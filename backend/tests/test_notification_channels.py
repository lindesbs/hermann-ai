"""Zustellung von Benachrichtigungen per E-Mail/Nextcloud (ADR-0010): API, Versand (SMTP/HTTP gefälscht), Worker.

Am Ende ein Integrationstest gegen die Nextcloud-Testinstanz (übersprungen, wenn nicht erreichbar).
"""
import os
import smtplib
import uuid
from typing import ClassVar

import httpx
import pytest
from sqlalchemy import select

from app import worker
from app.core import crypto
from app.core.config import settings
from app.models import Approval, Connection, Notification, NotificationChannel
from app.services import automation
from app.services import notification_channels as nc

EMAIL = {"host": "smtp.example.org", "port": 587, "security": "starttls", "username": "anna",
         "from_addr": "hermann@example.org", "to_addr": "anna@example.org"}


class FakeSMTP:
    """Ersetzt smtplib.SMTP/SMTP_SSL; sammelt Aufrufe in FakeSMTP.log."""

    log: ClassVar[list] = []
    fail: Exception | None = None

    def __init__(self, host, port, timeout=None, context=None):
        self.log.append(("connect", host, port, context is not None))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.log.append(("starttls",))

    def login(self, user, password):
        if FakeSMTP.fail:
            raise FakeSMTP.fail
        self.log.append(("login", user, password))

    def send_message(self, msg):
        self.log.append(("send", msg["Subject"], msg["To"], msg.get_content()))


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.log, FakeSMTP.fail = [], None
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    return FakeSMTP


@pytest.fixture
def fake_nc(monkeypatch):
    """Nextcloud-OCS-API gefälscht: data["requests"], data["status"] (Antwort-Status für POSTs)."""
    data = {"requests": [], "status": {}}

    def handler(request: httpx.Request) -> httpx.Response:
        data["requests"].append((request.method, request.url.path, request.content.decode()))
        status = next((s for p, s in data["status"].items() if p in request.url.path), None)
        if status:
            return httpx.Response(status, json={"ocs": {"meta": {"message": "nope"}, "data": {}}})
        if request.url.path.endswith("/api/v4/room"):
            return httpx.Response(200, json={"ocs": {"meta": {}, "data": {"token": "tok123"}}})
        return httpx.Response(201, json={"ocs": {"meta": {}, "data": {}}})

    real = httpx.AsyncClient
    monkeypatch.setattr(nc.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return data


async def _nc_connection(session, username="hermann"):
    session.add(Connection(type="nextcloud", name="nc", base_url="http://nc.test", username=username,
                           secret_encrypted=crypto.encrypt("app-pw")))
    await session.commit()


async def _channel(session, kind, settings_, enabled=True, min_level="info", password=None):
    session.add(NotificationChannel(kind=kind, enabled=enabled, min_level=min_level, settings=settings_,
                                    secret_encrypted=crypto.encrypt(password) if password else None))
    await session.commit()


async def _notification(session, level="info", approval=False) -> Notification:
    approval_id = None
    if approval:
        a = Approval(tool="create_task", args={}, summary="Aufgabe anlegen")
        session.add(a)
        await session.flush()
        approval_id = a.id
    n = Notification(title="Neue Dokumente", body="3 neue Dateien", level=level, approval_id=approval_id)
    session.add(n)
    await session.commit()
    return n


# --- API -------------------------------------------------------------------------------------------------------


async def test_api_defaults_and_secret_never_returned(auth, session):
    r = await auth.get("/notification-channels")
    assert r.status_code == 200
    assert [(c["kind"], c["enabled"], c["settings"]) for c in r.json()] == [("email", False, None),
                                                                            ("nextcloud", False, None)]

    r = await auth.put("/notification-channels/email", json={"enabled": True, "min_level": "warning",
                                                              "settings": EMAIL, "password": "geheim"})
    assert r.status_code == 200, r.text
    assert r.json()["password_set"] is True and "geheim" not in r.text
    row = await session.get(NotificationChannel, "email")
    assert row.secret_encrypted != "geheim" and crypto.decrypt(row.secret_encrypted) == "geheim"

    # ohne password: unverändert; "" löscht
    await auth.put("/notification-channels/email", json={"enabled": False, "settings": EMAIL})
    r = await auth.get("/notification-channels")
    email = r.json()[0]
    assert email["password_set"] is True and email["enabled"] is False and email["settings"]["host"] == EMAIL["host"]
    assert "geheim" not in r.text
    r = await auth.put("/notification-channels/email", json={"enabled": False, "settings": EMAIL, "password": ""})
    assert r.json()["password_set"] is False


async def test_api_validation(auth, session):
    r = await auth.put("/notification-channels/email", json={"enabled": True, "settings": {**EMAIL, "host": ""}})
    assert r.status_code == 422 and "host" in r.json()["detail"]
    r = await auth.put("/notification-channels/nextcloud",
                       json={"enabled": True, "settings": {"connection": "nc", "method": "talk"}})
    assert r.status_code == 422 and "Benutzer" in r.json()["detail"]
    r = await auth.put("/notification-channels/nextcloud",
                       json={"enabled": True, "settings": {"connection": "fehlt", "method": "notification"}})
    assert r.status_code == 422 and "nicht gefunden" in r.json()["detail"]
    assert (await auth.put("/notification-channels/sms", json={"enabled": True, "settings": {}})).status_code == 422
    await _nc_connection(session)
    r = await auth.put("/notification-channels/nextcloud",
                       json={"enabled": True, "settings": {"connection": "nc", "method": "talk", "target": " anna "}})
    assert r.status_code == 200 and r.json()["settings"]["target"] == "anna"


async def test_api_test_message(auth, session, smtp):
    assert (await auth.post("/notification-channels/email/test")).status_code == 409
    await _channel(session, "email", EMAIL, enabled=False, password="pw")
    r = await auth.post("/notification-channels/email/test")
    assert r.json() == {"ok": True, "error": None}
    assert ("starttls",) in smtp.log and ("login", "anna", "pw") in smtp.log
    smtp.fail = smtplib.SMTPAuthenticationError(535, b"bad")
    r = await auth.post("/notification-channels/email/test")
    assert r.json()["ok"] is False and "Anmeldung" in r.json()["error"] and "pw" not in r.json()["error"]


# --- Versand ---------------------------------------------------------------------------------------------------


async def test_deliver_email_with_approval_hint_and_level(session, smtp, monkeypatch):
    monkeypatch.setattr(settings, "web_url", "http://hermann.local:8080")
    await _channel(session, "email", {**EMAIL, "security": "ssl", "username": None}, min_level="warning")
    info = await _notification(session)
    warn = await _notification(session, level="warning", approval=True)
    assert await nc.deliver(session, [info.id, warn.id]) == {"sent": 1, "failed": 0}
    sends = [x for x in smtp.log if x[0] == "send"]
    assert len(sends) == 1
    _, subject, to, body = sends[0]
    assert subject == "Hermann ⚠ Neue Dokumente" and to == EMAIL["to_addr"]
    assert "Freigabe erforderlich" in body and "http://hermann.local:8080/" in body
    assert ("connect", "smtp.example.org", 587, True) in smtp.log  # SSL mit Kontext
    assert not any(x[0] in ("starttls", "login") for x in smtp.log)


async def test_deliver_failure_is_recorded_and_other_channel_still_sent(session, smtp, fake_nc):
    await _nc_connection(session)
    await _channel(session, "email", EMAIL, password="pw")
    await _channel(session, "nextcloud", {"connection": "nc", "method": "talk", "target": "anna"})
    smtp.fail = OSError("Connection refused")
    n = await _notification(session)
    assert await nc.deliver(session, [n.id]) == {"sent": 1, "failed": 1}
    await session.refresh(n)
    assert n.delivery_error.startswith("E-Mail: SMTP-Server smtp.example.org:587 nicht erreichbar")
    assert await session.get(Notification, n.id)  # In-App-Benachrichtigung bleibt
    (_, p1, b1), (_, p2, b2) = fake_nc["requests"]
    assert p1 == "/ocs/v2.php/apps/spreed/api/v4/room" and '"invite":"anna"' in b1.replace(" ", "")
    assert p2 == "/ocs/v2.php/apps/spreed/api/v1/chat/tok123" and "Neue Dokumente" in b2


async def test_nextcloud_admin_notification_and_errors(session, fake_nc):
    await _nc_connection(session)
    await _channel(session, "nextcloud", {"connection": "nc", "method": "notification"})
    n = await _notification(session)
    assert (await nc.deliver(session, [n.id]))["sent"] == 1
    _, path, body = fake_nc["requests"][0]
    assert path == "/ocs/v2.php/apps/notifications/api/v2/admin_notifications/hermann"  # leer = eigener Benutzer
    assert "shortMessage=Hermann" in body

    fake_nc["status"]["admin_notifications"] = 403
    await nc.deliver(session, [n.id])
    await session.refresh(n)
    assert "Administrator" in n.delivery_error

    ch = await session.get(NotificationChannel, "nextcloud")
    ch.settings = {"connection": "nc", "method": "talk", "target": "hermann"}
    fake_nc["status"]["/room"] = 403
    with pytest.raises(nc.DeliveryError, match="eigene Konto"):
        await nc.send(session, ch, "s", "t")
    fake_nc["status"]["/room"] = 404
    with pytest.raises(nc.DeliveryError, match="Talk ist nicht installiert"):
        await nc.send(session, ch, "s", "t")


async def test_no_channels_no_delivery(session):
    n = await _notification(session)
    assert await nc.deliver(session, [n.id]) == {"sent": 0, "failed": 0}


async def test_worker_enqueues_delivery(monkeypatch):
    ids = [str(uuid.uuid4())]

    async def execute_run(session, run_id):
        return {"status": "ok", "notification_ids": ids}

    class Redis:
        jobs: ClassVar[list] = []

        async def enqueue_job(self, *args, **kw):
            self.jobs.append(args)

    monkeypatch.setattr(automation, "execute_run", execute_run)
    redis = Redis()
    await worker.run_workflow({"redis": redis}, str(uuid.uuid4()), str(uuid.uuid4()))
    assert redis.jobs == [("deliver_notifications", ids)]
    assert worker.deliver_notifications in worker.WorkerSettings.functions


# --- Nextcloud-Testinstanz -------------------------------------------------------------------------------------

URL, USER, PASSWORD = (os.environ.get(f"HERMANN_TEST_NC_{k}") for k in ("URL", "USER", "PASSWORD"))


def _reachable() -> bool:
    if not (URL and USER and PASSWORD):
        return False
    try:
        return httpx.get(f"{URL}/status.php", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.mark.skipif(not _reachable(), reason="Nextcloud-Testinstanz (HERMANN_TEST_NC_*) nicht verfügbar")
async def test_nextcloud_instance_admin_notification(session):
    """Test-Benutzer ist Administrator → admin_notifications an sich selbst; danach wieder löschen."""
    session.add(Connection(type="nextcloud", name="nc", base_url=URL, username=USER,
                           secret_encrypted=crypto.encrypt(PASSWORD)))
    await _channel(session, "nextcloud", {"connection": "nc", "method": "notification"})
    marker = f"Hermann-Test {uuid.uuid4().hex[:8]}"
    n = Notification(title=marker, body="Integrationstest", level="info")
    session.add(n)
    await session.commit()
    assert await nc.deliver(session, [n.id]) == {"sent": 1, "failed": 0}
    async with httpx.AsyncClient(base_url=URL, auth=(USER, PASSWORD), headers=nc.OCS) as client:
        r = await client.get("/ocs/v2.php/apps/notifications/api/v2/notifications")
        found = [x for x in r.json()["ocs"]["data"] if marker in x["subject"]]
        assert found and found[0]["message"] == "Integrationstest"
        for x in found:
            await client.delete(f"/ocs/v2.php/apps/notifications/api/v2/notifications/{x['notification_id']}")
    assert (await session.scalar(select(Notification.delivery_error).where(Notification.id == n.id))) is None
