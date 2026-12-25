#pragma once
#include <QtCore/QObject>
#include <QtCore/QPointer>
#include <QtCore/QSet>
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
    void input(const QString &device, bool down);
    // From now on takes pictures only when told to, and compares them with the recording's.
    void replay();
    void grab(int number);
    bool isSending() const { return m_sending; }
    QQuickWindow *window() const;
private:
    void grabChange();
    Recorder &m_recorder;
    QThread m_thread;
    Sender *m_sender;
    QTimer m_quiet;
    QPointer<QQuickWindow> m_window;
    int m_number = 0;
    bool m_replaying = false;
    QSet<QString> m_down;
    bool m_changed = false;
    bool m_sending = false;
};

} // namespace theatre
