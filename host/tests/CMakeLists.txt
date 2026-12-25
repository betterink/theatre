add_executable(display-test display_test.cpp ../Display.cpp ../Display.h
    ${knowledge_SOURCE_DIR}/client/tablet/toolkit/display/tests/DisplayTestBackend.h)
target_include_directories(display-test PRIVATE .. ${knowledge_SOURCE_DIR}/client/tablet/toolkit/display/tests)
target_link_libraries(display-test PRIVATE rm::display Qt6::Quick)
add_test(NAME display COMMAND display-test)
set_tests_properties(display PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
