# voice-agent

一个实时语音助手示例：麦克风采集 16kHz 单声道 PCM，经 WebSocket 推流给 Python (FastAPI + FunASR) 服务端做中文语音识别，结果实时回显。同时提供**网页/手机端**采集与**文字朗读（TTS）**。

## 能力概览

- **识别（ASR）**：FunASR `paraformer-zh`，支持 C++ 客户端、网页、手机三种采集端
- **朗读（TTS）**：浏览器本地语音优先，浏览器不支持或失败时自动降级到服务端 `edge-tts` 合成
- **局域网手机测试**：单端口 HTTPS + 页面二维码，手机扫码即用（含微信内置浏览器）

## 架构

```
C++ 客户端 (miniaudio)   ─┐
网页/手机 (AudioWorklet) ─┼─ ws(s)://<host>/ws/asr ─→ FastAPI 服务端
   16kHz / 单声道 / s16le   │        二进制 PCM 分块        FunASR 识别
                          │     ←── JSON 识别结果 ───
                          └─ POST /tts ─→ edge-tts 合成 MP3（TTS 兜底）
```

第三方库（已 vendored 在 `cpp/third_party/`）：

- miniaudio：https://github.com/mackron/miniaudio/
- IXWebSocket：https://github.com/machinezone/IXWebSocket.git

## 环境

- Python >= 3.13，用 [uv](https://docs.astral.sh/uv/) 管理依赖
- 首次识别会从 ModelScope 下载 paraformer-zh 模型（约 990MB），之后走本地缓存
- C++ 端需要 CMake 与 MSVC（Windows）/ GCC、Clang（Linux、macOS）
- 服务端 TTS 使用 `edge-tts`（微软在线语音），**需要服务器能联网**
- 局域网 HTTPS 需要 OpenSSL（用于生成自签证书）

## 启动服务端（推荐：一键 HTTPS）

```bash
uv sync
uv run python scripts/start_server.py
```

该脚本会：

1. 自动探测本机局域网 IP
2. 按当前 IP 检查/自动重签自签证书（`certs/`，SAN 含 `localhost`、`127.0.0.1` 与局域网 IP），换网络无需手工处理
3. 启动 HTTPS 服务并打印访问地址

默认端口 `8443`，可用 `--port` 修改；`--http` 切换为本地 HTTP 调试（无证书）。

```
HTTPS 本机:   https://127.0.0.1:8443/
HTTPS 局域网: https://192.168.3.48:8443/    ← 手机扫页面二维码即可
```

> 自签证书首次访问会有安全警告，选择「继续访问」即可。手机用**系统浏览器**打开体验最好；微信内置浏览器没有 `speechSynthesis`，TTS 会自动走服务端合成。
> `certs/` 含私钥，已在 `.gitignore` 中排除，不要入库。

也可手动启动（HTTP 8000）：

```bash
uv run uvicorn server.main:app --host 0.0.0.0 --port 8000
```

## 服务端接口

| 接口 | 说明 |
|---|---|
| `GET /` | 返回 `web/index.html` 页面 |
| `GET /static/*` | 网页静态资源（app.js、qrcode.js） |
| `GET /health` | 健康检查与模型加载状态 |
| `GET /lan-info` | 返回局域网 IP 与 HTTPS 端口，供页面生成二维码 |
| `POST /asr` | 上传整段 WAV 识别（非流式，需 16kHz 单声道） |
| `POST /tts` | 文本合成 MP3，body `{"text":"...","voice":"可选"}`，默认 `zh-CN-XiaoxiaoNeural`，上限 1000 字 |
| `GET /tts/voices` | 列出可用中文语音 |
| `WS /ws/asr` | 流式识别，协议见下 |

`WS /ws/asr` 协议：

- 连接后服务端发 `{"type":"ready","sample_rate":16000,"channels":1,"format":"s16le"}`
- 客户端发 `{"type":"start"}` 开始会话
- 客户端连续发二进制帧（s16le PCM 分块，单次会话上限 60 秒）
- 客户端发 `{"type":"end"}` 结束
- 服务端回 `{"type":"result","text":"...","duration":0.0}`，可继续下一轮

## 网页 / 手机端

打开 `https://<局域网IP>:8443/`（页面上有二维码可扫）。

- **识别**：点「连接服务」→「开始录音」，对着设备说话，点「停止并识别」后回显结果，支持连续多轮。麦克风必须走 HTTPS 或 localhost，否则浏览器不给权限。
- **朗读**：在「文字朗读」卡片输入文字，点「朗读」。语音下拉框默认只列本地可用语音，并有「系统默认（推荐）」兜底项。
  - 浏览器有 `speechSynthesis` → 用本地语音
  - 浏览器没有该 API（微信/部分安卓 WebView）或朗读失败 → 自动切到服务端 `/tts` 合成后用 `<audio>` 播放
- **语音环境自检**：双击 `scripts/tts_check.html` 用系统浏览器打开，可列出 `getVoices()` 结果并单独测试朗读，用来区分「环境限制」和「代码问题」。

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

运行后连续多轮对话：每轮按 Enter 结束录音，识别结果打印在终端后输入 `y` 继续、`n` 退出。`wav_info` 是读取 WAV 元数据的小工具，同样在 `cpp/` 下。

服务地址可由第一个命令行参数覆盖，默认 `ws://127.0.0.1:8000/ws/asr`：

```bash
cpp/build/Release/voice_client.exe ws://127.0.0.1:8000/ws/asr
```

> **注意端口**：一键脚本启动的是 HTTPS `8443`，C++ 客户端默认连明文 `ws://...:8000`，两者不同。若要用 C++ 客户端，另起一个 HTTP 服务即可：
> ```bash
> uv run python scripts/start_server.py --http --port 8000
> ```
>
> **`wss://` 状态**：客户端已能接受 `wss://` 地址，但 CMake 默认关闭了 IXWebSocket 的 TLS（避免额外链接 TLS 库）。如需启用，先装好 TLS 开发库再配置：
> ```bash
> cmake -S cpp -B cpp/build -A x64 -DUSE_TLS=ON -DUSE_MBED_TLS=ON   # 或 -DUSE_OPEN_SSL=ON
> ```
> 未启用 TLS 时传入 `wss://` 会打印警告。当前开发机上 CMake 找不到 MbedTLS/OpenSSL 开发库，故默认保持 OFF。

VS Code 中 F5 可选 `Debug ASR server`（先启动）、`Debug voice_client` 等配置。

## Python 示例

源码位于 `python/voice_agent/`（uv 的源码根目录已配置为 `python/`）：

```bash
uv run voice-agent              # 生成并分析正弦波 WAV
python -m voice_agent.sf        # 用 soundfile 读取音频为 float32
python -m voice_agent.asr       # 识别 data/hello.wav
python -m voice_agent.mel_demo # mel 频谱
python -m voice_agent.cif_demo # CIF 示例
```

生成的数据文件在 `data/`（已在 `.gitignore` 中排除，不纳入版本库）。

## 工程化

### 配置（环境变量）

`server/config.py` 集中管理常量，均可用 `VOICE_AGENT_*` 环境变量覆盖，默认值与上述行为一致：

| 变量 | 默认 | 说明 |
|---|---|---|
| `VOICE_AGENT_ASR_MODEL` | `paraformer-zh` | FunASR 模型名 |
| `VOICE_AGENT_ASR_DEVICE` | `cpu` | 推理设备 |
| `VOICE_AGENT_SAMPLE_RATE` | `16000` | 采样率 |
| `VOICE_AGENT_MAX_SESSION_SECONDS` | `60` | 单次录音上限（秒） |
| `VOICE_AGENT_MAX_FILE_SIZE` | `20971520` | `/asr` 上传上限（字节） |
| `VOICE_AGENT_TTS_VOICE` | `zh-CN-XiaoxiaoNeural` | 服务端 TTS 默认语音 |
| `VOICE_AGENT_TTS_MAX_CHARS` | `1000` | TTS 文本上限 |
| `VOICE_AGENT_HTTPS_PORT` | `8443` | HTTPS 端口（也用于二维码） |
| `VOICE_AGENT_HTTP_PORT` | `8000` | `--http` 默认端口 |
| `VOICE_AGENT_LAN_IP` | 自动探测 | 容器内无法探测宿主机 IP 时手动指定 |
| `VOICE_AGENT_LOG_DIR` | `logs` | 日志目录 |
| `VOICE_AGENT_LOG_MAX_BYTES` | `5242880` | 单日志轮转上限 |
| `VOICE_AGENT_LOG_BACKUP_COUNT` | `3` | 保留日志份数 |

示例：

```bash
VOICE_AGENT_TTS_VOICE=zh-CN-YunxiNeural uv run python scripts/start_server.py
```

### 日志落盘

启动后自动写到 `logs/server.log`（`RotatingFileHandler` 轮转），uvicorn 与业务日志都会记录，控制台输出保持不变。`logs/` 已被忽略。

### 单元测试

```bash
uv run pytest -q
```

测试用假的 `funasr` 模块与 mock 的 edge-tts，**不加载 990MB 模型也不联网**，覆盖配置覆盖、`_pcm_to_float32`、`/health`、`/lan-info`、`/tts` 参数校验与成功路径、`/tts/voices`、启动脚本的证书检查逻辑。

### Docker

```bash
docker compose up --build
```

- 首次启动仍会下载约 990MB 模型，`modelscope` 缓存已挂卷，重建不重复下载
- 证书与日志同样挂卷持久化
- 容器里探测不到宿主机局域网 IP，需在 `.env` 或 compose 中设置 `VOICE_AGENT_LAN_IP`
- 镜像含 torch(CPU)，体积约 2~3GB；若宿主 8443 已被本地服务占用，改 compose 的端口映射

> Dockerfile / compose 已通过 `docker compose config` 校验；未执行实际镜像构建（体积大、耗时长）。
