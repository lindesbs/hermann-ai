from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Konfiguration über Umgebungsvariablen mit Präfix HERMANN_ oder backend/.env."""

    model_config = SettingsConfigDict(env_prefix="HERMANN_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://hermann:hermann@127.0.0.1:5432/hermann"
    data_dir: Path = Path.home() / ".local/share/hermann"
    redis_url: str = "redis://127.0.0.1:6379"  # arq (ADR-0003)
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    web_url: str | None = None  # Adresse der Weboberfläche für Links in E-Mail/Nextcloud (ADR-0010)

    # Modelle (ADR-0002)
    ollama_url: str = "http://127.0.0.1:11434"
    chat_model: str = "gemma4:e4b"
    report_model: str = "qwen3.8:27b"
    embedding_model: str = "qwen3-embedding:0.6b"
    whisper_model: str = "large-v3-turbo"
    whisper_device: str = "cuda"
    # Spracheingabe (ADR-0013): Parakeet über onnx-asr (Standard) oder faster-whisper; Nachbearbeitung per Ollama
    stt_engine: str = "parakeet"  # parakeet | whisper
    parakeet_model: str = "nemo-parakeet-tdt-0.6b-v3"
    speech_cleanup_model: str | None = None  # leer → chat_model (gemessen besser und ohne Extra-VRAM)
    piper_voice: str = "de_DE-thorsten-medium"

    # Sprachdienst auf dem Host (ADR-0009): gesetzt → Backend leitet /speech/* weiter, sonst In-Process
    speech_url: str | None = None
    speech_token: str | None = None  # gemeinsames Geheimnis, Header X-Hermann-Speech-Token
    speech_host: str = "127.0.0.1"  # nur hermann-speech
    speech_port: int = 8001

    # MCP-Client (ADR-0012): Zeitlimit je Verbindung/Aufruf, maximale Länge eines Werkzeug-Ergebnisses
    mcp_timeout: float = 30.0
    mcp_max_output: int = 20_000


settings = Settings()
