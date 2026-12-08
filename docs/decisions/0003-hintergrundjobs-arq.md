# ADR-0003: Hintergrundjobs mit arq

- **Status:** angenommen (08.12.2026)

## Kontext
idea.md lässt „arq oder Celery“ offen. Backend ist async (FastAPI); Last ist gering (ein Benutzer).

## Entscheidung
arq mit Redis: async-nativ, Cron-Jobs eingebaut, wenig Konfiguration. Celery bringt Funktionen
(mehrere Broker, Canvas, Worker-Pools), die ein Einzelplatz-System nicht braucht.

LangGraph wird nicht eingeführt, solange Pydantic AI die Abläufe abbildet.

## Konsequenzen
- Redis als zusätzlicher Container.
- Jobs müssen idempotent sein (arq wiederholt bei Fehlern).
