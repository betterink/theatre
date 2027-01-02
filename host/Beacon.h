#pragma once
#include <QtCore/QTimer>
#include <QtNetwork/QUdpSocket>

class Launcher;

// Answers mDNS queries for _theatre._tcp on the networks the launcher listens on.
class Beacon : public QObject {
    Q_OBJECT
public:
    Beacon(const Launcher &launcher, quint16 port);
private:
    void join();
    void read();
    QByteArray records(const QHostAddress &address) const;
    const Launcher &m_launcher;
    const QByteArray m_instance;
    const QByteArray m_host;
    QUdpSocket m_socket;
    QTimer m_joining;
};
