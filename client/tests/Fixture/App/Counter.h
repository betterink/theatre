#pragma once
#include <QtCore/QObject>
#include <QtQml/qqmlregistration.h>

class Counter : public QObject {
    Q_OBJECT
    QML_ELEMENT
    QML_UNCREATABLE("Passed in as an initial property")
    Q_PROPERTY(int count READ count NOTIFY countChanged)
public:
    int count() const { return m_count; }
    void increment() {
        ++m_count;
        emit countChanged();
    }
signals:
    void countChanged();
private:
    int m_count = 0;
};
