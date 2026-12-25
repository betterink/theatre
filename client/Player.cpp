#include "Player.h"
#include <QtCore/QCoreApplication>
#include <QtCore/QJsonDocument>
#include <QtNetwork/QNetworkAccessManager>
#include <QtNetwork/QNetworkReply>
#include <QtQuick/QQuickWindow>
#include <algorithm>
#include <chrono>
#include <utility>
#include "Recorder.h"
#include "Screen.h"

namespace theatre {

namespace {
constexpr qint64 patience = 10000;
constexpr std::chrono::milliseconds poll(5);
} // namespace

Player::Player(Recorder &recorder, Screen &screen, QNetworkAccessManager &network, const QUrl &endpoint)
    : m_recorder(recorder), m_screen(screen), m_network(network), m_endpoint(endpoint) {
    m_timer.setTimerType(Qt::PreciseTimer);
    m_timer.setSingleShot(true);
    connect(&m_timer, &QTimer::timeout, this, &Player::play);
    QNetworkReply *reply = m_network.get(QNetworkRequest(m_endpoint.resolved(QUrl("replay"))));
    connect(reply, &QNetworkReply::finished, this, [this, reply] {
        reply->deleteLater();
        const QList<QByteArray> lines = reply->readAll().split('\n');
        for (const QByteArray &line : lines)
            if (!line.isEmpty()) m_steps << QJsonDocument::fromJson(line).object();
        if (m_steps.isEmpty()) return finish("the recording has nothing to replay");
        play();
    });
}

void Player::loaded() {
    ++m_loads;
    if (!m_steps.isEmpty()) play();
}

void Player::play() {
    while (m_next < m_steps.size()) {
        const QJsonObject &step = m_steps[m_next];
        const double early = m_clock.isValid() ? step["t"].toDouble() - m_origin - double(m_clock.elapsed()) : 0;
        if (early >= 1 && step["type"] != "loaded") return m_timer.start(int(early));
        if (!m_waiting.isValid()) m_waiting.start();
        if (!perform(step)) {
            if (m_waiting.elapsed() < patience) return m_timer.start(poll);
            return finish(QString("no %1 within %2 s").arg(step["type"].toString()).arg(patience / 1000));
        }
        // Time spent waiting moves everything that follows.
        if (m_waiting.elapsed() > 0 || step["type"] == "loaded") {
            m_origin = step["t"].toDouble();
            m_clock.start();
        }
        m_waiting.invalidate();
        ++m_next;
    }
    if (m_screen.isSending()) return m_timer.start(poll);
    finish();
}

bool Player::perform(const QJsonObject &step) {
    const QString type = step["type"].toString();
    if (type == "loaded") {
        if (m_loads == 0) return false;
        --m_loads;
    } else if (type == "screen") {
        if (m_screen.isSending() || !m_screen.window()) return false;
        m_screen.grab(step["screen"].toInt());
    } else if (type == "reload") {
        QNetworkRequest request(m_endpoint.resolved(QUrl("versions/" + QString::number(step["version"].toInt()))));
        request.setHeader(QNetworkRequest::ContentTypeHeader, "text/plain");
        QNetworkReply *reply = m_network.post(request, QByteArray());
        connect(reply, &QNetworkReply::finished, reply, &QObject::deleteLater);
    } else {
        if (!m_screen.window()) return false;
        m_hand.send(m_screen.window(), step);
    }
    return true;
}

void Player::finish(const QString &problem) {
    m_recorder.record("replayed", {{"steps", m_next}, {"of", m_steps.size()}, {"problem", problem}});
    QCoreApplication::quit();
}

} // namespace theatre
