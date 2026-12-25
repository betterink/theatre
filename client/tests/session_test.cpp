#include <QtCore/QCoreApplication>
#include <QtCore/QDebug>
#include <QtCore/QDir>
#include <QtCore/QFile>
#include <QtCore/QFileInfo>
#include <QtCore/QTemporaryDir>
#include <QtQml/QQmlApplicationEngine>
#include <QtQml/QQmlExtensionPlugin>
#include "Counter.h"
#include "Session.h"

Q_IMPORT_QML_PLUGIN(Fixture_AppPlugin)
Q_IMPORT_QML_PLUGIN(Fixture_OtherPlugin)

namespace {

void write(const QString &path, const QByteArray &data) {
    QDir().mkpath(QFileInfo(path).path());
    QFile file(path);
    if (!file.open(QIODevice::WriteOnly) || file.write(data) != data.size()) qFatal() << file.errorString() << path;
}

void copy(const QString &from, const QString &to, const QByteArray &before, const QByteArray &after) {
    QFile file(from);
    if (!file.open(QIODevice::ReadOnly)) qFatal() << file.errorString() << from;
    const QByteArray data = file.readAll().replace(before, after);
    file.close();
    write(to, data);
}

bool shows(const QQmlApplicationEngine &engine, const QString &expected) {
    const QList<QObject *> roots = engine.rootObjects();
    const QString actual =
        roots.size() == 1 ? roots.first()->property("text").toString() : QString::number(roots.size()) + " roots";
    if (actual != expected) qCritical().noquote() << "expected" << expected << "got" << actual;
    return actual == expected;
}

} // namespace

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    QTemporaryDir server;
    for (const QString &file : QStringList{"Fixture/App/Main.qml", "Fixture/App/screens/Screen.qml",
                                           "Fixture/App/Theme.qml", "Fixture/Other/Badge.qml"})
        copy(FIXTURE_DIR "/" + file, server.filePath(file), "compiled", "served");
    write(server.filePath("Fixture/App/qmldir"), "prefer :/qt/qml/Fixture/App/\n");
    write(server.filePath("Fixture/App/screens/qmldir"), "prefer :/qt/qml/Fixture/App/\n");
    write(server.filePath("Fixture/Other/qmldir"), "prefer :/qt/qml/Fixture/Other/\n");

    Counter counter;
    QQmlApplicationEngine engine;
    engine.setInitialProperties({{"counter", QVariant::fromValue(&counter)}});
    theatre::Session session(engine, QUrl::fromLocalFile(server.path()), {"Fixture.App"});
    session.load("Fixture.App", "Main");
    if (!shows(engine, "main:served screen:served count:0 badge:compiled theme:served")) return 1;

    counter.increment();
    const QString screen = server.filePath("Fixture/App/screens/Screen.qml");
    const QString theme = server.filePath("Fixture/App/Theme.qml");
    copy(screen, screen, "served", "edited");
    copy(theme, theme, "served", "edited");
    session.reload();
    if (!shows(engine, "main:served screen:edited count:1 badge:compiled theme:edited")) return 1;
    return 0;
}
