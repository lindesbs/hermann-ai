# ADR-0005: Zugänge zu Nextcloud, GitHub, Forgejo

- **Status:** angenommen (08.12.2026)

## Entscheidung
- Zugänge in Tabelle `Connection` (`type`, `name`, `base_url`, `username`, `secret_encrypted`, …).
- Secrets verschlüsselt (Fernet aus `cryptography`); Schlüssel in lokaler Datei mit Rechten `0600`, nicht in der DB.
- Verwaltung per CLI (`hermann connection add|list|test|remove`, Secret interaktiv) und – seit dem
  Container-Betrieb – in der Weboberfläche (Einstellungen → Verbindungen, `/api/v1/connections`, nur mit
  Bearer-Token). Secrets werden nur geschrieben, nie über die API zurückgegeben.
- Minimale Rechte: Nextcloud-App-Passwort, GitHub Fine-grained PAT (nur lesen), Forgejo-Token
  `read:repository`, `read:issue`, `read:user`. Mehrere Forgejo-Instanzen möglich.

## Konsequenzen
- Verlust der Schlüsseldatei = alle Zugänge neu anlegen → Schlüsseldatei ins Backup.

## Änderung (Dezember 2026)
Im Container-Betrieb ist die CLI unbequem (`docker compose exec`). Verbindungen lassen sich daher auch in der
Weboberfläche verwalten. Risiko: Wer einen API-Token hat, kann Zugänge anlegen/ändern/löschen, aber keine Secrets
auslesen. Tokens entstehen weiterhin nur per CLI.
