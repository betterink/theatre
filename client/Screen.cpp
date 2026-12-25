#include "Screen.h"
#include <QtCore/QJsonArray>
#include <QtCore/QJsonObject>
#include <QtQuick/QQuickItem>
#include <QtQuick/QQuickWindow>
#include <chrono>
#include <utility>
#include "Recorder.h"
#include "Sender.h"

namespace theatre {

namespace {
constexpr std::chrono::milliseconds quiet(300);
constexpr std::chrono::seconds farewell(1);

// The visible scroll areas, which show the part of the page on screen.
void addScrollAreas(const QQuickItem *item, QJsonArray &areas) {
    if (!item->isVisible()) return;
    if (item->inherits("QQuickFlickable")) {
        const QPointF at = item->mapToScene({0, 0});
        areas << QJsonObject{{"name", item->objectName()},
                             {"x", at.x()},
                             {"y", at.y()},
                             {"width", item->width()},
                             {"height", item->height()},
                             {"contentX", item->property("contentX").toDouble()},
                             {"contentY", item->property("contentY").toDouble()},
                             {"contentWidth", item->property("contentWidth").toDouble()},
                             {"contentHeight", item->property("contentHeight").toDouble()}};
    }
    for (const QQuickItem *child : item->childItems())
        addScrollAreas(child, areas);
}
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

void Screen::input(bool down) {
    m_down = down;
    if (m_changed) m_quiet.start();
}

QQuickWindow *Screen::window() const { return m_window; }

void Screen::replay() {
    m_replaying = true;
    QMetaObject::invokeMethod(m_sender, [sender = m_sender] { sender->compareScreens(); });
}

void Screen::grabChange() {
    if (m_replaying || m_down || m_sending || !m_window || !m_window->isVisible()) return;
    m_changed = false;
    grab(m_number + 1);
}

void Screen::grab(int number) {
    QImage image = m_window->grabWindow();
    if (image.isNull()) return;
    QJsonArray areas;
    addScrollAreas(m_window->contentItem(), areas);
    m_recorder.record("screen", {{"screen", number}, {"scroll", areas}});
    m_number = number;
    m_sending = true;
    QMetaObject::invokeMethod(
        m_sender, [sender = m_sender, number, image = std::move(image)] { sender->sendScreen(number, image); });
}

} // namespace theatre
