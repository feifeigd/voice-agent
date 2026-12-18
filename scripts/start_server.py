"""一键启动 voice-agent HTTPS 服务（局域网手机测试用）。

    uv run python scripts/start_server.py            # 默认 HTTPS 8443
    uv run python scripts/start_server.py --port 9443
    uv run python scripts/start_server.py --http     # 仅本机 HTTP 调试，不开 HTTPS

会按当前局域网 IP 自动检查/重签自签证书（SAN 含 localhost、127.0.0.1 与本机 IP），
换网络导致 IP 变化时无需手工处理证书。
"""

import argparse
import os
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CERT_DIR = ROOT / 'certs'
CERT_FILE = CERT_DIR / 'cert.pem'
KEY_FILE = CERT_DIR / 'key.pem'


def lan_ip() -> str:
    """UDP connect 不真正发包，只用来选出通往外网的网卡地址。

    容器里探测到的是容器内部 IP，可用 VOICE_AGENT_LAN_IP 指定宿主机局域网 IP。
    """
    override = os.getenv('VOICE_AGENT_LAN_IP')
    if override:
        return override
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 80))
        return s.getsockname()[0]
    except OSError:
        return '127.0.0.1'
    finally:
        s.close()


def cert_san_text() -> str:
    """读取证书中的 SAN 文本；读取失败返回空串。"""
    try:
        out = subprocess.check_output(
            ['openssl', 'x509', '-in', str(CERT_FILE), '-noout', '-text'],
            stderr=subprocess.DEVNULL, text=True,
        )
        return out
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ''


def cert_valid(ip: str) -> bool:
    """证书存在、未过期（24h 内到期视为需重签）、且 SAN 覆盖当前 IP 才复用。"""
    if not (CERT_FILE.is_file() and KEY_FILE.is_file()):
        return False
    if ip not in cert_san_text():
        return False
    try:
        subprocess.check_call(
            ['openssl', 'x509', '-in', str(CERT_FILE), '-noout', '-checkend', '86400'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def ensure_cert(ip: str) -> None:
    """必要时用 openssl 生成含当前局域网 IP 的自签证书。"""
    if cert_valid(ip):
        print(f'复用现有证书（已覆盖 {ip}）')
        return
    CERT_DIR.mkdir(parents=True, exist_ok=True)
    san = f'DNS:localhost,IP:127.0.0.1,IP:{ip}'
    cmd = [
        'openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
        '-keyout', str(KEY_FILE), '-out', str(CERT_FILE),
        '-days', '365', '-subj', '/CN=voice-agent',
        '-addext', f'subjectAltName={san}',
    ]
    print(f'生成自签证书，SAN: {san}')
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def main() -> int:
    parser = argparse.ArgumentParser(description='启动 voice-agent 服务')
    parser.add_argument('--port', type=int, default=None,
                        help='HTTPS 端口，默认取 VOICE_AGENT_HTTPS_PORT 或 8443')
    parser.add_argument('--http', action='store_true', help='改用本地 HTTP（无证书）')
    args = parser.parse_args()

    sys.path.insert(0, str(ROOT))
    from server import config

    port = args.port or (config.HTTP_PORT if args.http else config.HTTPS_PORT)
    ip = lan_ip()
    import uvicorn

    if args.http:
        print(f'HTTP  本机: http://127.0.0.1:{port}/')
        uvicorn.run('server.main:app', host='0.0.0.0', port=port)
        return 0

    ensure_cert(ip)
    print(f'HTTPS 本机: https://127.0.0.1:{port}/')
    print(f'HTTPS 局域网(手机扫页面二维码): https://{ip}:{port}/')
    print('首次访问自签证书会有安全提示，选择「继续访问」即可。')
    uvicorn.run(
        'server.main:app', host='0.0.0.0', port=port,
        ssl_certfile=str(CERT_FILE), ssl_keyfile=str(KEY_FILE),
    )
    return 0


if __name__ == '__main__':
    sys.exit(main())
