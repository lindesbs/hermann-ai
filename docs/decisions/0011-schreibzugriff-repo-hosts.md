# ADR-0011: Schreibzugriff auf GitHub/Forgejo (Issues anlegen und kommentieren)

Status: angenommen · Datum: 09.12.2026 · ergänzt ADR-0007 („Nur lesend“)

## Kontext
ADR-0007 beschränkt den Coding Assistant aufs Lesen. Der Benutzer möchte aus dem Chat heraus Issues anlegen und
Issues/Pull Requests kommentieren lassen („Leg im Projekt Hermann ein Issue an …“).

## Entscheidung
- **Nur zwei schreibende Aktionen:** Issue anlegen (`create_issue`) und kommentieren (`comment`) auf
  GitHub/Forgejo. Kein Schließen, Labeln, Mergen, Pushen; lokale Repos bleiben unverändert (ADR-0007 gilt weiter).
- **Immer über das Tool Gateway mit Freigabe:** Tools `create_repo_issue` und `comment_repo_issue`
  (`requires_approval=True`). Die Freigabe zeigt Ziel-Repo, Verbindung, Titel/Nummer und den Textanfang.
  Automatisch (ohne Freigabe) nur, wenn der Benutzer das Tool in den Tool-Berechtigungen (ADR-0008) auf `auto`
  stellt – und dann nur für Workflows, nie im Chat.
- **Der Agent schreibt nur auf ausdrücklichen Wunsch**, nie von sich aus (Regel im Orchestrator-Prompt).
- **Ziel per Projektname** (Tabelle `projects`, Verbindung + Repo) oder direkt per Verbindung + `besitzer/name`.
- **Eine Implementierung in `HttpRepoHost`**: Beide APIs haben dieselben Endpunkte
  (`POST /repos/{o}/{r}/issues`, `POST /repos/{o}/{r}/issues/{n}/comments`, gilt auch für PRs). Einziger
  Unterschied: Forgejo erwartet Label-IDs statt Namen → Override löst Namen über `/labels` auf (unbekannte Labels
  → Fehler mit vorhandenen Labels statt stillem Weglassen).
- **Lesen bleibt mit Nur-Lese-Tokens möglich.** Schreibrechte sind optional: GitHub fine-grained
  „Issues: Read and write“, Forgejo `write:issue`. 403 beim Schreiben → `RepoHostError` 409 „Keine
  Schreibberechtigung …“ mit dem fehlenden Recht. Schreibende Aufrufe werden nicht wiederholt und nicht gecacht.

## Konsequenzen
- Keine DB-Migration; die Tools erscheinen automatisch in den Tool-Berechtigungen der Automatisierung.
- Ein fehlgeschlagenes freigegebenes Tool endet mit Status `failed` und deutscher Meldung (Token nie enthalten).
- Weitere Hosts (GitLab) bräuchten eine eigene Implementierung des Protokolls.
