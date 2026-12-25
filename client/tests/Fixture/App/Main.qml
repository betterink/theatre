import QtQml
import Fixture.Other

QtObject {
    id: root
    required property Counter counter
    readonly property Screen screen: Screen { counter: root.counter }
    readonly property Badge badge: Badge {}
    readonly property string text: "main:compiled " + screen.text + " " + badge.text + " " + Theme.text
}
