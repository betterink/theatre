find_package(Qt6 6.8 REQUIRED COMPONENTS Quick)
qt_policy(SET QTP0001 NEW)
qt_policy(SET QTP0004 NEW)
qt_add_qml_module(example-app
    URI Example
    STATIC
    PLUGIN_TARGET example-app
    OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/qml/Example
    SOURCES AppState.h
    QML_FILES Main.qml parts/Greeting.qml)
add_executable(example main.cpp)
target_link_libraries(example PRIVATE example-app rm::theatre Qt6::Quick)
