
import asyncio
import io
import json
import time
from contextlib import asynccontextmanager

import numpy as np
import soundfile as sf
from fastapi import (
    FastAPI,
    File,
    HTTPException,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from starlette.websockets import WebSocketDisconnected

from .asr_engine import asr_engine

SAMPLE_RATE = 16000
MAX_FILE_SIZE = 20 * 1024 * 1024
# 一次录音会话最多 60 秒（16kHz / 16bit / 单声道）
MAX_SESSION_BYTES = 60 * SAMPLE_RATE * 2


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 服务启动时加载一次模型
    asr_engine.load()

    yield

    # 服务退出时释放 Python 引用
    asr_engine.model = None


app = FastAPI(
    title='Voice Agent ASR Service',
    version='1.0.0',
    lifespan=lifespan,
)


@app.get('/')
def index():
    return {
        'server': 'voice-agent-asr',
        'version': '1.0.0',
    }


@app.get('/health')
def health():
    return {
        'status': 'ok',
        'model_loaded': asr_engine.model is not None,
    }


@app.post('/asr')
def recognize(file: UploadFile = File(...)):
    """一次性上传整段 WAV 文件并识别（非流式）。"""
    start_time = time.perf_counter()

    try:
        # 1. 读取上传文件
        content = file.file.read(MAX_FILE_SIZE + 1)
        if not content:
            raise HTTPException(
                status_code=400,
                detail='Empty audio file',
            )

        if len(content) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=413,
                detail='Audio file too large',
            )

        # 2. 解析 WAV
        try:
            audio, sample_rate = sf.read(io.BytesIO(content), dtype='float32')
        except Exception as e:
            raise HTTPException(
                status_code=400,
                detail=f'Invalid WAV file: {e}',
            )
        # 3. 校验采样率
        if sample_rate != SAMPLE_RATE:
            raise HTTPException(
                status_code=400,
                detail='Audio sample rate must be 16000 Hz',
            )

        # 4. 转成单声道
        if audio.ndim == 2:
            audio = audio.mean(axis=1)

        if audio.ndim != 1 or len(audio) == 0:
            raise HTTPException(
                status_code=400,
                detail='Invalid audio data',
            )

        duration = len(audio) / sample_rate

        # 5. 执行 ASR
        text = asr_engine.transcribe(audio)

        elapsed = time.perf_counter() - start_time

        return {
            'code': 0,
            'text': text,
            'duration': round(duration, 3),
            'elapsed': round(elapsed, 3),
        }
    finally:
        file.file.close()


def _pcm_to_float32(chunks: list[bytes]) -> np.ndarray:
    """把 s16le PCM 分块拼成 float32 单声道数组。"""
    pcm = b''.join(chunks)
    samples = np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768.0
    return samples


@app.websocket('/ws/asr')
async def ws_asr(websocket: WebSocket):
    """流式识别：start → 二进制 PCM 分块 → end，识别结果以纯文本回传。

    与 C++ 客户端（cpp/main.cpp）的协议对应：
      - 收到 {"type":"start"}：开始一段新会话，清空缓冲
      - 收到二进制帧：追加 PCM 数据
      - 收到 {"type":"end"}：识别并回传文本，可继续下一段
    """
    await websocket.accept()

    recording = False
    chunks: list[bytes] = []
    total_bytes = 0

    try:
        await websocket.send_json({
            "type": "ready",
            "sample_rate": SAMPLE_RATE,
            "channels": 1,
            "format": "s16le",
        })

        while True:
            message = await websocket.receive()

            # 二进制帧：累积 PCM
            data = message.get('bytes')
            if data is not None:
                if not recording:
                    continue
                total_bytes += len(data)
                if total_bytes > MAX_SESSION_BYTES:
                    recording = False
                    chunks.clear()
                    total_bytes = 0
                    await websocket.send_json({
                        "type": "error",
                        "message": "Audio duration exceeds limit",
                    })
                    await websocket.close(code=1009)
                    return
                else:
                    chunks.append(data)
                continue

            # 文本帧：控制消息
            text = message.get('text')
            if text is None:
                continue
            try:
                control = json.loads(text)
            except json.JSONDecodeError:
                await websocket.send_json({
                        "type": "error",
                        "message": "Invalid JSON command",
                    })
                continue

            msg_type = control.get('type')

            if msg_type == 'start':
                recording = True
                chunks = []
                total_bytes = 0
                await websocket.send_json({
                        "type": "started"
                    })

            elif msg_type == 'end':
                recording = False
                if not chunks:
                    await websocket.send_text('')
                    continue

                audio = _pcm_to_float32(chunks)
                chunks = []
                total_bytes = 0

                # funasr 是同步阻塞推理，放到线程里避免卡住事件循环
                try:
                    result = await asyncio.to_thread(asr_engine.transcribe, audio)
                except Exception as e:
                    await websocket.send_text(f'ASR error: {e}')
                    continue

                duration = (
                        len(audio) / SAMPLE_RATE
                    )
                
                await websocket.send_json({
                        "type": "result",
                        "text": result,
                        "duration": round(duration, 3),
                    })

    except (WebSocketDisconnect, WebSocketDisconnected):
        pass
    except Exception as e:
        print("WebSocket error:", e)

        try:
            await websocket.send_json({
                "type": "error",
                "message": str(e),
            })
        except Exception:
            pass



# uv run uvicorn server.main:app --host 0.0.0.0 --port 8000
