# ADR-0006: Wissensindex (Phase 4)

- **Status:** angenommen (08.12.2026, im Rahmen „arbeite weiter“; bei Bedarf revidierbar)

## Entscheidungen
- **Parser:** `pypdf` (PDF, BSD), `python-docx` (DOCX), `odfpy` (ODT), `openpyxl` (XLSX), Markdown/Text/Quellcode direkt. Bewusst kein PyMuPDF (AGPL) und kein docling (schwer, GPU-Konkurrenz). Gescannte PDFs ohne Textebene werden als „kein Text“ markiert (OCR später).
- **Chunking:** überschriftenbasiert (Markdown/DOCX-Überschriften), sonst Absätze; Ziel ~1200 Zeichen, Überlappung ~150. Je Chunk: Überschriftenpfad, Seite (PDF), Position.
- **Embeddings:** `qwen3-embedding:0.6b` (wie Memory, ADR-0002), Modellname je Chunk gespeichert.
- **Suche:** hybrid – pgvector (Kosinus) + Postgres-Volltext (`german`), zusammengeführt per Reciprocal Rank Fusion.
- **Änderungserkennung:** Pfad + mtime + Größe; bei Abweichung SHA-256; nur geänderte Dateien neu indexieren, gelöschte entfernen.
- **Hintergrundjobs:** arq + Redis (ADR-0003), eigener Worker-Prozess `hermann-worker`.
- **Quellen:** lokales Verzeichnis (nur lesend) und Nextcloud-WebDAV-Ordner über `Connection`. Standard-Ausschlüsse: versteckte Dateien/Ordner, `.git`, `node_modules`, `vendor`, `.venv`, `__pycache__`, Dateien > 50 MB.
