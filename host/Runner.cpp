#include "Runner.h"
#include <QtCore/QCoreApplication>
#include <QtCore/QFile>
#include <QtCore/QFileInfo>
#include <QtCore/QJsonArray>
#include <QtCore/QProcess>
#include <QtCore/QTimer>
#include <QtNetwork/QTcpSocket>
#include <chrono>

namespace {
constexpr std::chrono::seconds silence(15);
constexpr std::chrono::seconds patience(5);
} // namespace

void runInstalledApp(int argc, char **argv, const QJsonObject &handoff, QString &self) {
    QCoreApplication app(argc, argv);
    self = QCoreApplication::applicationFilePath();
    const QString binary = handoff["binary"].toString();
    QTcpSocket owner;
    owner.setSocketDescriptor(handoff["socket"].toInt());
    QProcess child;
    child.setProcessChannelMode(QProcess::ForwardedChannels);
    child.setWorkingDirectory(QFileInfo(binary).path());
    QProcessEnvironment environment = QProcessEnvironment::systemEnvironment();
    const QJsonObject added = handoff["env"].toObject();
    for (auto each = added.begin(); each != added.end(); ++each)
        environment.insert(each.key(), each.value().toString());
    child.setProcessEnvironment(environment);
    QTimer silent;
    silent.setSingleShot(true);
    const auto stop = [&child] {
        child.terminate();
        QTimer::singleShot(patience, &child, &QProcess::kill);
    };
    QObject::connect(&silent, &QTimer::timeout, &child, stop);
    QObject::connect(&owner, &QTcpSocket::disconnected, &child, stop);
    QObject::connect(&owner, &QTcpSocket::readyRead, &silent, [&] {
        owner.readAll();
        silent.start(silence);
    });
    QObject::connect(&child, &QProcess::finished, &app, &QCoreApplication::quit);
    QObject::connect(&child, &QProcess::errorOccurred, &app, [&app](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart) app.quit();
    });
    QStringList arguments;
    for (const QJsonValue argument : handoff["args"].toArray())
        arguments << argument.toString();
    child.start(binary, arguments);
    silent.start(silence);
    app.exec();
    for (const QJsonValue file : handoff["files"].toArray())
        QFile::remove(file.toString());
    owner.disconnectFromHost();
    if (owner.state() != QAbstractSocket::UnconnectedState) owner.waitForDisconnected(1000);
}
