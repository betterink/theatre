#include "Screen.h"
#include <QtCore/QJsonObject>
#include <QtQuick/QQuickWindow>
#include <chrono>
#include <utility>
#include "Recorder.h"
#include "Sender.h"

namespace theatre {

namespace {
constexpr std::chrono::milliseconds quiet(300);
constexpr std::chrono::seconds farewell(1);
} // namespace

Screen::Screen(Recorder &recorder, const QUrl &endpoint) : m_recorder(recorder), m_sender(new Sender(endpoint)) {
    m_sender->moveToThread(&m_thread);
    connect(&m_thread, &QThread::finished, m_sender, &QObject::deleteLater);
    connect(m_sender, &Sender::idle, this, [this] {
        m_sending = false;
        if (m_changed && !m_quiet.isActive()) m_quiet.start();
    });
    m_quiet.setSingleShot(true);
    m_quiet.setInterval(quiet);
    connect(&m_quiet, &QTimer::timeout, this, &Screen::grabChange);
    m_thread.start(QThread::LowestPriority);
}

Screen::~Screen() {
    QMetaObject::invokeMethod(m_sender, &Sender::close);
    if (m_thread.wait(farewell)) return;
    m_thread.quit();
    m_thread.wait();
}

void Screen::watch(QQuickWindow *window) {
    m_window = window;
    connect(window, &QQuickWindow::frameSwapped, this, [this] {
        m_changed = true;
        if (!m_quiet.isActive()) m_quiet.start();
    });
}

void Screen::input(const QString &device, bool down) {
    if (down) m_down.insert(device);
    else m_down.remove(device);
    if (m_changed) m_quiet.start();
}

QQuickWindow *Screen::window() const { return m_window; }

void Screen::replay() {
    m_replaying = true;
    QMetaObject::invokeMethod(m_sender, [sender = m_sender] { sender->compareScreens(); });
}

void Screen::grabChange() {
    if (m_replaying || !m_down.isEmpty() || m_sending || !m_window || !m_window->isVisible()) return;
    m_changed = false;
    grab(m_number + 1);
}

void Screen::grab(int number) {
    // A shared image would cut the app off from the panel.
    QImage image = m_window->grabWindow().copy();
    if (image.isNull()) return;
    // On e-paper the image covers the screen, whatever the window's size.
    const QSizeF size = image.deviceIndependentSize();
    // Degrees the app has turned its content clockwise inside the window.
    const QScreen *screen = m_window->screen();
    const int turned = screen->angleBetween(screen->primaryOrientation(), m_window->contentOrientation());
    m_recorder.record("screen",
                      {{"screen", number}, {"width", size.width()}, {"height", size.height()}, {"turned", turned}});
    m_number = number;
    m_sending = true;
    QMetaObject::invokeMethod(
        m_sender, [sender = m_sender, number, image = std::move(image)] { sender->sendScreen(number, image); });
}

} // namespace theatre
