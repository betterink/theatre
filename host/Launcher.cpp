#include "Launcher.h"
#include <QtCore/QCoreApplication>
#include <QtCore/QCryptographicHash>
#include <QtCore/QDir>
#include <QtCore/QJsonArray>
#include <QtCore/QJsonDocument>
#include <QtCore/QJsonObject>
#include <QtCore/QMessageAuthenticationCode>
#include <QtCore/QRandomGenerator>
#include <QtCore/QSettings>
#include <QtCore/QSysInfo>
#include <QtNetwork/QNetworkInterface>
#include <chrono>
#include <unistd.h>
#include <utility>

namespace {
constexpr int protocol = 2;
constexpr int attempts = 5;
constexpr qsizetype longestRequest = 1 << 20;
constexpr std::chrono::seconds silence(15);

QStringList pairedTokens() {
    return QSettings(QDir::homePath() + "/.theatre-host.ini", QSettings::IniFormat).value("tokens").toStringList();
}

void addPairedToken(const QString &token) {
    QSettings settings(QDir::homePath() + "/.theatre-host.ini", QSettings::IniFormat);
    settings.setValue("tokens", settings.value("tokens").toStringList() << token);
}

QString randomHex(qsizetype bytes) {
    QByteArray random(bytes, Qt::Uninitialized);
    QRandomGenerator::system()->generate(random.begin(), random.end());
    return QString::fromLatin1(random.toHex());
}

bool isFileName(const QString &name) {
    return !name.isEmpty() && !name.contains('/') && !name.startsWith('.');
}

bool proves(const QString &proof, const QByteArray &message) {
    for (const QString &token : pairedTokens()) {
        const QByteArray key = QByteArray::fromHex(token.toLatin1());
        if (QMessageAuthenticationCode::hash(message, key, QCryptographicHash::Sha256).toHex() == proof.toLatin1())
            return true;
    }
    return false;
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

Launcher::Launcher(Display &display, const QHostAddress &address, const QString &code)
    : m_display(display), m_address(address) {
    const QSettings settings(QDir::homePath() + "/.theatre-host.ini", QSettings::IniFormat);
    m_wifi = address == QHostAddress::AnyIPv4 || settings.value("wifi").toBool();
    if (code.isEmpty()) renewCode();
    else m_code = code;
    m_silence.setSingleShot(true);
    m_silence.setInterval(silence);
    connect(&m_silence, &QTimer::timeout, this, &Launcher::close);
    connect(&m_tcp, &QTcpServer::newConnection, this, [this] {
        while (QTcpSocket *socket = m_tcp.nextPendingConnection())
            accept(socket);
    });
    listen();
}

Launcher::~Launcher() = default;

void Launcher::listen() {
    m_tcp.close();
    m_addresses.clear();
    const QList<QHostAddress> all = m_wifi ? QNetworkInterface::allAddresses() : QList<QHostAddress>{m_address};
    if (!m_tcp.listen(m_wifi ? QHostAddress(QHostAddress::AnyIPv4) : m_address, port))
        m_addresses << m_tcp.errorString();
    else
        for (const QHostAddress &each : all)
            if (each.protocol() == QAbstractSocket::IPv4Protocol && (all.size() == 1 || !each.isLoopback()))
                m_addresses << each.toString();
    emit addressesChanged();
}

void Launcher::setWifi(bool wifi) {
    if (wifi == m_wifi || m_address == QHostAddress::AnyIPv4) return;
    m_wifi = wifi;
    QSettings(QDir::homePath() + "/.theatre-host.ini", QSettings::IniFormat).setValue("wifi", wifi);
    listen();
}

QString Launcher::id() const {
    QSettings settings(QDir::homePath() + "/.theatre-host.ini", QSettings::IniFormat);
    if (!settings.contains("id")) settings.setValue("id", randomHex(8));
    return settings.value("id").toString();
}

QString Launcher::name() const {
    return QSysInfo::machineHostName().section('.', 0, 0) + '-' + id().left(4);
}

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
    if (request.contains("challenge")) {
        const QString nonce = randomHex(16);
        socket->setProperty("nonce", nonce);
        return {{"nonce", nonce}};
    }
    const QString nonce = socket->property("nonce").toString();
    socket->setProperty("nonce", QString());
    const QString open = request["open"].toString(), session = request["session"].toString();
    const QString app = request["app"].toString();
    const QByteArray proved = QStringList{nonce, open, session, app}.join('\n').toUtf8();
    if (nonce.isEmpty() || !proves(request["proof"].toString(), proved))
        return {{"error", "not paired; run: theatre pair"}};
    if (m_app) return {{"error", "another app is open"}};
    const QUrl server(open);
    if (server.scheme() != "http") return {{"error", "expected an http address to open"}};
    const QJsonObject described = QJsonDocument::fromJson(app.toUtf8()).object();
    if (described["native"].toBool()) return run(socket, server, session, described);
    start(socket, server, session);
    return {{"qt", qVersion()}};
}

QJsonObject Launcher::run(QTcpSocket *socket, const QUrl &server, const QString &session, const QJsonObject &app) {
    const QString name = app["name"].toString();
    const QDir folder(QDir::homePath() + "/theatre/apps/" + name);
    QFile binary(folder.filePath(name));
    if (!isFileName(name) || !binary.open(QIODevice::ReadOnly))
        return {{"error", name + " is not installed on the tablet; run: theatre deploy"}};
    QCryptographicHash hash(QCryptographicHash::Sha256);
    hash.addData(&binary);
    const QString built = app["binary"].toString();
    if (!built.isEmpty() && built != hash.result().toHex())
        return {{"error", name + " on the tablet is not this computer's build; run: theatre deploy"}};
    QJsonArray files;
    const QJsonObject sent = app["files"].toObject();
    for (auto each = sent.begin(); each != sent.end(); ++each) {
        QFile file(folder.filePath(each.key()));
        if (!isFileName(each.key()) || each.key() == name || !file.open(QIODevice::WriteOnly))
            return {{"error", "cannot write the file " + each.key()}};
        file.setPermissions(QFile::ReadOwner | QFile::WriteOwner);
        file.write(QByteArray::fromBase64(each.value().toString().toLatin1()));
        files << file.fileName();
    }
    QJsonObject env = app["env"].toObject();
    env["THEATRE_SERVER"] = server.toString();
    env["THEATRE_SESSION"] = session;
    env["QML_DISABLE_DISK_CACHE"] = "1";
    // The copy stays open when this launcher closes the socket.
    m_handoff = QJsonDocument(QJsonObject{{"socket", dup(int(socket->socketDescriptor()))},
                                          {"binary", binary.fileName()},
                                          {"args", app["args"]},
                                          {"env", env},
                                          {"files", files}})
                    .toJson(QJsonDocument::Compact);
    connect(socket, &QTcpSocket::bytesWritten, QCoreApplication::instance(), &QCoreApplication::quit);
    return {{"qt", qVersion()}};
}

QJsonObject Launcher::pair(const QString &code) {
    if (code != m_code) {
        if (++m_attempts == attempts) renewCode();
        return {{"error", "wrong code"}};
    }
    renewCode();
    const QString token = randomHex(32);
    addPairedToken(token);
    return {{"token", token}, {"id", id()}};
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
