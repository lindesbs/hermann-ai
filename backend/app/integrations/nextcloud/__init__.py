"""Nextcloud-Adapter (CalDAV, CardDAV, WebDAV). Zugangsdaten kommen aus der Connection-Tabelle (ADR-0005)."""
from dataclasses import dataclass


@dataclass(frozen=True)
class NextcloudAuth:
    base_url: str  # z. B. "http://127.0.0.1:8081" (ohne /remote.php/...)
    username: str
    password: str  # App-Passwort

    def dav_url(self, path: str = "") -> str:
        """URL unterhalb von /remote.php/dav/, z. B. dav_url("calendars/admin/")."""
        return f"{self.base_url.rstrip('/')}/remote.php/dav/{path.lstrip('/')}"
