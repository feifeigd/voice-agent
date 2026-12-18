"""一键启动脚本的辅助逻辑（不真正启动服务）。"""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('start_server',
                                              ROOT / 'scripts' / 'start_server.py')
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)


def test_lan_ip_is_ipv4():
    ip = ss.lan_ip()
    parts = ip.split('.')
    assert len(parts) == 4
    assert all(0 <= int(p) <= 255 for p in parts)


def test_cert_san_text_missing_file():
    # 指向不存在的证书时应返回空串而非抛异常
    old = ss.CERT_FILE
    try:
        ss.CERT_FILE = ROOT / 'certs' / '__not_exist__.pem'
        assert ss.cert_san_text() == ''
        assert ss.cert_valid('192.168.1.1') is False
    finally:
        ss.CERT_FILE = old


def test_cert_valid_checks_file_pair(monkeypatch, tmp_path):
    monkeypatch.setattr(ss, 'CERT_FILE', tmp_path / 'cert.pem')
    monkeypatch.setattr(ss, 'KEY_FILE', tmp_path / 'key.pem')
    assert ss.cert_valid('192.168.1.1') is False
    (tmp_path / 'cert.pem').write_text('dummy')
    (tmp_path / 'key.pem').write_text('dummy')
    # SAN 不含该 IP（subprocess 调用 openssl 会失败或返回不含 IP 的文本）
    assert ss.cert_valid('192.168.1.1') is False
