"""配置读取与环境变量覆盖。"""

import importlib

from server import config


def test_defaults():
    assert config.SAMPLE_RATE == 16000
    assert config.ASR_MODEL == 'paraformer-zh'
    assert config.ASR_DEVICE == 'cpu'
    assert config.TTS_VOICE == 'zh-CN-XiaoxiaoNeural'
    assert config.HTTPS_PORT == 8443
    assert config.MAX_SESSION_SECONDS == 60
    assert config.MAX_FILE_SIZE == 20 * 1024 * 1024


def test_env_override(monkeypatch):
    monkeypatch.setenv('VOICE_AGENT_TTS_VOICE', 'zh-CN-YunxiNeural')
    monkeypatch.setenv('VOICE_AGENT_HTTPS_PORT', '9443')
    monkeypatch.setenv('VOICE_AGENT_MAX_SESSION_SECONDS', '30')
    reloaded = importlib.reload(config)
    try:
        assert reloaded.TTS_VOICE == 'zh-CN-YunxiNeural'
        assert reloaded.HTTPS_PORT == 9443
        assert reloaded.MAX_SESSION_SECONDS == 30
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_invalid_int_falls_back(monkeypatch):
    monkeypatch.setenv('VOICE_AGENT_HTTPS_PORT', 'not-a-number')
    reloaded = importlib.reload(config)
    try:
        assert reloaded.HTTPS_PORT == 8443
    finally:
        monkeypatch.undo()
        importlib.reload(config)
