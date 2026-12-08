# Projekte (Phase 5, Coding-Assistent)

Grundlagen: [ADR-0007](../decisions/0007-coding-assistant.md), API-Vertrag: [phase5-contract.md](phase5-contract.md),
Repo-Hosts (GitHub/Forgejo, Verbindungen per CLI): [repohosts.md](repohosts.md).

## Aufbau

| Datei | Aufgabe |
|---|---|
| `backend/app/services/projects/git.py` | Git-Aufrufe (nur lesend), Analyse von Branches/Commits/Änderungen |
| `backend/app/services/projects/mirror.py` | Mirror-Klon für Remote-only-Projekte, `GIT_ASKPASS`-Skript |
| `backend/app/services/projects/analyzers.py` | composer.json/lock, pyproject.toml/uv.lock/poetry.lock, Symfony, Contao-DCA |
| `backend/app/services/projects/deps.py` | Abgleich mit Packagist/PyPI, Schweregrad, 24-h-Cache |
| `backend/app/services/projects/snapshot.py` | Stale-Erkennung, deutsche Kurzfassung |
| `backend/app/services/projects/sync.py` | Ablauf eines Abgleichs inkl. Lock und Teilfehlern |
| `backend/app/services/projects/__init__.py` | Validierung, Doku-Wissensquelle, Snapshot-Abfragen, Namenssuche |
| `backend/app/api/routes/projects.py` | `/connections`, `/projects…` |
| `backend/app/tools/projects.py` | Chat-Tools |
| `backend/app/worker.py` | Jobs `sync_project`, Cron `sync_all_projects` (0/6/12/18 Uhr) |

Tabellen (Migration `0005`): `projects`, `project_snapshots` (JSONB `data`, Index `project_id, created_at`),
`dependency_cache` (`ecosystem, name` → neueste stabile Version, `fetched_at`).

## Abgleich

`POST /projects`, `PATCH` mit geändertem Ort und `POST /projects/{id}/sync` setzen `sync_status=queued` und reihen
`sync_project` ein (Job-ID `sync_project:<id>` → keine Doppelläufe in der Queue). Zusätzlich hält der Lauf einen
Postgres-Advisory-Lock je Projekt; ist er belegt, wird der Job nach 15 s erneut versucht.

Reihenfolge: Verbindung laden → (nur Remote-only) Mirror klonen/aktualisieren → Git-Analyse → Issues/PRs, Release,
CI → Stack-Analyse → Abhängigkeiten → Snapshot. Jeder Teil kann einzeln scheitern; der Snapshot wird trotzdem
gespeichert (fehlender Teil = `null`), die Meldungen landen gesammelt in `sync_error`, Status `error`.
Rate-Limit des Hosts (HTTP 429 bzw. Meldung mit „Rate“) → Status `rate_limited`, Remote-Teil wird übersprungen.
Kann der Mirror nicht aktualisiert werden, wird der vorhandene alte Mirror analysiert.

Ein Snapshot je Lauf; der Verlauf (`/snapshots`, Tool `get_project_history`) wird nicht ausgedünnt.

## Git: nur lesen

- `asyncio.create_subprocess_exec` mit Argumentliste, nie eine Shell; Timeout 30 s (Mirror 15 min).
- Umgebung: `GIT_OPTIONAL_LOCKS=0` (verhindert, dass `git status` den Index auffrischt), `GIT_TERMINAL_PROMPT=0`,
  `LC_ALL=C`, geerbte `GIT_*`-Variablen werden entfernt; zusätzlich `-c core.fsmonitor=false
  -c core.untrackedCache=false -c credential.helper=`.
- Verwendete Befehle: `rev-parse`, `for-each-ref`, `rev-list --count --left-right`, `log`, `status --porcelain -z`,
  `ls-files`, `ls-tree`, `show HEAD:<pfad>`. Kein `fetch` im lokalen Repo. Der Test
  `test_analysis_is_read_only` vergleicht Größe, mtime und Hash aller Dateien unter `.git` vor/nach einem Abgleich.
- Lokale Dateien werden über `Repo.read` gelesen (Pfad muss im Repo bleiben, max. 2 MB); bei Mirrors per
  `git show HEAD:<pfad>` bzw. Dateiliste per `git ls-tree -r HEAD`. `composer`/`php` werden nie ausgeführt.

## Mirror und Zugangsdaten

Remote-only-Projekte werden nach `<data_dir>/repos/<project-id>.git` gespiegelt (`clone --mirror`, danach
`remote update --prune`). Die Zugangsdaten aus `RepoHost.clone_auth()` gehen **per `GIT_ASKPASS`** an Git: das Skript
`<data_dir>/git-askpass.sh` (0700) enthält keine Geheimnisse, es gibt nur `HERMANN_GIT_USER`/`HERMANN_GIT_TOKEN` aus
der Umgebung des Git-Prozesses aus. Gewählt statt `-c http.extraHeader=…`, weil der Header in der Kommandozeile
stünde (für andere Benutzer per `ps` sichtbar). URLs mit eingebetteten Zugangsdaten werden abgelehnt, Fehlermeldungen
werden um das Token bereinigt; Token steht nie in URL, `config`, Snapshot oder Log.

`DELETE /projects/{id}` bzw. ein geänderter Ort löscht den Mirror – nur, wenn der aufgelöste Pfad wirklich in
`<data_dir>/repos/` liegt (Symlinks hinaus werden nicht verfolgt). Lokale Repos werden nie verändert oder gelöscht.

## Analyzer

- **Composer**: `composer.json` im Wurzelverzeichnis oder einer Ebene darunter; `require`/`require-dev` ohne
  Plattformpakete (`php`, `ext-*`, `lib-*`), installierte Versionen aus `composer.lock`.
- **Symfony**: Version aus `composer.lock` (sonst Constraint), Bundles aus `config/bundles.php`,
  `config/services.yaml`, Dateien in `config/packages/`.
- **Contao**: Version aus `contao/core-bundle`/`manager-bundle`; DCA-Dateien `…/contao/dca/*.php` (max. 200,
  ohne `vendor/`); Tabellenname und Felder per Regex/Klammer-Scanner (Strings und Kommentare werden übersprungen;
  sowohl `'fields' => [...]` als auch `$GLOBALS['TL_DCA']['tl_x']['fields']['feld'] = …`).
- **Python**: `[project]`, `[dependency-groups]`, Poetry (`[tool.poetry.*dependencies]`, Gruppen);
  Versionen aus `uv.lock` bzw. `poetry.lock`, sonst aus `==`/`>=`/`~=` des Constraints.

## Abhängigkeiten

Geprüft werden nur direkte Abhängigkeiten mit bekannter installierter Version (max. 300 je Projekt):
Packagist `https://repo.packagist.org/p2/<vendor>/<pkg>.json`, PyPI `https://pypi.org/pypi/<name>/json`.
Nur stabile Versionen zählen (keine `dev-*`, alpha/beta/RC; PyPI: vollständig zurückgezogene Releases ignoriert).
Schweregrad: erste abweichende Stelle von Major/Minor/Patch.

**Cache**: Tabelle `dependency_cache`, 24 h gültig (auch „Paket unbekannt“ wird gecacht, Netzwerkfehler nicht).
Gewählt statt Datei-Cache, weil mehrere Worker sich so ohne Dateisperren denselben Cache teilen und er mit der DB
gesichert/aufgeräumt wird. Abrufe parallel (max. 8), Timeout 15 s; Fehler einzelner Pakete →
`dependencies.error`, Rest bleibt gültig.

## Stale

Kein Commit (über alle Branches) seit mindestens 30 Tagen → `stale: true`, `stale_days` = Tage seit dem letzten
Commit. Das Tool `find_stale_projects` nimmt eine eigene Tagesgrenze.

## Doku als Wissensquelle

Bei `index_docs=true` und lokalem Repo wird eine Wissensquelle mit dem Projektnamen angelegt
(`include`: `docs/**`, `doc/**`, `README*`, `*.md`, `adr/**`, `*/adr/**`, `*/decisions/**`), damit
`knowledge_search` mit `source=<Projektname>` ADRs und Doku findet. Existiert eine Quelle dieses Namens schon,
wird keine angelegt. Umbenennen des Projekts benennt die Quelle mit um; `local_path` ändern → Quelle zeigt auf den
neuen Pfad und wird neu indexiert; Löschen des Projekts löscht den Index (nie Dateien).

## Tools

`list_projects`, `get_project_status`, `get_open_items`, `get_outdated_dependencies`, `find_stale_projects`,
`get_project_history` – alle lesend, ohne Freigabe, Daten aus dem jeweils letzten Snapshot (Chat löst keinen
Abgleich aus). Projektnamen werden tolerant aufgelöst (exakt, Teilstring, ähnlich). Die Regeln im Orchestrator
verlangen datenbegründete Empfehlungen und für Doku/ADRs `knowledge_search` mit `source=<Projekt>`.

## Tests

`backend/tests/test_projects.py` (temporäre Git-Repos, `file://`-Bare-Repo für den Mirror, MockTransport für
Packagist/PyPI, Fake-RepoHost). Integration gegen die Forgejo-Testinstanz:
`backend/tests/test_projects_forgejo.py` (übersprungen ohne `HERMANN_TEST_FJ_*`):

```bash
cd backend && set -a; . ./.env.fjtest; set +a; uv run pytest tests/test_projects_forgejo.py
```
