#include "Recorder.h"
#include <QtCore/QCoreApplication>
#include <QtCore/QJsonArray>
#include <QtCore/QJsonDocument>
#include <QtCore/QMutexLocker>
#include <QtCore/QSysInfo>
#include <QtCore/QTimer>
#include <QtGui/QGuiApplication>
#include <QtGui/QScreen>
#include <QtGui/QTabletEvent>
#include <QtNetwork/QNetworkAccessManager>
#include <QtNetwork/QNetworkReply>
#include <QtQml/QQmlApplicationEngine>
#include <QtQuick/QQuickWindow>
#include <chrono>
#include <utility>

namespace theatre {

namespace {

constexpr std::chrono::milliseconds batch(50);
constexpr std::chrono::seconds farewell(1);
Recorder *active = nullptr;
QMutex activeMutex;
QtMessageHandler previousHandler = nullptr;

void handleMessage(QtMsgType type, const QMessageLogContext &context, const QString &text) {
    static const char *const levels[] = {"debug", "warning", "critical", "fatal", "info"};
    if (previousHandler) previousHandler(type, context, text);
    const QMutexLocker lock(&activeMutex);
    if (active) active->record("log", {{"level", levels[type]}, {"category", context.category}, {"text", text}});
}

QElapsedTimer started() {
    QElapsedTimer timer;
    timer.start();
    return timer;
}

// Null for an event that is not recorded.
QJsonObject describe(const QEvent &event, const QWindow &window) {
    switch (event.type()) {
    case QEvent::TabletPress:
    case QEvent::TabletMove:
    case QEvent::TabletRelease: {
        const auto &e = static_cast<const QTabletEvent &>(event);
        return {{"input", "pen"},
                {"event", e.type()},
                {"time", qint64(e.timestamp())},
                {"x", e.position().x()},
                {"y", e.position().y()},
                {"pressure", e.pressure()},
                {"tiltX", e.xTilt()},
                {"tiltY", e.yTilt()},
                {"rotation", e.rotation()},
                {"tool", int(e.pointerType())},
                {"button", int(e.button())},
                {"buttons", int(e.buttons())}};
    }
    case QEvent::MouseButtonPress:
    case QEvent::MouseButtonDblClick:
    case QEvent::MouseMove:
    case QEvent::MouseButtonRelease: {
        const auto &e = static_cast<const QMouseEvent &>(event);
        return {{"input", "mouse"},
                {"event", e.type()},
                {"time", qint64(e.timestamp())},
                {"x", e.position().x()},
                {"y", e.position().y()},
                {"button", int(e.button())},
                {"buttons", int(e.buttons())},
                {"synthesized", e.pointingDevice()->type() != QInputDevice::DeviceType::Mouse}};
    }
    case QEvent::TouchBegin:
    case QEvent::TouchUpdate:
    case QEvent::TouchEnd:
    case QEvent::TouchCancel: {
        const auto &e = static_cast<const QTouchEvent &>(event);
        QJsonArray points;
        for (const QEventPoint &p : e.points()) {
            const QPointF at = window.mapFromGlobal(p.globalPosition());
            points << QJsonObject{
                {"id", p.id()}, {"state", int(p.state())}, {"x", at.x()}, {"y", at.y()}, {"pressure", p.pressure()}};
        }
        return {{"input", "touch"}, {"event", e.type()}, {"time", qint64(e.timestamp())}, {"points", points}};
    }
    case QEvent::Wheel: {
        const auto &e = static_cast<const QWheelEvent &>(event);
        return {{"input", "wheel"},         {"event", e.type()},      {"time", qint64(e.timestamp())},
                {"x", e.position().x()},    {"y", e.position().y()},  {"dx", e.angleDelta().x()},
                {"dy", e.angleDelta().y()}, {"phase", int(e.phase())}};
    }
    case QEvent::KeyPress:
    case QEvent::KeyRelease: {
        const auto &e = static_cast<const QKeyEvent &>(event);
        return {{"input", "key"},
                {"event", e.type()},
                {"time", qint64(e.timestamp())},
                {"key", e.key()},
                {"modifiers", int(e.modifiers())},
                {"text", e.text()},
                {"repeat", e.isAutoRepeat()}};
    }
    default: return {};
    }
}

struct Events : QObject {
    Q_OBJECT
public:
    Q_INVOKABLE void event(const QString &name, const QVariantMap &data = {}) { theatre::event(name, data); }
};

void registerTypes() {
    qmlRegisterSingletonType<Events>("Theatre", 1, 0, "Theatre", [](QQmlEngine *, QJSEngine *) { return new Events; });
}
Q_COREAPP_STARTUP_FUNCTION(registerTypes)

} // namespace

// Posts one batch at a time, so that batches arrive in order.
class Sender : public QObject {
    Q_OBJECT
public:
    explicit Sender(const QUrl &endpoint) : m_endpoint(endpoint) {}
    void send(const QByteArray &lines) {
        m_pending += lines;
        if (!m_busy) post();
    }
    void close() {
        m_closing = true;
        if (!m_busy) thread()->quit();
    }
private:
    void post() {
        if (m_pending.isEmpty()) {
            m_busy = false;
            if (m_closing) thread()->quit();
            return;
        }
        m_busy = true;
        if (!m_network) m_network = new QNetworkAccessManager(this);
        QNetworkRequest request(m_endpoint.resolved(QUrl("events")));
        request.setHeader(QNetworkRequest::ContentTypeHeader, "application/x-ndjson");
        const QByteArray lines = std::exchange(m_pending, {});
        QNetworkReply *reply = m_network->post(request, lines);
        connect(reply, &QNetworkReply::finished, this, [this, reply, size = lines.size()] {
            reply->deleteLater();
            if (reply->error() != QNetworkReply::NoError) m_lost += size;
            else if (m_lost)
                m_pending += "{\"type\":\"lost\",\"bytes\":" + QByteArray::number(std::exchange(m_lost, 0)) + "}\n";
            post();
        });
    }
    const QUrl m_endpoint;
    QNetworkAccessManager *m_network = nullptr;
    QByteArray m_pending;
    qsizetype m_lost = 0;
    bool m_busy = false;
    bool m_closing = false;
};

void event(const QString &name, const QVariantMap &data) {
    if (Recorder *recorder = Recorder::current())
        recorder->record("app", {{"name", name}, {"data", QJsonObject::fromVariantMap(data)}});
}

Recorder::Recorder(QQmlApplicationEngine &engine, const QUrl &endpoint)
    : m_clock(started()), m_sender(new Sender(endpoint)) {
    m_sender->moveToThread(&m_thread);
    connect(&m_thread, &QThread::finished, m_sender, &QObject::deleteLater);
    m_thread.start();
    {
        const QMutexLocker lock(&activeMutex);
        active = this;
    }
    previousHandler = qInstallMessageHandler(handleMessage);
    QJsonObject start{{"qt", qVersion()},
                      {"system", QSysInfo::prettyProductName()},
                      {"architecture", QSysInfo::currentCpuArchitecture()}};
    if (const QScreen *screen = qGuiApp ? QGuiApplication::primaryScreen() : nullptr) {
        start["platform"] = QGuiApplication::platformName();
        start["width"] = screen->size().width();
        start["height"] = screen->size().height();
    }
    record("start", start);
    connect(&engine, &QQmlApplicationEngine::objectCreated, this,
            [this](QObject *root) { record("loaded", {{"ok", root != nullptr}}); });
    QCoreApplication::instance()->installEventFilter(this);
}

Recorder::~Recorder() {
    qInstallMessageHandler(previousHandler);
    {
        const QMutexLocker lock(&activeMutex);
        active = nullptr;
    }
    flush();
    QMetaObject::invokeMethod(m_sender, &Sender::close);
    if (m_thread.wait(farewell)) return;
    m_thread.quit();
    m_thread.wait();
}

Recorder *Recorder::current() { return active; }

void Recorder::record(const char *type, QJsonObject event) {
    if (QThread::currentThread() == &m_thread) return;
    event["type"] = type;
    event["t"] = double(m_clock.nsecsElapsed() / 1000) / 1000;
    const QByteArray line = QJsonDocument(event).toJson(QJsonDocument::Compact) + '\n';
    const QMutexLocker lock(&m_mutex);
    if (m_lines.isEmpty())
        QMetaObject::invokeMethod(this, [this] { QTimer::singleShot(batch, this, &Recorder::flush); });
    m_lines += line;
}

void Recorder::flush() {
    const QMutexLocker lock(&m_mutex);
    if (m_lines.isEmpty()) return;
    QMetaObject::invokeMethod(m_sender,
                              [sender = m_sender, lines = std::exchange(m_lines, {})] { sender->send(lines); });
}

bool Recorder::eventFilter(QObject *watched, QEvent *event) {
    if (!watched->isWindowType()) return false;
    if (event->type() == QEvent::Resize) {
        const QSize size = static_cast<QResizeEvent *>(event)->size();
        record("window", {{"width", size.width()}, {"height", size.height()}});
    } else if (const QJsonObject input = describe(*event, *static_cast<QWindow *>(watched)); !input.isEmpty()) {
        record("input", input);
    }
    return false;
}

} // namespace theatre

#include "Recorder.moc"
