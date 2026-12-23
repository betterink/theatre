#pragma once
#include <QtCore/QObject>
#include <QtQml/qqmlregistration.h>

class AppState : public QObject {
    Q_OBJECT
    QML_ELEMENT
    QML_UNCREATABLE("Passed in as an initial property")
    Q_PROPERTY(int loads MEMBER m_loads NOTIFY loadsChanged)
signals:
    void loadsChanged();
private:
    int m_loads = 0;
};
