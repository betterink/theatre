#include "Player.h"
#include <QtCore/QCoreApplication>
#include <QtCore/QJsonArray>
#include <QtCore/QJsonDocument>
#include <QtGui/QTabletEvent>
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

QPointF position(const QJsonObject &event) { return {event["x"].toDouble(), event["y"].toDouble()}; }
} // namespace

Player::Player(Recorder &recorder, Screen &screen, QNetworkAccessManager &network, const QUrl &endpoint)
    : m_recorder(recorder), m_screen(screen), m_network(network), m_endpoint(endpoint),
      m_pen("theatre pen", 1, QInputDevice::DeviceType::Stylus, QPointingDevice::PointerType::Pen,
            QInputDevice::Capability::Position | QInputDevice::Capability::Pressure, 1, 3),
      m_eraser("theatre eraser", 2, QInputDevice::DeviceType::Stylus, QPointingDevice::PointerType::Eraser,
               QInputDevice::Capability::Position | QInputDevice::Capability::Pressure, 1, 3),
      m_finger("theatre finger", 3, QInputDevice::DeviceType::TouchScreen, QPointingDevice::PointerType::Finger,
               QInputDevice::Capability::Position, 10, 0) {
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
        send(m_screen.window(), step);
    }
    return true;
}

void Player::send(QWindow *window, const QJsonObject &input) {
    const QString kind = input["input"].toString();
    const auto type = QEvent::Type(input["event"].toInt());
    const auto time = quint64(input["time"].toDouble());
    const QPointF at = position(input);
    const auto button = Qt::MouseButton(input["button"].toInt());
    const auto buttons = Qt::MouseButtons(input["buttons"].toInt());
    if (kind == "pen") {
        m_last = input["tool"].toInt() == int(QPointingDevice::PointerType::Eraser) ? &m_eraser : &m_pen;
        QTabletEvent event(type, m_last, at, at, input["pressure"].toDouble(), float(input["tiltX"].toDouble()),
                           float(input["tiltY"].toDouble()), 0, input["rotation"].toDouble(), 0, Qt::NoModifier, button,
                           buttons);
        event.setTimestamp(time);
        QCoreApplication::sendEvent(window, &event);
    } else if (kind == "mouse") {
        const QPointingDevice *device =
            input["synthesized"].toBool() ? m_last : QPointingDevice::primaryPointingDevice();
        QMouseEvent event(type, at, at, at, button, buttons, Qt::NoModifier, device);
        event.setTimestamp(time);
        QCoreApplication::sendEvent(window, &event);
    } else if (kind == "touch") {
        m_last = &m_finger;
        QList<QEventPoint> points;
        const QJsonArray recorded = input["points"].toArray();
        for (const QJsonValue &each : recorded) {
            const QPointF point = position(each.toObject());
            points << QEventPoint(each["id"].toInt(), QEventPoint::State(each["state"].toInt()), point,
                                  window->mapToGlobal(point));
        }
        QTouchEvent event(type, &m_finger, Qt::NoModifier, points);
        event.setTimestamp(time);
        QCoreApplication::sendEvent(window, &event);
    } else if (kind == "wheel") {
        QWheelEvent event(at, at, {}, {input["dx"].toInt(), input["dy"].toInt()}, Qt::NoButton, Qt::NoModifier,
                          Qt::ScrollPhase(input["phase"].toInt()), false);
        event.setTimestamp(time);
        QCoreApplication::sendEvent(window, &event);
    } else if (kind == "key") {
        QKeyEvent event(type, input["key"].toInt(), Qt::KeyboardModifiers(input["modifiers"].toInt()),
                        input["text"].toString(), input["repeat"].toBool());
        event.setTimestamp(time);
        QCoreApplication::sendEvent(window, &event);
    }
}

void Player::finish(const QString &problem) {
    m_recorder.record("replayed", {{"steps", m_next}, {"of", m_steps.size()}, {"problem", problem}});
    QCoreApplication::quit();
}

} // namespace theatre
