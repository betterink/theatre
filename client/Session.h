#pragma once
#include <QtCore/QObject>
#include <QtCore/QSet>
#include <QtCore/QStringList>
#include <QtCore/QUrl>
#include <QtGui/QInputDevice>
#include <QtQml/QQmlAbstractUrlInterceptor>
#include <QtQml/QQmlApplicationEngine>
#include <optional>
#include "Recorder.h"

namespace theatre {

// Records to the server when given the session's token.
class Session : public QObject, private QQmlAbstractUrlInterceptor {
    Q_OBJECT
public:
    Session(QQmlApplicationEngine &engine, const QUrl &server, const QStringList &modules,
            const QString &session = qEnvironmentVariable("THEATRE_SESSION"));
    ~Session() override;
    void load(const QString &module, const QString &type);
    void reload();
protected:
    bool eventFilter(QObject *watched, QEvent *event) override;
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
    QSet<const QInputDevice *> m_pens;
    // A reload is held until the pen lifts.
    bool m_held = false;
};

} // namespace theatre
