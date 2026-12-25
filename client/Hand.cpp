#include "Hand.h"
#include <QtCore/QCoreApplication>
#include <QtCore/QJsonArray>
#include <QtCore/QJsonObject>
#include <QtGui/QTabletEvent>
#include <QtGui/QWindow>

namespace theatre {

namespace {
QPointF position(const QJsonObject &event) { return {event["x"].toDouble(), event["y"].toDouble()}; }
} // namespace

Hand::Hand()
    : m_pen("theatre pen", 1, QInputDevice::DeviceType::Stylus, QPointingDevice::PointerType::Pen,
            QInputDevice::Capability::Position | QInputDevice::Capability::Pressure, 1, 3),
      m_eraser("theatre eraser", 2, QInputDevice::DeviceType::Stylus, QPointingDevice::PointerType::Eraser,
               QInputDevice::Capability::Position | QInputDevice::Capability::Pressure, 1, 3),
      m_finger("theatre finger", 3, QInputDevice::DeviceType::TouchScreen, QPointingDevice::PointerType::Finger,
               QInputDevice::Capability::Position, 10, 0) {}

void Hand::send(QWindow *window, const QJsonObject &input) {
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
        m_accepted = event.isAccepted();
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

void Hand::sendLive(QWindow *window, const QJsonObject &input) {
    send(window, input);
    if (input["input"] != "pen" || m_accepted
        || !QCoreApplication::testAttribute(Qt::AA_SynthesizeMouseForUnhandledTabletEvents))
        return;
    QJsonObject mouse = input;
    mouse["input"] = "mouse";
    mouse["synthesized"] = true;
    const int type = input["event"].toInt();
    mouse["event"] = type == QEvent::TabletPress     ? QEvent::MouseButtonPress
                     : type == QEvent::TabletRelease ? QEvent::MouseButtonRelease
                                                     : QEvent::MouseMove;
    send(window, mouse);
}

} // namespace theatre
