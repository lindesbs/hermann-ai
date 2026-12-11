"""Sprachdienst `hermann-speech` (ADR-0009): nur die /speech/*-Routen, läuft nativ auf dem Host mit GPU.

Start: `uv run hermann-speech` (HERMANN_SPEECH_HOST/PORT, Standard 127.0.0.1:8001).
Ist HERMANN_SPEECH_TOKEN gesetzt, muss jede Anfrage (außer /health) den Header X-Hermann-Speech-Token tragen;
beim Lauschen auf einer Nicht-Loopback-Adresse ist das Token Pflicht.
"""

import hmac
import ipaddress
import sys
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException

from app.api.routes import health, speech
from app.api.routes.speech import TOKEN_HEADER
from app.core.config import settings

settings.speech_url = None  # der Dienst selbst verarbeitet immer In-Process (keine Weiterleitungsschleife)


def require_speech_token(token: Annotated[str | None, Header(alias=TOKEN_HEADER)] = None) -> None:
    if settings.speech_token and not hmac.compare_digest(token or "", settings.speech_token):
        raise HTTPException(401, "Ungültiges oder fehlendes Sprachdienst-Token")


app = FastAPI(title="Hermann Sprachdienst")
app.include_router(health.router)
app.include_router(speech.router, dependencies=[Depends(require_speech_token)])


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main() -> None:
    import uvicorn

    if not _is_loopback(settings.speech_host) and not settings.speech_token:
        sys.exit(f"HERMANN_SPEECH_TOKEN muss gesetzt sein, wenn hermann-speech auf {settings.speech_host} lauscht.")
    uvicorn.run(app, host=settings.speech_host, port=settings.speech_port)
