"""Fernet-Verschlüsselung für Secrets in der DB (ADR-0005). Schlüssel: settings.data_dir/secret.key (0600)."""
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

__all__ = ["InvalidToken", "decrypt", "encrypt", "key_path"]


def key_path() -> Path:
    return settings.data_dir / "secret.key"


def _fernet() -> Fernet:
    path = key_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            # O_EXCL: nie einen vorhandenen Schlüssel überschreiben; Rechte 0600 schon beim Anlegen
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass  # parallel angelegt
        else:
            with os.fdopen(fd, "wb") as f:
                f.write(Fernet.generate_key())
    return Fernet(path.read_bytes().strip())


def encrypt(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    """Wirft InvalidToken, wenn der Schlüssel nicht passt."""
    return _fernet().decrypt(token.encode()).decode()
