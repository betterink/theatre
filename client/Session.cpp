#include "Session.h"

namespace theatre {

namespace {
const QString qmlRoot = QStringLiteral("/qt/qml/");
}

Session::Session(QQmlApplicationEngine &engine, const QUrl &server, const QStringList &modules)
    : m_engine(engine), m_server(server.adjusted(QUrl::StripTrailingSlash).toString() + '/') {
    for (QString module : modules)
        m_roots << qmlRoot + module.replace('.', '/') + '/';
    m_engine.addUrlInterceptor(this);
}

Session::~Session() { m_engine.removeUrlInterceptor(this); }

void Session::load(const QString &module, const QString &type) {
    m_module = module;
    m_type = type;
    m_engine.loadFromModule(module, type);
}

void Session::reload() {
    qDeleteAll(m_engine.rootObjects());
    m_engine.clearComponentCache();
    m_engine.loadFromModule(m_module, m_type);
}

QUrl Session::intercept(const QUrl &url, DataType type) {
    if (type == QmldirFile || url.scheme() != QLatin1String("qrc")) return url;
    const QString path = url.path();
    for (const QString &root : m_roots)
        if (path.startsWith(root)) return QUrl(m_server + path.mid(qmlRoot.size()));
    return url;
}

} // namespace theatre
