import QtQuick

Window {
    required property AppState appState
    width: 640
    height: 480
    visible: true
    Greeting {
        id: greeting
        anchors.centerIn: parent
    }
    Component.onCompleted: console.log("example:", greeting.text, ++appState.loads)
}
