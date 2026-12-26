#include "Session.h"
#include <QtCore/QCoreApplication>
#include <QtCore/QEvent>
#include <QtCore/QTimer>
#include <QtGui/QInputEvent>
#include <QtNetwork/QNetworkAccessManager>
#include <QtNetwork/QNetworkReply>
#include <chrono>
#include <utility>

namespace theatre {

namespace {
const QString qmlRoot = QStringLiteral("/qt/qml/");
constexpr std::chrono::seconds retry(1);
} // namespace

Session::Session(QQmlApplicationEngine &engine, const QUrl &server, const QStringList &modules, const QString &session)
    : m_engine(engine), m_server(server.toString() + (server.path().endsWith('/') ? "" : "/")) {
    for (QString module : modules)
        m_roots << qmlRoot + module.replace('.', '/') + '/';
    m_engine.addUrlInterceptor(this);
    if (!session.isEmpty()) {
        m_recorder.emplace(m_engine, QUrl(m_server + "session/" + session + "/"));
        if (qEnvironmentVariableIsSet("THEATRE_REPLAY")) m_recorder->replay(*m_engine.networkAccessManager());
        else m_recorder->allowControl(*m_engine.networkAccessManager());
    }
    if (!qEnvironmentVariableIsSet("THEATRE_REPLAY")) QCoreApplication::instance()->installEventFilter(this);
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

// Qt drops later pen events once a pressed window goes.
bool Session::eventFilter(QObject *watched, QEvent *event) {
    if (!watched->isWindowType()) return false;
    if (event->type() == QEvent::TabletPress) m_pens.insert(static_cast<QInputEvent *>(event)->device());
    if (event->type() != QEvent::TabletRelease) return false;
    m_pens.remove(static_cast<QInputEvent *>(event)->device());
    if (m_pens.isEmpty() && std::exchange(m_held, false))
        QMetaObject::invokeMethod(this, &Session::reload, Qt::QueuedConnection);
    return false;
}

void Session::reload() {
    if (!m_pens.isEmpty()) {
        m_held = true;
        return;
    }
    if (m_state != State::Idle) {
        m_state = State::Stale;
        return;
    }
    qDeleteAll(m_engine.rootObjects());
    m_engine.clearSingletons();
    m_engine.clearComponentCache();
    start();
}

void Session::start() {
    m_state = State::Loading;
    m_engine.loadFromModule(m_module, m_type);
}

void Session::listen() {
    QNetworkRequest request(QUrl(m_server + "events"));
    if (!m_lastEvent.isEmpty()) request.setRawHeader("Last-Event-ID", m_lastEvent);
    QNetworkReply *events = m_engine.networkAccessManager()->get(request);
    events->setParent(this);
    connect(events, &QIODevice::readyRead, this,
            [this, events, type = QByteArray(), id = QByteArray(), version = 0]() mutable {
                while (events->canReadLine()) {
                    const QByteArray line = events->readLine().trimmed();
                    if (line.startsWith("event:")) type = line.mid(6).trimmed();
                    else if (line.startsWith("id:")) id = line.mid(3).trimmed();
                    else if (line.startsWith("data:")) version = line.mid(5).toInt();
                    if (!line.isEmpty()) continue;
                    if (!id.isEmpty()) m_lastEvent = std::exchange(id, {});
                    if (std::exchange(type, {}) == "reload") {
                        if (m_recorder) m_recorder->record("reload", {{"version", version}});
                        reload();
                    }
                }
            });
    connect(events, &QNetworkReply::finished, this, [this, events] {
        events->deleteLater();
        if (m_lastEvent.isEmpty()) m_lastEvent = "none";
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
