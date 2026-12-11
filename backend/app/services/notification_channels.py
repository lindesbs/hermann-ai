"""Benachrichtigungen zusätzlich per E-Mail oder Nextcloud zustellen (ADR-0010). Doku: docs/development/notifications.md.

Der Worker ruft deliver() nach einem Workflow-Lauf auf (eigener Job, blockiert den Lauf nicht). Fehler landen in
Notification.delivery_error – die Benachrichtigung in der Weboberfläche bleibt immer erhalten.
"""
import asyncio
import logging
import smtplib
import ssl
import uuid
from email.message import EmailMessage
from typing import Literal
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import crypto
from app.core.config import settings
from app.integrations.nextcloud import NextcloudError, get_nextcloud_auth
from app.models import Notification, NotificationChannel

log = logging.getLogger(__name__)

KINDS = ("email", "nextcloud")
LABEL = {"email": "E-Mail", "nextcloud": "Nextcloud"}
LEVELS = {"info": 0, "warning": 1}
OCS = {"OCS-APIRequest": "true", "Accept": "application/json"}


class DeliveryError(Exception):
    """Deutsche, für den Benutzer lesbare Meldung (ohne Secrets)."""


class EmailSettings(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(587, ge=1, le=65535)
    security: Literal["starttls", "ssl", "none"] = "starttls"
    username: str | None = Field(None, max_length=255)
    from_addr: str = Field(min_length=3, max_length=255, pattern=r"@")
    to_addr: str = Field(min_length=3, max_length=1000, pattern=r"@")  # mehrere mit Komma


class NextcloudSettings(BaseModel):
    connection: str = Field(min_length=1, max_length=100)
    method: Literal["talk", "notification"] = "talk"
    target: str | None = Field(None, max_length=200)  # Nextcloud-Benutzer; bei notification leer = eigener Benutzer

    @model_validator(mode="after")
    def _target(self):
        self.target = (self.target or "").strip() or None
        if self.method == "talk" and not self.target:
            raise ValueError("Für Talk bitte den Nextcloud-Benutzer angeben, der die Nachricht bekommen soll.")
        return self


SETTINGS_MODEL = {"email": EmailSettings, "nextcloud": NextcloudSettings}


# --- Versand ---------------------------------------------------------------------------------------------------


def _send_mail(cfg: EmailSettings, password: str | None, subject: str, text: str) -> None:
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, cfg.from_addr, cfg.to_addr
    msg.set_content(text)
    context = ssl.create_default_context()
    try:
        if cfg.security == "ssl":
            smtp = smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=30, context=context)
        else:
            smtp = smtplib.SMTP(cfg.host, cfg.port, timeout=30)
        with smtp:
            if cfg.security == "starttls":
                smtp.starttls(context=context)
            if cfg.username:
                smtp.login(cfg.username, password or "")
            smtp.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise DeliveryError("Anmeldung am SMTP-Server fehlgeschlagen (Benutzer/Passwort prüfen).") from None
    except smtplib.SMTPRecipientsRefused:
        raise DeliveryError(f"Der SMTP-Server hat den Empfänger „{cfg.to_addr}“ abgelehnt.") from None
    except (smtplib.SMTPException, ssl.SSLError) as exc:
        raise DeliveryError(f"E-Mail-Versand fehlgeschlagen: {exc}") from None
    except OSError as exc:
        raise DeliveryError(f"SMTP-Server {cfg.host}:{cfg.port} nicht erreichbar ({exc}).") from None


def _ocs_error(r: httpx.Response, what: str) -> DeliveryError:
    if r.status_code == 401:
        return DeliveryError("Anmeldung bei Nextcloud fehlgeschlagen (App-Passwort der Verbindung prüfen).")
    try:
        meta = r.json()["ocs"]["meta"].get("message") or ""
    except (ValueError, KeyError, TypeError):
        meta = ""
    return DeliveryError(f"{what} fehlgeschlagen (HTTP {r.status_code}{': ' + meta if meta else ''}).")


async def _send_nextcloud(session: AsyncSession, cfg: NextcloudSettings, subject: str, text: str) -> None:
    try:
        auth = await get_nextcloud_auth(session, cfg.connection)
    except NextcloudError as exc:
        raise DeliveryError(str(exc)) from None
    target = cfg.target or auth.username
    try:
        async with httpx.AsyncClient(base_url=auth.base_url, auth=(auth.username, auth.password), headers=OCS,
                                     timeout=20) as client:
            if cfg.method == "notification":
                r = await client.post(f"/ocs/v2.php/apps/notifications/api/v2/admin_notifications/{quote(target)}",
                                      data={"shortMessage": subject[:255], "longMessage": text[:4000]})
                if r.status_code == 403:
                    raise DeliveryError(f"Nextcloud-Benachrichtigungen erfordern ein Administrator-Konto – "
                                        f"„{auth.username}“ ist keiner. Stattdessen Talk verwenden.")
                if r.status_code == 404:
                    raise DeliveryError("Die Nextcloud-App „Notifications“ ist nicht aktiv oder der Benutzer "
                                        f"„{target}“ existiert nicht.")
                if r.status_code >= 400:
                    raise _ocs_error(r, "Nextcloud-Benachrichtigung")
                return
            # Talk: 1:1-Gespräch mit dem Empfänger (wird angelegt bzw. das vorhandene zurückgegeben)
            r = await client.post("/ocs/v2.php/apps/spreed/api/v4/room", json={"roomType": 1, "invite": target})
            if r.status_code == 403 and target == auth.username:
                raise DeliveryError("Talk kann keine Nachricht an das eigene Konto schicken – Hermann braucht ein "
                                    "eigenes Nextcloud-Konto, oder als Empfänger einen anderen Benutzer wählen.")
            if r.status_code == 404:
                raise DeliveryError(f"Nextcloud-Benutzer „{target}“ nicht gefunden." if "invite" in r.text
                                    else "Nextcloud Talk ist nicht installiert bzw. nicht aktiviert.")
            if r.status_code >= 400:
                raise _ocs_error(r, f"Talk-Gespräch mit „{target}“")
            token = r.json()["ocs"]["data"]["token"]
            r = await client.post(f"/ocs/v2.php/apps/spreed/api/v1/chat/{token}",
                                  json={"message": f"**{subject}**\n\n{text}"[:32000]})
            if r.status_code >= 400:
                raise _ocs_error(r, "Talk-Nachricht")
    except httpx.TransportError:
        raise DeliveryError(f"Nextcloud ist nicht erreichbar ({auth.base_url}).") from None


async def send(session: AsyncSession, channel: NotificationChannel, subject: str, text: str) -> None:
    """Eine Nachricht über den Kanal senden. Wirft DeliveryError."""
    cfg = SETTINGS_MODEL[channel.kind].model_validate(channel.settings or {})
    if channel.kind == "email":
        try:
            password = crypto.decrypt(channel.secret_encrypted) if channel.secret_encrypted else None
        except crypto.InvalidToken:
            raise DeliveryError("SMTP-Passwort kann nicht entschlüsselt werden (Schlüsseldatei geändert?) – "
                                "bitte neu eingeben.") from None
        await asyncio.to_thread(_send_mail, cfg, password, subject, text)
    else:
        await _send_nextcloud(session, cfg, subject, text)


def message(n: Notification) -> tuple[str, str]:
    """Betreff und Text (Markdown) einer Benachrichtigung; mit Freigabe-Hinweis."""
    subject = f"Hermann: {n.title}" if n.level != "warning" else f"Hermann ⚠ {n.title}"
    text = n.body
    if n.approval_id:
        where = f" ({settings.web_url.rstrip('/')}/)" if settings.web_url else ""
        text += ("\n\n---\nFreigabe erforderlich: bitte in der Hermann-Weboberfläche" + where
                 + " über die Glocke (Benachrichtigungen) freigeben oder ablehnen.")
    return subject, text


async def deliver(session: AsyncSession, notification_ids: list[uuid.UUID]) -> dict:
    """Benachrichtigungen über alle aktiven Kanäle senden (Mindest-Stufe beachten). Fehler → delivery_error."""
    channels = list(await session.scalars(select(NotificationChannel).where(NotificationChannel.enabled)
                                          .order_by(NotificationChannel.kind)))
    sent = failed = 0
    if not channels:
        return {"sent": 0, "failed": 0}
    for n in await session.scalars(select(Notification).where(Notification.id.in_(notification_ids))):
        errors = []
        for ch in channels:
            if LEVELS.get(n.level, 0) < LEVELS.get(ch.min_level, 0):
                continue
            try:
                await send(session, ch, *message(n))
                sent += 1
            except Exception as exc:
                if not isinstance(exc, DeliveryError):
                    log.exception("Zustellung über %s fehlgeschlagen", ch.kind)
                else:
                    log.warning("Zustellung über %s fehlgeschlagen: %s", ch.kind, exc)
                errors.append(f"{LABEL[ch.kind]}: {exc if isinstance(exc, DeliveryError) else 'interner Fehler'}")
                failed += 1
        n.delivery_error = "\n".join(errors) or None
    await session.commit()
    return {"sent": sent, "failed": failed}
