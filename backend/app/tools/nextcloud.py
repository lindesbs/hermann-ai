"""Nextcloud-Tools: Kalender, Aufgaben, Kontakte, Tages-/Wochenübersicht (Phase 3).

Fehler (keine Verbindung, Anmeldung, nicht erreichbar) kommen als NextcloudError mit deutscher Meldung;
das Gateway gibt sie dem Modell als „Fehler: …“ zurück, der Chat läuft weiter.
"""
from datetime import date, datetime, timedelta
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.integrations.nextcloud import NextcloudAuth, carddav, get_nextcloud_auth, map_error
from app.integrations.nextcloud import caldav_client as cal
from app.integrations.nextcloud.caldav_client import TZ, CalendarEvent, DateOrDateTime, Task, day_start, local
from app.tools import WEEKDAYS, ToolContext, ToolSpec

WHEN = "ISO-Format in Ortszeit Europe/Berlin: YYYY-MM-DD (nur Datum) oder YYYY-MM-DDTHH:MM"


# --- Formatierung ----------------------------------------------------------------------------------------------


def fmt_date(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]}, {d:%d.%m.%Y}"


def fmt_when(value: date | datetime) -> str:
    if isinstance(value, datetime):
        value = local(value)
        return f"{fmt_date(value)}, {value:%H:%M}"
    return fmt_date(value)


def fmt_span(start: date | datetime, end: date | datetime) -> str:
    """„Freitag, 11.12.2026, 14:00–15:00“, ganztägig „Freitag, 11.12.2026 (ganztägig)“, sonst „… bis …“."""
    if isinstance(start, datetime):
        start, end = local(start), local(end)
        if start.date() == end.date():
            return f"{fmt_date(start)}, {start:%H:%M}–{end:%H:%M}"
        return f"{fmt_when(start)} bis {fmt_when(end)}"
    return f"{fmt_date(start)} (ganztägig)" if start == end else f"{fmt_date(start)} bis {fmt_date(end)} (ganztägig)"


def fmt_event(e: CalendarEvent) -> str:
    text = f"- {fmt_span(e.start, e.end)}: {e.title}"
    if e.location:
        text += f" (Ort: {e.location})"
    return text + f" [Kalender: {e.calendar}]"


PRIORITY = {1: "hoch", 2: "hoch", 3: "hoch", 4: "hoch", 5: "mittel", 6: "niedrig", 7: "niedrig", 8: "niedrig",
            9: "niedrig"}


def is_overdue(t: Task, now: datetime) -> bool:
    if t.status != "open" or t.due is None:
        return False
    return local(t.due) < now if isinstance(t.due, datetime) else t.due < now.date()


def fmt_task(t: Task, now: datetime | None = None) -> str:
    now = now or datetime.now(TZ)
    parts = [f"- [{t.uid}] {t.title}"]
    if t.due is not None:
        parts.append(f"fällig {fmt_when(t.due)}" + (" – ÜBERFÄLLIG" if is_overdue(t, now) else ""))
    if t.priority:
        parts.append(f"Priorität {PRIORITY.get(t.priority, t.priority)}")
    if t.status == "completed":
        parts.append("erledigt" + (f" am {fmt_when(t.completed_at)}" if t.completed_at else ""))
    if t.description:
        parts.append(f"Notiz: {t.description}")
    return " | ".join(parts)


def _until(value: date | datetime) -> datetime:
    """Ende eines Zeitraums (exklusiv): ein reines Datum zählt einschließlich dieses Tages."""
    return local(value) if isinstance(value, datetime) else day_start(value + timedelta(days=1))


async def _auth(ctx: ToolContext) -> NextcloudAuth:
    return await get_nextcloud_auth(ctx.session)


# --- Kalender --------------------------------------------------------------------------------------------------


class GetEventsArgs(BaseModel):
    start: DateOrDateTime = Field(description=f"Beginn des Zeitraums, {WHEN}")
    end: DateOrDateTime = Field(description=f"Ende des Zeitraums, {WHEN}; ein reines Datum zählt einschließlich")
    include_birthdays: bool = Field(default=True, description="Geburtstage aus dem Adressbuch mit anzeigen")

    @model_validator(mode="after")
    def _check(self) -> Self:
        start = local(self.start) if isinstance(self.start, datetime) else day_start(self.start)
        if _until(self.end) <= start:
            raise ValueError("end muss nach start liegen")
        if _until(self.end) - start > timedelta(days=366):
            raise ValueError("Zeitraum höchstens ein Jahr")
        return self


async def _get_events(args: GetEventsArgs, ctx: ToolContext) -> str:
    start = local(args.start) if isinstance(args.start, datetime) else day_start(args.start)
    events = await cal.get_events(await _auth(ctx), start, _until(args.end), include_birthdays=args.include_birthdays)
    if not events:
        return "Keine Termine in diesem Zeitraum."
    return "\n".join(fmt_event(e) for e in events)


class CreateEventArgs(BaseModel):
    title: str = Field(min_length=1, max_length=200, description="Titel des Termins, z. B. „Zahnarzt“")
    start: DateOrDateTime = Field(description=f"Beginn, {WHEN}. Nur Datum = ganztägiger Termin")
    end: DateOrDateTime | None = Field(
        default=None, description="Ende (gleiches Format wie start; ganztägig: letzter Tag). Optional"
    )
    duration_minutes: int | None = Field(
        default=None, ge=1, le=14 * 24 * 60, description="Dauer in Minuten statt end. Ohne end/Dauer: 60 Minuten"
    )
    location: str | None = Field(default=None, max_length=500, description="Ort")
    description: str | None = Field(default=None, max_length=5000, description="Beschreibung")
    calendar: str | None = Field(default=None, max_length=200, description="Kalendername; leer = Standardkalender")

    @model_validator(mode="after")
    def _normalize(self) -> Self:
        """Ende festlegen (end ODER duration_minutes, sonst 60 min bzw. ein Tag); Zeiten in Europe/Berlin."""
        if self.end is not None and self.duration_minutes is not None:
            raise ValueError("Entweder end oder duration_minutes angeben, nicht beides")
        if isinstance(self.start, datetime):
            self.start = local(self.start)
            if self.end is None:
                self.end = self.start + timedelta(minutes=self.duration_minutes or 60)
            elif not isinstance(self.end, datetime):
                raise ValueError("end braucht eine Uhrzeit, wenn start eine Uhrzeit hat")
            self.end = local(self.end)
            if self.end <= self.start:
                raise ValueError("end muss nach start liegen")
        else:
            if self.duration_minutes is not None or isinstance(self.end, datetime):
                raise ValueError("Ganztägige Termine (start nur Datum) haben kein end mit Uhrzeit und keine Dauer")
            self.end = self.end or self.start
            if self.end < self.start:
                raise ValueError("end darf nicht vor start liegen")
        self.duration_minutes = None  # in end aufgegangen – Freigabe speichert die normalisierten Argumente
        return self


def _summarize_event(a: CreateEventArgs) -> str:
    kind = "Termin" if isinstance(a.start, datetime) else "Ganztägigen Termin"
    text = f"{kind} „{a.title}“ am {fmt_span(a.start, a.end)} anlegen"
    if a.location:
        text += f" (Ort: {a.location})"
    return text + (f" im Kalender „{a.calendar}“" if a.calendar else "") + "."


async def _create_event(args: CreateEventArgs, ctx: ToolContext) -> str:
    e = await cal.create_event(
        await _auth(ctx), args.title, args.start, args.end, location=args.location, description=args.description,
        calendar=args.calendar,
    )
    return f"Termin angelegt: {fmt_event(e)[2:]}"


# --- Aufgaben --------------------------------------------------------------------------------------------------


class ListTasksArgs(BaseModel):
    status: Literal["open", "completed", "all"] = Field(default="open", description="open, completed oder all")
    due_before: DateOrDateTime | None = Field(
        default=None, description=f"Nur Aufgaben, die bis dahin fällig sind (reines Datum: einschließlich), {WHEN}"
    )


async def _list_tasks(args: ListTasksArgs, ctx: ToolContext) -> str:
    due_before = _until(args.due_before) if args.due_before is not None else None
    tasks = await cal.list_tasks(await _auth(ctx), args.status, due_before)
    if not tasks:
        return "Keine passenden Aufgaben."
    return "\n".join(fmt_task(t) for t in tasks)


Priority = Field(default=None, ge=1, le=9, description="Priorität 1 (hoch) bis 9 (niedrig), 5 = mittel")


class CreateTaskArgs(BaseModel):
    title: str = Field(min_length=1, max_length=200, description="Titel der Aufgabe")
    due: DateOrDateTime | None = Field(default=None, description=f"Fälligkeit, {WHEN}")
    description: str | None = Field(default=None, max_length=5000, description="Beschreibung/Notiz")
    priority: int | None = Priority
    calendar: str | None = Field(default=None, max_length=200, description="Aufgabenliste; leer = Standardliste")


def _summarize_task(a: CreateTaskArgs) -> str:
    text = f"Aufgabe „{a.title}“ anlegen"
    if a.due is not None:
        text += f" (fällig {fmt_when(a.due)})"
    return text + "."


async def _create_task(args: CreateTaskArgs, ctx: ToolContext) -> str:
    t = await cal.create_task(
        await _auth(ctx), args.title, due=args.due, description=args.description, priority=args.priority,
        calendar=args.calendar,
    )
    return f"Aufgabe angelegt: {fmt_task(t)[2:]}"


class UpdateTaskArgs(BaseModel):
    uid: str = Field(min_length=1, max_length=500, description="UID der Aufgabe (aus list_tasks, in eckigen Klammern)")
    title: str | None = Field(default=None, min_length=1, max_length=200, description="Neuer Titel")
    due: DateOrDateTime | None = Field(default=None, description=f"Neue Fälligkeit, {WHEN}")
    description: str | None = Field(default=None, max_length=5000, description="Neue Beschreibung")
    status: Literal["open", "completed"] | None = Field(
        default=None, description="completed = erledigt, open = wieder offen"
    )
    priority: int | None = Priority

    @model_validator(mode="after")
    def _something(self) -> Self:
        if not self.model_dump(exclude={"uid"}, exclude_none=True):
            raise ValueError("Mindestens eine Änderung angeben (title, due, description, status oder priority)")
        return self


def _changes_text(a: UpdateTaskArgs) -> str:
    parts = []
    if a.status == "completed":
        parts.append("als erledigt markieren")
    elif a.status == "open":
        parts.append("wieder öffnen")
    if a.title:
        parts.append(f"Titel → „{a.title}“")
    if a.due is not None:
        parts.append(f"fällig → {fmt_when(a.due)}")
    if a.priority is not None:
        parts.append(f"Priorität → {PRIORITY[a.priority]}")
    if a.description is not None:
        parts.append("Beschreibung ändern")
    return ", ".join(parts)


async def _summarize_update(a: UpdateTaskArgs, ctx: ToolContext) -> str:
    """Mit aktuellem Titel aus Nextcloud, damit die Freigabe verständlich ist."""
    name = f"mit UID {a.uid}"
    try:
        tasks = await cal.list_tasks(await _auth(ctx), "all")
        name = next((f"„{t.title}“" for t in tasks if t.uid == a.uid), name + " (nicht gefunden)")
    except Exception:  # noqa: BLE001 – Zusammenfassung darf die Freigabe nicht verhindern
        name += " (Titel nicht abrufbar)"
    return f"Aufgabe {name}: {_changes_text(a)}."


async def _update_task(args: UpdateTaskArgs, ctx: ToolContext) -> str:
    changes = args.model_dump(exclude={"uid"}, exclude_none=True)
    if "due" in changes:
        changes["due"] = args.due  # date/datetime-Objekt statt JSON
    t = await cal.update_task(await _auth(ctx), args.uid, changes)
    return f"Aufgabe geändert: {fmt_task(t)[2:]}"


# --- Kontakte --------------------------------------------------------------------------------------------------


class SearchContactsArgs(BaseModel):
    query: str = Field(min_length=1, max_length=200, description="Name, E-Mail, Telefonnummer oder Firma")


async def _search_contacts(args: SearchContactsArgs, ctx: ToolContext) -> str:
    auth = await _auth(ctx)
    try:
        contacts = await carddav.search_contacts(auth, args.query, limit=10)
    except Exception as exc:
        raise map_error(exc, auth) from exc
    if not contacts:
        return f"Keine Kontakte zu „{args.query}“ gefunden."
    lines = []
    for c in contacts:
        parts = [c.full_name]
        if c.organization:
            parts.append(c.organization)
        if c.emails:
            parts.append("E-Mail: " + ", ".join(c.emails))
        if c.phones:
            parts.append("Telefon: " + ", ".join(c.phones))
        if c.addresses:
            parts.append("Adresse: " + "; ".join(c.addresses))
        if c.birthday:
            parts.append(f"Geburtstag: {c.birthday:%d.%m.%Y}")
        if c.note:
            parts.append(f"Notiz: {c.note}")
        lines.append("- " + " | ".join(parts))
    return "\n".join(lines)


# --- Übersicht -------------------------------------------------------------------------------------------------


class OverviewArgs(BaseModel):
    period: Literal["day", "week"] = Field(default="day", description="day = ein Tag, week = 7 Tage ab date")
    date: DateOrDateTime | None = Field(default=None, description="Erster Tag (YYYY-MM-DD); leer = heute")


async def _overview(args: OverviewArgs, ctx: ToolContext) -> str:
    now = datetime.now(TZ)
    first = args.date.date() if isinstance(args.date, datetime) else (args.date or now.date())
    days = 1 if args.period == "day" else 7
    start, end = day_start(first), day_start(first + timedelta(days=days))
    auth = await _auth(ctx)
    events = await cal.get_events(auth, start, end)
    tasks = await cal.list_tasks(auth, "open", end)  # fällig im Zeitraum oder überfällig
    head = fmt_date(first) if days == 1 else f"{fmt_date(first)} bis {fmt_date(first + timedelta(days=6))}"
    lines = [f"Übersicht {head}:", "", "Termine:"]
    lines += [fmt_event(e) for e in events] or ["- keine"]
    lines += ["", "Fällige und überfällige Aufgaben:"]
    lines += [fmt_task(t, now) for t in tasks] or ["- keine"]
    return "\n".join(lines)


TOOLS = [
    ToolSpec(
        name="get_calendar_events",
        description="Liest Termine aus dem Nextcloud-Kalender in einem Zeitraum (alle Kalender).",
        args_model=GetEventsArgs,
        execute=_get_events,
    ),
    ToolSpec(
        name="create_calendar_event",
        description=(
            "Legt einen Termin im Nextcloud-Kalender an. Erfordert Freigabe durch den Benutzer. "
            "Start nur als Datum = ganztägig. Ohne end/duration_minutes dauert der Termin 60 Minuten."
        ),
        args_model=CreateEventArgs,
        execute=_create_event,
        requires_approval=True,
        summarize=_summarize_event,
    ),
    ToolSpec(
        name="list_tasks",
        description="Listet Aufgaben (Nextcloud Tasks) mit UID, Fälligkeit und Priorität.",
        args_model=ListTasksArgs,
        execute=_list_tasks,
    ),
    ToolSpec(
        name="create_task",
        description="Legt eine Aufgabe in Nextcloud an. Erfordert Freigabe durch den Benutzer.",
        args_model=CreateTaskArgs,
        execute=_create_task,
        requires_approval=True,
        summarize=_summarize_task,
    ),
    ToolSpec(
        name="update_task",
        description=(
            "Ändert eine Aufgabe (per UID aus list_tasks): Titel, Fälligkeit, Beschreibung, Priorität oder "
            "Status (completed = erledigt). Erfordert Freigabe durch den Benutzer."
        ),
        args_model=UpdateTaskArgs,
        execute=_update_task,
        requires_approval=True,
        summarize=_summarize_update,
    ),
    ToolSpec(
        name="search_contacts",
        description="Sucht Kontakte in Nextcloud nach Name, E-Mail, Telefonnummer oder Firma.",
        args_model=SearchContactsArgs,
        execute=_search_contacts,
    ),
    ToolSpec(
        name="get_overview",
        description=(
            "Tages- oder Wochenübersicht: Termine sowie fällige und überfällige Aufgaben. "
            "Für Fragen wie „Was steht heute/morgen/diese Woche an?“."
        ),
        args_model=OverviewArgs,
        execute=_overview,
    ),
]
