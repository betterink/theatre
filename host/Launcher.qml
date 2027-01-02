import QtQuick

Window {
    id: window
    required property QtObject launcher
    // The e-paper platform ignores the full-screen request.
    width: Screen.width
    height: Screen.height
    visibility: launcher.open ? Window.Hidden : Window.FullScreen
    color: "white"
    Column {
        anchors.centerIn: parent
        width: parent.width * 0.8
        spacing: 32
        Text { text: "Theatre"; font.pixelSize: 72 }
        Text {
            width: parent.width
            wrapMode: Text.Wrap
            font.pixelSize: 36
            text: "On your computer, run theatre dev in your project, choose " + window.launcher.name
                + " and enter this code.\n\nOr run\n\ntheatre pair "
                + window.launcher.addresses.join("\nor theatre pair ")
                + "\n\nOnce paired, theatre dev opens your app here."
        }
        Text { text: window.launcher.code; font.pixelSize: 120; font.letterSpacing: 12 }
        Text { text: "Development servers"; font.pixelSize: 36; visible: window.launcher.offers.length > 0 }
        Repeater {
            model: window.launcher.offers
            Rectangle {
                required property string modelData
                required property int index
                width: parent.width
                height: 96
                border.width: 3
                Text { anchors.centerIn: parent; text: parent.modelData; font.pixelSize: 36 }
                TapHandler { onTapped: window.launcher.openOffer(parent.index) }
            }
        }
        Row {
            spacing: 32
            Rectangle {
                width: 320
                height: 96
                border.width: 3
                Text { anchors.centerIn: parent; text: "Close"; font.pixelSize: 36 }
                TapHandler { onTapped: Qt.quit() }
            }
            Rectangle {
                width: 320
                height: 96
                border.width: 3
                Text { anchors.centerIn: parent; text: window.launcher.wifi ? "Wi-Fi: on" : "Wi-Fi: off"; font.pixelSize: 36 }
                TapHandler { onTapped: window.launcher.wifi = !window.launcher.wifi }
            }
        }
        Text {
            width: parent.width
            wrapMode: Text.Wrap
            font.pixelSize: 28
            visible: window.launcher.wifi
            text: "Anyone on this Wi-Fi network can read the traffic. Use a network you trust."
        }
    }
}
