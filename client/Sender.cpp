#include "Sender.h"
#include <QtCore/QBuffer>
#include <QtCore/QJsonArray>
#include <QtCore/QJsonDocument>
#include <QtCore/QJsonObject>
#include <QtCore/QThread>
#include <QtNetwork/QNetworkAccessManager>
#include <QtNetwork/QNetworkReply>
#include <chrono>
#include <utility>

namespace theatre {

namespace {
constexpr qsizetype largestBacklog = 16 * 1024 * 1024;
constexpr std::chrono::seconds patience(10);
} // namespace

void Sender::send(const QByteArray &lines) {
    if (m_pending.size() + lines.size() > largestBacklog) m_lost += lines.size();
    else m_pending += lines;
    if (!m_busy) next();
}

void Sender::close() {
    m_closing = true;
    if (!m_busy) thread()->quit();
}

QNetworkReply *Sender::post(const QString &path, const char *type, const QByteArray &body) {
    m_busy = true;
    if (!m_network) m_network = new QNetworkAccessManager(this);
    QNetworkRequest request(m_endpoint.resolved(QUrl(path)));
    request.setHeader(QNetworkRequest::ContentTypeHeader, type);
    request.setTransferTimeout(patience);
    QNetworkReply *reply = m_network->post(request, body);
    connect(reply, &QNetworkReply::finished, reply, &QObject::deleteLater);
    return reply;
}

void Sender::sendScreen(int number, const QImage &image) {
    if (image == m_screen && !m_comparing) {
        send(QByteArray("{\"type\":\"image\",\"screen\":%1,\"as\":%2}\n")
                 .replace("%1", QByteArray::number(number))
                 .replace("%2", QByteArray::number(m_screenNumber)));
        return;
    }
    QByteArray png;
    QBuffer buffer(&png);
    buffer.open(QIODevice::WriteOnly);
    image.save(&buffer, "PNG", 80);
    QNetworkReply *reply = post("screens/" + QString::number(number), "image/png", png);
    connect(reply, &QNetworkReply::finished, this, [this, reply, number, image] {
        if (reply->error() == QNetworkReply::NoError) {
            m_screen = image;
            m_screenNumber = number;
        }
        if (m_comparing) compare(number, image);
        else next();
    });
}

void Sender::compare(int number, const QImage &image) {
    QNetworkRequest request(m_endpoint.resolved(QUrl("screens/" + QString::number(number))));
    request.setTransferTimeout(patience);
    QNetworkReply *reply = m_network->get(request);
    connect(reply, &QNetworkReply::finished, this, [this, reply, number, image] {
        reply->deleteLater();
        const QImage recorded = QImage::fromData(reply->readAll()).convertToFormat(QImage::Format_RGB32);
        const QImage now = image.convertToFormat(QImage::Format_RGB32);
        QJsonObject result{{"type", "compared"}, {"screen", number}};
        if (recorded.size() != now.size()) {
            result["problem"] = recorded.isNull() ? "no recorded screen" : "another size";
        } else {
            qint64 different = 0;
            QRect area;
            for (int y = 0; y < now.height(); ++y) {
                const auto *a = reinterpret_cast<const QRgb *>(recorded.constScanLine(y));
                const auto *b = reinterpret_cast<const QRgb *>(now.constScanLine(y));
                for (int x = 0; x < now.width(); ++x) {
                    if (a[x] == b[x]) continue;
                    ++different;
                    area |= QRect(x, y, 1, 1);
                }
            }
            result["different"] = different;
            result["area"] = QJsonArray{area.x(), area.y(), area.width(), area.height()};
        }
        m_pending += QJsonDocument(result).toJson(QJsonDocument::Compact) + '\n';
        next();
    });
}

void Sender::next() {
    if (m_pending.isEmpty()) {
        m_busy = false;
        emit idle();
        if (m_closing) thread()->quit();
        return;
    }
    const QByteArray lines = std::exchange(m_pending, {});
    QNetworkReply *reply = post("events", "application/x-ndjson", lines);
    connect(reply, &QNetworkReply::finished, this, [this, reply, size = lines.size()] {
        if (reply->error() != QNetworkReply::NoError) m_lost += size;
        else if (m_lost)
            m_pending += "{\"type\":\"lost\",\"bytes\":" + QByteArray::number(std::exchange(m_lost, 0)) + "}\n";
        next();
    });
}

} // namespace theatre
