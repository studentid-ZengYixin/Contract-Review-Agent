FROM python:3.13-slim

# uv（与开发环境一致的包管理工具）
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /bin/

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    AUDIT_DB_PATH=/app/data/audit.db

# 先装依赖（利用 Docker 层缓存），再拷贝源码
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

COPY . .

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health')" || exit 1

CMD ["uv", "run", "--no-sync", "streamlit", "run", "app/ui.py", \
     "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true"]