"""服务端配置：全部通过环境变量覆盖，默认值与既有行为一致。

用法示例：
    VOICE_AGENT_TTS_VOICE=zh-CN-YunxiNeural uv run python scripts/start_server.py
"""

import os


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


# ---- ASR ----
ASR_MODEL = os.getenv('VOICE_AGENT_ASR_MODEL', 'paraformer-zh')
ASR_DEVICE = os.getenv('VOICE_AGENT_ASR_DEVICE', 'cpu')
SAMPLE_RATE = _int('VOICE_AGENT_SAMPLE_RATE', 16000)
MAX_FILE_SIZE = _int('VOICE_AGENT_MAX_FILE_SIZE', 20 * 1024 * 1024)
# 一次录音会话最多 60 秒（16kHz / 16bit / 单声道）
MAX_SESSION_SECONDS = _int('VOICE_AGENT_MAX_SESSION_SECONDS', 60)

# ---- TTS（edge-tts 服务端合成） ----
TTS_VOICE = os.getenv('VOICE_AGENT_TTS_VOICE', 'zh-CN-XiaoxiaoNeural')
TTS_MAX_CHARS = _int('VOICE_AGENT_TTS_MAX_CHARS', 1000)

# ---- 服务端口 ----
HTTPS_PORT = _int('VOICE_AGENT_HTTPS_PORT', 8443)
HTTP_PORT = _int('VOICE_AGENT_HTTP_PORT', 8000)

# ---- 日志 ----
LOG_DIR = os.getenv('VOICE_AGENT_LOG_DIR', 'logs')
LOG_MAX_BYTES = _int('VOICE_AGENT_LOG_MAX_BYTES', 5 * 1024 * 1024)
LOG_BACKUP_COUNT = _int('VOICE_AGENT_LOG_BACKUP_COUNT', 3)
