# HERMANN
## Technisches Lasten- und Pflichtenheft

**Projekt:** Hermann – Persönlicher KI-Assistent  
**Dokumentversion:** 1.0  
**Stand:** 8. Dezember 2026  
**Status:** Architektur- und Umsetzungskonzept

---

# Teil A – Lastenheft

## 1. Projektbeschreibung

Hermann ist ein persönlicher, modularer KI-Assistent, der lokal betriebene Sprachmodelle mit den eigenen Daten, Dokumenten, Nextcloud-Diensten und Softwareentwicklungsprojekten verbindet.

Ziel ist ein zentraler Assistent, der Informationen nicht nur beantwortet, sondern Zusammenhänge erkennt, Aufgaben verwaltet, Projekte analysiert und – nach entsprechender Freigabe – Aktionen selbstständig ausführen kann.

Hermann soll sowohl über eine grafische Weboberfläche als auch über Sprache bedienbar sein.

Die Anwendung wird als eigenständiges Open-Source-fähiges Projekt entwickelt. Sie ist nicht von Nextcloud abhängig, sondern integriert Nextcloud als eine ihrer Datenquellen.

## 2. Projektziele

Hermann soll folgende Hauptaufgaben übernehmen:

1. Persönliche Organisation und Terminverwaltung.
2. Verwaltung und Recherche persönlicher Dokumente.
3. Verständnis und Überwachung von Softwareentwicklungsprojekten.
4. Unterstützung bei technischen und organisatorischen Aufgaben.
5. Sprachgesteuerte Interaktion.
6. Automatisierung wiederkehrender Aufgaben.
7. Zentrale Wissensverwaltung mit langfristigem Kontext.

## 3. Funktionale Anforderungen

### 3.1 Persönlicher Assistent

Hermann soll:

- Termine aus Nextcloud abrufen und erstellen können.
- Aufgaben und To-dos verwalten.
- Kontakte recherchieren und bearbeiten.
- Aufgaben aus Gesprächen ableiten.
- Erinnerungen und Zusammenfassungen erstellen.
- Auf Wunsch Tages- und Wochenübersichten liefern.

**Datenquellen:**
- CalDAV: Kalender
- CalDAV VTODO: Aufgaben
- CardDAV: Kontakte
- Nextcloud OCS API: ergänzende Nextcloud-Funktionen

### 3.2 Dokumenten- und Wissensassistent

Hermann soll ausgewählte lokale Verzeichnisse und Nextcloud-Dateien analysieren können.

Anforderungen:

- Dokumente erkennen und klassifizieren.
- Inhalte aus PDF, Markdown, Textdateien und Office-Dokumenten extrahieren.
- Semantische Suche ermöglichen.
- Zusammenhänge zwischen Dokumenten erkennen.
- Fragen zu vorhandenen Dokumenten beantworten.
- Quellen und Fundstellen zu Antworten anzeigen.
- Änderungen an Dokumenten erkennen und den Wissensindex aktualisieren.

Die Originaldateien bleiben an ihrem ursprünglichen Speicherort.

### 3.3 Coding Assistant

Hermann soll Softwareprojekte kontinuierlich analysieren und ihren Entwicklungsstand verständlich darstellen.

Besonders relevant sind Symfony-, Contao- und Python-Projekte.

Zu analysierende Informationen:

- Git-Repositories, Branches und Commits.
- Änderungen und offene Entwicklungsarbeiten.
- Projektstruktur und Abhängigkeiten.
- Composer-Konfigurationen.
- Symfony-Services, Bundles und Konfigurationen.
- Contao-DCA und Erweiterungsstrukturen.
- Tests und Testergebnisse.
- Dokumentationen und Architekturentscheidungen.
- Issues und Pull Requests, sofern angebunden.

Beispielfragen:

- Wie ist der aktuelle Entwicklungsstand von AgentForge?
- Welche Aufgaben sind bei contao.space noch offen?
- Welche Architekturentscheidungen wurden getroffen?
- Welche Projekte wurden längere Zeit nicht verändert?
- Welche Abhängigkeiten sollten aktualisiert werden?
- Welche nächsten Entwicklungsschritte empfiehlst du?

Hermann soll nicht nur Quellcode durchsuchen, sondern die Entwicklungshistorie und Projektzusammenhänge berücksichtigen.

### 3.4 Sprachsteuerung

Sprache und Texteingabe sind gleichwertige Kommunikationswege.

Funktionen:

- Spracheingabe über Mikrofon.
- Speech-to-Text zur Transkription.
- Text-to-Speech zur Sprachausgabe.
- Gemeinsamer Dialogkern für beide Eingabearten.
- Wechsel zwischen Sprache und Tastatur.
- Unterbrechung laufender Sprachausgaben.
- Anzeige des erkannten Sprachtextes.
- Konfigurierbare Aktivierung der Spracheingabe.

Die Sprachverarbeitung soll möglichst lokal erfolgen.

### 3.5 Automatisierung

Hermann soll wiederkehrende Aufgaben ausführen können.

Beispiele:

- Tägliche Kalenderübersicht.
- Wöchentliche Projektberichte.
- Überwachung von Git-Repositories.
- Erkennung neuer Dokumente.
- Hinweise auf veraltete Abhängigkeiten.
- Erstellung von Aufgaben aus Gesprächen.
- Erinnerungen an offene Tätigkeiten.

Automatisierungen müssen nachvollziehbar, konfigurierbar und jederzeit deaktivierbar sein.

## 4. Nichtfunktionale Anforderungen

| Bereich | Anforderung |
|---|---|
| Betrieb | Lokaler Betrieb muss möglich sein |
| KI | Nutzung lokaler LLMs über Ollama |
| Datenschutz | Keine verpflichtende Übertragung persönlicher Daten an externe KI-Dienste |
| Erweiterbarkeit | Modulare Agentenarchitektur |
| Schnittstellen | REST API und MCP |
| Oberfläche | Responsive Weboberfläche |
| Sprache | Deutsche Kommunikation, weitere Sprachen optional |
| Sicherheit | Rollen, Berechtigungen und Audit-Protokolle |
| Wartbarkeit | Klare Trennung von Fachlogik und KI-Komponenten |
| Performance | Asynchrone Verarbeitung zeitintensiver Aufgaben |

---

# Teil B – Pflichtenheft

## 5. Technische Gesamtarchitektur

Hermann wird als modulare Python-Anwendung entwickelt.

### 5.1 Technologieentscheidungen

| Komponente | Technologie |
|---|---|
| Backend | Python 3 |
| API | FastAPI |
| Datenvalidierung | Pydantic |
| Agentenframework | Pydantic AI |
| Komplexe Workflows | LangGraph, optional |
| Lokale LLM-Laufzeit | Ollama |
| Embeddings | Separates Embedding-Modell |
| Datenbank | PostgreSQL |
| Vektorsuche | pgvector |
| Frontend | Vue 3 + TypeScript |
| Hintergrundjobs | arq oder Celery |
| Kommunikation | REST API + SSE |
| Agentenintegration | MCP |
| Container | Podman / Docker |

### 5.2 Architekturübersicht

```mermaid
flowchart TB
    U[Benutzer]
    UI[Vue 3 Weboberfläche]
    VOICE[Spracheingabe und Sprachausgabe]
    API[FastAPI Backend]
    ORCH[Agent Orchestrator]
    LLM[Ollama / lokale LLMs]
    DB[(PostgreSQL + pgvector)]
    TOOLS[Tool Gateway]
    NC[Nextcloud Adapter]
    FS[Filesystem Adapter]
    GIT[Git / Coding Adapter]
    JOBS[Background Worker]

    U --> UI
    U --> VOICE
    UI --> API
    VOICE --> API
    API --> ORCH
    ORCH <--> LLM
    ORCH <--> DB
    ORCH --> TOOLS
    TOOLS --> NC
    TOOLS --> FS
    TOOLS --> GIT
    API --> JOBS
    JOBS --> TOOLS
```

## 6. Backend-Struktur

Vorgeschlagene Projektstruktur:

```text
hermann/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── routes/
│   │   │   └── dependencies/
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── security.py
│   │   │   └── logging.py
│   │   ├── agents/
│   │   │   ├── orchestrator.py
│   │   │   ├── personal/
│   │   │   ├── knowledge/
│   │   │   ├── coding/
│   │   │   └── automation/
│   │   ├── integrations/
│   │   │   ├── nextcloud/
│   │   │   ├── filesystem/
│   │   │   ├── git/
│   │   │   └── ollama/
│   │   ├── tools/
│   │   ├── knowledge/
│   │   ├── speech/
│   │   ├── workflows/
│   │   ├── models/
│   │   ├── services/
│   │   └── main.py
│   ├── tests/
│   └── pyproject.toml
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── views/
│   │   ├── composables/
│   │   ├── services/
│   │   └── stores/
│   └── package.json
├── infrastructure/
│   ├── containers/
│   └── compose.yaml
├── docs/
│   ├── architecture/
│   ├── decisions/
│   └── development/
└── README.md
```

Die Struktur ist modular ausgelegt. Neue Agenten und Integrationen sollen ohne grundlegende Änderungen am Orchestrator ergänzt werden können.

## 7. Agentenarchitektur

### 7.1 Orchestrator

Der Orchestrator ist die zentrale Steuerungseinheit.

Aufgaben:

- Eingaben analysieren.
- Passenden Agenten auswählen.
- Kontext bereitstellen.
- Tool-Aufrufe koordinieren.
- Ergebnisse zusammenführen.
- Berechtigungen und Freigaben berücksichtigen.
- Antworten an die Oberfläche zurückgeben.

### 7.2 Personal Agent

Zuständig für:

- Kalender.
- Aufgaben.
- Kontakte.
- Erinnerungen.
- Persönliche Organisation.

### 7.3 Knowledge Agent

Zuständig für:

- Dokumentensuche.
- Indexierung.
- Wissensverwaltung.
- Semantische Recherche.
- Zusammenfassungen.
- Verknüpfung von Informationen.

### 7.4 Coding Agent

Zuständig für:

- Git-Analyse.
- Projektverständnis.
- Codeanalyse.
- Architekturüberwachung.
- Abhängigkeitsanalyse.
- Entwicklungsberichte.
- Vorschläge für nächste Schritte.

### 7.5 Automation Agent

Zuständig für:

- Geplante Aufgaben.
- Wiederkehrende Abläufe.
- Überwachung.
- Benachrichtigungen.
- Agentenübergreifende Workflows.

## 8. Nextcloud-Integration

Nextcloud wird über eigenständige Adapter angebunden.

| Schnittstelle | Verwendung |
|---|---|
| CalDAV | Kalender |
| CalDAV VTODO | Aufgaben |
| CardDAV | Kontakte |
| WebDAV | Dateien |
| OCS API | Ergänzende Nextcloud-Funktionen |

Die Adapter kapseln Authentifizierung, Datenübertragung und Fehlerbehandlung.

Nextcloud bleibt führendes System für die dort gespeicherten Daten.

Hermann soll keine unnötigen Datenkopien anlegen. Für die Suche dürfen Metadaten, extrahierte Inhalte und Embeddings lokal gespeichert werden.

## 9. Dokumentenindex und Wissensspeicher

Die Indexierung erfolgt in mehreren Schritten:

1. Verzeichnisse und Datenquellen erfassen.
2. Neue oder geänderte Dateien erkennen.
3. Inhalte extrahieren.
4. Inhalte in semantisch sinnvolle Abschnitte aufteilen.
5. Embeddings erzeugen.
6. Inhalte und Metadaten in PostgreSQL speichern.
7. Bei Fragen passende Inhalte abrufen.
8. Antworten mit Quellenangaben versehen.

Wichtig: Der Wissensspeicher ist ein Such- und Kontextsystem, kein Ersatz für die Originaldateien.

## 10. Spracharchitektur

Die Sprachverarbeitung wird als eigenständiges Modul implementiert.

```text
Mikrofon
   |
   v
Speech-to-Text
   |
   v
Normalisierter Dialogeingang
   |
   v
Agent Orchestrator
   |
   v
Antworttext
   |
   +----> Weboberfläche
   |
   +----> Text-to-Speech
               |
               v
          Audioausgabe
```

Mögliche lokale Komponenten:

- Whisper bzw. faster-whisper für Speech-to-Text.
- Piper für Text-to-Speech.
- Alternative Sprachmodelle können über Adapter ergänzt werden.

Die konkrete Modellwahl erfolgt anhand von Qualität, Geschwindigkeit und Ressourcenverbrauch auf der vorhandenen Hardware.

## 11. Datenmodell

Zentrale Datenbankobjekte:

| Entität | Zweck |
|---|---|
| User | Benutzer und Berechtigungen |
| Conversation | Gesprächsverlauf |
| Message | Einzelne Nachrichten |
| Agent | Agentenkonfiguration |
| Tool | Registrierte Funktionen |
| DataSource | Angeschlossene Datenquelle |
| Document | Dokumentmetadaten |
| DocumentChunk | Extrahierte Dokumentabschnitte |
| Embedding | Vektorrepräsentation |
| Project | Registriertes Softwareprojekt |
| ProjectSnapshot | Erfasster Projektzustand |
| Task | Interne Aufgaben |
| Workflow | Automatisierungsabläufe |
| Approval | Freigaben für Aktionen |
| AuditLog | Nachvollziehbare Aktionen |

Die Datenmodelle werden mit SQLAlchemy und Alembic umgesetzt.

## 12. API-Konzept

Vorgeschlagene API-Routen:

| Methode | Route | Funktion |
|---|---|---|
| POST | `/api/v1/chat` | Neue Nachricht |
| GET | `/api/v1/conversations` | Gespräche abrufen |
| GET | `/api/v1/conversations/{id}` | Gespräch anzeigen |
| POST | `/api/v1/speech/transcribe` | Audio transkribieren |
| POST | `/api/v1/speech/synthesize` | Sprache erzeugen |
| GET | `/api/v1/agents` | Agenten auflisten |
| POST | `/api/v1/agents/{id}/execute` | Agent ausführen |
| GET | `/api/v1/sources` | Datenquellen anzeigen |
| POST | `/api/v1/sources` | Datenquelle registrieren |
| GET | `/api/v1/projects` | Projekte auflisten |
| GET | `/api/v1/projects/{id}/status` | Projektstatus abrufen |
| POST | `/api/v1/knowledge/search` | Wissenssuche |
| GET | `/api/v1/tasks` | Aufgaben abrufen |
| POST | `/api/v1/tasks` | Aufgabe anlegen |
| GET | `/api/v1/workflows` | Automatisierungen anzeigen |

Für längere Antworten und laufende Verarbeitung wird Server-Sent Events (SSE) verwendet.

## 13. MCP-Integration

Hermann soll MCP sowohl als Client als auch perspektivisch als Server unterstützen.

**Als MCP-Client:**

- Externe MCP-Server anbinden.
- Werkzeuge anderer Systeme nutzen.
- Projektbezogene Tools integrieren.

**Als MCP-Server:**

- Hermann-Funktionen anderen Agenten bereitstellen.
- Projektwissen kontrolliert freigeben.
- Definierte Aktionen über standardisierte Tools anbieten.

Alle MCP-Aufrufe müssen durch das zentrale Berechtigungs- und Audit-System laufen.

## 14. Sicherheitskonzept

Sicherheit ist eine zentrale Architekturvorgabe.

### Berechtigungsstufen

| Stufe | Berechtigung |
|---|---|
| 1 | Lesen |
| 2 | Analysieren |
| 3 | Vorschläge erstellen |
| 4 | Änderungen vorbereiten |
| 5 | Änderungen nach Freigabe durchführen |
| 6 | Automatisierte Aktionen innerhalb definierter Grenzen |

### Grundregeln

- Lokale Dateien zunächst ausschließlich lesend einbinden.
- Schreibzugriffe nur auf explizit freigegebene Verzeichnisse.
- Keine unkontrollierten Shell-Aufrufe.
- Tool-Aufrufe serverseitig validieren.
- Berechtigungen nicht allein dem Sprachmodell überlassen.
- Kritische Aktionen benötigen eine explizite Freigabe.
- Jede ausgeführte Aktion wird protokolliert.
- Zugangsdaten verschlüsselt bzw. über sichere Secret-Verwaltung speichern.
- Externe KI-Dienste sind optional und standardmäßig deaktiviert.

## 15. Hardware und Modellbetrieb

Als vorhandene Entwicklungs- und Betriebsgrundlage ist eine NVIDIA-GPU mit 16 GB VRAM und 64 GB RAM bekannt.

Daraus ergibt sich folgende Strategie:

- Ollama als lokale Modelllaufzeit.
- Quantisierte Modelle passend zum verfügbaren VRAM.
- Unterschiedliche Modelle für unterschiedliche Aufgaben.
- Embedding-Modell unabhängig vom Chatmodell.
- Sprachmodelle separat hinsichtlich Performance testen.

Die endgültige Modellauswahl wird nicht ausschließlich nach Modellgröße getroffen, sondern anhand praktischer Tests mit deutschen Anfragen, Symfony-Code und Tool-Aufrufen.

---

# Teil C – Umsetzungsplan

## 16. Entwicklungsphasen

### Phase 1 – Technisches Fundament

- Python-Projekt einrichten.
- FastAPI aufsetzen.
- PostgreSQL und pgvector integrieren.
- Ollama anbinden.
- Erste Chat-API implementieren.
- Vue-Frontend erstellen.
- Containerbetrieb einrichten.

**Ergebnis:** Ein lokal nutzbarer KI-Chat mit Ollama.

### Phase 2 – Kommunikation und Sprache

- Mikrofonintegration.
- Speech-to-Text.
- Text-to-Speech.
- Gemeinsamer Dialogkern.
- Umschaltung zwischen Sprache und Texteingabe.
- Unterbrechung der Sprachausgabe.

**Ergebnis:** Hermann kann geschrieben und gesprochen werden.

### Phase 3 – Nextcloud-Anbindung

- CalDAV-Integration.
- Aufgabenverwaltung.
- CardDAV-Integration.
- WebDAV-Integration.
- Berechtigungskonzept.
- Termin- und Aufgabenassistent.

**Ergebnis:** Hermann kann persönliche Organisationsdaten verwalten.

### Phase 4 – Wissensassistent

- Lokale Verzeichnisse registrieren.
- Dokumentenparser integrieren.
- Indexierung implementieren.
- Embeddings und semantische Suche.
- Quellenangaben und Dokumentenreferenzen.
- Automatische Aktualisierung.

**Ergebnis:** Hermann kann Fragen zu persönlichen Dokumenten beantworten.

### Phase 5 – Coding Assistant

- Git-Repositories registrieren.
- Branches und Commits analysieren.
- Projektstrukturen erfassen.
- Composer- und Python-Abhängigkeiten untersuchen.
- Tests und Dokumentation auswerten.
- Projektstatus erstellen.
- Empfehlungen für nächste Schritte generieren.

**Ergebnis:** Hermann versteht die registrierten Entwicklungsprojekte.

### Phase 6 – Automatisierung

- Hintergrundjobs.
- Zeitgesteuerte Workflows.
- Regelbasierte Überwachung.
- Benachrichtigungen.
- Freigabeprozesse.
- Agentenübergreifende Aufgaben.

**Ergebnis:** Hermann kann definierte Aufgaben selbstständig erledigen.

---

# Teil D – Abnahmekriterien

## 17. Funktionale Abnahme

| ID | Kriterium | Abnahme |
|---|---|---|
| H-001 | Hermann kann über die Weboberfläche angesprochen werden. | Chat funktioniert |
| H-002 | Hermann kann Spracheingaben transkribieren. | Sprachtext korrekt erfasst |
| H-003 | Hermann kann Antworten vorlesen. | Audioausgabe funktioniert |
| H-004 | Hermann kann Nextcloud-Kalender lesen. | Termine werden korrekt angezeigt |
| H-005 | Hermann kann Aufgaben verwalten. | Aufgaben können erstellt und geändert werden |
| H-006 | Hermann kann Kontakte lesen. | CardDAV funktioniert |
| H-007 | Hermann kann lokale Dokumente durchsuchen. | Suchergebnisse mit Quellen |
| H-008 | Hermann kann Entwicklungsprojekte analysieren. | Projektstatus nachvollziehbar |
| H-009 | Hermann kann automatisierte Aufgaben ausführen. | Workflow erfolgreich |
| H-010 | Kritische Aktionen benötigen Freigabe. | Freigabe wird technisch erzwungen |

## 18. Qualitätskriterien

- Klare Modulgrenzen.
- Automatisierte Tests.
- Dokumentierte API.
- Nachvollziehbare Agentenentscheidungen.
- Keine unkontrollierten Schreibzugriffe.
- Reproduzierbare Installation.
- Erweiterbarkeit ohne grundlegende Architekturänderungen.

---

# Teil E – Offene Architekturentscheidungen

## 19. Noch festzulegende Punkte

| Thema | Aktueller Stand |
|---|---|
| Projektname | Hermann – festgelegt |
| Backend | Python / FastAPI – festgelegt |
| Agentenframework | Pydantic AI – vorgeschlagen |
| LLM-Laufzeit | Ollama – festgelegt |
| Frontend | Vue 3 / TypeScript – vorgeschlagen |
| Datenbank | PostgreSQL / pgvector – vorgeschlagen |
| Spracheingabe | Bestandteil der ersten Entwicklungsphasen – festgelegt |
| Nextcloud | CalDAV, WebDAV, CardDAV – festgelegt |
| MCP | Vorgesehen |
| Betriebsmodell | Noch offen |
| Authentifizierung | Technisch auszuarbeiten |
| Backup und Wiederherstellung | Technisch auszuarbeiten |

### Besonders wichtige Entscheidung: Betriebsmodell

Die Architektur soll lokale Dateizugriffe ermöglichen. Gleichzeitig kann ein zentraler Server den Zugriff über Smartphone und andere Geräte erleichtern.

Die endgültige Entscheidung zwischen rein lokalem Betrieb und zentral erreichbarer Serverarchitektur steht noch aus. Die Software soll deshalb so aufgebaut werden, dass die Betriebsform später nicht die gesamte Architektur verändert.

---

# 20. Zusammenfassung

Hermann wird als eigenständige, modulare und lokal orientierte KI-Agentenplattform entwickelt.

Der Schwerpunkt liegt auf vier Kernbereichen:

1. Persönliche Organisation über Nextcloud.
2. Wissensmanagement über lokale Dateien und Dokumente.
3. Technisches Verständnis und Überwachung von Softwareentwicklungsprojekten.
4. Natürliche Kommunikation per Tastatur und Sprache.

Die Architektur trennt Sprachverarbeitung, Agenten, Datenquellen, Wissensspeicher und Benutzeroberfläche voneinander.

Dadurch kann Hermann schrittweise erweitert werden, ohne dass die grundlegenden Komponenten neu entwickelt werden müssen.

**Leitgedanke: Hermann soll nicht einfach nur Fragen beantworten, sondern die persönlichen Informationen, Aufgaben und Entwicklungsprojekte seines Benutzers verstehen und bei deren Verwaltung unterstützen.**


