#include "Sender.h"
#include <QtCore/QBuffer>
#include <QtCore/QThread>
#include <QtNetwork/QNetworkAccessManager>
#include <QtNetwork/QNetworkReply>
#include <utility>

namespace theatre {

void Sender::send(const QByteArray &lines) {
    m_pending += lines;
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
    QNetworkReply *reply = m_network->post(request, body);
    connect(reply, &QNetworkReply::finished, reply, &QObject::deleteLater);
    return reply;
}

void Sender::sendScreen(int number, const QImage &image) {
    if (image == m_screen) {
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
