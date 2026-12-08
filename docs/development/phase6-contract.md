# Vertrag Phase 6: Automatisierung

Grundlage: ADR-0008. Alle Routen unter `/api/v1`, Bearer-Token, Fehler als `{"detail": "…"}`, Texte deutsch.

## Workflow-Arten (`kind`)

| kind | Zweck | Parameter (`params`) | Standard-Zeitplan |
|---|---|---|---|
| `daily_agenda` | Termine und fällige/überfällige Aufgaben des Tages | `{}` | `0 7 * * *` |
| `weekly_project_report` | Bericht je Projekt (Commits, Issues/PRs, CI, Abhängigkeiten), LLM-Zusammenfassung | `{"project_ids": [] }` (leer = alle) | `0 8 * * 1` |
| `git_watch` | Meldet neue Commits, rote CI, neue Issues/PRs seit dem letzten Lauf | `{"project_ids": []}` | `0 * * * *` |
| `new_documents` | Meldet neu indexierte Dokumente seit dem letzten Lauf | `{"source_ids": []}` (leer = alle) | `0 18 * * *` |
| `outdated_dependencies` | Meldet veraltete Abhängigkeiten (neue Major-Versionen hervorgehoben) | `{"project_ids": [], "only_major": false}` | `0 9 * * 1` |
| `open_tasks_reminder` | Erinnert an überfällige und heute fällige Aufgaben | `{"include_due_today": true}` | `0 17 * * *` |
| `tasks_from_conversations` | Erkennt Aufgaben in den Gesprächen seit dem letzten Lauf und legt sie per `create_task` an (Freigabe oder `auto`) | `{}` | `0 20 * * *` |

Ein Lauf ohne Neuigkeiten erzeugt **keine** Benachrichtigung (Status `ok`, Zusammenfassung „Keine Neuigkeiten“).
„Seit dem letzten Lauf“ = seit `started_at` des letzten erfolgreichen Laufs (erster Lauf: letzte 24 h).

## Datentypen

```jsonc
// Workflow
{ "id": "uuid", "kind": "daily_agenda", "name": "Tägliche Kalenderübersicht", "enabled": false,
  "schedule": "0 7 * * *", "params": {}, "next_run_at": "2026-12-09T06:00:00Z" /* null wenn inaktiv */,
  "last_run": WorkflowRun | null, "created_at": "…" }
// WorkflowRun
{ "id": "uuid", "workflow_id": "uuid", "trigger": "schedule" /* | manual */, "status": "ok" /* queued|running|ok|error */,
  "started_at": "…", "finished_at": "…"|null, "summary": "Text"|null, "error": "Text"|null }
// WorkflowKind (Katalog)
{ "kind": "daily_agenda", "label": "Tägliche Kalenderübersicht", "description": "…", "default_schedule": "0 7 * * *",
  "params_schema": { /* JSON-Schema des Pydantic-Modells */ } }
// Notification
{ "id": "uuid", "created_at": "…", "title": "Text", "body": "Markdown", "level": "info" /* | warning */,
  "workflow_id": "uuid"|null, "approval_id": "uuid"|null, "read_at": "…"|null }
// ToolPermission
{ "tool": "create_task", "description": "…", "mode": "approval" /* | auto */ }
```

## Routen

| Methode | Pfad | Body / Query | Antwort |
|---|---|---|---|
| GET | `/workflow-kinds` | – | `WorkflowKind[]` |
| GET | `/workflows` | – | `Workflow[]` nach Name |
| POST | `/workflows` | `{kind, name, schedule?, params?, enabled?}` | 201 `Workflow` |
| GET | `/workflows/{id}` | – | `Workflow` |
| PATCH | `/workflows/{id}` | `{name?, schedule?, params?, enabled?}` | `Workflow` |
| DELETE | `/workflows/{id}` | – | 204 (Läufe werden mitgelöscht) |
| POST | `/workflows/{id}/run` | – | 202 `WorkflowRun` (status `queued`); 409 wenn schon queued/running; 503 ohne Redis |
| GET | `/workflows/{id}/runs` | `?limit=20` (1–200) | `WorkflowRun[]` neueste zuerst |
| GET | `/notifications` | `?unread=true&limit=50` | `Notification[]` neueste zuerst |
| GET | `/notifications/unread-count` | – | `{"count": 3}` |
| POST | `/notifications/{id}/read` | – | `Notification` |
| POST | `/notifications/read-all` | – | `{"count": n}` |
| DELETE | `/notifications/{id}` | – | 204 |
| GET | `/tool-permissions` | – | `ToolPermission[]` (nur Tools mit `requires_approval`) |
| PUT | `/tool-permissions/{tool}` | `{"mode": "auto"|"approval"}` | `ToolPermission`; 404 unbekannt/nicht freigabepflichtig |

Validierung: ungültiger Cron-Ausdruck, unbekannte `kind`, ungültige `params` → 422 mit verständlicher Meldung.
Mehrere Instanzen derselben Art sind erlaubt. Name 1–100 Zeichen.

Freigaben aus Workflows: `approval_id` in der Benachrichtigung; die Oberfläche nutzt die bestehenden Routen
`POST /approvals/{id}/approve|reject`.

## Chat (Automation Agent)
Tools: `list_workflows` (Name, aktiv, Zeitplan, letzter Lauf), `run_workflow` (nach Name, ohne Freigabe – nur
Lesen/Melden; schreibende Schritte im Workflow unterliegen trotzdem den Tool-Berechtigungen),
`set_workflow_enabled` (mit Freigabe), `list_notifications` (ungelesene). Regeln im Orchestrator-Prompt ergänzen.

## Oberfläche
- Neue Ansicht **„Automatisierung“** (`/automatisierung`): Karten je Workflow (Name, Art, Zeitplan lesbar,
  z. B. „täglich 07:00“, nächster Lauf, letzter Lauf mit Status), Schalter aktiv/inaktiv, „Jetzt ausführen“,
  Bearbeiten, Entfernen; Dialog zum Anlegen (Art aus Katalog wählen → Standardwerte) mit Zeitplan-Feld und
  einfachen Parametern (Projekte/Quellen als Mehrfachauswahl, Checkboxen); Verlauf der Läufe pro Workflow.
- **Benachrichtigungen:** Glocke in der Kopfleiste mit Zähler ungelesener (Polling 30 s), Liste mit Markdown-Text,
  „gelesen“, „alle gelesen“, Löschen; bei `approval_id` Buttons „Freigeben“/„Ablehnen“.
- **Einstellungen:** Abschnitt „Automatische Aktionen“ – je freigabepflichtigem Tool Auswahl „Immer nachfragen“ /
  „In Workflows automatisch“ mit Warnhinweis.
