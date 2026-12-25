import QtQml

QtObject {
    required property Counter counter
    readonly property string text: "screen:compiled count:" + counter.count
}
