#include "Remote.h"
#include <QtCore/QJsonArray>
#include <QtCore/QJsonDocument>
#include <QtCore/QEvent>
#include <QtGui/QEventPoint>
#include <QtNetwork/QNetworkAccessManager>
#include <QtNetwork/QNetworkReply>
#include <QtQuick/QQuickWindow>
#include <chrono>
#include <utility>
#include "Screen.h"

namespace theatre {

namespace {
constexpr std::chrono::seconds retry(1);
// The viewer repeats a held position well within this time.
constexpr std::chrono::seconds abandoned(5);
} // namespace

Remote::Remote(Screen &screen, QNetworkAccessManager &network, const QUrl &endpoint)
    : m_screen(screen), m_network(network), m_input(endpoint.resolved(QUrl("input"))) {
    m_abandoned.setSingleShot(true);
    m_abandoned.setInterval(abandoned);
    connect(&m_abandoned, &QTimer::timeout, this, &Remote::release);
    listen();
}

void Remote::listen() {
    QNetworkReply *reply = m_network.get(QNetworkRequest(m_input));
    reply->setParent(this);
    connect(reply, &QIODevice::readyRead, this, [this, reply] {
        while (reply->canReadLine())
            if (const QByteArray line = reply->readLine().trimmed(); !line.isEmpty())
                perform(QJsonDocument::fromJson(line).object());
    });
    connect(reply, &QNetworkReply::finished, this, [this, reply] {
        reply->deleteLater();
        release();
        QTimer::singleShot(retry, this, &Remote::listen);
    });
}

void Remote::perform(const QJsonObject &input) {
    if (!m_screen.window()) return;
    const int type = input["event"].toInt();
    if (type == QEvent::TabletRelease || type == QEvent::TouchEnd) {
        m_held = {};
        m_abandoned.stop();
    } else if (input["input"] != "key") {
        m_held = input;
        m_abandoned.start();
    }
    m_hand.sendLive(m_screen.window(), input);
}

void Remote::release() {
    if (m_held.isEmpty()) return;
    QJsonObject last = std::exchange(m_held, {});
    if (last["input"] == "pen") {
        last["event"] = QEvent::TabletRelease;
        last["button"] = int(Qt::LeftButton);
        last["buttons"] = 0;
    } else {
        last["event"] = QEvent::TouchEnd;
        QJsonObject point = last["points"][0].toObject();
        point["state"] = QEventPoint::Released;
        last["points"] = QJsonArray{point};
    }
    perform(last);
}

} // namespace theatre
