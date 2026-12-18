
import asyncio
import io
import json
import logging
import time
from contextlib import asynccontextmanager

import socket
from pathlib import Path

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
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnected

import edge_tts

from .asr_engine import asr_engine
from . import config
from .logging_config import setup_logging

logger = logging.getLogger(__name__)

SAMPLE_RATE = config.SAMPLE_RATE
MAX_FILE_SIZE = config.MAX_FILE_SIZE
# 一次录音会话最多 N 秒（16kHz / 16bit / 单声道）
MAX_SESSION_BYTES = config.MAX_SESSION_SECONDS * SAMPLE_RATE * 2


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    logger.info('服务启动，加载 ASR 模型: %s (%s)', config.ASR_MODEL, config.ASR_DEVICE)
    # 服务启动时加载一次模型
    asr_engine.load()

    yield

    # 服务退出时释放 Python 引用
    asr_engine.model = None
    logger.info('服务已停止')


app = FastAPI(
    title='Voice Agent ASR Service',
    version='1.0.0',
    lifespan=lifespan,
)


# 网页静态资源目录（项目根 web/），让手机访问同一 HTTPS 端口即可
WEB_DIR = Path(__file__).resolve().parents[1] / 'web'


@app.get('/')
def index():
    index_file = WEB_DIR / 'index.html'
    if index_file.is_file():
        return FileResponse(index_file)
    return {
        'server': 'voice-agent-asr',
        'version': '1.0.0',
    }


# 挂载静态文件（app.js 等），需在具体 API 路由之后定义
app.mount('/static', StaticFiles(directory=WEB_DIR), name='static')


@app.get('/health')
def health():
    return {
        'status': 'ok',
        'model_loaded': asr_engine.model is not None,
    }


def _lan_ip():
    """获取本机局域网 IPv4（UDP connect 不真正发包，只用来选路由网卡）。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 80))
        return s.getsockname()[0]
    except OSError:
        return '127.0.0.1'
    finally:
        s.close()


@app.get('/lan-info')
def lan_info():
    """供页面生成手机扫码用的二维码：局域网地址 + HTTPS 端口。"""
    return {
        'lan_ip': _lan_ip(),
        'https_port': config.HTTPS_PORT,
    }


# 服务端 TTS：浏览器不支持 speechSynthesis 时的兜底（微信内置浏览器等）
# edge-tts 调用微软在线语音，合成 MP3 后由前端 <audio> 播放，不依赖浏览器 API。
DEFAULT_TTS_VOICE = config.TTS_VOICE
MAX_TTS_CHARS = config.TTS_MAX_CHARS


@app.post('/tts')
async def tts(payload: dict):
    """把文字合成为 MP3 音频流。payload: {"text": "...", "voice": "可选"}"""
    text = (payload.get('text') or '').strip()
    if not text:
        raise HTTPException(status_code=400, detail='Empty text')
    if len(text) > MAX_TTS_CHARS:
        raise HTTPException(status_code=413, detail='Text too long')

    voice = payload.get('voice') or DEFAULT_TTS_VOICE
    try:
        communicate = edge_tts.Communicate(text, voice)
        chunks = bytearray()
        async for item in communicate.stream():
            if item['type'] == 'audio':
                chunks.extend(item['data'])
        if not chunks:
            raise RuntimeError('No audio data returned')
        return Response(content=bytes(chunks), media_type='audio/mpeg')
    except Exception as e:
        raise HTTPException(status_code=502, detail=f'TTS failed: {e}')


@app.get('/tts/voices')
async def tts_voices():
    """列出可用的中文语音，供前端下拉框展示。"""
    try:
        voices = await edge_tts.list_voices()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f'Cannot list voices: {e}')
    return [
        {'name': v['ShortName'], 'gender': v['Gender'], 'locale': v['Locale']}
        for v in voices if str(v['Locale']).lower().startswith('zh')
    ]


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
        logger.exception('WebSocket error: %s', e)

        try:
            await websocket.send_json({
                "type": "error",
                "message": str(e),
            })
        except Exception:
            pass



# uv run uvicorn server.main:app --host 0.0.0.0 --port 8000
