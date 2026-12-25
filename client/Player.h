#pragma once
#include <QtCore/QElapsedTimer>
#include <QtCore/QJsonObject>
#include <QtCore/QList>
#include <QtCore/QObject>
#include <QtCore/QTimer>
#include <QtCore/QUrl>
#include <QtGui/QPointingDevice>

class QNetworkAccessManager;
class QWindow;

namespace theatre {

class Recorder;
class Screen;

// Repeats a recorded session: its input and reloads with their timing, and a picture wherever one was taken.
class Player : public QObject {
    Q_OBJECT
public:
    Player(Recorder &recorder, Screen &screen, QNetworkAccessManager &network, const QUrl &endpoint);
    void loaded();
private:
    void play();
    // False while the step has to wait.
    bool perform(const QJsonObject &step);
    void send(QWindow *window, const QJsonObject &input);
    void finish(const QString &problem = {});
    Recorder &m_recorder;
    Screen &m_screen;
    QNetworkAccessManager &m_network;
    const QUrl m_endpoint;
    QPointingDevice m_pen;
    QPointingDevice m_eraser;
    QPointingDevice m_finger;
    QPointingDevice *m_last = &m_pen;
    QList<QJsonObject> m_steps;
    qsizetype m_next = 0;
    int m_loads = 0;
    double m_origin = 0;
    QElapsedTimer m_clock;
    QElapsedTimer m_waiting;
    QTimer m_timer;
};

} // namespace theatre
