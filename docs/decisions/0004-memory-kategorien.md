# ADR-0004: Memory-Kategorien

- **Status:** vorgeschlagen (08.12.2026) – Bestätigung durch Benutzer ausstehend

## Entscheidung (Vorschlag)
Feste Startkategorien, später erweiterbar:

| Kategorie | Beispiel |
|---|---|
| Person | „Maria Schulz ist meine Steuerberaterin.“ |
| Projekt | „AgentForge nutzt PostgreSQL.“ |
| Vorliebe | „Kaffee immer schwarz.“ |
| Fakt | „Mein Auto ist ein VW Golf, Baujahr 2019.“ |
| Entscheidung | „contao.space bleibt bei Contao 5.3 LTS.“ |
| Termin/Routine | „Jeden Montag 9 Uhr Teammeeting.“ |
| Sonstiges | alles Übrige |

Kategorie ist ein Enum im Tool-Schema (`memory_save`), damit das Modell keine eigenen erfindet.
Im Phase-0-Test hat gemma4 „Kaffee schwarz“ korrekt als `Vorliebe` gespeichert.
