#pragma once
#include <QtCore/QPointer>
#include <QtCore/QStringList>
#include <QtCore/QTimer>
#include <QtNetwork/QTcpServer>
#include <QtNetwork/QTcpSocket>
#include <QtQml/QQmlApplicationEngine>
#include <memory>
#include "Display.h"
#include "Session.h"

// Lets a paired computer open its app on this tablet. Requests and replies are JSON lines.
class Launcher : public QObject {
    Q_OBJECT
    Q_PROPERTY(QString code READ code NOTIFY codeChanged)
    Q_PROPERTY(QStringList addresses READ addresses CONSTANT)
    Q_PROPERTY(bool open READ isOpen NOTIFY openChanged)
public:
    // code: the first pairing code, random when empty
    Launcher(Display &display, const QHostAddress &address, const QString &code);
    ~Launcher() override;
    QString code() const { return m_code; }
    QStringList addresses() const { return m_addresses; }
    bool isOpen() const { return bool(m_app); }
signals:
    void codeChanged();
    void openChanged();
private:
    struct App;
    void accept(QTcpSocket *socket);
    QJsonObject answer(QTcpSocket *socket, const QJsonObject &request);
    QJsonObject pair(const QString &code);
    void start(QTcpSocket *socket, const QUrl &server, const QString &session);
    void close();
    void renewCode();
    Display &m_display;
    QTcpServer m_tcp;
    QStringList m_addresses;
    QString m_code;
    int m_attempts = 0;
    std::unique_ptr<App> m_app;
    QPointer<QTcpSocket> m_owner;
    QTimer m_silence;
};
