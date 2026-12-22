# ---- 阶段 1：构建依赖虚拟环境（不装 dev 依赖、不预编译 pyc） ----
FROM python:3.13-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /bin/

WORKDIR /app

ENV UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# ---- 阶段 2：运行镜像（只拷贝 .venv + 源码，不含 uv 与构建缓存） ----
FROM python:3.13-slim

WORKDIR /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    AUDIT_DB_PATH=/app/data/audit.db

COPY --from=builder /app/.venv /app/.venv
COPY . .

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health')" || exit 1

CMD ["streamlit", "run", "app/ui.py", \
     "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true"]