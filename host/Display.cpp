#include "Display.h"
#include <QtQml/QQmlContext>
#include <QtQuick/QQuickWindow>

Display::~Display() { shutdown(); }

void Display::follow(QQmlApplicationEngine &engine) {
    engine.rootContext()->setContextProperty("displayControl", this);
    connect(&engine, &QQmlApplicationEngine::objectCreated, this, [this](QObject *root) {
        auto *window = qobject_cast<QQuickWindow *>(root);
        if (!window) return;
        // The panel's backend exists once a window has drawn.
        connect(window, &QQuickWindow::afterRendering, this, &Display::initialize,
                static_cast<Qt::ConnectionType>(Qt::QueuedConnection | Qt::SingleShotConnection));
        connect(window, &QObject::destroyed, this, &Display::release);
    });
}

void Display::release() {
    setCanvasPenMode(true);
    setCanvasActive(false);
    setInkActive(false);
    setDragPageActive(false);
    setMotionActive(false);
    setEnabled(true);
}
