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
#include <QtQml/QQmlApplicationEngine>
#include <QtQuick/QQuickWindow>
#include <chrono>
#include <utility>
#include "Player.h"
#include "Remote.h"
#include "Sender.h"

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

// Whether a pen, finger or button is still down after an input event.
bool isDown(const QEvent &event) {
    switch (event.type()) {
    case QEvent::TabletPress:
    case QEvent::MouseButtonPress:
    case QEvent::MouseButtonDblClick:
    case QEvent::TouchBegin:
    case QEvent::TouchUpdate: return true;
    case QEvent::TabletMove:
    case QEvent::MouseMove: return static_cast<const QSinglePointEvent &>(event).buttons() != Qt::NoButton;
    default: return false;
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

void event(const QString &name, const QVariantMap &data) {
    const QJsonObject event{{"name", name}, {"data", QJsonObject::fromVariantMap(data)}};
    const QMutexLocker lock(&activeMutex);
    if (active) active->record("app", event);
}

Recorder::Recorder(QQmlApplicationEngine &engine, const QUrl &endpoint)
    : m_clock(started()), m_sender(new Sender(endpoint)), m_screen(*this, endpoint), m_endpoint(endpoint) {
    m_sender->moveToThread(&m_thread);
    connect(&m_thread, &QThread::finished, m_sender, &QObject::deleteLater);
    m_thread.start();
    {
        // The first of several recorders gets the logs and app events.
        const QMutexLocker lock(&activeMutex);
        if (!active) {
            active = this;
            previousHandler = qInstallMessageHandler(handleMessage);
        }
    }
    QJsonObject start{{"qt", qVersion()},
                      {"system", QSysInfo::prettyProductName()},
                      {"architecture", QSysInfo::currentCpuArchitecture()}};
    if (const QScreen *screen = qGuiApp ? QGuiApplication::primaryScreen() : nullptr) {
        start["platform"] = QGuiApplication::platformName();
        start["width"] = screen->size().width();
        start["height"] = screen->size().height();
    }
    record("start", start);
    connect(&engine, &QQmlApplicationEngine::objectCreated, this, [this](QObject *root) {
        record("loaded", {{"ok", root != nullptr}});
        if (auto *window = qobject_cast<QQuickWindow *>(root)) m_screen.watch(window);
        if (m_player) m_player->loaded();
    });
    QCoreApplication::instance()->installEventFilter(this);
}

Recorder::~Recorder() {
    {
        const QMutexLocker lock(&activeMutex);
        if (active == this) {
            qInstallMessageHandler(previousHandler);
            active = nullptr;
        }
    }
    flush();
    QMetaObject::invokeMethod(m_sender, &Sender::close);
    if (m_thread.wait(farewell)) return;
    m_thread.quit();
    m_thread.wait();
}

void Recorder::replay(QNetworkAccessManager &network) {
    m_screen.replay();
    m_player = std::make_unique<Player>(*this, m_screen, network, m_endpoint);
}

void Recorder::allowControl(QNetworkAccessManager &network) {
    m_remote = std::make_unique<Remote>(m_screen, network, m_endpoint);
}

void Recorder::record(const char *type, QJsonObject event) {
    if (QThread::currentThread() == &m_thread) return;
    event["type"] = type;
    const QMutexLocker lock(&m_mutex);
    event["t"] = double(m_clock.nsecsElapsed() / 1000) / 1000;
    const QByteArray line = QJsonDocument(event).toJson(QJsonDocument::Compact) + '\n';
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
        if (m_player && event->spontaneous()) return true;
        record("input", input);
        // The pen or finger behind a synthesized event is tracked itself.
        if (!input["synthesized"].toBool()) m_screen.input(input["input"].toString(), isDown(*event));
    }
    return false;
}

} // namespace theatre

#include "Recorder.moc"
