"""Zustellwege für Benachrichtigungen (E-Mail, Nextcloud). Doku: docs/development/notifications.md (ADR-0010)."""
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy import select

from app.api.deps import SessionDep
from app.core import crypto
from app.models import Connection, NotificationChannel
from app.services import notification_channels as nc

router = APIRouter()
Kind = Literal["email", "nextcloud"]


class ChannelOut(BaseModel):
    kind: Kind
    enabled: bool = False
    min_level: Literal["info", "warning"] = "info"
    settings: dict[str, Any] | None = None  # None = noch nicht eingerichtet
    password_set: bool = False


class ChannelIn(BaseModel):
    enabled: bool
    min_level: Literal["info", "warning"] = "info"
    settings: dict[str, Any]
    password: str | None = None  # nur E-Mail; None = unverändert, "" = löschen


class TestResult(BaseModel):
    ok: bool
    error: str | None = None


def _out(kind: str, ch: NotificationChannel | None) -> ChannelOut:
    if ch is None:
        return ChannelOut(kind=kind)
    return ChannelOut(kind=kind, enabled=ch.enabled, min_level=ch.min_level, settings=ch.settings,
                      password_set=bool(ch.secret_encrypted))


@router.get("/notification-channels", response_model=list[ChannelOut])
async def list_channels(session: SessionDep):
    rows = {c.kind: c for c in await session.scalars(select(NotificationChannel))}
    return [_out(kind, rows.get(kind)) for kind in nc.KINDS]


@router.put("/notification-channels/{kind}", response_model=ChannelOut)
async def save_channel(kind: Kind, body: ChannelIn, session: SessionDep):
    try:
        cfg = nc.SETTINGS_MODEL[kind].model_validate(body.settings)
    except ValidationError as exc:
        err = exc.errors()[0]
        field = ".".join(str(x) for x in err["loc"])
        msg = err["msg"].removeprefix("Value error, ")
        raise HTTPException(422, f"Ungültige Einstellung {field}: {msg}" if field else msg) from None
    if kind == "nextcloud" and not await session.scalar(select(Connection).where(
            Connection.name == cfg.connection, Connection.type == "nextcloud")):
        raise HTTPException(422, f"Nextcloud-Verbindung „{cfg.connection}“ nicht gefunden.")
    ch = await session.get(NotificationChannel, kind) or NotificationChannel(kind=kind)
    ch.enabled, ch.min_level, ch.settings = body.enabled, body.min_level, cfg.model_dump()
    if kind == "email" and body.password is not None:
        ch.secret_encrypted = crypto.encrypt(body.password) if body.password else None
    session.add(ch)
    await session.commit()
    return _out(kind, ch)


@router.post("/notification-channels/{kind}/test", response_model=TestResult)
async def test_channel(kind: Kind, session: SessionDep):
    """Testnachricht mit den gespeicherten Einstellungen (auch wenn der Kanal deaktiviert ist)."""
    ch = await session.get(NotificationChannel, kind)
    if ch is None:
        raise HTTPException(409, "Bitte die Einstellungen zuerst speichern.")
    try:
        await nc.send(session, ch, "Hermann: Testnachricht",
                      "Diese Testnachricht zeigt, dass Hermann dich über diesen Weg erreicht.")
    except nc.DeliveryError as exc:
        return TestResult(ok=False, error=str(exc))
    return TestResult(ok=True)
