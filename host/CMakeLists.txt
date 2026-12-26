include(FetchContent)
find_package(Qt6 6.8 REQUIRED COMPONENTS Network Quick)
FetchContent_Declare(knowledge
    URL https://github.com/betterink/knowledge/archive/fecdc341d14da8ef3ca8570f6d7523df2a58e9f9.tar.gz
    DOWNLOAD_EXTRACT_TIMESTAMP FALSE
    SOURCE_SUBDIR client/tablet/toolkit/display)
FetchContent_MakeAvailable(knowledge)
add_subdirectory(${knowledge_SOURCE_DIR}/client/tablet/toolkit/interaction ${knowledge_BINARY_DIR}/interaction)
qt_policy(SET QTP0001 NEW)
add_executable(theatre-host main.cpp Display.cpp Display.h Launcher.cpp Launcher.h)
qt_add_qml_module(theatre-host
    URI Theatre.Host
    OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/qml/Theatre/Host
    QML_FILES Launcher.qml Main.qml)
target_link_libraries(theatre-host PRIVATE rm::display rm::interaction rm::theatre Qt6::Network Qt6::Quick)
if(THEATRE_BUILD_TESTS)
    add_subdirectory(tests)
endif()
