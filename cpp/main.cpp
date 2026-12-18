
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
#endif

#define MINIAUDIO_IMPLEMENTATION
#include "miniaudio.h"

#include <ixwebsocket/IXNetSystem.h>
#include <ixwebsocket/IXWebSocket.h>
#include <nlohmann/json.hpp>


constexpr ma_uint32 SAMPLE_RATE = 16000; // 采样率
constexpr ma_uint32 CHANNELS = 1; // 声道数

constexpr size_t MAX_QUEUE_SIZE = 100;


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


int main()
{
    // IXWebSocket 在 Windows 需要初始化网络系统
    ix::initNetSystem();

    const std::string serverUrl =
        "ws://127.0.0.1:8000/ws/asr";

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
                }
                else if (type == "error")
                {
                    std::cerr << "[Server error] "
                              << data.value("message", std::string())
                              << std::endl;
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

    // 通知服务端开始一次录音会话
    webSocket.send(R"({"type":"start"})");

    AudioQueue audioQueue;

    // 配置麦克风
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

    result = ma_device_start(&device);

    if (result != MA_SUCCESS)
    {
        std::cerr << "Microphone start failed: "
                  << result << std::endl;

        ma_device_uninit(&device);
        webSocket.stop();
        ix::uninitNetSystem();
        return 1;
    }

    std::cout << "Recording... Press Enter to stop."
              << std::endl;

    std::atomic<bool> recording{true};

    // 单独线程等待用户按 Enter
    std::thread inputThread([&recording]()
    {
        std::cin.get();
        recording.store(false);
    });

    // 网络线程：从队列取 PCM 并发送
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
                break;
            }
        }
    }

    // 停止采集，确保不再产生新数据
    ma_device_stop(&device);
    ma_device_uninit(&device);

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

    // 通知服务端：本次录音结束
    webSocket.send(R"({"type":"end"})");

    std::cout << "Recording stopped." << std::endl;

    std::cout << "Dropped audio chunks: "
              << audioQueue.dropped.load()
              << std::endl;

    if (inputThread.joinable())
        inputThread.join();

    std::cout << "Press Enter to exit..." << std::endl;

    // 等待服务端最终识别结果
    std::cin.get();

    webSocket.stop();

    ix::uninitNetSystem();

    return 0;
}
