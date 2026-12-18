cmake_minimum_required(VERSION 3.15)

project(wav_info LANGUAGES C CXX)

# 使用 C++23，禁用编译器扩展以保持可移植
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
# 客户端连的是明文 ws://，关闭 IXWebSocket 的 TLS（否则需额外链接 OpenSSL/SChannel）
set(USE_TLS OFF CACHE BOOL "" FORCE)
# 不需要 permessage-deflate 压缩（否则要求系统安装 zlib）
set(USE_ZLIB OFF CACHE BOOL "" FORCE)
# 不构建 IXWebSocket 自带的示例程序与测试
set(USE_WS OFF CACHE BOOL "" FORCE)
set(USE_TEST OFF CACHE BOOL "" FORCE)

add_subdirectory(
    third_party/IXWebSocket
    ${CMAKE_BINARY_DIR}/ixwebsocket
)

add_executable(voice_client
    main.cpp
)
target_include_directories(voice_client PRIVATE
    third_party/miniaudio
    third_party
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
    # 源码含中文注释/字符串，按 UTF-8 解析，避免代码页 936 下乱码
    target_compile_options(voice_client PRIVATE /utf-8)
    target_compile_options(wav_info PRIVATE /W4 /utf-8)
else()
    target_compile_options(voice_client PRIVATE -Wall -Wextra)
    target_compile_options(wav_info PRIVATE -Wall -Wextra -Wpedantic)
endif()
