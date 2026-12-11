# Benachrichtigungen per E-Mail/Nextcloud

Entscheidung: ADR-0010 · Code: `backend/app/services/notification_channels.py`,
`backend/app/api/routes/notification_channels.py`, Worker-Job `deliver_notifications` (`backend/app/worker.py`),
Oberfläche: Einstellungen → „Benachrichtigungen“ (`frontend/src/components/NotificationChannels.vue`).

## Ablauf
Workflow-Lauf legt `notifications` an → Worker reiht `deliver_notifications(ids)` ein → für jeden aktiven Kanal,
dessen Mindest-Stufe passt, wird gesendet. Fehler je Kanal stehen in `Notification.delivery_error`
(`"E-Mail: …\nNextcloud: …"`, `null` = alles zugestellt bzw. kein Kanal aktiv).

Betreff: `Hermann: <Titel>` bzw. `Hermann ⚠ <Titel>` (Warnung). Text = Markdown der Benachrichtigung; mit Freigabe
zusätzlich der Hinweis, in der Weboberfläche über die Glocke freizugeben (Adresse aus `HERMANN_WEB_URL`, optional,
z. B. `http://127.0.0.1:8080`).

## API (`/api/v1`, Token nötig)
| Methode | Pfad | Body | Antwort |
|---|---|---|---|
| GET | `/notification-channels` | – | `Channel[]` (immer `email` und `nextcloud`) |
| PUT | `/notification-channels/{kind}` | `ChannelIn` | `Channel`; 422 mit deutscher Meldung |
| POST | `/notification-channels/{kind}/test` | – | `{"ok": true, "error": null}` bzw. `ok: false` + Meldung; 409 = noch nicht gespeichert |

```
Channel   = {kind: "email"|"nextcloud", enabled, min_level: "info"|"warning", settings: {...}|null, password_set}
ChannelIn = {enabled, min_level, settings, password?}   // password nur E-Mail: fehlt/null = unverändert, "" = löschen
email     = {host, port (587), security: "starttls"|"ssl"|"none", username|null, from_addr, to_addr}
nextcloud = {connection, method: "talk"|"notification", target|null}
```
`to_addr` darf mehrere Adressen mit Komma enthalten. Nextcloud: `connection` = Name einer Nextcloud-Verbindung;
`talk` braucht `target` (Nextcloud-Benutzer des Empfängers), bei `notification` ist leer = Benutzer der Verbindung.
Die Testnachricht nutzt die gespeicherten Einstellungen, auch wenn der Kanal inaktiv ist.
`GET /notifications` liefert zusätzlich `delivery_error`.

## Nextcloud
- **Talk** (Standard, normale Benutzer): 1:1-Gespräch zwischen dem Konto der Verbindung und `target`. Geht nicht an das
  eigene Konto → für Hermann ein eigenes Nextcloud-Konto anlegen, App-Passwort als Verbindung eintragen.
- **Nextcloud-Benachrichtigung** (`admin_notifications`): nur wenn das Konto der Verbindung Administrator ist,
  sonst 403 → Meldung „erfordern ein Administrator-Konto“. Kurztext max. 255, Langtext max. 4000 Zeichen.

## Testen
`uv run pytest -q tests/test_notification_channels.py` (SMTP und Nextcloud-HTTP gefälscht; ein Test gegen die
Nextcloud-Testinstanz mit Admin-Benachrichtigung, übersprungen ohne `.env.nctest`). Talk wurde manuell gegen die
Testinstanz geprüft (`occ app:install spreed`, zweiter Benutzer).
