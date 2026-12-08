"""CardDAV (nur lesen): Kontakte aus allen Benutzer-Adressbüchern der Nextcloud.

Strategie: Adressbücher per PROPFIND finden, dann je Adressbuch alle vCards per REPORT `addressbook-query`
(ohne Filter) laden und lokal filtern. Serverseitiges `text-match` ist für Umlaute/Groß-Kleinschreibung je nach
Collation unzuverlässig und kann Telefonnummern nicht ziffernweise vergleichen; persönliche Adressbücher sind klein.
shortcut: kein Caching, jede Suche lädt alle vCards – bei Adressbüchern mit >10k Kontakten sync-token/ctag-Cache einbauen.
"""
import logging
import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import date
from urllib.parse import unquote, urljoin, urlparse

import httpx
import vobject
from pydantic import BaseModel

from . import NextcloudAuth

log = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(20.0, connect=5.0)
NS = {"d": "DAV:", "card": "urn:ietf:params:xml:ns:carddav"}
# Nextcloud-eigene Adressbücher (Systemadressbuch, „Kürzlich kontaktiert“) nicht durchsuchen.
SKIP_PREFIXES = ("z-server-generated--", "z-app-generated--")

PROPFIND_BOOKS = """<?xml version="1.0"?>
<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/><d:displayname/></d:prop></d:propfind>"""
REPORT_ALL = """<?xml version="1.0"?>
<card:addressbook-query xmlns:d="DAV:" xmlns:card="urn:ietf:params:xml:ns:carddav">
<d:prop><card:address-data/></d:prop></card:addressbook-query>"""


class Contact(BaseModel):
    uid: str
    full_name: str
    emails: list[str]
    phones: list[str]
    organization: str | None
    addresses: list[str]
    birthday: date | None
    note: str | None
    addressbook: str


def _client(auth: NextcloudAuth) -> httpx.AsyncClient:
    return httpx.AsyncClient(auth=(auth.username, auth.password), timeout=TIMEOUT)


def _norm(s: str) -> str:
    # NFKC: macOS/iOS liefern Umlaute teils zerlegt (NFD); casefold: „Straße“ == „STRASSE“.
    return unicodedata.normalize("NFKC", s).casefold()


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _text(value) -> str:
    if isinstance(value, list):
        return " ".join(str(v) for v in value if v).strip()
    return str(value or "").strip()


def _parse_bday(raw: str) -> date | None:
    raw = raw.strip()
    m = re.match(r"^(\d{4})-?(\d{2})-?(\d{2})", raw)  # 1985-03-15, 19850315, 1985-03-15T00:00:00Z
    if not m:
        return None  # ohne Jahr (--0315) oder Freitext → nicht als date darstellbar
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def _address(adr) -> str:
    v = adr.value
    if isinstance(v, vobject.vcard.Address):
        parts = [_text(v.box), _text(v.extended), _text(v.street), f"{_text(v.code)} {_text(v.city)}".strip(),
                 _text(v.region), _text(v.country)]
        return ", ".join(p for p in parts if p)
    return _text(v).replace(";", " ").strip()


def parse_vcard(data: str, addressbook: str) -> Contact | None:
    """vCard 3/4 → Contact; None bei unlesbarer vCard oder fehlender UID."""
    try:
        card = vobject.readOne(data)
    except Exception as e:  # noqa: BLE001 – vobject wirft je nach Defekt beliebige Exception-Typen
        log.warning("vCard nicht lesbar (%s): %s", addressbook, e)
        return None
    c = card.contents

    def values(key: str) -> list[str]:
        out = []
        for p in c.get(key, []):
            v = _text(p.value)
            v = re.sub(r"^(tel|mailto):", "", v, flags=re.IGNORECASE)  # vCard 4: VALUE=uri
            if v:
                out.append(v)
        return out

    uid = (values("uid") or [""])[0]
    if not uid:
        return None
    name = (values("fn") or [""])[0]
    if not name and "n" in c:
        n = c["n"][0].value
        name = " ".join(_text(x) for x in (n.prefix, n.given, n.additional, n.family, n.suffix) if _text(x))
    orgs = [_text(o.value) for o in c.get("org", []) if _text(o.value)]
    bday = values("bday")
    notes = values("note")
    return Contact(
        uid=uid,
        full_name=name or (values("email") or orgs or [uid])[0],
        emails=values("email"),
        phones=values("tel"),
        organization=orgs[0] if orgs else None,
        addresses=[a for a in (_address(x) for x in c.get("adr", [])) if a],
        birthday=_parse_bday(bday[0]) if bday else None,
        note="\n".join(notes) or None,
        addressbook=addressbook,
    )


def _ok_responses(xml: bytes):
    for resp in ET.fromstring(xml).findall("d:response", NS):
        for ps in resp.findall("d:propstat", NS):
            if " 200 " in (ps.findtext("d:status", "", NS) + " "):
                yield resp.findtext("d:href", "", NS), ps.find("d:prop", NS)


async def _addressbooks(client: httpx.AsyncClient, auth: NextcloudAuth) -> list[tuple[str, str]]:
    """[(url, name)] aller Adressbücher des Benutzers ohne System-/App-Adressbücher."""
    home = auth.dav_url(f"addressbooks/users/{auth.username}/")
    r = await client.request("PROPFIND", home, headers={"Depth": "1", "Content-Type": "application/xml"},
                             content=PROPFIND_BOOKS)
    r.raise_for_status()
    books = []
    for href, prop in _ok_responses(r.content):
        rt = prop.find("d:resourcetype", NS)
        if rt is None or rt.find("card:addressbook", NS) is None:
            continue
        slug = unquote(urlparse(href).path.rstrip("/").rsplit("/", 1)[-1])
        if slug.startswith(SKIP_PREFIXES):
            continue
        books.append((urljoin(home, href), (prop.findtext("d:displayname", "", NS) or slug).strip()))
    return books


async def _all_contacts(auth: NextcloudAuth) -> list[Contact]:
    contacts = []
    async with _client(auth) as client:
        for url, name in await _addressbooks(client, auth):
            r = await client.request("REPORT", url, headers={"Depth": "1", "Content-Type": "application/xml"},
                                     content=REPORT_ALL)
            r.raise_for_status()
            for _, prop in _ok_responses(r.content):
                data = prop.findtext("card:address-data", "", NS)
                if data.strip() and (contact := parse_vcard(data, name)):
                    contacts.append(contact)
    return contacts


def _matches(c: Contact, q: str, q_digits: str) -> bool:
    fields = [c.full_name, c.organization or "", *c.emails, *c.phones]
    if any(q in _norm(f) for f in fields):
        return True
    # Telefonnummern ziffernweise: „0171 1234“ findet „0171-1234“; nur bei Anfragen, die im Kern eine Nummer sind.
    if len(q_digits) >= 3 and re.fullmatch(r"[\d\s+()/.-]+", q):
        return any(q_digits in _digits(p) for p in c.phones)
    return False


async def search_contacts(auth: NextcloudAuth, query: str, limit: int = 10) -> list[Contact]:
    """Case-insensitive Teilstring-Suche in Name, E-Mail, Telefon, Organisation über alle Benutzer-Adressbücher."""
    q = _norm(query.strip())
    if not q:
        return []
    q_digits = _digits(q)
    hits = [c for c in await _all_contacts(auth) if _matches(c, q, q_digits)]
    # Namensanfang zuerst, dann alphabetisch.
    hits.sort(key=lambda c: (not _norm(c.full_name).startswith(q), _norm(c.full_name)))
    return hits[:limit]


async def get_contact(auth: NextcloudAuth, uid: str) -> Contact | None:
    return next((c for c in await _all_contacts(auth) if c.uid == uid), None)
