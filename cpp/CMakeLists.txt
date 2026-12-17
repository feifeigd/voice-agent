cmake_minimum_required(VERSION 3.15)

project(wav_info LANGUAGES CXX)

# 使用 C++23，禁用编译器扩展以保持可移植
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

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
