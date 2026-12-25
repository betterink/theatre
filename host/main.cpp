#include <QtGui/QGuiApplication>
#include <QtQml/QQmlApplicationEngine>
#include "Session.h"

int main(int argc, char **argv) {
    const QString server = qEnvironmentVariable("THEATRE_SERVER");
    const QString installed = qEnvironmentVariable("THEATRE_APP");
    if (server.isEmpty() && installed.isEmpty()) {
        qCritical("usage: THEATRE_SERVER=http://HOST:PORT/ or THEATRE_APP=DIR theatre-host");
        return 1;
    }
    QGuiApplication app(argc, argv);
    QQmlApplicationEngine engine;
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
