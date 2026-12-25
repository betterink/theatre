find_package(Qt6 6.8 REQUIRED COMPONENTS Network Quick)
qt_policy(SET QTP0001 NEW)
add_executable(theatre-host main.cpp Launcher.cpp Launcher.h)
qt_add_qml_module(theatre-host
    URI Theatre.Host
    OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/qml/Theatre/Host
    QML_FILES Launcher.qml Main.qml)
target_link_libraries(theatre-host PRIVATE rm::theatre Qt6::Network Qt6::Quick)
