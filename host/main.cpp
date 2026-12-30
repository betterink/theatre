#include <QtGui/QGuiApplication>
#include <QtQml/QQmlApplicationEngine>
#include <QtQml/QQmlExtensionPlugin>
#include "Beacon.h"
#include "Display.h"
#include "Launcher.h"
#include "Session.h"
#include "Toolkit.h"

Q_IMPORT_QML_PLUGIN(Ink_StrokesPlugin)

int main(int argc, char **argv) {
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
                          qEnvironmentVariable("THEATRE_TEST_CODE"));
        Beacon beacon(launcher, qEnvironmentVariable("THEATRE_MDNS_PORT", "5353").toUShort());
        engine.setInitialProperties({{"launcher", QVariant::fromValue(&launcher)}});
        engine.loadFromModule("Theatre.Host", "Launcher");
        return app.exec();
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
