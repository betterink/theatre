add_library(rm-theatre STATIC Hand.cpp Hand.h Player.cpp Player.h Recorder.cpp Recorder.h Remote.cpp Remote.h Screen.cpp Screen.h Sender.cpp Sender.h Session.cpp Session.h)
add_library(rm::theatre ALIAS rm-theatre)
target_include_directories(rm-theatre PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(rm-theatre PUBLIC Qt6::Qml PRIVATE Qt6::Network Qt6::Quick)
