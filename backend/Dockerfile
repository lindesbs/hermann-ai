# Backend + Worker (gleiches Image, anderer Befehl). Build-Kontext: backend/
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system safe.directory '*'  # eingebundene Repos gehören einem anderen Benutzer
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 \
    HERMANN_DATA_DIR=/data HF_HOME=/data/hf HERMANN_WHISPER_DEVICE=cpu
WORKDIR /srv/hermann/backend

# Keine GPU im Container (Plan: Sprachdienst später auf dem Host) → CUDA-Wheels (~2,5 GB) weglassen
ARG NO_CUDA="--no-install-package nvidia-cublas-cu12 --no-install-package nvidia-cudnn-cu12"
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project $NO_CUDA
COPY . .
RUN uv sync --frozen --no-dev $NO_CUDA \
    && python -m piper.download_voices de_DE-thorsten-medium --download-dir /srv/hermann/eval/models/piper \
    && useradd -m -u 1000 hermann && mkdir -p /data && chown hermann /data

USER hermann
VOLUME /data
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
