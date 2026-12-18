"""测试夹具：用假的 funasr 模块避免加载 990MB 模型 / torch，让测试秒级完成。"""

import os
import sys
import types

# 日志写到临时目录，别污染项目
os.environ.setdefault('VOICE_AGENT_LOG_DIR', 'logs-test')

# 在导入 server.* 之前注入假模块
fake_funasr = types.ModuleType('funasr')


class _FakeAutoModel:
    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs

    def generate(self, *args, **kwargs):
        return [{'text': '识别结果'}]


fake_funasr.AutoModel = _FakeAutoModel
sys.modules.setdefault('funasr', fake_funasr)

import pytest  # noqa: E402


@pytest.fixture
def asr_engine_stub(monkeypatch):
    """让 lifespan 的 asr_engine.load() 变成空操作，不触碰模型。"""
    from server import asr_engine as mod
    monkeypatch.setattr(mod.asr_engine, 'load', lambda: None)
    monkeypatch.setattr(mod.asr_engine, 'model', object())
    return mod.asr_engine
