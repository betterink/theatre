#pragma once
#include <QtCore/QElapsedTimer>
#include <QtCore/QJsonObject>
#include <QtCore/QMutex>
#include <QtCore/QObject>
#include <QtCore/QThread>
#include <QtCore/QUrl>
#include <QtCore/QVariantMap>
#include <memory>
#include "Screen.h"

class QNetworkAccessManager;
class QQmlApplicationEngine;

namespace theatre {

class Player;
class Remote;
class Sender;

// Records an app event. Does nothing outside a recorded session.
void event(const QString &name, const QVariantMap &data = {});

// Sends input, loads, logs and app events to the dev server from its own thread.
class Recorder : public QObject {
    Q_OBJECT
public:
    // endpoint: <server>/session/<token>/
    Recorder(QQmlApplicationEngine &engine, const QUrl &endpoint);
    ~Recorder() override;
    static Recorder *current();
    void record(const char *type, QJsonObject event);
    // Repeats the session the server replays, then quits the app.
    void replay(QNetworkAccessManager &network);
    // Lets the viewer touch, draw and type.
    void allowControl(QNetworkAccessManager &network);
protected:
    bool eventFilter(QObject *watched, QEvent *event) override;
private:
    void flush();
    const QElapsedTimer m_clock;
    QThread m_thread;
    Sender *m_sender;
    Screen m_screen;
    const QUrl m_endpoint;
    std::unique_ptr<Player> m_player;
    std::unique_ptr<Remote> m_remote;
    QMutex m_mutex;
    QByteArray m_lines;
};

} // namespace theatre
