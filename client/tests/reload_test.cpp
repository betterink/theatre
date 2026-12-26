#include <QtCore/QCoreApplication>
#include <QtGui/QGuiApplication>
#include <QtGui/QPointingDevice>
#include <QtGui/QTabletEvent>
#include <QtGui/QWindow>
#include <QtCore/QDebug>
#include <QtCore/QEventLoop>
#include <QtCore/QFile>
#include <QtCore/QPointer>
#include <QtCore/QTimer>
#include <QtNetwork/QTcpServer>
#include <QtNetwork/QTcpSocket>
#include <QtQml/QQmlApplicationEngine>
#include <QtQml/QQmlExtensionPlugin>
#include <algorithm>
#include <functional>
#include <utility>
#include "Counter.h"
#include "Session.h"

Q_IMPORT_QML_PLUGIN(Fixture_AppPlugin)
Q_IMPORT_QML_PLUGIN(Fixture_OtherPlugin)

namespace {

const QByteArray screen = "/Fixture/App/screens/Screen.qml";

QByteArray source(const QString &path, const QByteArray &word) {
    QFile file(FIXTURE_DIR "/Fixture/App/" + path);
    if (!file.open(QIODevice::ReadOnly)) qFatal() << file.errorString() << path;
    return file.readAll().replace("compiled", word);
}

bool waitFor(const std::function<bool()> &done, int timeout = 5000) {
    QEventLoop loop;
    QTimer poll;
    QObject::connect(&poll, &QTimer::timeout, &loop, [&] {
        if (done()) loop.quit();
    });
    poll.start(5);
    QTimer::singleShot(timeout, &loop, &QEventLoop::quit);
    loop.exec();
    return done();
}

bool expect(const char *what, const std::function<bool()> &done) {
    if (waitFor(done)) return true;
    qCritical() << "timed out waiting for" << what;
    return false;
}

QString shown(const QQmlApplicationEngine &engine) {
    const QList<QObject *> roots = engine.rootObjects();
    return roots.size() == 1 ? roots.first()->property("text").toString() : QString::number(roots.size()) + " roots";
}

struct Server {
    QTcpServer tcp;
    QHash<QByteArray, QByteArray> files;
    QByteArray held;
    QList<std::pair<QTcpSocket *, QByteArray>> parked;
    QPointer<QTcpSocket> events;
    int subscriptions = 0;
    QByteArray lastEventId;

    Server() {
        QObject::connect(&tcp, &QTcpServer::newConnection, &tcp, [this] {
            while (QTcpSocket *socket = tcp.nextPendingConnection())
                accept(socket);
        });
        if (!tcp.listen(QHostAddress::LocalHost)) qFatal() << tcp.errorString();
    }

    void accept(QTcpSocket *socket) {
        QObject::connect(socket, &QTcpSocket::disconnected, socket, &QObject::deleteLater);
        QObject::connect(socket, &QTcpSocket::readyRead, socket,
                         [this, socket, path = QByteArray(), id = QByteArray()]() mutable {
                             while (socket->canReadLine()) {
                                 const QByteArray line = socket->readLine();
                                 if (path.isEmpty()) path = line.split(' ').value(1);
                                 else if (line.toLower().startsWith("last-event-id:")) id = line.mid(14).trimmed();
                                 else if (line == "\r\n") {
                                     if (path == "/events") lastEventId = id;
                                     respond(socket, path);
                                 }
                             }
                         });
    }

    void respond(QTcpSocket *socket, const QByteArray &path) {
        if (path == "/events") {
            socket->write("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n");
            events = socket;
            ++subscriptions;
        } else if (path == held) {
            parked.append({socket, file(path)});
        } else {
            finish(socket, file(path));
        }
    }

    QByteArray file(const QByteArray &path) const {
        const auto found = files.constFind(path);
        if (found == files.cend()) return "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n";
        return "HTTP/1.1 200 OK\r\nContent-Length: " + QByteArray::number(found->size())
               + "\r\nConnection: close\r\n\r\n" + *found;
    }

    void release() {
        held.clear();
        for (const auto &[socket, response] : std::exchange(parked, {}))
            finish(socket, response);
    }

    static void finish(QTcpSocket *socket, const QByteArray &response) {
        socket->write(response);
        socket->disconnectFromHost();
    }
};

} // namespace

int main(int argc, char **argv) {
    QGuiApplication app(argc, argv);
    Server server;
    server.files = {{"/Fixture/App/Main.qml", source("Main.qml", "served")},
                    {"/Fixture/App/qmldir", "prefer :/qt/qml/Fixture/App/\n"},
                    {"/Fixture/App/screens/qmldir", "prefer :/qt/qml/Fixture/App/\n"},
                    {"/Fixture/App/Theme.qml", source("Theme.qml", "served")},
                    {screen, source("screens/Screen.qml", "served")}};
    const auto edit = [&](const QByteArray &word) { server.files[screen] = source("screens/Screen.qml", word); };
    const auto send = [&](const QByteArray &data) { server.events->write(data); };

    Counter counter;
    QQmlApplicationEngine engine;
    engine.setInitialProperties({{"counter", QVariant::fromValue(&counter)}});
    qsizetype most = 0;
    int failures = 0;
    QObject::connect(&engine, &QQmlApplicationEngine::objectCreated,
                     [&] { most = std::max(most, engine.rootObjects().size()); });
    QObject::connect(&engine, &QQmlApplicationEngine::objectCreationFailed, [&] { ++failures; });
    const auto shows = [&](const QString &expected) {
        if (waitFor([&] { return shown(engine) == expected; }) && most == 1) return true;
        qCritical().noquote() << "expected" << expected << "got" << shown(engine) << "after" << most << "roots at once";
        return false;
    };

    const QUrl url("http://127.0.0.1:" + QString::number(server.tcp.serverPort()) + "/");
    theatre::Session session(engine, url, {"Fixture.App"});
    session.load("Fixture.App", "Main");
    if (!shows("main:served screen:served count:0 badge:compiled theme:served")) return 1;
    if (!expect("the event stream", [&] { return server.subscriptions == 1; })) return 1;

    if (!server.lastEventId.isEmpty()) return 1;

    counter.increment();
    edit("edited");
    send(": ping\n\nevent: rel");
    waitFor([] { return false; }, 100);
    send("oad\nid: a.1\ndata: 1\n\n");
    if (!shows("main:served screen:edited count:1 badge:compiled theme:served")) return 1;

    edit("twice");
    send("event: reload\ndata: 2\n\nevent: reload\ndata: 3\n\n");
    if (!shows("main:served screen:twice count:1 badge:compiled theme:served")) return 1;

    server.held = screen;
    edit("stale");
    send("event: reload\ndata: 4\n\n");
    if (!expect("a load in flight", [&] { return !server.parked.isEmpty(); })) return 1;
    edit("latest");
    send("event: reload\ndata: 5\n\n");
    server.events->disconnectFromHost();
    if (!expect("a reconnect", [&] { return server.subscriptions == 2; })) return 1;
    if (server.lastEventId != "a.1") return 1;
    server.release();
    if (!shows("main:served screen:latest count:1 badge:compiled theme:served")) return 1;

    edit("again");
    send("event: reload\ndata: 6\n\n");
    if (!shows("main:served screen:again count:1 badge:compiled theme:served")) return 1;

    QWindow window;
    const QPointingDevice second("second", 2, QInputDevice::DeviceType::Stylus, QPointingDevice::PointerType::Pen,
                                 QInputDevice::Capability::Position, 1, 1);
    const auto pen = [&](QEvent::Type type, const QPointingDevice *device) {
        const bool down = type == QEvent::TabletPress;
        const Qt::MouseButtons buttons = down ? Qt::LeftButton : Qt::NoButton;
        QTabletEvent event(type, device, {}, {}, down ? 1 : 0, 0, 0, 0, 0, 0, Qt::NoModifier, Qt::LeftButton, buttons);
        QCoreApplication::sendEvent(&window, &event);
    };
    const auto held = [&](const char *when) {
        QCoreApplication::processEvents();
        if (shown(engine) == "main:served screen:again count:1 badge:compiled theme:served") return true;
        qCritical() << "reloaded" << when;
        return false;
    };
    pen(QEvent::TabletPress, QPointingDevice::primaryPointingDevice());
    pen(QEvent::TabletPress, &second);
    edit("lifted");
    session.reload();
    if (!held("while the pen was down")) return 1;
    pen(QEvent::TabletRelease, &second);
    if (!held("while one of two pens was down")) return 1;
    pen(QEvent::TabletRelease, QPointingDevice::primaryPointingDevice());
    if (!shows("main:served screen:lifted count:1 badge:compiled theme:served")) return 1;

    server.files[screen] = "import QtQml\nQtObject {\n";
    send("event: reload\ndata: 7\n\n");
    if (!expect("a failed load", [&] { return failures == 1; })) return 1;
    edit("fixed");
    send("event: reload\ndata: 8\n\n");
    if (!shows("main:served screen:fixed count:1 badge:compiled theme:served")) return 1;
    return 0;
}
