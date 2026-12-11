# ADR-0010: Benachrichtigungskanäle (E-Mail, Nextcloud)

Status: angenommen · Datum: 09.12.2026

## Kontext
Phase 6 (ADR-0008) zeigt Benachrichtigungen nur in der Weboberfläche. Wer Hermann nicht offen hat, verpasst
Hinweise und Freigaben. Gewünscht: optional zusätzlich per E-Mail und über Nextcloud.

## Entscheidung
- **Zwei feste Kanäle** `email` und `nextcloud` (Tabelle `notification_channels`, ein Eintrag je Kanal): aktiv,
  Mindest-Stufe (`info` = alle, `warning` = nur Warnungen), Einstellungen (JSONB). Das SMTP-Passwort wird wie bei
  Verbindungen Fernet-verschlüsselt gespeichert und nie zurückgegeben.
- **E-Mail mit `smtplib`** aus der Standardbibliothek in `asyncio.to_thread` (keine neue Abhängigkeit;
  `aiosmtplib` ist nicht installiert). STARTTLS, SSL/TLS oder unverschlüsselt (nur lokales Netz), Zertifikat wird
  geprüft.
- **Nextcloud: Talk-Nachricht als Standard.** Geprüft gegen die Testinstanz (Nextcloud 34, Talk 24):
  - `POST /ocs/v2.php/apps/notifications/api/v2/admin_notifications/{userId}` erzeugt eine echte
    Nextcloud-Benachrichtigung, liefert für normale Benutzer aber 403 „Logged in account must be an admin“.
    Hermann bietet das als Option „Nextcloud-Benachrichtigung (nur mit Administrator-Konto)“ an.
  - Talk funktioniert für normale Benutzer: `POST /ocs/v2.php/apps/spreed/api/v4/room` mit `roomType=1` und
    `invite=<Empfänger>` legt das 1:1-Gespräch an bzw. liefert das vorhandene, danach
    `POST /ocs/v2.php/apps/spreed/api/v1/chat/{token}`. Der Empfänger bekommt eine Push-/Web-Benachrichtigung.
  - **Einschränkung:** Talk kann nicht an das eigene Konto schreiben (403), und eigene Nachrichten lösen keine
    Benachrichtigung aus. Für Talk braucht Hermann daher ein eigenes Nextcloud-Konto (Verbindung), Empfänger ist
    der Benutzer. Talk muss installiert sein.
- **Zustellung im Worker als eigener Job** `deliver_notifications(ids)`, eingereiht nach einem Workflow-Lauf. Der
  Lauf ist da schon abgeschlossen; Zustellfehler landen in `notifications.delivery_error` (sichtbar in der Glocke)
  und im Log. Die Benachrichtigung in der Weboberfläche bleibt immer erhalten. Kein automatischer Wiederholversuch.
- **Freigaben:** Benachrichtigungen mit `approval_id` bekommen den Hinweis, in der Weboberfläche (Glocke)
  freizugeben; mit `HERMANN_WEB_URL` inklusive Adresse. Freigeben per E-Mail/Talk ist bewusst nicht möglich.
- Zustellung ist kein Tool und läuft nicht über das Tool Gateway: sie schreibt nur an vom Benutzer selbst
  eingerichtete Empfänger und enthält nur Texte, die ohnehin als Benachrichtigung entstehen.

## Konsequenzen
- Migration `0007`, neue Einstellung `HERMANN_WEB_URL` (optional).
- Gehen Zustellungen verloren (Worker/Redis aus), bleibt nur die Benachrichtigung in der Weboberfläche.
