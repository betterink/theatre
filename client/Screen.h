#pragma once
#include <QtCore/QObject>
#include <QtCore/QPointer>
#include <QtCore/QThread>
#include <QtCore/QTimer>
#include <QtCore/QUrl>

class QQuickWindow;

namespace theatre {

class Recorder;
class Sender;

// Sends a picture of the window after it changed, once input has been quiet for a moment.
class Screen : public QObject {
    Q_OBJECT
public:
    Screen(Recorder &recorder, const QUrl &endpoint);
    ~Screen() override;
    void watch(QQuickWindow *window);
    void input(bool down);
private:
    void grab();
    Recorder &m_recorder;
    QThread m_thread;
    Sender *m_sender;
    QTimer m_quiet;
    QPointer<QQuickWindow> m_window;
    int m_number = 0;
    bool m_down = false;
    bool m_changed = false;
    bool m_sending = false;
};

} // namespace theatre
