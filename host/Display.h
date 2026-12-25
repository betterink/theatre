#pragma once
#include <QtQml/QQmlApplicationEngine>
#include "EpaperDisplayControl.h"

// Apps reach the panel's modes as displayControl. Each load starts in the UI mode.
class Display : public EpaperDisplayControl {
    Q_OBJECT
public:
    using EpaperDisplayControl::EpaperDisplayControl;
    ~Display() override;
    void follow(QQmlApplicationEngine &engine);
private:
    void release();
};
