"""WebDAV: Pfadnormalisierung, Unit-Tests mit MockTransport, Integrationstests gegen die Testinstanz."""
import os
import uuid
from datetime import UTC, datetime

import httpx
import pytest

from app.integrations.nextcloud import NextcloudAuth, webdav

AUTH = NextcloudAuth("http://nc.test/", "anna", "secret")
ROOT = "http://nc.test/remote.php/dav/files/anna/"


@pytest.mark.parametrize("raw,expected", [
    ("", "/"), ("/", "/"), (".", "/"), ("//", "/"),
    ("Dokumente", "/Dokumente"), ("/Dokumente/", "/Dokumente"), ("a//b/./c", "/a/b/c"),
    ("a/b/../c", "/a/c"), ("a/..", "/"), ("/a/b/../../", "/"),
    ("a\\b", "/a/b"), ("...", "/..."), ("..a/b..", "/..a/b.."),
    ("%2e%2e", "/%2e%2e"), ("%2e%2e/%2f", "/%2e%2e/%2f"),  # Klartext, wird später als %25… kodiert
    ("/etc/passwd", "/etc/passwd"),  # „absolut“ heißt: relativ zum Benutzer-Root
    ("Über uns/Größe 1.txt", "/Über uns/Größe 1.txt"),
])
def test_normalize(raw, expected):
    assert webdav.normalize_path(raw) == expected


@pytest.mark.parametrize("raw", [
    "..", "/..", "../", "../x", "/../anna2", "a/../..", "a/../../b", "./../", "..\\x", "a\\..\\..",
    "/a/b/../../../etc/passwd", "x\x00", "a\nb", "a\rb",
])
def test_normalize_rejects_escape(raw):
    with pytest.raises(ValueError):
        webdav.normalize_path(raw)


@pytest.mark.parametrize("raw,url", [
    ("/", ROOT),
    ("Über uns/Größe 1.txt", ROOT + "%C3%9Cber%20uns/Gr%C3%B6%C3%9Fe%201.txt"),
    ("%2e%2e/x", ROOT + "%252e%252e/x"),
    ("a?b#c;d", ROOT + "a%3Fb%23c%3Bd"),
    ("http://evil/x", ROOT + "http%3A/evil/x"),
])
def test_file_url(raw, url):
    assert webdav.file_url(AUTH, raw) == url


def test_file_url_encodes_username():
    assert webdav.file_url(NextcloudAuth("http://nc.test", "max muster/x", "p"), "a") == \
        "http://nc.test/remote.php/dav/files/max%20muster%2Fx/a"


def _resp(href, *, dir=False, size=None, ctype=None, status="HTTP/1.1 200 OK"):
    props = "<d:resourcetype><d:collection/></d:resourcetype>" if dir else "<d:resourcetype/>"
    if size is not None:
        props += f"<oc:size>{size}</oc:size>" if dir else f"<d:getcontentlength>{size}</d:getcontentlength>"
    if ctype:
        props += f"<d:getcontenttype>{ctype}</d:getcontenttype>"
    props += '<d:getlastmodified>Tue, 08 Dec 2026 17:22:06 GMT</d:getlastmodified><d:getetag>"abc"</d:getetag>'
    return f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>{props}</d:prop><d:status>{status}</d:status>" \
           "</d:propstat></d:response>"


def _ms(*responses):
    return f'<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns">' \
           f'{"".join(responses)}</d:multistatus>'


P = "/remote.php/dav/files/anna/"
LISTING = _ms(
    _resp(P + "Dokumente/", dir=True, size=300),
    _resp(P + "Dokumente/Zeugnis%20%C3%9Cbersicht.pdf", size=200, ctype="application/pdf"),
    _resp(P + "Dokumente/alt/", dir=True, size=100),
    _resp(P + "Dokumente/b.txt", size=5, ctype="text/plain"),
    _resp("/remote.php/dav/files/bob/fremd.txt", size=1),  # darf nie durchrutschen
    _resp(P + "Dokumente/weg.txt", status="HTTP/1.1 404 Not Found"),
)


@pytest.fixture
def mock(monkeypatch):
    state = {"requests": [], "routes": {}}

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        return state["routes"].get((request.method, request.url.raw_path.decode()), httpx.Response(404))

    monkeypatch.setattr(webdav, "_client", lambda auth: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return state


async def test_list_dir(mock):
    mock["routes"][("PROPFIND", P + "Dokumente")] = httpx.Response(207, text=LISTING)
    entries = await webdav.list_dir(AUTH, "Dokumente/")
    assert [e.path for e in entries] == ["/Dokumente/alt", "/Dokumente/b.txt", "/Dokumente/Zeugnis Übersicht.pdf"]
    alt, _, pdf = entries
    assert alt.is_dir and alt.size == 100 and alt.content_type is None and alt.name == "alt"
    assert pdf.name == "Zeugnis Übersicht.pdf" and pdf.size == 200 and pdf.content_type == "application/pdf"
    assert pdf.modified == datetime(2026, 12, 8, 17, 22, 6, tzinfo=UTC) and pdf.etag == "abc"
    req = mock["requests"][0]
    assert req.headers["Depth"] == "1"


async def test_list_dir_infinity_and_file(mock):
    mock["routes"][("PROPFIND", P + "Dokumente/b.txt")] = httpx.Response(207, text=LISTING)
    entries = await webdav.list_dir(AUTH, "/Dokumente/b.txt", depth="infinity")
    assert [e.path for e in entries] == ["/Dokumente/b.txt"]
    assert mock["requests"][0].headers["Depth"] == "infinity"


async def test_list_dir_rejects_escape_without_request(mock):
    with pytest.raises(ValueError):
        await webdav.list_dir(AUTH, "../bob")
    assert mock["requests"] == []


async def test_list_dir_http_error(mock):
    with pytest.raises(httpx.HTTPStatusError):
        await webdav.list_dir(AUTH, "/fehlt")


async def test_download(mock):
    mock["routes"][("GET", P + "Gr%C3%B6%C3%9Fe.txt")] = httpx.Response(200, content=b"x" * 10)
    assert await webdav.download(AUTH, "Größe.txt") == b"x" * 10
    with pytest.raises(ValueError, match="zu groß"):
        await webdav.download(AUTH, "Größe.txt", max_bytes=9)
    assert await webdav.download(AUTH, "Größe.txt", max_bytes=10) == b"x" * 10


async def test_download_limit_without_content_length(mock):
    async def body():
        for _ in range(10):
            yield b"y" * 100

    mock["routes"][("GET", P + "stream")] = httpx.Response(200, content=body())
    with pytest.raises(ValueError, match="zu groß"):
        await webdav.download(AUTH, "stream", max_bytes=250)


async def test_download_rejects_escape(mock):
    with pytest.raises(ValueError):
        await webdav.download(AUTH, "a/../../bob/geheim.txt")
    assert mock["requests"] == []


# --- Integration gegen die Testinstanz -------------------------------------------------------------------------

NC_ENV = ("HERMANN_TEST_NC_URL", "HERMANN_TEST_NC_USER", "HERMANN_TEST_NC_PASSWORD")
nc = pytest.mark.skipif(not all(os.environ.get(k) for k in NC_ENV), reason="Nextcloud-Testinstanz nicht konfiguriert")


@pytest.fixture
async def nc_tree():
    auth = NextcloudAuth(*(os.environ[k] for k in NC_ENV))
    base = f"/hermann-test-{uuid.uuid4().hex[:8]}"
    async with httpx.AsyncClient(auth=(auth.username, auth.password), timeout=20) as client:
        for d in (base, f"{base}/Ärger Ordner"):
            (await client.request("MKCOL", webdav.file_url(auth, d))).raise_for_status()
        for f, data in ((f"{base}/Über mich.txt", "Grüße aus Köln".encode()),
                        (f"{base}/Ärger Ordner/50%.txt", b"0123456789")):
            (await client.put(webdav.file_url(auth, f), content=data)).raise_for_status()
        try:
            yield auth, base
        finally:
            await client.delete(webdav.file_url(auth, base))


@nc
async def test_integration_list_and_download(nc_tree):
    auth, base = nc_tree
    entries = await webdav.list_dir(auth, base + "/")
    assert [(e.name, e.is_dir) for e in entries] == [("Ärger Ordner", True), ("Über mich.txt", False)]
    f = entries[1]
    assert f.path == f"{base}/Über mich.txt" and f.size == len("Grüße aus Köln".encode())
    assert f.content_type.startswith("text/plain") and f.modified and f.etag

    deep = await webdav.list_dir(auth, base, depth="infinity")
    assert f"{base}/Ärger Ordner/50%.txt" in [e.path for e in deep]

    assert await webdav.download(auth, f.path) == "Grüße aus Köln".encode()
    assert await webdav.download(auth, f"{base}/Ärger Ordner/../Ärger Ordner/50%.txt") == b"0123456789"
    with pytest.raises(ValueError):
        await webdav.download(auth, f"{base}/Ärger Ordner/50%.txt", max_bytes=5)
    root = await webdav.list_dir(auth, "/")
    assert base in [e.path for e in root]
