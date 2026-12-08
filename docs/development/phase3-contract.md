# Vertrag Phase 3 – Nextcloud

## Testinstanz
`podman compose -f infrastructure/compose.nextcloud-test.yaml up -d` → `http://127.0.0.1:8081`, Login `admin` / `hermann-test-admin`
(Apps calendar, contacts, tasks installiert). Integrationstests lesen `HERMANN_TEST_NC_URL`, `HERMANN_TEST_NC_USER`,
`HERMANN_TEST_NC_PASSWORD` (Defaults = Testinstanz) und werden übersprungen, wenn die Instanz nicht erreichbar ist.
Tests legen eigene Daten an (Präfix `hermann-test-`) und räumen auf. Kalender-Tests nutzen einen eigenen Kalender `hermann-test`.

## Module (`backend/app/integrations/nextcloud/`)
- `__init__.py`: `NextcloudAuth(base_url, username, password)` mit `dav_url(path)` – vorhanden.
- `caldav_client.py` (Kalender + VTODO) – Worker A.
- `carddav.py` (nur lesen) – Worker B:
  - `class Contact(BaseModel)`: `uid: str`, `full_name: str`, `emails: list[str]`, `phones: list[str]`, `organization: str | None`,
    `addresses: list[str]`, `birthday: date | None`, `note: str | None`, `addressbook: str`
  - `async def search_contacts(auth: NextcloudAuth, query: str, limit: int = 10) -> list[Contact]` – sucht in Name, E-Mail, Telefon, Organisation (case-insensitive), über alle Adressbücher außer system-/app-generierten.
  - `async def get_contact(auth: NextcloudAuth, uid: str) -> Contact | None`
- `webdav.py` (nur lesen, Basis für Phase 4) – Worker B:
  - `class FileEntry(BaseModel)`: `path: str` (relativ zum Benutzer-Root, beginnt mit `/`), `name`, `is_dir: bool`, `size: int | None`, `modified: datetime | None`, `content_type: str | None`, `etag: str | None`
  - `async def list_dir(auth, path: str = "/", depth: Literal[1, "infinity"] = 1) -> list[FileEntry]`
  - `async def download(auth, path: str, max_bytes: int = 50_000_000) -> bytes` – `ValueError` bei zu groß
  - Pfade werden normalisiert; `..` außerhalb des Roots → `ValueError`. URL-Encoding korrekt (Umlaute, Leerzeichen).
- Fehler: `NextcloudError(Exception)` in `__init__.py` ergänzt Worker A; Worker B definiert sie bis dahin lokal NICHT, sondern wirft `httpx.HTTPStatusError` weiter. (Worker A mappt in den Tools auf lesbare Meldungen.)

## Tools (Worker A, im Tool Gateway)
| Tool | Freigabe | Zweck |
|---|---|---|
| `get_calendar_events(start, end)` | nein | Termine (alle Kalender außer Geburtstage optional) |
| `create_calendar_event(title, start, end|duration_minutes, location?, description?, calendar?)` | **ja** | Termin anlegen |
| `list_tasks(status=open|completed|all, due_before?)` | nein | Aufgaben (VTODO) |
| `create_task(title, due?, description?, priority?)` | **ja** | Aufgabe anlegen |
| `update_task(uid, title?, due?, status?, …)` | **ja** | Aufgabe ändern/erledigen |
| `search_contacts(query)` | nein | Kontakte (ruft carddav.search_contacts) |
| `get_overview(period=day|week, date?)` | nein | Tages-/Wochenübersicht: Termine + fällige/überfällige Aufgaben |

Zeitzone: Europe/Berlin. Freigabe-Zusammenfassungen lesbar, z. B. „Termin „Zahnarzt“ am Freitag, 11.12.2026, 14:00–15:00 anlegen“.

## API (Worker A)
- `GET /tasks?status=open|completed|all` → `[{"uid", "title", "description", "due", "status": "open|completed", "priority", "completed_at", "calendar"}]`
- `POST /tasks` `{title, due?, description?, priority?}` → `201` Task. Vom Benutzer direkt ausgelöst → keine Freigabe, aber Audit.
- `PATCH /tasks/{uid}` `{title?, due?, description?, status?, priority?}` → Task
- Ohne konfigurierte Nextcloud-Verbindung → `409 {"detail": "Keine Nextcloud-Verbindung konfiguriert …"}`.

## Verbindungen (Worker A, ADR-0005)
Tabelle `Connection`, Fernet-Verschlüsselung (Schlüssel `settings.data_dir/secret.key`, 0600, automatisch erzeugt),
CLI `hermann connection add nextcloud --name … --url … --user …` (Passwort interaktiv/`--password-stdin`), `list`, `test <name>`, `remove <name>`.
`async def get_nextcloud_auth(session, name: str | None = None) -> NextcloudAuth` (erste Nextcloud-Verbindung, wenn kein Name).
