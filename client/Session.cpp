#include "Session.h"
#include <QtCore/QTimer>
#include <QtNetwork/QNetworkAccessManager>
#include <QtNetwork/QNetworkReply>
#include <chrono>
#include <utility>

namespace theatre {

namespace {
const QString qmlRoot = QStringLiteral("/qt/qml/");
constexpr std::chrono::seconds retry(1);
} // namespace

Session::Session(QQmlApplicationEngine &engine, const QUrl &server, const QStringList &modules)
    : m_engine(engine), m_server(server.toString() + (server.path().endsWith('/') ? "" : "/")) {
    for (QString module : modules)
        m_roots << qmlRoot + module.replace('.', '/') + '/';
    m_engine.addUrlInterceptor(this);
    connect(&m_engine, &QQmlApplicationEngine::objectCreated, this, [this] {
        if (std::exchange(m_state, State::Idle) == State::Stale)
            QMetaObject::invokeMethod(this, &Session::reload, Qt::QueuedConnection);
    });
}

Session::~Session() { m_engine.removeUrlInterceptor(this); }

void Session::load(const QString &module, const QString &type) {
    if (m_module.isEmpty() && m_server.startsWith(QLatin1String("http"))) listen();
    m_module = module;
    m_type = type;
    start();
}

void Session::reload() {
    if (m_state != State::Idle) {
        m_state = State::Stale;
        return;
    }
    qDeleteAll(m_engine.rootObjects());
    m_engine.clearComponentCache();
    start();
}

void Session::start() {
    m_state = State::Loading;
    m_engine.loadFromModule(m_module, m_type);
}

void Session::listen() {
    QNetworkReply *events = m_engine.networkAccessManager()->get(QNetworkRequest(QUrl(m_server + "events")));
    events->setParent(this);
    connect(events, &QIODevice::readyRead, this, [this, events, type = QByteArray()]() mutable {
        while (events->canReadLine()) {
            const QByteArray line = events->readLine().trimmed();
            if (line.startsWith("event:")) type = line.mid(6).trimmed();
            else if (line.isEmpty() && std::exchange(type, {}) == "reload") reload();
        }
    });
    connect(events, &QNetworkReply::finished, this, [this, events] {
        events->deleteLater();
        QTimer::singleShot(retry, this, &Session::listen);
    });
}

QUrl Session::intercept(const QUrl &url, DataType type) {
    if (type == QmldirFile || url.scheme() != QLatin1String("qrc")) return url;
    const QString path = url.path();
    for (const QString &root : m_roots)
        if (path.startsWith(root)) return QUrl(m_server + path.mid(qmlRoot.size()));
    return url;
}

} // namespace theatre
