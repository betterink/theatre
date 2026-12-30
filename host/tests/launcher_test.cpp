#include <QtCore/QTemporaryDir>
#include <QtGui/QGuiApplication>
#include "Display.h"
#include "Launcher.h"

int main(int argc, char **argv) {
    QTemporaryDir home;
    qputenv("HOME", home.path().toUtf8());
    QGuiApplication app(argc, argv);
    Display display;
    const QHostAddress usb(QHostAddress::LocalHost);
    const QStringList usbOnly{usb.toString()};
    {
        Launcher launcher(display, usb, "123456");
        if (launcher.wifi() || launcher.addresses() != usbOnly) return 1;
        launcher.setWifi(true);
        if (!launcher.wifi() || launcher.addresses() == usbOnly) return 2;
    }
    Launcher launcher(display, usb, "123456");
    if (!launcher.wifi() || launcher.addresses() == usbOnly) return 3;
    launcher.setWifi(false);
    return launcher.wifi() || launcher.addresses() != usbOnly ? 4 : 0;
}
