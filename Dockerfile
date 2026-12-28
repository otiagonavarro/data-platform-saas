# --- frontend
FROM node:22-alpine AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- backend + estáticos
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    PATH=/app/backend/.venv/bin:$PATH \
    HOME=/opt/lakeforge \
    LF_DATA_DIR=/data
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock* ./
RUN uv sync --no-dev --no-install-project
COPY backend/ ./
COPY --from=web /app/frontend/dist /app/frontend/dist
# Extensões do DuckDB embutidas na imagem: ambientes sem internet (on-premise isolado) leem
# S3/MinIO, Azure, GCS, PostgreSQL e MySQL sem baixar nada em tempo de execução.
RUN mkdir -p /opt/lakeforge /data \
 && python -c "import duckdb; c = duckdb.connect(); [c.execute(f'INSTALL {e}') for e in ('httpfs', 'aws', 'azure', 'postgres', 'mysql')]" \
 && useradd --uid 10001 --home-dir /opt/lakeforge --no-create-home lakeforge \
 && chown -R lakeforge /data /opt/lakeforge
USER 10001
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
