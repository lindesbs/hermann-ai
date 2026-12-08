# Nextcloud-Anbindung (Phase 3)

Hermann liest und schreibt Kalender (CalDAV, VEVENT), Aufgaben (CalDAV, VTODO) und liest Kontakte (CardDAV)
sowie Dateien (WebDAV, Basis für Phase 4). Vertrag: [phase3-contract.md](phase3-contract.md), Zugänge: ADR-0005.

## Einrichtung

1. In Nextcloud ein **App-Passwort** anlegen (nicht das Hauptpasswort):
   *Persönliche Einstellungen → Sicherheit → Geräte & Sitzungen → „Neues App-Passwort erstellen“*, Name z. B. `hermann`.
2. Verbindung lokal per CLI anlegen (aus `backend/`):
   ```bash
   uv run hermann connection add nextcloud --name nextcloud --url https://cloud.example.org --user stefan
   # App-Passwort: (verdeckte Eingabe)
   ```
   Das Passwort wird nie als Argument übergeben (Shell-History). Für Skripte: `--password-stdin`.
   Beim Anlegen wird die Verbindung sofort getestet; ein fehlgeschlagener Test wird gemeldet, die Verbindung
   bleibt gespeichert.
3. Weitere Befehle:
   ```bash
   uv run hermann connection list            # ohne Secrets, mit Status ok|error|unknown und letzter Prüfung
   uv run hermann connection test nextcloud  # Anmeldung + Kalenderzugriff
   uv run hermann connection remove nextcloud
   ```

Typen: `nextcloud`, `github`, `forgejo` (Test bisher nur für `nextcloud`). Ohne `--name` beim Zugriff nutzt Hermann
die zuerst angelegte Nextcloud-Verbindung (`get_nextcloud_auth(session, name=None)`).

### Verschlüsselung
Secrets liegen Fernet-verschlüsselt in `connections.secret_encrypted`. Der Schlüssel liegt in
`$HERMANN_DATA_DIR/secret.key` (Standard `~/.local/share/hermann/secret.key`), wird beim ersten Gebrauch mit
Rechten `0600` erzeugt und nie überschrieben. **Schlüsseldatei ins Backup** – ohne sie müssen alle Verbindungen
neu angelegt werden.

### Kalender
- Termine werden aus allen Kalendern gelesen, die VEVENT unterstützen (Geburtstagskalender optional).
- Neue Termine landen im ersten Kalender mit VEVENT (außer Geburtstage) oder im per Name/URL-Teil angegebenen.
- Aufgaben: alle Kalender mit VTODO; neue Aufgaben in der ersten Aufgabenliste. Gibt es keine, meldet Hermann
  „In Nextcloud gibt es keinen Kalender für Aufgaben.“ → in der Tasks-App eine Liste anlegen.
- Zeitzone Europe/Berlin. Zeiten ohne Zone gelten als Ortszeit. Ganztägige Termine: nur Datum, Ende inklusiv
  (intern DTEND exklusiv). Serientermine werden beim Lesen expandiert.

## Tools (Tool Gateway)

| Tool | Freigabe | Hinweise |
|---|---|---|
| `get_calendar_events(start, end, include_birthdays=true)` | nein | `end` als reines Datum zählt einschließlich, max. 1 Jahr |
| `create_calendar_event(title, start, end?, duration_minutes?, location?, description?, calendar?)` | **ja** | nur Datum = ganztägig; ohne Ende 60 min |
| `list_tasks(status=open\|completed\|all, due_before?)` | nein | Ausgabe enthält die UID in `[…]` |
| `create_task(title, due?, description?, priority?, calendar?)` | **ja** | Priorität 1 (hoch) … 9 (niedrig) |
| `update_task(uid, title?, due?, description?, status?, priority?)` | **ja** | `status=completed` = erledigt |
| `search_contacts(query)` | nein | ruft `carddav.search_contacts` |
| `get_overview(period=day\|week, date?)` | nein | Termine + fällige/überfällige offene Aufgaben; `week` = 7 Tage ab `date` |

Datumsangaben: `YYYY-MM-DD` (Datum) oder `YYYY-MM-DDTHH:MM` (Ortszeit). Relative Angaben („morgen“) rechnet das
Modell anhand des Datums in den Instruktionen bzw. `get_current_datetime` um (`NEXTCLOUD_RULES` in
`app/agents/orchestrator.py`).

Freigabetexte, z. B. „Termin „Zahnarzt“ am Mittwoch, 09.12.2026, 15:00–16:00 anlegen.“ und
„Aufgabe „Steuererklärung abgeben“: als erledigt markieren.“ (der Titel wird dafür in Nextcloud nachgeschlagen).
Die Argumente werden vor der Freigabe normalisiert (Ende berechnet, Zeitzone gesetzt) – ausgeführt wird genau das,
was in der Freigabe steht.

### Fehler
`NextcloudError` (`app/integrations/nextcloud/__init__.py`) mit deutschen Meldungen: keine Verbindung (409),
Anmeldung fehlgeschlagen, keine Berechtigung, nicht erreichbar (502), nicht gefunden (404). Tools geben die Meldung
als „Fehler: …“ an das Modell zurück – der Chat bricht nicht ab. Die API bildet sie auf `{"detail": …}` ab.

## API
- `GET /tasks?status=open|completed|all` → Liste von `{"uid", "title", "description", "due", "status", "priority", "completed_at", "calendar"}`
- `POST /tasks` `{title, due?, description?, priority?, calendar?}` → `201` Task (Audit `task.create`, keine Freigabe)
- `PATCH /tasks/{uid}` `{title?, due?, description?, status?, priority?}` → Task (`due: null` entfernt die Fälligkeit; Audit `task.update`)
- Ohne Verbindung `409 {"detail": "Keine Nextcloud-Verbindung konfiguriert …"}`, Nextcloud nicht erreichbar `502`.

## Tests
- Ohne Nextcloud: `tests/test_nextcloud_unit.py` (Verschlüsselung, CLI, Argumentprüfung, fehlende/unerreichbare
  Verbindung, Chat übersteht ausgefallene Nextcloud).
- Gegen die Testinstanz: `tests/test_nextcloud_integration.py`, übersprungen ohne `HERMANN_TEST_NC_URL/USER/PASSWORD`
  oder wenn die Instanz nicht erreichbar ist:
  ```bash
  podman compose -f infrastructure/compose.nextcloud-test.yaml up -d
  cd backend && set -a && . ./.env.nctest && set +a && uv run pytest -q
  ```
  `backend/.env.nctest` (nicht im Git) enthält die drei Variablen. Die Tests arbeiten im eigenen Kalender
  `hermann-test` (VEVENT+VTODO, Objekte mit Präfix `hermann-test-`) und löschen ihn am Ende endgültig
  (`X-NC-CalDAV-No-Trashbin: 1`, sonst blockiert der Papierkorb den Namen).
