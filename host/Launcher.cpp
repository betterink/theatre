#include "Launcher.h"
#include <QtCore/QCoreApplication>
#include <QtCore/QDir>
#include <QtCore/QJsonDocument>
#include <QtCore/QJsonObject>
#include <QtCore/QRandomGenerator>
#include <QtCore/QSettings>
#include <QtNetwork/QNetworkInterface>
#include <chrono>
#include <utility>

namespace {
constexpr int protocol = 1;
constexpr quint16 port = 8432;
constexpr int attempts = 5;
constexpr qsizetype longestRequest = 4096;
constexpr std::chrono::seconds silence(15);

QStringList pairedTokens() {
    return QSettings(QDir::homePath() + "/.theatre-host.ini", QSettings::IniFormat).value("tokens").toStringList();
}

void addPairedToken(const QString &token) {
    QSettings settings(QDir::homePath() + "/.theatre-host.ini", QSettings::IniFormat);
    settings.setValue("tokens", settings.value("tokens").toStringList() << token);
}
} // namespace

struct Launcher::App {
    QQmlApplicationEngine engine;
    theatre::Session session;
    App(Display &display, const QUrl &server, const QString &token) : session(engine, server, {}, token) {
        display.follow(engine);
        engine.setInitialProperties({{"app", server.resolved(QUrl("app/Main.qml"))}});
        session.load("Theatre.Host", "Main");
    }
};

Launcher::Launcher(Display &display, const QHostAddress &address, const QString &code) : m_display(display) {
    if (code.isEmpty()) renewCode();
    else m_code = code;
    m_silence.setSingleShot(true);
    m_silence.setInterval(silence);
    connect(&m_silence, &QTimer::timeout, this, &Launcher::close);
    connect(&m_tcp, &QTcpServer::newConnection, this, [this] {
        while (QTcpSocket *socket = m_tcp.nextPendingConnection())
            accept(socket);
    });
    if (!m_tcp.listen(address, port)) {
        m_addresses << m_tcp.errorString();
        return;
    }
    const QList<QHostAddress> all =
        address == QHostAddress::AnyIPv4 ? QNetworkInterface::allAddresses() : QList<QHostAddress>{address};
    for (const QHostAddress &each : all)
        if (each.protocol() == QAbstractSocket::IPv4Protocol && (all.size() == 1 || !each.isLoopback()))
            m_addresses << each.toString();
}

Launcher::~Launcher() = default;

void Launcher::renewCode() {
    m_attempts = 0;
    m_code = QString::number(QRandomGenerator::system()->bounded(100000, 1000000));
    emit codeChanged();
}

void Launcher::accept(QTcpSocket *socket) {
    connect(socket, &QTcpSocket::disconnected, socket, &QObject::deleteLater);
    connect(socket, &QTcpSocket::disconnected, this, [this, socket] {
        if (socket == m_owner) close();
    });
    connect(socket, &QTcpSocket::readyRead, this, [this, socket] {
        while (socket->canReadLine()) {
            const QByteArray line = socket->readLine();
            if (socket == m_owner) m_silence.start();
            if (line == "\n") continue;
            const QJsonObject reply = answer(socket, QJsonDocument::fromJson(line).object());
            socket->write(QJsonDocument(reply).toJson(QJsonDocument::Compact) + '\n');
        }
        if (socket->bytesAvailable() > longestRequest) socket->abort();
    });
}

QJsonObject Launcher::answer(QTcpSocket *socket, const QJsonObject &request) {
    if (request["protocol"].toInt() != protocol)
        return {{"error", QString("this host speaks version %1; update it with: theatre host").arg(protocol)}};
    if (request.contains("pair")) return pair(request["pair"].toString());
    const QString token = request["token"].toString();
    if (token.isEmpty() || !pairedTokens().contains(token)) return {{"error", "not paired; run: theatre pair"}};
    if (m_app) return {{"error", "another app is open"}};
    const QUrl server(request["open"].toString());
    if (server.scheme() != "http") return {{"error", "expected an http address to open"}};
    start(socket, server, request["session"].toString());
    return {{"qt", qVersion()}};
}

QJsonObject Launcher::pair(const QString &code) {
    if (code != m_code) {
        if (++m_attempts == attempts) renewCode();
        return {{"error", "wrong code"}};
    }
    renewCode();
    QByteArray random(32, Qt::Uninitialized);
    QRandomGenerator::system()->generate(random.begin(), random.end());
    const QString token = QString::fromLatin1(random.toHex());
    addPairedToken(token);
    return {{"token", token}};
}

void Launcher::start(QTcpSocket *socket, const QUrl &server, const QString &session) {
    m_owner = socket;
    m_app = std::make_unique<App>(m_display, server, session);
    // The app's own Qt.quit() returns to the launcher.
    disconnect(&m_app->engine, &QQmlEngine::quit, QCoreApplication::instance(), nullptr);
    connect(&m_app->engine, &QQmlEngine::quit, this, &Launcher::close, Qt::QueuedConnection);
    m_silence.start();
    emit openChanged();
}

void Launcher::close() {
    if (!m_app) return;
    m_silence.stop();
    m_app.reset();
    if (QTcpSocket *owner = std::exchange(m_owner, nullptr)) owner->disconnectFromHost();
    emit openChanged();
}
