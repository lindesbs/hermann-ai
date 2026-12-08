# ADR-0005: Zugänge zu Nextcloud, GitHub, Forgejo

- **Status:** angenommen (08.12.2026)

## Entscheidung
- Zugänge in Tabelle `Connection` (`type`, `name`, `base_url`, `username`, `secret_encrypted`, …).
- Secrets verschlüsselt (Fernet aus `cryptography`); Schlüssel in lokaler Datei mit Rechten `0600`, nicht in der DB.
- Verwaltung nur per CLI (`hermann connection add|list|test|remove`); Secret wird interaktiv abgefragt.
- Minimale Rechte: Nextcloud-App-Passwort, GitHub Fine-grained PAT (nur lesen), Forgejo-Token
  `read:repository`, `read:issue`, `read:user`. Mehrere Forgejo-Instanzen möglich.

## Konsequenzen
- Verlust der Schlüsseldatei = alle Zugänge neu anlegen → Schlüsseldatei ins Backup.
