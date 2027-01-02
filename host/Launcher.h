#pragma once
#include <QtCore/QJsonObject>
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
    Q_PROPERTY(QStringList addresses READ addresses NOTIFY addressesChanged)
    Q_PROPERTY(bool wifi READ wifi WRITE setWifi NOTIFY addressesChanged)
    Q_PROPERTY(bool open READ isOpen NOTIFY openChanged)
    Q_PROPERTY(QString name READ name CONSTANT)
    Q_PROPERTY(QStringList offers READ offers NOTIFY offersChanged)
public:
    static constexpr quint16 port = 8432;
    // address: where to listen while Wi-Fi is off. code: the first pairing code, random when empty.
    // tap: opens each offer as it arrives, for tests
    Launcher(Display &display, const QHostAddress &address, const QString &code, bool tap = false);
    ~Launcher() override;
    QString code() const { return m_code; }
    QStringList addresses() const { return m_addresses; }
    bool isOpen() const { return bool(m_app); }
    QString id() const;
    QString name() const;
    // The installed app to run once this launcher is gone. Empty when there is none.
    QByteArray handoff() const { return m_handoff; }
    // The apps that paired computers are serving, as the launcher lists them.
    QStringList offers() const;
    Q_INVOKABLE void openOffer(int index);
    bool wifi() const { return m_wifi; }
    void setWifi(bool wifi);
signals:
    void addressesChanged();
    void offersChanged();
    void codeChanged();
    void openChanged();
private:
    struct App;
    struct Offer {
        QTcpSocket *socket;
        QUrl server;
        QString session;
        QJsonObject app;
    };
    void accept(QTcpSocket *socket);
    QJsonObject answer(QTcpSocket *socket, const QJsonObject &request);
    QJsonObject pair(const QString &code);
    void start(QTcpSocket *socket, const QUrl &server, const QString &session);
    QJsonObject run(QTcpSocket *socket, const QUrl &server, const QString &session, const QJsonObject &app);
    QJsonObject openApp(QTcpSocket *socket, const QUrl &server, const QString &session, const QJsonObject &app);
    QString refusal(const QJsonObject &app) const;
    void forget(QTcpSocket *socket);
    void dropSilentOffers();
    void close();
    void renewCode();
    void listen();
    Display &m_display;
    const QHostAddress m_address;
    bool m_wifi;
    QTcpServer m_tcp;
    QStringList m_addresses;
    QString m_code;
    int m_attempts = 0;
    std::unique_ptr<App> m_app;
    QPointer<QTcpSocket> m_owner;
    QTimer m_silence;
    QByteArray m_handoff;
    QList<Offer> m_offers;
    QTimer m_watch;
    const bool m_tap;
};
