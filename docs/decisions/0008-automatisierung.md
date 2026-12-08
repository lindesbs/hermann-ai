# ADR-0008: Automatisierung (Workflows, Benachrichtigungen, automatische Aktionen)

Status: angenommen · Datum: 08.12.2026

## Kontext
Phase 6 (Lastenheft 3.5, 7.5, Berechtigungsstufe 6, Abnahme H-009): wiederkehrende Abläufe, nachvollziehbar,
konfigurierbar, jederzeit deaktivierbar; automatische Aktionen nur innerhalb freigegebener Grenzen.

## Entscheidung
- **Feste Workflow-Arten statt freier Workflow-Sprache.** Jede Art ist eine Python-Funktion mit validierten
  Parametern (Pydantic). Benutzer legen Instanzen an (Name, Zeitplan, Parameter, aktiv/inaktiv). Kein LangGraph –
  die Abläufe sind kurz und linear.
- **Zeitplan als Cron-Ausdruck** (5 Felder, Zeitzone Europe/Berlin), ausgewertet von einem arq-Cron-Tick jede
  Minute im bestehenden Worker (ADR-0003). Bibliothek `croniter`. Fällige Läufe werden als eigener Job mit fester
  Job-ID eingereiht (kein doppelter Lauf); „Jetzt ausführen“ nutzt denselben Job.
- **Jeder Lauf wird protokolliert** (`workflow_runs`: Start, Ende, Status, Zusammenfassung, Fehler).
- **Benachrichtigungen zunächst nur in der Weboberfläche** (Tabelle `notifications`, Glocke mit Zähler, Polling).
  Nextcloud-Notifications/E-Mail später.
- **Texte deterministisch, LLM nur wo nötig:** Kalender-, Aufgaben-, Abhängigkeits- und Git-Meldungen werden aus
  Daten formatiert. Der Projektbericht und „Aufgaben aus Gesprächen“ nutzen das Chat-Modell; ist Ollama nicht
  erreichbar, fällt der Bericht auf die reinen Daten zurück bzw. der Lauf endet mit Fehler.
- **Automatische Aktionen über das Tool Gateway.** Workflows führen schreibende Tools nur über `call_tool` aus
  (Actor `automation:<workflow-name>`, Audit-Log). Ein Tool mit `requires_approval` wird automatisch nur
  ausgeführt, wenn es in den **Tool-Berechtigungen** auf `auto` steht (Standard: `approval`). Sonst entsteht eine
  normale Freigabe (ohne Gespräch) plus Benachrichtigung. Lesende Tools laufen immer.
- **Mitgelieferte Workflows werden beim ersten Start deaktiviert angelegt** – nichts läuft ungefragt.

## Konsequenzen
- Neue Abhängigkeit `croniter`.
- Der Worker muss laufen, damit Workflows ausgeführt werden (wie Indexierung und Projekt-Sync).
- Die Stufe `auto` ist eine bewusste Entscheidung des Benutzers pro Tool und gilt nur für Workflows, nie für den
  Chat.
