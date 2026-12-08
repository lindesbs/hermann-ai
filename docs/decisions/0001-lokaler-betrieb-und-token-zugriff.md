# ADR-0001: Lokaler Betrieb mit Token-Zugriff

- **Status:** angenommen (08.12.2026)

## Kontext
Der PC des Benutzers hat die GPU; ein Netzwerkserver hätte keine. Hermann wird nur vom Benutzer selbst genutzt.

## Entscheidung
- Hermann läuft ausschließlich lokal; alle Dienste binden an `127.0.0.1`.
- Kein Login. Jeder API-Aufruf braucht `Authorization: Bearer <token>`.
- Tokens werden **nur lokal per CLI** erzeugt/widerrufen (`hermann token create|list|revoke`); es gibt keinen
  API-Endpunkt dafür. In der DB liegt nur der SHA-256-Hash.

## Konsequenzen
- Browser-Mikrofon funktioniert auf `localhost` ohne HTTPS.
- Das Frontend speichert das Token im Browser (`localStorage`); XSS könnte es auslesen – für Einzelplatz akzeptiert.
- Ein späterer Netzwerkserver braucht HTTPS; die Token-Prüfung kann bleiben.
