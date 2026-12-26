#include <QtCore/QDebug>
#include <QtCore/QElapsedTimer>
#include <QtCore/QJsonArray>
#include <QtCore/QJsonDocument>
#include <QtCore/QJsonObject>
#include <QtGui/QGuiApplication>
#include <QtGui/QScreen>
#include <QtGui/QTabletEvent>
#include <QtNetwork/QTcpServer>
#include <QtNetwork/QTcpSocket>
#include <QtQml/QQmlApplicationEngine>
#include <QtQuick/QQuickWindow>
#include <atomic>
#include <chrono>
#include <optional>
#include <thread>
#include "Recorder.h"

namespace {

struct Server {
    QTcpServer tcp;
    QByteArray target;
    QList<QJsonObject> events;

    Server() {
        QObject::connect(&tcp, &QTcpServer::newConnection, &tcp, [this] {
            QTcpSocket *socket = tcp.nextPendingConnection();
            QObject::connect(socket, &QTcpSocket::readyRead, socket, [this, socket, data = QByteArray()]() mutable {
                data += socket->readAll();
                const qsizetype body = data.indexOf("\r\n\r\n") + 4;
                const qsizetype length = data.toLower().indexOf("content-length:") + 15;
                if (body < 4 || data.size() < body + data.mid(length, data.indexOf('\r', length) - length).toInt())
                    return;
                socket->write("HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n");
                socket->disconnectFromHost();
                target = data.left(data.indexOf(" HTTP"));
                if (target.contains("/screens/")) {
                    events << QJsonObject{{"type", "image"}, {"png", data.mid(body + 1, 3) == "PNG"}};
                    return;
                }
                for (const QByteArray &line : data.mid(body).split('\n'))
                    if (!line.isEmpty()) events << QJsonDocument::fromJson(line).object();
            });
        });
        if (!tcp.listen(QHostAddress::LocalHost)) qFatal() << tcp.errorString();
    }

    QJsonObject last(const char *type) const {
        for (auto event = events.crbegin(); event != events.crend(); ++event)
            if (event->value("type") == type) return *event;
        return {};
    }
};

bool check(const char *what, bool ok) {
    if (!ok) qCritical() << "failed:" << what;
    return ok;
}

void pen(QWindow &window, QEvent::Type type, double pressure, quint64 time) {
    const QPointF at(10.5, 20);
    QTabletEvent event(type, QPointingDevice::primaryPointingDevice(), at, at, pressure, 1, 2, 0, 0, 0, Qt::NoModifier,
                       Qt::LeftButton, Qt::LeftButton);
    event.setTimestamp(time);
    QCoreApplication::sendEvent(&window, &event);
}

} // namespace

int main(int argc, char **argv) {
    QGuiApplication app(argc, argv);
    Server server;
    const auto wait = [&](const char *type) {
        QElapsedTimer clock;
        clock.start();
        while (server.last(type).isEmpty() && clock.elapsed() < 5000)
            QCoreApplication::processEvents(QEventLoop::AllEvents, 10);
        return check(type, !server.last(type).isEmpty());
    };
    theatre::event("ignored");

    QQmlApplicationEngine engine;
    std::optional<theatre::Recorder> recorder;
    recorder.emplace(engine, QUrl(QString("http://127.0.0.1:%1/session/abc/").arg(server.tcp.serverPort())));
    engine.loadData("import QtQuick\nimport Theatre\n"
                    "Window { visible: true; Component.onCompleted: Theatre.event('ready', {pages: 2}) }");
    if (!wait("app") || !wait("loaded")) return 1;
    if (!check("target", server.target.startsWith("POST /session/abc/"))) return 1;
    if (!check("start first", server.events.first()["type"] == "start")) return 1;
    const QJsonObject ready = server.last("app");
    if (!check("app event", ready["name"] == "ready" && ready["data"]["pages"] == 2)) return 1;

    auto &window = *qobject_cast<QWindow *>(engine.rootObjects().first());
    if (!wait("image") || !wait("screen")) return 1;
    if (!check("first screen", server.last("screen")["screen"] == 1)) return 1;
    if (!check("upright content", server.last("screen")["turned"] == 0)) return 1;
    pen(window, QEvent::TabletPress, 0.25, 1234);
    if (!wait("input")) return 1;
    const QJsonObject press = server.last("input");
    if (!check("pen", press["input"] == "pen" && press["event"] == QEvent::TabletPress && press["x"] == 10.5
                          && press["pressure"] == 0.25 && press["tiltX"] == 1 && press["time"] == 1234))
        return 1;

    // Each is a quarter turn clockwise from the next.
    const QList<Qt::ScreenOrientation> turns{Qt::PortraitOrientation, Qt::LandscapeOrientation,
                                             Qt::InvertedPortraitOrientation, Qt::InvertedLandscapeOrientation};
    window.reportContentOrientationChange(turns[(turns.indexOf(window.screen()->primaryOrientation()) + 3) % 4]);
    window.setWidth(300);
    QKeyEvent key(QEvent::KeyPress, Qt::Key_A, Qt::NoModifier);
    QCoreApplication::sendEvent(&window, &key);
    QElapsedTimer held;
    held.start();
    while (held.elapsed() < 600)
        QCoreApplication::processEvents(QEventLoop::AllEvents, 10);
    if (!check("no screen while the pen is down", server.last("screen")["screen"] == 1)) return 1;
    pen(window, QEvent::TabletRelease, 0, 1300);
    held.start();
    while (server.last("screen")["screen"] != 2 && held.elapsed() < 5000)
        QCoreApplication::processEvents(QEventLoop::AllEvents, 10);
    if (!check("a screen after the pen lifts", server.last("screen")["screen"] == 2)) return 1;
    if (!check("content turned a quarter clockwise", server.last("screen")["turned"] == 90)) return 1;

    std::atomic_bool working = true;
    std::thread worker([&working] {
        while (working) {
            theatre::event("busy");
            std::this_thread::sleep_for(std::chrono::microseconds(20));
        }
    });
    {
        const theatre::Recorder second(engine, QUrl("http://127.0.0.1:9/session/abc/"));
        qWarning("two recorders");
    }

    constexpr int points = 5000;
    QElapsedTimer clock;
    clock.start();
    for (int i = 0; i < points; ++i)
        recorder->record("cost", {{"x", i * 0.1}, {"y", i * 0.2}, {"pressure", 0.5}, {"time", i}});
    qInfo() << "microseconds per event" << double(clock.nsecsElapsed()) / 1000 / points;
    qWarning("a warning");
    recorder.reset();
    working = false;
    worker.join();
    if (!wait("log")) return 1;
    if (!check("log text", server.last("log")["text"] == "a warning")) return 1;
    qsizetype costs = 0;
    double before = 0;
    for (const QJsonObject &event : std::as_const(server.events)) {
        if (event["type"] == "image") continue;
        if (!check("time order", event["t"].toDouble() >= before)) return 1;
        before = event["t"].toDouble();
        costs += event["type"] == "cost";
    }
    return check("every event before exit", costs == points) ? 0 : 1;
}
