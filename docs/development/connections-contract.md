# Vertrag: Verbindungen in der Weboberfläche

Externe Dienste (Nextcloud, GitHub, Forgejo) lassen sich zusätzlich zur CLI (`hermann connection …`) in der
Weboberfläche anlegen, prüfen, ändern und löschen (Änderung an ADR-0005). Secrets (App-Passwort/Token) werden
nur geschrieben, **nie** zurückgegeben. Alle Routen brauchen den Bearer-Token.

## Datentyp `Connection`

```json
{
  "name": "nextcloud",
  "type": "nextcloud",            // nextcloud | github | forgejo
  "base_url": "https://cloud.example.org",
  "username": "ich",              // null möglich (GitHub/Forgejo: wird beim Test ermittelt)
  "status": "ok",                 // unknown | ok | error
  "last_check_at": "2026-12-08T19:00:00Z",   // null möglich
  "check_error": null             // nur in Antworten von POST/PATCH/test: deutsche Fehlermeldung oder null
}
```

## Routen (`/api/v1`)

| Methode | Pfad | Body | Antwort |
|---|---|---|---|
| GET | `/connections` | – | `Connection[]` (ohne `check_error`), nach Name sortiert |
| POST | `/connections` | `{type, name, base_url?, username?, secret \| login_token}` | 201 `Connection` (inkl. Prüfergebnis) |
| PATCH | `/connections/{name}` | `{base_url?, username?, secret?, login_token?}` – nur geänderte Felder | 200 `Connection` (neu geprüft) |
| POST | `/connections/nextcloud-login` | `{base_url}` | 200 `{login_url, token}`; Nextcloud nicht erreichbar → **502** |
| POST | `/connections/nextcloud-login/poll` | `{token}` | 200 `{status: "pending"}` oder `{status: "done", username}`; abgelaufen → **410** |
| POST | `/connections/{name}/test` | – | 200 `Connection` |
| DELETE | `/connections/{name}` | – | 204 |

Regeln:
- `name`: 1–100 Zeichen, `[A-Za-z0-9._-]`. Doppelt → **409**.
- `base_url`: muss mit `http://` oder `https://` beginnen; abschließender `/` wird entfernt. Bei `github` optional
  (Standard `https://github.com`), sonst Pflicht → **422**.
- `username`: bei `nextcloud` Pflicht → **422**.
- `secret`: nicht leer → **422**.
- **Anmeldung im Browser (Nextcloud Login Flow v2):** Das Backend startet den Flow, die Oberfläche öffnet
  `login_url` in einem neuen Tab und fragt alle 2 s `poll` ab. Nach „Zugriff gewähren“ legt Nextcloud ein eigenes
  App-Passwort („Hermann“) an; es bleibt im Backend (Speicher des API-Prozesses, 20 min gültig) und wird mit
  `login_token` statt `username`/`secret` beim Speichern eingelöst (einmalig; unbekannt/verbraucht → **422**). Die
  Nextcloud-Adresse muss dafür vom Browser **und** vom Backend erreichbar sein.
- Eine fehlgeschlagene Prüfung ist **kein** HTTP-Fehler: die Verbindung wird gespeichert, `status = "error"`,
  `check_error` enthält den Grund.
- DELETE einer Verbindung, die von Projekten oder Wissensquellen benutzt wird → **409** mit Meldung, die die
  Namen nennt.
- Unbekannter Name → **404**. Fehlermeldungen kommen als `{"detail": "…"}` (bei 422 ggf. Pydantic-Liste).

## Oberfläche

Neue Ansicht **„Einstellungen“** (`/einstellungen`, Navigationseintrag), Abschnitt „Verbindungen“:
Karten je Verbindung (Name, Typ, URL, Benutzer, Status-Badge, zuletzt geprüft) mit „Prüfen“, „Bearbeiten“,
„Entfernen“; Dialog zum Anlegen/Bearbeiten mit typabhängigen Hinweisen (Nextcloud: App-Passwort unter
Einstellungen → Sicherheit; GitHub: Fine-grained Token, nur lesend; Forgejo: Token mit `read:repository`,
`read:issue`, `read:user`). Beim Bearbeiten bleibt das Secret-Feld leer = unverändert.
