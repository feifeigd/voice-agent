"""把运行日志落盘到 logs/server.log（轮转），不影响 uvicorn 的控制台输出。"""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import config

_MARKER = '_voice_agent_file_handler'


def setup_logging() -> None:
    """给 root logger 挂一个文件 handler，uvicorn 与业务日志都会写入。

    可重复调用（例如 lifespan 重启），已挂载时直接返回。
    """
    root = logging.getLogger()
    if any(getattr(h, _MARKER, False) for h in root.handlers):
        return

    log_dir = Path(config.LOG_DIR)
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        log_dir / 'server.log',
        maxBytes=config.LOG_MAX_BYTES,
        backupCount=config.LOG_BACKUP_COUNT,
        encoding='utf-8',
    )
    setattr(handler, _MARKER, True)
    handler.setFormatter(logging.Formatter(
        '%(asctime)s [%(levelname)s] %(name)s: %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    ))
    root.addHandler(handler)
    if root.level > logging.INFO:
        root.setLevel(logging.INFO)

    logging.getLogger(__name__).info(
        '日志落盘已启用: %s (单文件上限 %s 字节, 保留 %s 份)',
        (log_dir / 'server.log').resolve(),
        config.LOG_MAX_BYTES,
        config.LOG_BACKUP_COUNT,
    )
