#pragma once
#include <QtGui/QPointingDevice>

class QJsonObject;
class QWindow;

namespace theatre {

// Sends recorded or remote input into a window as if a pen, finger or key had caused it.
class Hand {
public:
    Hand();
    void send(QWindow *window, const QJsonObject &input);
    // Also sends the mouse event that Qt makes from a pen event nobody accepted.
    void sendLive(QWindow *window, const QJsonObject &input);
private:
    QPointingDevice m_pen;
    QPointingDevice m_eraser;
    QPointingDevice m_finger;
    QPointingDevice *m_last = &m_pen;
    bool m_accepted = false;
};

} // namespace theatre
