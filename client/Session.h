#pragma once
#include <QtCore/QObject>
#include <QtCore/QStringList>
#include <QtCore/QUrl>
#include <QtQml/QQmlAbstractUrlInterceptor>
#include <QtQml/QQmlApplicationEngine>
#include <optional>
#include "Recorder.h"

namespace theatre {

// Records the session when THEATRE_SESSION names one on the server.
class Session : public QObject, private QQmlAbstractUrlInterceptor {
    Q_OBJECT
public:
    Session(QQmlApplicationEngine &engine, const QUrl &server, const QStringList &modules);
    ~Session() override;
    void load(const QString &module, const QString &type);
    void reload();
private:
    // Stale: loading, and a reload is waiting.
    enum class State { Idle, Loading, Stale };
    QUrl intercept(const QUrl &url, DataType type) override;
    void start();
    void listen();
    QQmlApplicationEngine &m_engine;
    const QString m_server;
    QStringList m_roots;
    QString m_module;
    QString m_type;
    QByteArray m_lastEvent;
    std::optional<Recorder> m_recorder;
    State m_state = State::Idle;
};

} // namespace theatre
