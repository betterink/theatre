#pragma once
#include <QtCore/QObject>
#include <QtCore/QStringList>
#include <QtCore/QUrl>
#include <QtQml/QQmlAbstractUrlInterceptor>
#include <QtQml/QQmlApplicationEngine>

namespace theatre {

class Session : public QObject, private QQmlAbstractUrlInterceptor {
    Q_OBJECT
public:
    Session(QQmlApplicationEngine &engine, const QUrl &server, const QStringList &modules);
    ~Session() override;
    void load(const QString &module, const QString &type);
    void reload();
private:
    QUrl intercept(const QUrl &url, DataType type) override;
    QQmlApplicationEngine &m_engine;
    const QString m_server;
    QStringList m_roots;
    QString m_module;
    QString m_type;
};

} // namespace theatre
