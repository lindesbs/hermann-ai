"""WebDAV (nur lesen): Dateien unterhalb von /remote.php/dav/files/<user>/.

Pfade sind immer relativ zum Datei-Root des Benutzers (beginnen mit `/`). Eingaben sind Klartextpfade (nicht
URL-kodiert); sie werden normalisiert und erst danach segmentweise kodiert – `%2e%2e` ist damit ein harmloser
Dateiname und kein `..`.
"""
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Literal
from urllib.parse import quote, unquote, urlparse

import httpx
from pydantic import BaseModel

from . import NextcloudAuth

TIMEOUT = httpx.Timeout(30.0, connect=5.0)
NS = {"d": "DAV:", "oc": "http://owncloud.org/ns"}
PROPFIND = """<?xml version="1.0"?>
<d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:prop>
<d:resourcetype/><d:getcontentlength/><d:getlastmodified/><d:getcontenttype/><d:getetag/><oc:size/>
</d:prop></d:propfind>"""


class FileEntry(BaseModel):
    path: str
    name: str
    is_dir: bool
    size: int | None
    modified: datetime | None
    content_type: str | None
    etag: str | None


def _client(auth: NextcloudAuth) -> httpx.AsyncClient:
    return httpx.AsyncClient(auth=(auth.username, auth.password), timeout=TIMEOUT)


def normalize_path(path: str) -> str:
    """Klartextpfad → kanonischer Pfad relativ zum Benutzer-Root ("/", "/a/b"). `..` über den Root → ValueError."""
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
        raise ValueError("Ungültiger Pfad: Steuerzeichen")
    parts: list[str] = []
    for seg in path.replace("\\", "/").split("/"):  # Backslash als Trenner, damit „..\\“ nicht durchrutscht
        if seg in ("", "."):
            continue
        if seg == "..":
            if not parts:
                raise ValueError(f"Pfad verlässt das Benutzerverzeichnis: {path!r}")
            parts.pop()
        else:
            parts.append(seg)
    return "/" + "/".join(parts)


def _root_url(auth: NextcloudAuth) -> str:
    return auth.dav_url(f"files/{quote(auth.username, safe='')}/")


def file_url(auth: NextcloudAuth, path: str) -> str:
    rel = normalize_path(path).lstrip("/")
    return _root_url(auth) + "/".join(quote(seg, safe="") for seg in rel.split("/") if seg)


def _parse_int(s: str | None) -> int | None:
    try:
        return int(s) if s else None
    except ValueError:
        return None


def _parse_date(s: str | None) -> datetime | None:
    try:
        return parsedate_to_datetime(s) if s else None
    except (TypeError, ValueError):
        return None


def _entries(xml: bytes, auth: NextcloudAuth) -> list[FileEntry]:
    root_path = unquote(urlparse(_root_url(auth)).path)
    out = []
    for resp in ET.fromstring(xml).findall("d:response", NS):
        href = unquote(urlparse(resp.findtext("d:href", "", NS)).path)
        if not href.startswith(root_path):
            continue  # defensiv: nichts außerhalb des Benutzer-Roots zurückgeben
        prop = next((ps.find("d:prop", NS) for ps in resp.findall("d:propstat", NS)
                     if " 200 " in ps.findtext("d:status", "", NS) + " "), None)
        if prop is None:
            continue
        rt = prop.find("d:resourcetype", NS)
        is_dir = rt is not None and rt.find("d:collection", NS) is not None
        path = "/" + href[len(root_path):].strip("/")
        size = prop.findtext("oc:size", None, NS) if is_dir else prop.findtext("d:getcontentlength", None, NS)
        out.append(FileEntry(
            path=path,
            name=path.rsplit("/", 1)[-1],
            is_dir=is_dir,
            size=_parse_int(size),
            modified=_parse_date(prop.findtext("d:getlastmodified", None, NS)),
            content_type=None if is_dir else (prop.findtext("d:getcontenttype", None, NS) or None),
            etag=(prop.findtext("d:getetag", "", NS) or "").strip('"') or None,
        ))
    return out


async def list_dir(auth: NextcloudAuth, path: str = "/", depth: Literal[1, "infinity"] = 1) -> list[FileEntry]:
    """Inhalt eines Ordners (ohne den Ordner selbst). Ist `path` eine Datei, kommt genau diese zurück."""
    target = normalize_path(path)
    async with _client(auth) as client:
        r = await client.request("PROPFIND", file_url(auth, target),
                                 headers={"Depth": str(depth), "Content-Type": "application/xml"}, content=PROPFIND)
        r.raise_for_status()
    entries = _entries(r.content, auth)
    if any(e.path == target and not e.is_dir for e in entries):
        return [e for e in entries if e.path == target]
    return sorted((e for e in entries if e.path != target), key=lambda e: (not e.is_dir, e.path.casefold()))


async def download(auth: NextcloudAuth, path: str, max_bytes: int = 50_000_000) -> bytes:
    """Dateiinhalt; ValueError, wenn größer als max_bytes (geprüft per Content-Length und beim Streamen)."""
    async with _client(auth) as client, client.stream("GET", file_url(auth, path)) as r:
        r.raise_for_status()
        if (_parse_int(r.headers.get("content-length")) or 0) > max_bytes:
            raise ValueError(f"Datei zu groß (> {max_bytes} Bytes): {normalize_path(path)}")
        buf = bytearray()
        async for chunk in r.aiter_bytes():
            buf += chunk
            if len(buf) > max_bytes:
                raise ValueError(f"Datei zu groß (> {max_bytes} Bytes): {normalize_path(path)}")
        return bytes(buf)

