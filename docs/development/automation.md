# Automatisierung (Phase 6)

Entscheidung: ADR-0008 · API/Oberfläche: `phase6-contract.md`.

- **Code:** `backend/app/services/automation/` (`__init__.py`: Zeitplan, Läufe, Tick; `kinds.py`: die sieben
  Workflow-Arten; `llm.py`: Projektbericht und Aufgaben-Erkennung mit dem Chat-Modell),
  `backend/app/api/routes/automation.py`, Chat-Tools `backend/app/tools/automation.py`, Migration `0006`.
- **Zeitplan:** Cron-Ausdruck (5 Felder, Europe/Berlin, `croniter`). Der Worker (`hermann-worker`) prüft jede
  Minute (`tick`), welche aktiven Workflows fällig sind, und reiht `run_workflow` mit fester Job-ID ein. Läufe, die
  länger als 2 h in `queued`/`running` hängen, gelten als abgebrochen.
- **„Seit dem letzten Lauf“** = Start des letzten erfolgreichen Laufs, beim ersten Lauf die letzten 24 h.
  `git_watch` sieht Remote-Daten nur so aktuell wie der letzte Projekt-Sync (alle 6 h).
- **Schreibende Aktionen** nur über `call_tool` mit Actor `automation:<Name>`: Tool auf `auto` → direkt
  ausgeführt (Audit-Log), sonst Freigabe ohne Gespräch + Benachrichtigung mit `approval_id`. Im Chat gilt `auto` nie.
- **Mitgelieferte Workflows** legt die Migration einmalig deaktiviert an.

## Testen
`uv run pytest -q tests/test_automation.py` (Nextcloud/Ollama gemockt). Manuell: Worker starten, Workflow mit
Zeitplan `* * * * *` anlegen und aktivieren – nach spätestens einer Minute erscheint ein Lauf.
