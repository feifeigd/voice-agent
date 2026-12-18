
#include <iostream>
#include <vector>
#include <deque>
#include <string>
#include <thread>
#include <mutex>
#include <condition_variable>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstring>

#ifdef _WIN32
// 先于 miniaudio.h 引入 winsock2，避免 windows.h 先拉入旧版 winsock 导致重定义
#  ifndef WIN32_LEAN_AND_MEAN
#    define WIN32_LEAN_AND_MEAN
#  endif
#  ifndef NOMINMAX
#    define NOMINMAX
#  endif
#  include <winsock2.h>
#  include <windows.h>   // SetConsoleOutputCP / CP_UTF8
#endif

#define MINIAUDIO_IMPLEMENTATION
#include "miniaudio.h"

#include <ixwebsocket/IXNetSystem.h>
#include <ixwebsocket/IXWebSocket.h>
#include <nlohmann/json.hpp>


constexpr ma_uint32 SAMPLE_RATE = 16000; // 采样率
constexpr ma_uint32 CHANNELS = 1; // 声道数

constexpr size_t MAX_QUEUE_SIZE = 100;

// 服务端识别结果由 WebSocket 回调线程异步打印，
// 主线程用该标志等待结果打印完再进入下一轮
std::atomic<bool> g_result_ready{false};


struct AudioQueue
{
    std::mutex mutex;
    std::condition_variable cv;

    std::deque<std::vector<uint8_t>> queue;

    std::atomic<uint64_t> dropped{0};
};


// 麦克风回调：只负责复制 PCM 到队列
void audio_callback(
    ma_device* device,
    void* output,
    const void* input,
    ma_uint32 frameCount
)
{
    (void)output;

    if (input == nullptr)
        return;

    auto* audioQueue =
        static_cast<AudioQueue*>(device->pUserData);

    const size_t byteCount =
        frameCount * sizeof(int16_t) * CHANNELS;

    std::vector<uint8_t> chunk(byteCount);

    std::memcpy(
        chunk.data(),
        input,
        byteCount
    );

    {
        std::lock_guard<std::mutex> lock(
            audioQueue->mutex
        );

        // 有界队列，防止网络阻塞导致内存无限增长
        if (audioQueue->queue.size() >= MAX_QUEUE_SIZE)
        {
            audioQueue->dropped.fetch_add(1);
            return;
        }

        audioQueue->queue.push_back(
            std::move(chunk)
        );
    }

    audioQueue->cv.notify_one();
}


int main(int argc, char* argv[])
{
#ifdef _WIN32
    // 服务端回传的识别结果是 UTF-8；把控制台输出切到 UTF-8，
    // 否则中文会按系统默认代码页(GBK)解读而乱码
    SetConsoleOutputCP(CP_UTF8);
#endif

    // IXWebSocket 在 Windows 需要初始化网络系统
    ix::initNetSystem();

    // 服务地址可由第一个命令行参数覆盖，默认连本地 HTTP 服务。
    // 例：voice_client ws://127.0.0.1:8000/ws/asr
    const std::string serverUrl =
        (argc > 1) ? std::string(argv[1])
                   : "ws://127.0.0.1:8000/ws/asr";

    std::cout << "服务地址: " << serverUrl << std::endl;
    if (serverUrl.rfind("wss://", 0) == 0)
    {
#ifndef IXWEBSOCKET_USE_TLS
        std::cerr << "警告: 当前构建未启用 TLS，wss:// 可能无法连接；"
                  << "请检查 CMake 的 USE_TLS 选项。" << std::endl;
#endif
    }

    ix::WebSocket webSocket;

    webSocket.setUrl(serverUrl);

    // 接收服务端消息（服务端发来结构化 JSON）
    webSocket.setOnMessageCallback(
        [](const ix::WebSocketMessagePtr& msg)
        {
            if (msg->type == ix::WebSocketMessageType::Message)
            {
                // 解析失败时不抛异常，交给后面的兜底分支原样打印
                auto data = nlohmann::json::parse(
                    msg->str, nullptr, false
                );

                if (data.is_discarded())
                {
                    std::cout << "\n[Server] "
                              << msg->str << std::endl;
                    return;
                }

                const std::string type =
                    data.value("type", std::string());

                if (type == "ready")
                {
                    std::cout << "[Server ready] "
                              << data.value("sample_rate", 0)
                              << " Hz, "
                              << data.value("channels", 0)
                              << " ch, "
                              << data.value("format", std::string())
                              << std::endl;
                }
                else if (type == "started")
                {
                    std::cout << "[Server] Recording started."
                              << std::endl;
                }
                else if (type == "result")
                {
                    std::cout << "\n[识别结果] "
                              << data.value("text", std::string())
                              << "  ("
                              << data.value("duration", 0.0)
                              << "s)" << std::endl;
                    g_result_ready.store(true);
                }
                else if (type == "error")
                {
                    std::cerr << "[Server error] "
                              << data.value("message", std::string())
                              << std::endl;
                    g_result_ready.store(true);
                }
                else
                {
                    std::cout << "\n[Server] "
                              << msg->str << std::endl;
                }
            }
            else if (msg->type == ix::WebSocketMessageType::Error)
            {
                std::cerr << "[WebSocket Error] "
                          << msg->errorInfo.reason
                          << std::endl;
            }
        }
    );

    webSocket.start();

    // 等待连接成功
    for (int i = 0; i < 100; ++i)
    {
        if ((webSocket.getReadyState() == ix::ReadyState::Open))
            break;

        std::this_thread::sleep_for(
            std::chrono::milliseconds(100)
        );
    }

    if (!(webSocket.getReadyState() == ix::ReadyState::Open))
    {
        std::cerr << "WebSocket connection failed."
                  << std::endl;

        webSocket.stop();
        ix::uninitNetSystem();
        return 1;
    }

    std::cout << "WebSocket connected." << std::endl;

    AudioQueue audioQueue;

    // 配置麦克风（整个进程只初始化一次，多轮复用同一个设备）
    ma_device_config config =
        ma_device_config_init(
            ma_device_type_capture
        );

    config.capture.format = ma_format_s16;
    config.capture.channels = CHANNELS;

    config.sampleRate = SAMPLE_RATE;
    config.dataCallback = audio_callback;
    config.pUserData = &audioQueue;

    ma_device device;

    ma_result result = ma_device_init(
        nullptr,
        &config,
        &device
    );

    if (result != MA_SUCCESS)
    {
        std::cerr << "Microphone initialization failed: "
                  << result << std::endl;

        webSocket.stop();
        ix::uninitNetSystem();
        return 1;
    }

    int round = 0;

    // 每轮：start → 录音 → end → 等结果 → 询问是否再来一次
    while (true)
    {
        ++round;

        // 清空上一轮残留的音频与统计
        {
            std::lock_guard<std::mutex> lock(
                audioQueue.mutex
            );
            audioQueue.queue.clear();
        }
        audioQueue.dropped.store(0);
        g_result_ready.store(false);

        // 通知服务端开始本轮录音会话
        webSocket.send(R"({"type":"start"})");

        result = ma_device_start(&device);

        if (result != MA_SUCCESS)
        {
            std::cerr << "Microphone start failed: "
                      << result << std::endl;
            break;
        }

        std::cout << "\n=== Round " << round
                  << " === Recording... Press Enter to stop."
                  << std::endl;

        std::atomic<bool> recording{true};

        // 单独线程等待用户按 Enter 停止本轮录音
        // 用 getline 一次读完一行，避免残留字符影响下一轮的 y/n 输入
        std::thread inputThread([&recording]()
        {
            std::string line;
            std::getline(std::cin, line);
            recording.store(false);
        });

        // 网络线程：从队列取 PCM 并发送
        bool sendFailed = false;

        while (recording.load())
        {
            std::vector<uint8_t> chunk;

            {
                std::unique_lock<std::mutex> lock(
                    audioQueue.mutex
                );

                audioQueue.cv.wait_for(
                    lock,
                    std::chrono::milliseconds(50),
                    [&]()
                    {
                        return !audioQueue.queue.empty()
                            || !recording.load();
                    }
                );

                if (!audioQueue.queue.empty())
                {
                    chunk = std::move(
                        audioQueue.queue.front()
                    );

                    audioQueue.queue.pop_front();
                }
            }

            if (!chunk.empty())
            {
                std::string binaryData(
                    reinterpret_cast<const char*>(
                        chunk.data()
                    ),
                    chunk.size()
                );

                auto sendResult =
                    webSocket.sendBinary(binaryData);

                if (!sendResult.success)
                {
                    std::cerr << "WebSocket send failed."
                              << std::endl;
                    sendFailed = true;
                    recording.store(false);
                    break;
                }
            }
        }

        // 停止采集，确保不再产生新数据
        ma_device_stop(&device);

        if (inputThread.joinable())
            inputThread.join();

        // 发送剩余队列数据
        while (true)
        {
            std::vector<uint8_t> chunk;

            {
                std::lock_guard<std::mutex> lock(
                    audioQueue.mutex
                );

                if (audioQueue.queue.empty())
                    break;

                chunk = std::move(
                    audioQueue.queue.front()
                );

                audioQueue.queue.pop_front();
            }

            std::string binaryData(
                reinterpret_cast<const char*>(
                    chunk.data()
                ),
                chunk.size()
            );

            webSocket.sendBinary(binaryData);
        }

        std::cout << "Recording stopped. Dropped chunks: "
                  << audioQueue.dropped.load()
                  << std::endl;

        if (sendFailed)
            break;

        // 通知服务端：本轮录音结束
        webSocket.send(R"({"type":"end"})");

        // 等待服务端识别结果由回调线程打印出来（最多 30 秒）
        for (int i = 0; i < 3000 && !g_result_ready.load(); ++i)
        {
            std::this_thread::sleep_for(
                std::chrono::milliseconds(10)
            );
        }

        if (!g_result_ready.load())
            std::cerr << "[Timeout] No result from server."
                      << std::endl;

        // 询问是否继续下一轮
        std::cout << "\nRecord again? (y/n, default n): ";

        std::string answer;
        std::getline(std::cin, answer);

        if (answer.empty()
            || (answer[0] != 'y' && answer[0] != 'Y'))
            break;
    }

    ma_device_uninit(&device);

    webSocket.stop();

    ix::uninitNetSystem();

    std::cout << "Bye." << std::endl;

    return 0;
}
