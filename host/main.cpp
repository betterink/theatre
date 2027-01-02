#include <QtGui/QGuiApplication>
#include <QtQml/QQmlApplicationEngine>
#include <QtCore/QFile>
#include <QtCore/QJsonDocument>
#include <QtQml/QQmlExtensionPlugin>
#include <unistd.h>
#include "Beacon.h"
#include "Display.h"
#include "Launcher.h"
#include "Runner.h"
#include "Session.h"
#include "Toolkit.h"

Q_IMPORT_QML_PLUGIN(Ink_StrokesPlugin)

namespace {
// handoff: receives the installed app that the launcher was asked to run
int show(int argc, char **argv, QByteArray &handoff, QString &self) {
    const QString server = qEnvironmentVariable("THEATRE_SERVER");
    const QString installed = qEnvironmentVariable("THEATRE_APP");
    QGuiApplication app(argc, argv);
    Display display;
    Ink::registerTypes();
    QQmlApplicationEngine engine;
    display.follow(engine);
    if (server.isEmpty() && installed.isEmpty()) {
        app.setQuitOnLastWindowClosed(false);
        Launcher launcher(display, QHostAddress(qEnvironmentVariable("THEATRE_LISTEN", "10.11.99.1")),
                          qEnvironmentVariable("THEATRE_TEST_CODE"), qEnvironmentVariableIsSet("THEATRE_TEST_TAP"));
        Beacon beacon(launcher, qEnvironmentVariable("THEATRE_MDNS_PORT", "5353").toUShort());
        engine.setInitialProperties({{"launcher", QVariant::fromValue(&launcher)}});
        engine.loadFromModule("Theatre.Host", "Launcher");
        self = QCoreApplication::applicationFilePath();
        const int code = app.exec();
        handoff = launcher.handoff();
        return code;
    }
    if (server.isEmpty()) {
        engine.setInitialProperties({{"app", QUrl::fromLocalFile(installed + "/Main.qml")}});
        engine.loadFromModule("Theatre.Host", "Main");
        return app.exec();
    }
    engine.setInitialProperties({{"app", QUrl(server).resolved(QUrl("app/Main.qml"))}});
    theatre::Session session(engine, QUrl(server), {});
    session.load("Theatre.Host", "Main");
    return app.exec();
}
} // namespace

// The launcher and an installed app take turns as this process, so each has the display to itself.
int main(int argc, char **argv) {
    QString self;
    if (const QByteArray handoff = qgetenv("THEATRE_RUN"); !handoff.isEmpty()) {
        qunsetenv("THEATRE_RUN");
        runInstalledApp(argc, argv, QJsonDocument::fromJson(handoff).object(), self);
    } else {
        QByteArray next;
        const int code = show(argc, argv, next, self);
        if (next.isEmpty()) return code;
        qputenv("THEATRE_RUN", next);
    }
    const QByteArray program = QFile::encodeName(self);
    execl(program.constData(), program.constData(), nullptr);
    return 1;
}
