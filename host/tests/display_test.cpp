#include <QtGui/QGuiApplication>
#include <QtQml/QQmlApplicationEngine>
#include "Display.h"
#include "DisplayTestBackend.h"

class TestDisplay : public Display {
public:
    using Display::attachBackend;
};

int main(int argc, char **argv) {
    QGuiApplication app(argc, argv);
    DisplayTestBackend backend;
    const QVector<EPScreenMode> ui{EPScreenMode::UI}, pen{EPScreenMode::Pen};
    {
        TestDisplay display;
        if (!display.attachBackend(&backend) || backend.stack != ui) return 1;
        QQmlApplicationEngine engine;
        display.follow(engine);
        for (const char *line : {"displayControl.setCanvasActive(true)", "displayControl.setInkActive(true)"}) {
            engine.loadData(QByteArray("import QtQuick\nWindow { Component.onCompleted: ") + line + " }");
            if (backend.stack != pen) return 2;
            qDeleteAll(engine.rootObjects());
            if (backend.stack != ui) return 3;
        }
        engine.loadData("import QtQuick\nWindow { Component.onCompleted: displayControl.enabled = false }");
        if (!backend.stack.isEmpty()) return 4;
        qDeleteAll(engine.rootObjects());
        if (backend.stack != ui) return 5;
    }
    return backend.stack.isEmpty() ? 0 : 6;
}
