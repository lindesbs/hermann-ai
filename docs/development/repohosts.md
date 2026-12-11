# Repo-Hosts (GitHub, Forgejo) – Phase 5

Adapter hinter dem Interface `app.integrations.repohost.RepoHost` (ADR-0005, ADR-0007): lesend, dazu Issues
anlegen und kommentieren – nur über freigabepflichtige Tools (ADR-0011).

## Verwendung
```python
from app.integrations.repohost import RepoHostError, get_repo_host

host = await get_repo_host(session, "github")      # RepoHostError 409: fehlt / falscher Typ / nicht entschlüsselbar
repos = await host.list_repos()                     # list[RepoInfo]
items = await host.list_issues("owner/repo")        # Issues UND PRs, kind="issue"|"pr", draft nur bei PRs
rel = await host.latest_release("owner/repo")       # None, wenn kein Release
ci = await host.ci_status("owner/repo", "main")     # state success|failure|pending|none
issue = await host.create_issue("owner/repo", "Titel", "Text", ["bug"])  # → Issue (number, url)
url = await host.comment("owner/repo", 12, "Text")  # Issue ODER PR; → URL des Kommentars
```
Alle Fehler sind `RepoHostError` mit deutscher `message` und `status_code`:
401/403 → 502 „Zugang abgelehnt – Token prüfen“, 404 → 404, nicht erreichbar/Timeout → 502, Rate-Limit → 503.
Das Token erscheint nie in Meldungen, Logs, URLs oder `repr()`.

`host_from_connection(conn)` liefert die Implementierung zu einer bereits geladenen `Connection` (genutzt vom CLI).

## Schreiben (ADR-0011)
- Nur über die Chat-Tools `create_repo_issue` / `comment_repo_issue` (`app/tools/projects.py`, Freigabe nötig;
  Ziel per `project` oder `connection` + `repo`). Freigabetext z. B. „Issue „Login kaputt“ in o/r (github) anlegen –
  Labels: bug; Text: „…““.
- Gemeinsam in `HttpRepoHost` (gleiche Endpunkte auf beiden Hosts); Forgejo übersetzt Label-Namen in IDs
  (`GET /labels`, nur Repo-Labels; unbekannte Labels → 409 mit den vorhandenen).
- Fehler: 403 → 409 „Keine Schreibberechtigung für „o/r“ – dem Token fehlt das Recht …“ (mit nötigem Scope),
  404 → 404 (Repo bzw. „Issue/PR #n“), 410 (GitHub, Issues deaktiviert) → 409, Rate-Limit → 503.
  Keine Wiederholung, kein ETag-Cache.
- **Token-Rechte:** Lesen reicht wie bisher. Zum Schreiben zusätzlich GitHub fine-grained „Issues: Read and
  write“ (klassisches Token: `repo` bzw. `public_repo`; für Kommentare an PRs ggf. zusätzlich „Pull requests:
  Read and write“ – nicht verifiziert), Forgejo `write:issue` statt `read:issue`.

## Rate-Limit (GitHub)
- `host.rate_remaining` / `host.rate_reset` (UTC) aus `X-RateLimit-*` der letzten Antwort; Forgejo: `None`.
- Sinkt der Rest unter 50, wirft **die nächste** Anfrage `RepoHostError(…, 503)` („GitHub-Rate-Limit erreicht …“),
  bis `rate_reset` vorbei ist. 403/429 mit `X-RateLimit-Remaining: 0` bzw. `Retry-After` → ebenfalls 503.
  Sync: `status_code == 503` → Projektstatus `rate_limited`.
- Zustand (Rest, ETag-Cache mit 256 Einträgen) wird pro API-URL+Token im Prozess geteilt, auch über neue
  Host-Objekte hinweg; 304-Antworten zählen bei GitHub nicht gegen das Limit.

## Klonen (`clone_auth`)
`clone_auth()` → `(benutzer, token)`; GitHub: `("x-access-token", token)`, Forgejo: gespeicherter Benutzername
(wird beim `connection add/test` per `/user` ermittelt). Token nie in die URL schreiben, sondern per `GIT_ASKPASS`:
```sh
#!/bin/sh   # askpass.sh (0700), liest nur Umgebungsvariablen
case "$1" in Username*) echo "$HERMANN_GIT_USER";; *) echo "$HERMANN_GIT_TOKEN";; esac
```
Aufruf mit `GIT_ASKPASS=askpass.sh GIT_TERMINAL_PROMPT=0 HERMANN_GIT_USER=… HERMANN_GIT_TOKEN=… git -c credential.helper= clone --mirror <clone_url> …`
(Beispiel: `git_ls_remote` in `backend/tests/test_repohost_forgejo.py`).

## Details
- GitHub: API `https://api.github.com` (bei `github.com`/`api.github.com`), sonst Enterprise `<url>/api/v3`.
  Header `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28`, `User-Agent: hermann-ai`.
  Issues per `/issues?sort=updated` (enthält PRs, erkannt am Schlüssel `pull_request`); `draft` aus `/pulls`
  (nur abgefragt, wenn PRs vorkommen). CI = Combined Status + Check-Runs (ohne „Checks“-Leserecht nur Statuses).
- Forgejo: `<url>/api/v1`, `Authorization: token …`; Paginierung per `Link`-Header (50 je Seite);
  Issues/PRs in einem Aufruf, `draft` aus `pull_request.draft`, Sortierung nach `updated_at` clientseitig (innerhalb
  des Limits). CI = `/commits/{ref}/status` (`warning` zählt als Erfolg); Branches mit `/` werden als `%2F` kodiert.
- `latest_release`: `/releases/latest` (ohne Entwürfe/Vorabversionen); 404 → `None` (auch bei fehlendem Repo).
- Paginierung folgt `next`-Links nur auf den eigenen API-Host (Token geht nie an fremde Hosts).

## CLI
```sh
hermann connection add github --name github            # URL-Standard https://github.com; Token verdeckt
hermann connection add forgejo --name codeberg --url https://codeberg.org
hermann connection test codeberg                       # prüft /user, speichert status ok|error
```

## Tests
- `tests/test_repohost_unit.py`: MockTransport (Paginierung, PR/Issue, Draft, CI, Rate-Limit, ETag, Fehler).
- `tests/test_repohost_forgejo.py`: gegen die Forgejo-Testinstanz (`.env.fjtest`), legt `hermann-test-<zufall>` an
  und löscht es. Das Test-Token hat kein `write:user`; zum Anlegen des Repos wird dann das Admin-Passwort der
  Testinstanz verwendet (`HERMANN_TEST_FJ_PASSWORD`, Standard aus `docker-compose.yml` (Profil `test`, Dienst `forgejo-test`)).
  Optional echtes GitHub mit `HERMANN_TEST_GH_TOKEN` (nur lesend).
- `tests/test_repo_write.py`: Tools nur nach Freigabe (Fake-Host); gegen die Forgejo-Testinstanz Issue + Kommentar
  über das Gateway und ein temporäres Nur-Lese-Token (Lesen ok, Schreiben → „Keine Schreibberechtigung“).
