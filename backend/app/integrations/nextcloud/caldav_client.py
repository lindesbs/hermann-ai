"""CalDAV: Termine (VEVENT) und Aufgaben (VTODO) in Nextcloud.

Die caldav-Bibliothek wird synchron (niquests) in einem Thread benutzt – die Dual-Mode-Async-API ist noch jung.
Alle Zeiten werden in Europe/Berlin geliefert; naive Eingaben gelten als Europe/Berlin.
Ganztägige Termine: start/end sind `date`, end inklusiv (iCal speichert DTEND exklusiv).
Alle Fehler kommen als NextcloudError mit lesbarer Meldung.
"""
import asyncio
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

import caldav
import icalendar
from pydantic import BaseModel, BeforeValidator

from . import NextcloudAuth, NextcloudError, map_error

TZ = ZoneInfo("Europe/Berlin")
BIRTHDAY_CALENDAR = "contact_birthdays"


def _parse_when(value: Any) -> Any:
    """"2026-12-10" → date, alles andere ISO → datetime (pydantic würde beides als datetime lesen)."""
    if isinstance(value, str):
        value = value.strip()
        return date.fromisoformat(value) if len(value) == 10 else datetime.fromisoformat(value)
    return value


DateOrDateTime = Annotated[date | datetime, BeforeValidator(_parse_when)]


class CalendarEvent(BaseModel):
    uid: str
    title: str
    start: datetime | date
    end: datetime | date  # ganztägig: letzter Tag (inklusiv)
    all_day: bool
    location: str | None = None
    description: str | None = None
    calendar: str


class Task(BaseModel):
    uid: str
    title: str
    description: str | None = None
    due: datetime | date | None = None
    status: Literal["open", "completed"]
    priority: int | None = None  # 1 (hoch) … 9 (niedrig)
    completed_at: datetime | None = None
    calendar: str


# --- Hilfsfunktionen -------------------------------------------------------------------------------------------


def local(value: datetime | date) -> datetime | date:
    """datetime → Europe/Berlin (naiv = Europe/Berlin); date bleibt date."""
    if isinstance(value, datetime):
        return value.replace(tzinfo=TZ) if value.tzinfo is None else value.astimezone(TZ)
    return value


def day_start(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=TZ)


def _sort_key(value: datetime | date | None) -> datetime:
    if value is None:
        return datetime.max.replace(tzinfo=UTC)
    return local(value) if isinstance(value, datetime) else day_start(value)


def _client(auth: NextcloudAuth) -> caldav.DAVClient:
    return caldav.DAVClient(url=auth.dav_url(), username=auth.username, password=auth.password, timeout=20)


async def _call[T](auth: NextcloudAuth, fn: Callable[..., T], *args: Any) -> T:
    def run() -> T:
        with _client(auth) as client:
            return fn(client, *args)

    try:
        return await asyncio.to_thread(run)
    except Exception as exc:
        raise map_error(exc, auth) from exc


def _slug(cal: caldav.Calendar) -> str:
    return str(cal.url).rstrip("/").rsplit("/", 1)[-1]


def _name(cal: caldav.Calendar) -> str:
    return cal.get_display_name() or _slug(cal)


def _calendars(client: caldav.DAVClient, component: str, name: str | None = None) -> list[caldav.Calendar]:
    """Kalender, die `component` (VEVENT/VTODO) unterstützen; optional per Anzeigename oder URL-Teil gefiltert."""
    cals = [c for c in client.get_calendars() if component in c.get_supported_components()]
    if name:
        wanted = name.strip().casefold()
        cals = [c for c in cals if wanted in (_name(c).casefold(), _slug(c).casefold())]
        if not cals:
            raise NextcloudError(f"Kalender „{name}“ nicht gefunden.", 404)
    return cals


def _write_calendar(client: caldav.DAVClient, component: str, name: str | None) -> caldav.Calendar:
    cals = [c for c in _calendars(client, component, name) if _slug(c) != BIRTHDAY_CALENDAR]
    if not cals:
        what = "Termine" if component == "VEVENT" else "Aufgaben"
        raise NextcloudError(f"In Nextcloud gibt es keinen Kalender für {what}.", 409)
    return cals[0]


def _ical(component: icalendar.Component) -> str:
    cal = icalendar.Calendar()
    cal.add("prodid", "-//Hermann//DE")
    cal.add("version", "2.0")
    cal.add_component(component)
    cal.add_missing_timezones()
    return cal.to_ical().decode()


def _text(comp: icalendar.Component, key: str) -> str | None:
    value = comp.get(key)
    return str(value) if value not in (None, "") else None


# --- Termine ---------------------------------------------------------------------------------------------------


def _event(comp: icalendar.Component, calendar: str) -> CalendarEvent:
    start = comp.decoded("dtstart")
    all_day = not isinstance(start, datetime)
    if "dtend" in comp:
        end = comp.decoded("dtend")
    elif "duration" in comp:
        end = start + comp.decoded("duration")
    else:
        end = start + timedelta(days=1) if all_day else start
    if all_day:
        end = max(start, end - timedelta(days=1))  # DTEND exklusiv → letzter Tag
    return CalendarEvent(
        uid=str(comp.get("uid", "")), title=_text(comp, "summary") or "(ohne Titel)", start=local(start),
        end=local(end), all_day=all_day, location=_text(comp, "location"),
        description=_text(comp, "description"), calendar=calendar,
    )


async def get_events(
    auth: NextcloudAuth, start: datetime, end: datetime, calendar: str | None = None, include_birthdays: bool = True
) -> list[CalendarEvent]:
    """Termine, die sich mit [start, end) überschneiden; Serientermine werden expandiert."""

    def run(client: caldav.DAVClient) -> list[CalendarEvent]:
        result = []
        for cal in _calendars(client, "VEVENT", calendar):
            if not include_birthdays and _slug(cal) == BIRTHDAY_CALENDAR:
                continue
            for obj in cal.search(start=local(start), end=local(end), event=True, expand=True):
                result.append(_event(obj.get_icalendar_component(), _name(cal)))
        return sorted(result, key=lambda e: _sort_key(e.start))

    return await _call(auth, run)


async def create_event(
    auth: NextcloudAuth, title: str, start: datetime | date, end: datetime | date, *, location: str | None = None,
    description: str | None = None, calendar: str | None = None,
) -> CalendarEvent:
    """Legt einen Termin an. start/end beide date (ganztägig, end inklusiv) oder beide datetime."""
    all_day = not isinstance(start, datetime)
    if all_day == isinstance(end, datetime):
        raise ValueError("Beginn und Ende müssen beide ein Datum oder beide ein Zeitpunkt sein.")
    start, end = local(start), local(end)
    if end < start or (not all_day and end == start):
        raise ValueError("Das Ende muss nach dem Beginn liegen.")
    comp = icalendar.Event()
    comp.add("uid", str(uuid.uuid4()))
    comp.add("dtstamp", datetime.now(UTC))
    comp.add("summary", title)
    comp.add("dtstart", start)
    comp.add("dtend", end + timedelta(days=1) if all_day else end)
    if location:
        comp.add("location", location)
    if description:
        comp.add("description", description)

    def run(client: caldav.DAVClient) -> CalendarEvent:
        cal = _write_calendar(client, "VEVENT", calendar)
        cal.add_event(_ical(comp))
        return _event(comp, _name(cal))

    return await _call(auth, run)


# --- Aufgaben --------------------------------------------------------------------------------------------------


def _task(comp: icalendar.Component, calendar: str) -> Task:
    due = comp.decoded("due") if "due" in comp else None
    completed = comp.decoded("completed") if "completed" in comp else None
    status = str(comp.get("status", "")).upper()
    priority = int(comp.get("priority", 0)) or None
    return Task(
        uid=str(comp.get("uid", "")), title=_text(comp, "summary") or "(ohne Titel)",
        description=_text(comp, "description"), due=local(due) if due is not None else None,
        status="completed" if status == "COMPLETED" or completed else "open", priority=priority,
        completed_at=local(completed) if isinstance(completed, datetime) else None, calendar=calendar,
    )


async def list_tasks(
    auth: NextcloudAuth, status: Literal["open", "completed", "all"] = "open",
    due_before: datetime | date | None = None, calendar: str | None = None,
) -> list[Task]:
    """Aufgaben aller Aufgabenkalender, sortiert nach Fälligkeit (ohne Fälligkeit zuletzt). Abgesagte fehlen."""
    limit = _sort_key(due_before) if due_before is not None else None

    def run(client: caldav.DAVClient) -> list[Task]:
        result = []
        for cal in _calendars(client, "VTODO", calendar):
            for obj in cal.get_todos(include_completed=status != "open"):
                comp = obj.get_icalendar_component()
                if str(comp.get("status", "")).upper() == "CANCELLED":
                    continue
                task = _task(comp, _name(cal))
                if status != "all" and task.status != status:
                    continue
                if limit is not None and (task.due is None or _sort_key(task.due) >= limit):
                    continue
                result.append(task)
        return sorted(result, key=lambda t: (_sort_key(t.due), t.priority or 10, t.title.casefold()))

    return await _call(auth, run)


def _set(comp: icalendar.Component, key: str, value: Any) -> None:
    comp.pop(key, None)
    if value is not None and value != "":
        comp.add(key, value)


async def create_task(
    auth: NextcloudAuth, title: str, *, due: datetime | date | None = None, description: str | None = None,
    priority: int | None = None, calendar: str | None = None,
) -> Task:
    comp = icalendar.Todo()
    comp.add("uid", str(uuid.uuid4()))
    comp.add("dtstamp", datetime.now(UTC))
    comp.add("summary", title)
    comp.add("status", "NEEDS-ACTION")
    _set(comp, "due", local(due) if due is not None else None)
    _set(comp, "description", description)
    _set(comp, "priority", priority or None)

    def run(client: caldav.DAVClient) -> Task:
        cal = _write_calendar(client, "VTODO", calendar)
        cal.add_todo(_ical(comp))
        return _task(comp, _name(cal))

    return await _call(auth, run)


async def update_task(auth: NextcloudAuth, uid: str, changes: dict[str, Any]) -> Task:
    """changes: title, due, description, priority (None = entfernen) und status ("open"|"completed")."""

    def run(client: caldav.DAVClient) -> Task:
        for cal in _calendars(client, "VTODO"):
            try:
                todo = cal.get_todo_by_uid(uid)
            except caldav.error.NotFoundError:
                continue
            with todo.edit_icalendar_component() as comp:
                if changes.get("title"):
                    _set(comp, "summary", changes["title"])
                if "due" in changes:
                    _set(comp, "due", local(changes["due"]) if changes["due"] is not None else None)
                if "description" in changes:
                    _set(comp, "description", changes["description"])
                if "priority" in changes:
                    _set(comp, "priority", changes["priority"] or None)
            if changes.get("status") == "completed":
                todo.complete()  # setzt STATUS, COMPLETED, PERCENT-COMPLETE und speichert
            elif changes.get("status") == "open":
                todo.uncomplete()
            else:
                todo.save()
            return _task(todo.get_icalendar_component(), _name(cal))
        raise NextcloudError(f"Aufgabe {uid} nicht gefunden.", 404)

    return await _call(auth, run)


async def check(auth: NextcloudAuth) -> int:
    """Verbindungstest: Anzahl der Kalender. Wirft NextcloudError."""
    return await _call(auth, lambda client: len(client.get_calendars()))
