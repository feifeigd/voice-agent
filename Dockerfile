# voice-agent 服务端镜像
# 注意：torch(CPU) + FunASR 让镜像较大（约 2~3GB）；首次启动还会下载约 990MB 模型，
# 建议用 compose 把模型缓存挂成卷，避免每次重建都重新下载。
FROM python:3.13-slim

# 生成自签证书需要 openssl
RUN apt-get update \
    && apt-get install -y --no-install-recommends openssl \
    && rm -rf /var/lib/apt/lists/*

# 借用官方 uv 镜像里的二进制
COPY --from=ghcr.io/astral-sh/uv:0.9.18 /uv /uvx /bin/

ENV UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /app

# 先只复制依赖清单，利用层缓存
COPY pyproject.toml uv.lock README.md ./
COPY python/ ./python/
RUN uv sync --frozen --no-dev

# 再复制应用代码
COPY server/ ./server/
COPY web/ ./web/
COPY scripts/ ./scripts/

ENV PATH="/opt/venv/bin:$PATH"

EXPOSE 8443

CMD ["python", "scripts/start_server.py"]
