# Alpha-Checkliste: Durchklicken im Browser

Die Nummern entsprechen den automatisierten Tests in `frontend/e2e/` (Playwright). Jeder Punkt wurde
dort vorab durchgespielt. Beim Durchklicken geht es um das, was ein Test nicht sieht: Ist es verständlich,
fühlt es sich flüssig an, stimmen Texte und Darstellung?

Was auffällt, einfach als Liste notieren (Nummer + was passiert ist).

## Vorbereitung

```bash
./dev.sh                                        # startet Postgres, Backend und Frontend
cd backend && uv run hermann token create mein-pc   # Token einmalig anlegen, wird nur einmal angezeigt
```

Dann http://127.0.0.1:5173 öffnen. Für Abschnitt 3 bis 8 braucht es eine Nextcloud, für 5.2 ein
Forgejo oder GitHub. Die Testinstanzen startet `podman compose --profile test up -d nextcloud-test forgejo-test`
(Nextcloud: http://127.0.0.1:8081, Forgejo: http://127.0.0.1:3001; Zugangsdaten in `backend/.env.nctest` und `.env.fjtest`).

Automatisiert prüfen (Stack muss laufen): `cd frontend && npm run e2e`. Der Lauf räumt danach alles weg,
was er angelegt hat (Namen beginnen mit „E2E“ oder „e2e-“).

## 0 Anmeldung

- [ ] 0.1 Ohne Token erscheint der Token-Dialog. Token einfügen → Chat ist nutzbar.
      „Abmelden“ oben rechts → Dialog erscheint wieder. Ein falsches Token wird mit
      „Das gespeicherte Token wurde vom Server abgelehnt.“ abgewiesen.

## 1 Chat

- [ ] 1.1 Modus „Schnell“, eine einfache Frage stellen. Die Antwort erscheint Stück für Stück, die Adresse wechselt auf `/c/…`.
      Seite neu laden: der Verlauf ist noch da.
- [ ] 1.2 Modus „Gründlich“: eine Rechenfrage, dann eine Folgefrage, die sich auf die erste bezieht. Hermann kennt den Zusammenhang.
- [ ] 1.3 Eine lange Antwort anfordern und mit „■ Stopp“ abbrechen.
- [ ] 1.4 Links: neues Gespräch, zwischen Gesprächen wechseln, ein Gespräch löschen.

## 2 Gedächtnis

- [ ] 2.1 Im Chat sagen „Merk dir: Mein Hund heißt Bello.“ Unter der Antwort erscheint ein Hinweis mit Link ins Gedächtnis.
      In einem neuen Gespräch fragen „Wie heißt mein Hund?“
- [ ] 2.2 Gedächtnis: Eintrag von Hand anlegen (leer speichern zeigt die Pflichtfelder), bearbeiten, mit Schlagwort versehen,
      nach Schlagwort und Kategorie filtern, über die Suche finden.
      Export als Markdown und als JSON herunterladen, Eintrag löschen.

## 3 Verbindungen (Einstellungen)

- [ ] 3.1 Nextcloud-Verbindung mit falschem Passwort anlegen → Karte zeigt „Fehler“ mit Begründung.
      Bearbeiten, richtiges App-Passwort eintragen → „Verbunden“. „Prüfen“ aktualisiert „Zuletzt geprüft“.
- [ ] 3.2 Forgejo- oder GitHub-Verbindung mit Token → „Verbunden“, der Benutzername wird angezeigt.
- [ ] 3.3 Leer speichern zeigt die Pflichtfelder; ein doppelter Name wird abgelehnt; eine Verbindung entfernen.
- [ ] 3.4 Nextcloud „Im Browser anmelden“: neuer Tab, dort anmelden und „Zugriff gewähren“ → Dialog zeigt
      „Angemeldet als …“, Speichern → „Verbunden“; in Nextcloud steht unter Sicherheit ein Gerät „Hermann“.

## 4 Wissen

- [ ] 4.1 Lokalen Ordner als Quelle hinzufügen → Status wechselt auf „Bereit“, Anzahl Dokumente stimmt.
      „▸ Dokumente“ aufklappen, ein Dokument öffnet sich in einem neuen Tab.
- [ ] 4.2 Suche: ein Begriff aus einem Dokument findet die passende Stelle; Treffer öffnet das Dokument.
- [ ] 4.3 Im Chat nach etwas aus den Dokumenten fragen → Antwort mit Abschnitt „Quellen“, Quelle lässt sich öffnen.
- [ ] 4.4 Nextcloud-Ordner als Quelle (Verbindung aus 3.1) → wird indexiert und ist durchsuchbar.
- [ ] 4.5 Quelle bearbeiten (Muster, Aktiv an/aus), „Neu indexieren“, „Vollständig neu aufbauen“, entfernen.

## 5 Projekte

- [ ] 5.1 Lokales Git-Repository (z. B. dieses hier) hinzufügen → „Bereit“. Detailansicht: Branch und Commits, Stack,
      Abhängigkeiten, „Jetzt synchronisieren“, Verlauf.
- [ ] 5.2 Repository über die Forgejo/GitHub-Verbindung auswählen → offene Issues erscheinen, Reiter „Pull Requests“.
- [ ] 5.3 Filter und Sortierung der Projektliste; „Im Chat fragen“ füllt die Frage ins Eingabefeld (wird nicht automatisch gesendet).
- [ ] 5.4 Projekt bearbeiten und entfernen.

## 6 Freigaben

- [ ] 6.1 Im Chat: „Lege in Nextcloud eine Aufgabe … an.“ → Karte „Freigabe erforderlich“, oben „Freigaben“ zeigt sie.
      „Freigeben“ → Aufgabe existiert in Nextcloud.
- [ ] 6.2 Dasselbe mit „Ablehnen“ → nichts wird angelegt, die Freigabe verschwindet aus der Liste oben.

## 7 Automatisierung

- [ ] 7.1 Workflow „Tägliche Kalenderübersicht“ anlegen. Unter dem Zeitplan steht eine lesbare Vorschau („täglich 07:00“),
      ein ungültiger Zeitplan wird abgewiesen. Nächster Lauf wird angezeigt.
- [ ] 7.2 „Jetzt ausführen“ → „Erfolgreich“, Verlauf zeigt den Lauf, die Glocke oben zeigt eine neue Benachrichtigung.
- [ ] 7.3 Workflow bearbeiten, deaktivieren (bleibt nach Neuladen inaktiv), entfernen.

## 8 Benachrichtigungen

- [ ] 8.1 Glocke: „Alle gelesen“, einzelne Benachrichtigung löschen.
- [ ] 8.2 Einstellungen → Benachrichtigungen → E-Mail: SMTP-Daten eintragen, speichern, „Testnachricht senden“ → Mail kommt an.
- [ ] 8.3 Nextcloud-Kanal: Verbindung wählen, Zustellung wählen, Testnachricht → erscheint in Nextcloud.
- [ ] 8.4 Kanäle wieder deaktivieren (oder aktiv lassen, wenn gewünscht).

## 9 MCP-Server

- [ ] 9.1 MCP-Server hinzufügen (z. B. Programm `backend/.venv/bin/python`, Argument `backend/tests/mcp_test_server.py`,
      Variable `TEST_SECRET=…`) → „Verbunden“, Werkzeuge werden gelistet, der Variablenwert wird nicht angezeigt.
- [ ] 9.2 Im Chat das Werkzeug benutzen lassen → zuerst Freigabe. Werkzeug in den Einstellungen anhaken → nächstes Mal ohne Freigabe.
- [ ] 9.3 „Prüfen“, mit falschem Befehl bearbeiten → „Fehler“ mit Meldung, entfernen.

## 10 Sprache

- [ ] 10.1 Einstellungen → Sprache: Stimmen werden gelistet, Auswahl bleibt nach Neuladen erhalten.
- [ ] 10.2 Mikrofon-Knopf klicken, sprechen, nochmal klicken (oder gedrückt halten) → Text wird erkannt und gesendet,
      die Antwort wird vorgelesen. „■ Vorlesen stoppen“ bricht ab.
- [ ] 10.3 „Antworten vorlesen“ aus → Spracheingabe funktioniert, nichts wird vorgelesen.

## Rückmeldung

Pro Auffälligkeit: Nummer, was du gemacht hast, was passiert ist, was du erwartet hättest. Ein Screenshot hilft.
