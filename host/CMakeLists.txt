include(FetchContent)
find_package(Qt6 6.8 REQUIRED COMPONENTS Network Quick)
FetchContent_Declare(knowledge
    URL https://github.com/betterink/knowledge/archive/02e8e81fdc9a38b6eac41f0b433e933ea8d75eb8.tar.gz
    DOWNLOAD_EXTRACT_TIMESTAMP FALSE
    SOURCE_SUBDIR client/tablet/toolkit/display)
FetchContent_MakeAvailable(knowledge)
foreach(module ink interaction)
    add_subdirectory(${knowledge_SOURCE_DIR}/client/tablet/toolkit/${module} ${knowledge_BINARY_DIR}/${module})
endforeach()
qt_policy(SET QTP0001 NEW)
add_executable(theatre-host main.cpp Beacon.cpp Beacon.h Display.cpp Display.h Launcher.cpp Launcher.h Runner.cpp
    Runner.h)
qt_add_qml_module(theatre-host
    URI Theatre.Host
    OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/qml/Theatre/Host
    QML_FILES Launcher.qml Main.qml)
target_link_libraries(theatre-host PRIVATE rm::display rm::ink rm::interaction rm::theatre Qt6::Network Qt6::Quick)
if(THEATRE_BUILD_TESTS)
    add_subdirectory(tests)
endif()
