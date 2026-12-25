#pragma once
#include <QtCore/QObject>
#include <QtCore/QUrl>
#include <QtGui/QImage>

class QNetworkAccessManager;
class QNetworkReply;

namespace theatre {

// Posts to the session, one request at a time so that batches arrive in order. Lives on a worker thread.
class Sender : public QObject {
    Q_OBJECT
public:
    explicit Sender(const QUrl &endpoint) : m_endpoint(endpoint) {}
    void send(const QByteArray &lines);
    void sendScreen(int number, const QImage &image);
    // Compares every screen from now on with the recorded one of the same number.
    void compareScreens() { m_comparing = true; }
    // Ends the thread once everything is sent.
    void close();
signals:
    void idle();
private:
    QNetworkReply *post(const QString &path, const char *type, const QByteArray &body);
    void next();
    void compare(int number, const QImage &image);
    const QUrl m_endpoint;
    QNetworkAccessManager *m_network = nullptr;
    QByteArray m_pending;
    QImage m_screen;
    int m_screenNumber = 0;
    qsizetype m_lost = 0;
    bool m_busy = false;
    bool m_closing = false;
    bool m_comparing = false;
};

} // namespace theatre
