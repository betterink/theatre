qt_add_qml_module(fixture-app
    URI Fixture.App
    STATIC
    PLUGIN_TARGET fixture-app
    SOURCES Counter.h
    QML_FILES Main.qml screens/Screen.qml)
target_include_directories(fixture-app PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
