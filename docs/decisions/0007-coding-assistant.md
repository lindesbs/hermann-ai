# ADR-0007: Coding Assistant (Phase 5)

- **Status:** angenommen (08.12.2026); ergänzt durch ADR-0011 (Issues anlegen/kommentieren mit Freigabe)

## Entscheidungen
- **Nur lesend.** Lokale Repos werden nie verändert: kein `fetch`, `checkout`, `gc`; Git-Aufrufe über `subprocess` mit fester Argumentliste (keine Shell) und `GIT_OPTIONAL_LOCKS=0`.
- **Remote-only-Repos:** `git clone --mirror` in `<data_dir>/repos/<project-id>.git`, Aktualisierung per `git remote update --prune` beim Sync. Token nur per `GIT_ASKPASS`/Header, nie in der Remote-URL gespeichert.
- **Veraltete Abhängigkeiten ohne Code-Ausführung:** Abgleich `composer.lock` gegen die Packagist-API und `uv.lock`/`poetry.lock`/`pyproject.toml` gegen die PyPI-JSON-API statt `composer outdated` (würde Plugins laden). Ergebnisse 24 h gecacht.
- **Analyse aus Dateien:** composer.json/lock, pyproject.toml, Symfony (`config/bundles.php`, `config/services.yaml`, `config/packages/*`), Contao (`contao/dca/*.php` bzw. `src/Resources/contao/dca/*.php`, Tabellen- und Feldnamen per Regex, nicht ausgeführt).
- **Snapshots:** jeder Sync speichert einen `ProjectSnapshot` (JSON) → Verlauf, „lange nicht verändert“ (Standard: 30 Tage ohne Commit).
- **Sync:** arq-Job `sync_project`, Cron alle 6 h für alle Projekte; GitHub-Rate-Limit beachten (bei Restkontingent < 50 abbrechen, Status „rate_limited“).
- **Dokumentation:** `docs/`, `README*`, `*.md` im Root und ADR-Ordner werden als Wissensquelle (Phase 4) registriert, sofern lokale Kopie vorhanden.
- **Forgejo-Testinstanz** als Container (`infrastructure/compose.forgejo-test.yaml`); GitHub nur mit gemockten Antworten getestet (optional echter Test mit `HERMANN_TEST_GH_TOKEN`).
