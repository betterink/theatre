#include <QtGui/QGuiApplication>
#include <QtQml/QQmlApplicationEngine>
#include <QtQml/QQmlExtensionPlugin>
#include <optional>
#include "AppState.h"
#include "Session.h"

Q_IMPORT_QML_PLUGIN(ExamplePlugin)

int main(int argc, char **argv) {
    QGuiApplication app(argc, argv);
    AppState appState;
    QQmlApplicationEngine engine;
    engine.setInitialProperties({{"appState", QVariant::fromValue(&appState)}});
    const QString server = qEnvironmentVariable("THEATRE_SERVER");
    std::optional<theatre::Session> session;
    if (server.isEmpty()) {
        engine.loadFromModule("Example", "Main");
    } else {
        session.emplace(engine, QUrl(server), QStringList{"Example"});
        session->load("Example", "Main");
    }
    return app.exec();
}
