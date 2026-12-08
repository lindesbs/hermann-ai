"""CardDAV: Unit-Tests mit MockTransport + Integrationstests gegen die Nextcloud-Testinstanz."""
import os
import unicodedata
import uuid
from datetime import date

import httpx
import pytest

from app.integrations.nextcloud import NextcloudAuth, carddav

AUTH = NextcloudAuth("http://nc.test", "anna", "secret")
HOME = "/remote.php/dav/addressbooks/users/anna/"

BOOKS = f"""<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:" xmlns:card="urn:ietf:params:xml:ns:carddav">
<d:response><d:href>{HOME}</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop>
<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>
<d:response><d:href>{HOME}contacts/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/><card:addressbook/>
</d:resourcetype><d:displayname>Kontakte</d:displayname></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat>
</d:response>
<d:response><d:href>{HOME}familie/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/><card:addressbook/>
</d:resourcetype></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>
<d:response><d:href>{HOME}z-server-generated--system/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/>
<card:addressbook/></d:resourcetype></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>
<d:response><d:href>{HOME}z-app-generated--contactsinteraction--recent/</d:href><d:propstat><d:prop><d:resourcetype>
<d:collection/><card:addressbook/></d:resourcetype></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>
</d:multistatus>"""

V3 = """BEGIN:VCARD
VERSION:3.0
UID:u-mueller
FN:Jürgen Müller
N:Müller;Jürgen;;;
EMAIL;TYPE=WORK:j.mueller@beispiel.de
TEL;TYPE=CELL:+49 171 1234567
ORG:Bäckerei Groß;Verkauf
ADR;TYPE=HOME:;;Hauptstraße 5;München;Bayern;80331;Deutschland
BDAY:1985-03-15
NOTE:Mag Brezn\\, kein Kaffee
END:VCARD"""

V4 = """BEGIN:VCARD
VERSION:4.0
UID:urn:uuid:u-schulz
N:Schulz;Erika;;Dr.;
TEL;VALUE=uri;TYPE=work:tel:+49-30-555-0100
EMAIL:erika@schulz.example
BDAY:--0704
END:VCARD"""

# Name in NFD (zerlegte Umlaute, wie von macOS/iOS), keine UID → wird ignoriert bzw. eigene Karte mit UID
V_NFD = unicodedata.normalize("NFD", "BEGIN:VCARD\nVERSION:3.0\nUID:u-oe\nFN:Ömer Özdemir\nEND:VCARD")
V_NO_UID = "BEGIN:VCARD\nVERSION:3.0\nFN:Ohne UID\nEND:VCARD"
V_BROKEN = "BEGIN:VCARD\nthis is not a vcard"


def _report(*cards: str) -> str:
    body = "".join(
        f"<d:response><d:href>{HOME}x/{i}.vcf</d:href><d:propstat><d:prop><card:address-data>"
        f"{c.replace('&', '&amp;').replace('<', '&lt;')}</card:address-data></d:prop>"
        "<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
        for i, c in enumerate(cards)
    )
    return f'<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:card="urn:ietf:params:xml:ns:carddav">{body}</d:multistatus>'


@pytest.fixture
def requests(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if request.method == "PROPFIND" and path == HOME:
            return httpx.Response(207, text=BOOKS)
        if request.method == "REPORT" and path == HOME + "contacts/":
            return httpx.Response(207, text=_report(V3, V4, V_NO_UID, V_BROKEN))
        if request.method == "REPORT" and path == HOME + "familie/":
            return httpx.Response(207, text=_report(V_NFD))
        if "generated" in path:
            raise AssertionError(f"System-Adressbuch abgefragt: {path}")
        return httpx.Response(404)

    monkeypatch.setattr(carddav, "_client", lambda auth: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return seen


def test_parse_vcard3():
    c = carddav.parse_vcard(V3, "Kontakte")
    assert c.uid == "u-mueller"
    assert c.full_name == "Jürgen Müller"
    assert c.emails == ["j.mueller@beispiel.de"]
    assert c.phones == ["+49 171 1234567"]
    assert c.organization == "Bäckerei Groß Verkauf"
    assert c.addresses == ["Hauptstraße 5, 80331 München, Bayern, Deutschland"]
    assert c.birthday == date(1985, 3, 15)
    assert c.note == "Mag Brezn, kein Kaffee"
    assert c.addressbook == "Kontakte"


def test_parse_vcard4_without_fn():
    c = carddav.parse_vcard(V4, "Kontakte")
    assert c.full_name == "Dr. Erika Schulz"
    assert c.phones == ["+49-30-555-0100"]
    assert c.birthday is None  # ohne Jahr
    assert c.organization is None and c.note is None


@pytest.mark.parametrize("raw,expected", [
    ("19850315", date(1985, 3, 15)), ("1985-03-15T00:00:00Z", date(1985, 3, 15)),
    ("--0315", None), ("1985-02-30", None), ("irgendwann", None),
])
def test_parse_bday(raw, expected):
    assert carddav._parse_bday(raw) == expected


def test_parse_invalid():
    assert carddav.parse_vcard(V_NO_UID, "x") is None
    assert carddav.parse_vcard(V_BROKEN, "x") is None


@pytest.mark.parametrize("query,uids", [
    ("müller", ["u-mueller"]),
    ("MÜLLER", ["u-mueller"]),
    ("bäckerei groß", ["u-mueller"]),
    ("BÄCKEREI GROSS", ["u-mueller"]),  # casefold: ß == ss
    ("beispiel.de", ["u-mueller"]),
    ("171 1234567", ["u-mueller"]),
    ("1711234567", ["u-mueller"]),  # ziffernweise
    ("030 555", []),  # führende 0 vs +49-30: bewusst kein Rufnummern-Mapping
    ("30-555-0100", ["urn:uuid:u-schulz"]),
    ("erika", ["urn:uuid:u-schulz"]),
    ("özdemir", ["u-oe"]),  # NFD im vCard, NFC in der Anfrage
    ("ohne uid", []),
    ("", []),
    ("   ", []),
])
async def test_search(requests, query, uids):
    assert [c.uid for c in await carddav.search_contacts(AUTH, query)] == uids


async def test_search_multiple_books(requests):
    hits = await carddav.search_contacts(AUTH, "er")
    assert [c.full_name for c in hits] == ["Dr. Erika Schulz", "Jürgen Müller", unicodedata.normalize("NFD", "Ömer Özdemir")]
    assert [c.addressbook for c in hits] == ["Kontakte", "Kontakte", "familie"]  # displayname, sonst Slug
    assert len(await carddav.search_contacts(AUTH, "er", limit=1)) == 1
    assert requests[0].headers["Depth"] == "1"


async def test_search_ranks_name_prefix_first(monkeypatch):
    def mk(name):
        return carddav.Contact(uid=name, full_name=name, emails=[], phones=[], organization=None, addresses=[],
                               birthday=None, note=None, addressbook="x")

    async def fake(auth):
        return [mk("Anna Bauer"), mk("Bauer Zoe"), mk("Abel Bauermann")]

    monkeypatch.setattr(carddav, "_all_contacts", fake)
    assert [c.uid for c in await carddav.search_contacts(AUTH, "bauer")] == ["Bauer Zoe", "Abel Bauermann", "Anna Bauer"]


async def test_get_contact(requests):
    c = await carddav.get_contact(AUTH, "u-oe")
    assert c and c.full_name == unicodedata.normalize("NFD", "Ömer Özdemir") and c.addressbook == "familie"
    assert await carddav.get_contact(AUTH, "gibt-es-nicht") is None


async def test_http_error_propagates(monkeypatch):
    monkeypatch.setattr(carddav, "_client", lambda auth: httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(401))))
    with pytest.raises(httpx.HTTPStatusError):
        await carddav.search_contacts(AUTH, "x")


# --- Integration gegen die Testinstanz -------------------------------------------------------------------------

NC_ENV = ("HERMANN_TEST_NC_URL", "HERMANN_TEST_NC_USER", "HERMANN_TEST_NC_PASSWORD")
nc = pytest.mark.skipif(not all(os.environ.get(k) for k in NC_ENV), reason="Nextcloud-Testinstanz nicht konfiguriert")


@pytest.fixture
async def nc_contacts():
    auth = NextcloudAuth(*(os.environ[k] for k in NC_ENV))
    tag = uuid.uuid4().hex[:8]
    cards = {
        f"hermann-test-{tag}-1": f"BEGIN:VCARD\nVERSION:3.0\nUID:hermann-test-{tag}-1\nFN:Hermann-Test Jürgen Weiß{tag}\n"
                                 f"N:Weiß{tag};Jürgen;;;\nEMAIL:juergen.{tag}@hermann-test.example\n"
                                 f"TEL;TYPE=CELL:+49 171 {tag[:4]}\nORG:Hermann-Test Größe GmbH\nBDAY:1970-01-02\n"
                                 "END:VCARD\n",
        f"hermann-test-{tag}-2": f"BEGIN:VCARD\nVERSION:4.0\nUID:hermann-test-{tag}-2\nFN:Hermann-Test Ärger {tag}\n"
                                 f"EMAIL:aerger.{tag}@hermann-test.example\nEND:VCARD\n",
    }
    book = auth.dav_url(f"addressbooks/users/{auth.username}/contacts/")
    async with httpx.AsyncClient(auth=(auth.username, auth.password), timeout=20) as client:
        for uid, data in cards.items():
            r = await client.put(f"{book}{uid}.vcf", content=data.replace("\n", "\r\n").encode(),
                                 headers={"Content-Type": "text/vcard; charset=utf-8"})
            r.raise_for_status()
        try:
            yield auth, tag
        finally:
            for uid in cards:
                await client.delete(f"{book}{uid}.vcf")


@nc
async def test_integration_search(nc_contacts):
    auth, tag = nc_contacts
    hits = await carddav.search_contacts(auth, f"WEISS{tag}")
    assert [c.uid for c in hits] == [f"hermann-test-{tag}-1"]
    c = hits[0]
    assert c.emails == [f"juergen.{tag}@hermann-test.example"]
    assert c.organization == "Hermann-Test Größe GmbH"
    assert c.birthday == date(1970, 1, 2)
    assert c.addressbook  # Anzeigename des Adressbuchs
    assert {c.uid for c in await carddav.search_contacts(auth, tag)} == {
        f"hermann-test-{tag}-1", f"hermann-test-{tag}-2"}
    assert [c.uid for c in await carddav.search_contacts(auth, f"ärger {tag}")] == [f"hermann-test-{tag}-2"]


@nc
async def test_integration_get_contact(nc_contacts):
    auth, tag = nc_contacts
    c = await carddav.get_contact(auth, f"hermann-test-{tag}-2")
    assert c and c.full_name == f"Hermann-Test Ärger {tag}"
    assert await carddav.get_contact(auth, f"hermann-test-{tag}-nope") is None
