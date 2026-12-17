# voice-agent

一个实时语音助手示例：C++ 客户端采集麦克风 PCM，通过 WebSocket 推流给 Python (FastAPI + FunASR) 服务端做流式中文语音识别，结果实时回传显示。另附 Python 侧的音频生成/分析/特征示例。

## 架构

```
C++ 麦克风 (miniaudio)  --ws://127.0.0.1:8000/ws/asr-->  FastAPI 服务端
   16kHz/单声道/s16le 分块推送                              FunASR paraformer-zh 识别
                                                         <-- JSON 识别结果 --
```

第三方库（已 vendored 在 `cpp/third_party/`）：

- miniaudio：https://github.com/mackron/miniaudio/
- IXWebSocket：https://github.com/machinezone/IXWebSocket.git

## 环境

- Python >= 3.13，用 [uv](https://docs.astral.sh/uv/) 管理依赖
- 首次识别会从 ModelScope 下载 paraformer-zh 模型（约 990MB），之后走本地缓存
- C++ 端需要 CMake 与 MSVC（Windows）/ GCC、Clang（Linux、macOS）

## 启动服务端

```bash
uv sync
uv run uvicorn server.main:app --host 0.0.0.0 --port 8000
```

服务端接口：

- `GET /health`：健康检查与模型加载状态
- `POST /asr`：上传整段 WAV 文件识别（非流式，需 16kHz）
- `WS /ws/asr`：流式识别，协议如下
  - 连接后服务端发 `{"type":"ready","sample_rate":16000,"channels":1,"format":"s16le"}`
  - 客户端发 `{"type":"start"}` 开始会话
  - 客户端连续发二进制帧（s16le PCM 分块）
  - 客户端发 `{"type":"end"}` 结束
  - 服务端回 `{"type":"result","text":"...","duration":0.0}`

## 编译并运行 C++ 客户端

```bash
# Windows（多配置生成器需指定 -A x64）
cmake -S cpp -B cpp/build -A x64
cmake --build cpp/build --config Release
cpp/build/Release/voice_client.exe

# Linux / macOS
cmake -S cpp -B cpp/build
cmake --build cpp/build
./cpp/build/voice_client
```

运行后对着麦克风说话，按 Enter 结束录音，识别结果会打印在终端。`wav_info` 是读取 WAV 元数据的小工具，同样在 `cpp/` 下。

## Python 示例

源码位于 `python/voice_agent/`（uv 的源码根目录已配置为 `python/`）：

```bash
uv run voice-agent            # 生成并分析正弦波 WAV
python -m voice_agent.sf      # 用 soundfile 读取音频为 float32
python -m voice_agent.asr     # 识别 data/hello.wav
python -m voice_agent.mel_demo    # mel 频谱
python -m voice_agent.cif_demo    # CIF 示例
```

生成的数据文件在 `data/`（不纳入版本库）。
