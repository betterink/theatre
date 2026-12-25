import QtQuick

Text {
    property int taps
    text: taps ? "tapped " + taps : "hello"
    font.pixelSize: 40
}
