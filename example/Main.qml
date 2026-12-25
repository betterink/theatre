import QtQuick
import Theatre

Window {
    id: window
    required property AppState appState
    property int taps: 0
    readonly property bool onTablet: Qt.platform.pluginName === "epaper"
    width: onTablet ? Screen.width : 640
    height: onTablet ? Screen.height : 480
    visible: true
    title: "Example"
    Greeting {
        id: greeting
        anchors.centerIn: parent
        taps: window.taps
    }
    ListModel { id: ink }
    Repeater {
        model: ink
        Rectangle {
            required property real px
            required property real py
            x: px - 2
            y: py - 2
            width: 4
            height: 4
            color: "black"
        }
    }
    TapHandler {
        acceptedDevices: PointerDevice.TouchScreen | PointerDevice.Mouse
        onTapped: {
            ++window.taps;
            Theatre.event("tapped", { taps: window.taps });
        }
    }
    PointHandler {
        acceptedDevices: PointerDevice.Stylus
        onPointChanged: if (active) ink.append({ px: point.position.x, py: point.position.y })
    }
    Component.onCompleted: console.log("example:", greeting.text, ++appState.loads)
}
