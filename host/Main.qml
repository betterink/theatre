import QtQuick

Window {
    id: window
    required property url app
    // The e-paper platform ignores the full-screen request.
    width: Screen.width
    height: Screen.height
    visibility: Window.FullScreen
    Loader {
        id: loader
        anchors.fill: parent
        source: window.app
    }
    Text {
        anchors.fill: parent
        visible: loader.status !== Loader.Ready
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        wrapMode: Text.Wrap
        text: [window.app, ["Null", "Ready", "Loading", "Error"][loader.status],
            loader.status === Loader.Error ? loader.sourceComponent.errorString() : ""].join("\n")
    }
}
