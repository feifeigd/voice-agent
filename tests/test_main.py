"""服务端接口与纯函数测试（不加载真实模型、不联网）。"""

import asyncio

import httpx
import numpy as np

from server import main


def _request(method, path, **kwargs):
    async def do():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport,
                                   base_url='http://test') as client:
            return await client.request(method, path, **kwargs)
    return asyncio.run(do())


def test_pcm_to_float32():
    # s16le: [0, 16384, -32768] → [0.0, 0.5, -1.0]
    pcm = np.array([0, 16384, -32768], dtype='<i2').tobytes()
    out = main._pcm_to_float32([pcm[:2], pcm[2:]])
    assert out.dtype == np.float32
    np.testing.assert_allclose(out, [0.0, 0.5, -1.0])


def test_health():
    resp = _request('GET', '/health')
    assert resp.status_code == 200
    assert resp.json()['status'] == 'ok'


def test_lan_info():
    resp = _request('GET', '/lan-info')
    assert resp.status_code == 200
    data = resp.json()
    assert 'lan_ip' in data and data['https_port'] == 8443


def test_tts_empty_text():
    resp = _request('POST', '/tts', json={'text': '   '})
    assert resp.status_code == 400


def test_tts_too_long():
    resp = _request('POST', '/tts', json={'text': '啊' * (main.MAX_TTS_CHARS + 1)})
    assert resp.status_code == 413


def test_tts_success(monkeypatch):
    class FakeCommunicate:
        def __init__(self, text, voice):
            self.text, self.voice = text, voice

        async def stream(self):
            yield {'type': 'WordBoundary', 'data': ''}
            yield {'type': 'audio', 'data': b'fake-mp3-bytes'}

    monkeypatch.setattr(main.edge_tts, 'Communicate', FakeCommunicate)
    resp = _request('POST', '/tts', json={'text': '你好'})
    assert resp.status_code == 200
    assert resp.headers['content-type'].startswith('audio/mpeg')
    assert resp.content == b'fake-mp3-bytes'


def test_tts_voices(monkeypatch):
    async def fake_list():
        return [
            {'ShortName': 'zh-CN-XiaoxiaoNeural', 'Gender': 'Female', 'Locale': 'zh-CN'},
            {'ShortName': 'en-US-JennyNeural', 'Gender': 'Female', 'Locale': 'en-US'},
        ]

    monkeypatch.setattr(main.edge_tts, 'list_voices', fake_list)
    resp = _request('GET', '/tts/voices')
    assert resp.status_code == 200
    names = [v['name'] for v in resp.json()]
    assert names == ['zh-CN-XiaoxiaoNeural']  # 只返回中文语音
