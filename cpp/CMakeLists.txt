cmake_minimum_required(VERSION 3.15)

project(wav_info LANGUAGES C CXX)

# 使用 C++23，禁用编译器扩展以保持可移植
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
# 客户端连的是明文 ws://，关闭 IXWebSocket 的 TLS（否则需额外链接 OpenSSL/SChannel）
set(USE_TLS OFF CACHE BOOL "" FORCE)

add_subdirectory(
    third_party/IXWebSocket
    ${CMAKE_BINARY_DIR}/ixwebsocket
)

add_executable(voice_client
    main.cpp
)
target_include_directories(voice_client PRIVATE
    third_party/miniaudio
    third_party/IXWebSocket/third_party
)

target_link_libraries(voice_client PRIVATE
    ixwebsocket
)

if(WIN32)
    target_link_libraries(voice_client PRIVATE
        winmm
        ole32
        version
        uuid
        ws2_32
    )
endif()

add_executable(wav_info wav_info.cpp)

# 可执行文件输出到构建目录顶层，方便运行
set_target_properties(wav_info PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}"
)

if(MSVC)
    target_compile_options(wav_info PRIVATE /W4)
else()
    target_compile_options(wav_info PRIVATE -Wall -Wextra -Wpedantic)
endif()
