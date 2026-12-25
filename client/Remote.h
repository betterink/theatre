#pragma once
#include <QtCore/QJsonObject>
#include <QtCore/QObject>
#include <QtCore/QTimer>
#include <QtCore/QUrl>
#include "Hand.h"

class QNetworkAccessManager;

namespace theatre {

class Screen;

// Performs the input that the viewer sends.
class Remote : public QObject {
    Q_OBJECT
public:
    Remote(Screen &screen, QNetworkAccessManager &network, const QUrl &endpoint);
private:
    void listen();
    void perform(const QJsonObject &input);
    void release();
    Screen &m_screen;
    QNetworkAccessManager &m_network;
    const QUrl m_input;
    Hand m_hand;
    QJsonObject m_held;
    QTimer m_abandoned;
};

} // namespace theatre
