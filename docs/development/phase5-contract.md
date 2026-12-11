# Vertrag Phase 5 – Coding Assistant

Grundlage: ADR-0007, ADR-0005. Routen unter `/api/v1`, Token-Auth, deutsche Fehler `{"detail": "…"}`.

## Module und Zuständigkeiten
- **Worker B (Repo-Hosts):** `app/integrations/repohost.py` (Interface – vorgegeben, nur `get_repo_host` implementieren, Modelle nicht ändern ohne Rückmeldung), `app/integrations/github/`, `app/integrations/forgejo/`, CLI `hermann connection add|test` für `github`/`forgejo` (in `app/cli.py`), Tests `tests/test_repohost_*.py`.
- **Worker A (Projekte):** Modelle + Migration `0005`, `app/services/projects/` (git, mirror, analyzers, deps, snapshot, sync), `app/api/routes/projects.py`, `app/tools/projects.py`, Agent-Regeln, arq-Job + Cron, Tests `tests/test_projects*.py`. Ändert `app/cli.py` nicht.
- **Worker C (Frontend):** Ansicht „Projekte“.

## Datenmodell
- `Project`: id, name (eindeutig), description, local_path (absolut, Git-Repo, nullable), connection (Name, nullable), repo (`owner/name`, nullable), default_branch, knowledge_source_id (nullable), sync_status (`idle|queued|syncing|error|rate_limited`), sync_error, last_synced_at, created_at. Mindestens `local_path` oder `connection`+`repo`.
- `ProjectSnapshot`: id, project_id, created_at, data (JSON, Schema unten), summary (Kurztext deutsch).

Snapshot `data`:
```json
{"git": {"source": "local|mirror", "head_branch": "main", "head_commit": {"sha": "…", "message": "…", "author": "…", "date": "…"},
         "branches": [{"name": "main", "last_commit_date": "…", "ahead": 0, "behind": 0}],
         "commits_30d": 12, "last_commit_at": "…", "uncommitted": {"modified": 2, "untracked": 1, "files": ["…"]} },
 "remote": {"open_issues": 3, "open_prs": 1, "latest_release": {"tag": "v1.2", "published_at": "…"}, "ci": {"state": "success", "ref": "main"}, "items": [Issue…]} ,
 "stack": {"languages": ["php", "python"], "composer": {"name": "…", "php": "^8.2", "require": {…}}, "pyproject": {"name": "…", "dependencies": […]},
           "symfony": {"version": "7.1.*", "bundles": ["…"]}, "contao": {"version": "5.3.*", "dca_tables": [{"table": "tl_…", "fields": 12, "file": "…"}]}},
 "dependencies": {"outdated": [{"ecosystem": "composer|pypi", "name": "…", "current": "…", "latest": "…", "severity": "major|minor|patch"}], "checked_at": "…", "error": null},
 "stale": false, "stale_days": 3}
```
Fehlende Teile sind `null` (z. B. kein Remote → `remote: null`).

## API
| Methode | Route | Funktion |
|---|---|---|
| GET | `/connections` | `[{name, type, base_url, status, last_check_at}]` – nur lesen, keine Secrets |
| GET | `/connections/{name}/repos` | Repos der Verbindung (`RepoInfo`-Liste) zur Auswahl beim Anlegen; nur github/forgejo |
| GET | `/projects` | Liste: Projektfelder + `summary`, `last_commit_at`, `open_issues`, `open_prs`, `uncommitted_count`, `outdated_count`, `stale` (aus letztem Snapshot, sonst null) |
| POST | `/projects` | `{name, description?, local_path?, connection?, repo?, index_docs=true}` → 201, Sync eingereiht. 422: Pfad nicht absolut/kein Git-Repo, Verbindung unbekannt/falscher Typ, weder lokal noch remote; 409 Name doppelt |
| GET | `/projects/{id}` | Projekt + `status` (letzter Snapshot komplett: `{created_at, summary, data}` oder null) |
| PATCH | `/projects/{id}` | `{name?, description?, local_path?, connection?, repo?}` |
| DELETE | `/projects/{id}` | 204; entfernt Snapshots, Mirror und zugehörige Wissensquelle, nie lokale Dateien |
| GET | `/projects/{id}/status` | wie `status` oben (404 ohne Snapshot: „Noch nicht analysiert“) |
| GET | `/projects/{id}/snapshots?limit=30` | `[{id, created_at, summary, commits_30d, open_issues, open_prs, outdated_count, uncommitted_count}]` |
| GET | `/projects/{id}/issues?state=open&kind=issue|pr` | aus dem letzten Snapshot (`remote.items`) |
| POST | `/projects/{id}/sync` | 202 `{status: "queued"}` |

## Chat-Tools (lesend, keine Freigabe)
`list_projects()`, `get_project_status(project)` (Name, unscharf/case-insensitive), `get_open_items(project?)`, `get_outdated_dependencies(project?)`, `find_stale_projects(days=30)`, `get_project_history(project, days=90)`. Projektdokumentation über das vorhandene `knowledge_search(query, source=<Projektname>)` (Wissensquelle heißt wie das Projekt). Agent-Regeln: Status zusammenfassen, Empfehlungen für nächste Schritte begründen (offene PRs, rote CI, uncommitted Changes, Major-Updates, lange inaktiv).

## Chat-Tools (schreibend, mit Freigabe – ADR-0011)
`create_repo_issue(project | connection+repo, title, body="", labels?)`, `comment_repo_issue(project | connection+repo, number, body)` (Issue oder PR). Nur auf ausdrücklichen Wunsch des Benutzers; Details in `repohosts.md`.

## Hintergrund
arq-Job `sync_project(project_id)` (je Projekt höchstens einer), Cron `sync_all_projects` alle 6 h. Sync-Reihenfolge: Mirror aktualisieren (nur Remote-only) → Git-Analyse → Remote (Issues/PRs/Release/CI) → Stack → Abhängigkeiten (gecacht 24 h) → Snapshot speichern. Teilfehler (z. B. Remote nicht erreichbar) landen in `sync_error`, Snapshot wird trotzdem mit den übrigen Teilen gespeichert.

## Testumgebung
Forgejo: `docker-compose.yml` (Profil `test`, Dienst `forgejo-test`), `http://127.0.0.1:3001`, Zugangsdaten in `backend/.env.fjtest` (`HERMANN_TEST_FJ_URL`, `HERMANN_TEST_FJ_USER`, `HERMANN_TEST_FJ_TOKEN`; Token hat Schreibrechte nur für Test-Fixtures). Integrationstests überspringen ohne diese Variablen; Test-Repos heißen `hermann-test-*` und werden gelöscht.
