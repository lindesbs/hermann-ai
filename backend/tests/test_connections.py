"""Verbindungen über die API (connections-contract.md). Prüfung gegen nicht erreichbare Hosts bzw. gemockt."""
from sqlalchemy import select

from app.core import crypto
from app.models import Connection, Project
from app.services import connections

UNREACHABLE = "http://127.0.0.1:9"


async def test_lifecycle(auth, session):
    r = await auth.post("/connections", json={"type": "nextcloud", "name": "nc", "base_url": UNREACHABLE + "/",
                                              "username": "anna", "secret": "streng-geheim"})
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["base_url"] == UNREACHABLE and c["username"] == "anna"
    assert c["status"] == "error" and c["check_error"]  # gespeichert trotz fehlgeschlagener Prüfung
    assert "streng-geheim" not in r.text
    row = await session.scalar(select(Connection).where(Connection.name == "nc"))
    assert row.secret_encrypted != "streng-geheim" and crypto.decrypt(row.secret_encrypted) == "streng-geheim"

    r = await auth.get("/connections")
    assert [x["name"] for x in r.json()] == ["nc"] and "check_error" not in r.json()[0]
    assert "streng-geheim" not in r.text

    r = await auth.patch("/connections/nc", json={"username": "bert", "secret": "neu"})
    assert r.status_code == 200 and r.json()["username"] == "bert"
    session.expire_all()
    row = await session.scalar(select(Connection).where(Connection.name == "nc"))
    assert crypto.decrypt(row.secret_encrypted) == "neu"

    assert (await auth.post("/connections/nc/test")).json()["status"] == "error"
    assert (await auth.delete("/connections/nc")).status_code == 204
    assert (await auth.get("/connections")).json() == []


async def test_validation(auth):
    base = {"type": "nextcloud", "name": "x", "base_url": "https://cloud.example.org", "username": "u", "secret": "s"}
    for bad in ({"base_url": "ftp://x"}, {"username": ""}, {"secret": ""}, {"name": "a b"}, {"type": "dropbox"},
                {"base_url": None}):
        assert (await auth.post("/connections", json=base | bad)).status_code == 422, bad
    assert (await auth.patch("/connections/nix", json={})).status_code == 404
    assert (await auth.post("/connections/nix/test")).status_code == 404
    assert (await auth.delete("/connections/nix")).status_code == 404


async def test_github_default_url_and_duplicate(auth, monkeypatch):
    async def ok(conn):
        conn.status, conn.username = "ok", conn.username or "octo"

    monkeypatch.setattr(connections, "check", ok)
    r = await auth.post("/connections", json={"type": "github", "name": "gh", "secret": "t"})
    assert r.status_code == 201 and r.json()["base_url"] == "https://github.com"
    assert r.json()["username"] == "octo" and r.json()["check_error"] is None
    r = await auth.post("/connections", json={"type": "github", "name": "gh", "secret": "t"})
    assert r.status_code == 409


async def test_delete_in_use(auth, session):
    session.add(Connection(type="forgejo", name="fj", base_url=UNREACHABLE, secret_encrypted=crypto.encrypt("t")))
    session.add(Project(name="Shop", connection="fj", repo="acme/shop"))
    await session.commit()
    r = await auth.delete("/connections/fj")
    assert r.status_code == 409 and "Shop" in r.json()["detail"]


async def test_requires_token(client):
    assert (await client.get("/connections")).status_code == 401
    assert (await client.post("/connections", json={})).status_code == 401


async def test_nextcloud_browser_login(auth, session, monkeypatch):
    import httpx

    granted = False

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/index.php/login/v2":
            assert req.headers["user-agent"] == "Hermann"
            return httpx.Response(200, json={"poll": {"token": "tok", "endpoint": "https://nc.test/login/v2/poll"},
                                             "login": "https://nc.test/login/v2/flow/abc"})
        assert req.url.path == "/login/v2/poll" and b"token=tok" in req.content
        if not granted:
            return httpx.Response(404)
        return httpx.Response(200, json={"server": "https://nc.test", "loginName": "anna", "appPassword": "app-pw"})

    monkeypatch.setattr(connections, "_client", lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), headers={"User-Agent": "Hermann"}))
    r = await auth.post("/connections/nextcloud-login", json={"base_url": "https://nc.test/"})
    assert r.json() == {"login_url": "https://nc.test/login/v2/flow/abc", "token": "tok"}
    assert (await auth.post("/connections/nextcloud-login/poll", json={"token": "tok"})).json() == {"status": "pending"}
    granted = True
    r = await auth.post("/connections/nextcloud-login/poll", json={"token": "tok"})
    assert r.json() == {"status": "done", "username": "anna"} and "app-pw" not in r.text

    r = await auth.post("/connections", json={"type": "nextcloud", "name": "nc", "base_url": UNREACHABLE,
                                              "login_token": "tok"})
    assert r.status_code == 201 and r.json()["username"] == "anna"
    row = await session.scalar(select(Connection).where(Connection.name == "nc"))
    assert crypto.decrypt(row.secret_encrypted) == "app-pw"
    # verbraucht bzw. unbekannt
    r = await auth.post("/connections", json={"type": "nextcloud", "name": "nc2", "base_url": UNREACHABLE,
                                              "login_token": "tok"})
    assert r.status_code == 422
    assert (await auth.post("/connections/nextcloud-login/poll", json={"token": "tok"})).status_code == 410
    assert (await auth.post("/connections", json={"type": "nextcloud", "name": "nc3", "base_url": UNREACHABLE,
                                                   "username": "x"})).status_code == 422
