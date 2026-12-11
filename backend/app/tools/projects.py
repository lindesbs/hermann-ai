"""Projekt-Tools (Phase 5): lesend, ohne Freigabe. Daten aus dem jeweils letzten Snapshot (Abgleich im Worker).
Dazu Issues anlegen/kommentieren auf GitHub/Forgejo – nur mit Freigabe (ADR-0011)."""
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from app.integrations.repohost import RepoHostError, get_repo_host
from app.models import Project, ProjectSnapshot
from app.services import projects
from app.services.projects.snapshot import stale_info
from app.tools import NoArgs, ToolContext, ToolSpec

TZ = ZoneInfo("Europe/Berlin")
MAX_ITEMS = 20
NOT_ANALYZED = "noch nicht analysiert (Abgleich läuft oder steht aus)"
PROJECT = Field(min_length=1, max_length=100, description="Projektname (Groß-/Kleinschreibung egal)")


def _date(value: str | datetime | None) -> str:
    if not value:
        return "unbekannt"
    dt = datetime.fromisoformat(value) if isinstance(value, str) else value
    return f"{dt.astimezone(TZ):%d.%m.%Y}"


class ProjectArgs(BaseModel):
    project: str = PROJECT


class OptionalProjectArgs(BaseModel):
    project: str | None = Field(default=None, max_length=100, description="Optional: Projektname; leer = alle")


class StaleArgs(BaseModel):
    days: int = Field(default=30, ge=1, le=3650, description="Tage ohne Commit")


class HistoryArgs(BaseModel):
    project: str = PROJECT
    days: int = Field(default=90, ge=1, le=3650, description="Zeitraum in Tagen")


async def _resolve(ctx: ToolContext, name: str | None) -> list[Project] | str:
    if name:
        found = await projects.find_project(ctx.session, name)
        return [found] if isinstance(found, Project) else found
    found = list(await ctx.session.scalars(select(Project).order_by(Project.name)))
    return found or "Es sind noch keine Projekte registriert."


def _sync_note(p: Project) -> str:
    if p.sync_status == "error" and p.sync_error:
        return f" [Abgleich teilweise fehlgeschlagen: {p.sync_error[:300]}]"
    if p.sync_status == "rate_limited":
        return " [Abgleich wegen API-Rate-Limit abgebrochen]"
    return ""


async def _list_projects(_: NoArgs, ctx: ToolContext) -> str:
    items = await _resolve(ctx, None)
    if isinstance(items, str):
        return items
    latest = await projects.latest_snapshots(ctx.session)
    lines = []
    for p in items:
        s = latest.get(p.id)
        where = ", ".join(x for x in (p.local_path and "lokal", p.repo and f"{p.connection}:{p.repo}") if x)
        lines.append(f"- {p.name} ({where}): " + (f"{s.summary} (Stand {_date(s.created_at)})" if s else NOT_ANALYZED)
                     + _sync_note(p))
    return "\n".join(lines)


def _status_text(p: Project, s: ProjectSnapshot) -> str:
    d = s.data
    lines = [f"Projekt {p.name} – Stand {_date(s.created_at)}" + _sync_note(p), f"Kurzfassung: {s.summary}"]
    if p.description:
        lines.append(f"Beschreibung: {p.description}")
    if git := d.get("git"):
        if head := git.get("head_commit"):
            lines.append(f"HEAD: {git.get('head_branch') or 'losgelöst'} – „{head['message']}“ von {head['author']} "
                         f"am {_date(head['date'])}")
        lines.append(f"Commits in 30 Tagen: {git['commits_30d']}; letzter Commit: {_date(git['last_commit_at'])}")
        others = [b for b in git.get("branches") or [] if b["name"] != p.default_branch]
        if others:
            lines.append(f"Weitere Branches (gegenüber {p.default_branch}): " + "; ".join(
                f"{b['name']} +{b['ahead']}/-{b['behind']} (zuletzt {_date(b['last_commit_date'])})"
                for b in others[:10]))
        if (u := git.get("uncommitted")) and (u["modified"] or u["untracked"]):
            lines.append(f"Nicht committet: {u['modified']} geänderte, {u['untracked']} neue Dateien: "
                         + ", ".join(u["files"][:10]) + (" …" if len(u["files"]) > 10 else ""))
    if remote := d.get("remote"):
        lines.append(f"Offen: {remote['open_issues']} Issues, {remote['open_prs']} Pull Requests")
        if ci := remote.get("ci"):
            lines.append(f"CI ({ci['ref']}): {ci['state']}" + (f" – {', '.join(ci['details'][:5])}"
                                                                 if ci.get("details") else ""))
        if rel := remote.get("latest_release"):
            lines.append(f"Letztes Release: {rel['tag']} ({_date(rel.get('published_at'))})")
    if stack := d.get("stack"):
        parts = [f"Sprachen: {', '.join(stack['languages']) or 'unbekannt'}"]
        if c := stack.get("composer"):
            parts.append(f"Composer-Paket {c.get('name') or '?'} (PHP {c.get('php') or '?'}, "
                         f"{len(c.get('require') or {})} Abhängigkeiten)")
        if sf := stack.get("symfony"):
            parts.append(f"Symfony {sf.get('version') or '?'} mit {len(sf['bundles'])} Bundles")
        if ct := stack.get("contao"):
            tables = ", ".join(f"{t['table']} ({t['fields']} Felder)" for t in ct["dca_tables"][:15])
            parts.append(f"Contao {ct.get('version') or '?'}" + (f", DCA-Tabellen: {tables}" if tables else ""))
        if py := stack.get("pyproject"):
            parts.append(f"Python-Paket {py.get('name') or '?'} ({len(py['dependencies'])} Abhängigkeiten)")
        lines.append("Stack: " + "; ".join(parts))
    if (deps := d.get("dependencies")) and deps.get("outdated"):
        counts = {sev: sum(1 for x in deps["outdated"] if x["severity"] == sev) for sev in ("major", "minor", "patch")}
        lines.append(f"Veraltete Abhängigkeiten: {len(deps['outdated'])} (Major {counts['major']}, Minor "
                     f"{counts['minor']}, Patch {counts['patch']}) – Details mit get_outdated_dependencies")
    if d.get("stale"):
        lines.append(f"Seit {d['stale_days']} Tagen kein Commit (lange nicht verändert).")
    if p.knowledge_source_id:
        lines.append(f"Projektdokumentation/ADRs: knowledge_search mit source=„{p.name}“.")
    return "\n".join(lines)


async def _get_project_status(args: ProjectArgs, ctx: ToolContext) -> str:
    found = await _resolve(ctx, args.project)
    if isinstance(found, str):
        return found
    p = found[0]
    s = (await projects.latest_snapshots(ctx.session, [p.id])).get(p.id)
    return _status_text(p, s) if s else f"Projekt {p.name}: {NOT_ANALYZED}.{_sync_note(p)}"


async def _get_open_items(args: OptionalProjectArgs, ctx: ToolContext) -> str:
    found = await _resolve(ctx, args.project)
    if isinstance(found, str):
        return found
    latest = await projects.latest_snapshots(ctx.session, [p.id for p in found])
    blocks = []
    for p in found:
        s = latest.get(p.id)
        if s is None:
            blocks.append(f"{p.name}: {NOT_ANALYZED}")
            continue
        lines = [f"{p.name}:"]
        remote = s.data.get("remote")
        if remote is None:
            lines.append("  Kein Remote-Repo angebunden (keine Issues/PRs).")
        else:
            items = remote.get("items") or []
            for i in items[:MAX_ITEMS]:
                kind = "PR" if i["kind"] == "pr" else "Issue"
                labels = f" [{', '.join(i['labels'])}]" if i.get("labels") else ""
                lines.append(f"  - {kind} #{i['number']}: {i['title']}{labels}"
                             f"{' (Entwurf)' if i.get('draft') else ''}, aktualisiert {_date(i['updated_at'])}")
            if not items:
                lines.append("  Keine offenen Issues oder Pull Requests.")
            elif len(items) > MAX_ITEMS:
                lines.append(f"  … und {len(items) - MAX_ITEMS} weitere")
        if (u := (s.data.get("git") or {}).get("uncommitted")) and (u["modified"] or u["untracked"]):
            lines.append(f"  Nicht committete Änderungen: {u['modified']} geändert, {u['untracked']} neu")
        blocks.append("\n".join(lines))
    return "\n".join(blocks)


async def _get_outdated_dependencies(args: OptionalProjectArgs, ctx: ToolContext) -> str:
    found = await _resolve(ctx, args.project)
    if isinstance(found, str):
        return found
    latest = await projects.latest_snapshots(ctx.session, [p.id for p in found])
    blocks = []
    for p in found:
        s = latest.get(p.id)
        deps = (s.data.get("dependencies") if s else None) or {}
        if s is None:
            blocks.append(f"{p.name}: {NOT_ANALYZED}")
        elif deps.get("outdated") is None:
            blocks.append(f"{p.name}: keine Abhängigkeiten geprüft (keine composer.json/pyproject.toml gefunden)")
        elif not deps["outdated"]:
            blocks.append(f"{p.name}: alle geprüften direkten Abhängigkeiten sind aktuell (Stand {_date(deps['checked_at'])})")
        else:
            lines = [f"{p.name} (Stand {_date(deps['checked_at'])}):"]
            lines += [f"  - {x['name']} ({x['ecosystem']}): {x['current']} → {x['latest']} ({x['severity']})"
                      for x in deps["outdated"][:30]]
            if len(deps["outdated"]) > 30:
                lines.append(f"  … und {len(deps['outdated']) - 30} weitere")
            blocks.append("\n".join(lines))
        if deps.get("error"):
            blocks.append(f"  Hinweis: {deps['error']}")
    return "\n".join(blocks)


async def _find_stale_projects(args: StaleArgs, ctx: ToolContext) -> str:
    found = await _resolve(ctx, None)
    if isinstance(found, str):
        return found
    latest = await projects.latest_snapshots(ctx.session)
    stale, active, unknown = [], [], []
    for p in found:
        last = ((latest[p.id].data.get("git") or {}).get("last_commit_at")) if p.id in latest else None
        is_stale, age = stale_info(last, days=args.days)
        if age is None:
            unknown.append(p.name)
        else:
            (stale if is_stale else active).append((age, p.name, last))
    lines = [f"Projekte ohne Commit seit mindestens {args.days} Tagen:"]
    lines += [f"- {name}: letzter Commit {_date(last)} (vor {age} Tagen)" for age, name, last in sorted(stale,
              reverse=True)] or ["- keine"]
    if active:
        lines.append("Aktiv: " + ", ".join(f"{name} (vor {age} Tagen)" for age, name, _ in sorted(active)))
    if unknown:
        lines.append("Ohne Daten: " + ", ".join(unknown))
    return "\n".join(lines)


async def _get_project_history(args: HistoryArgs, ctx: ToolContext) -> str:
    found = await _resolve(ctx, args.project)
    if isinstance(found, str):
        return found
    p = found[0]
    rows = list(await ctx.session.scalars(
        select(ProjectSnapshot).where(ProjectSnapshot.project_id == p.id,
                                      ProjectSnapshot.created_at >= datetime.now(UTC) - timedelta(days=args.days))
        .order_by(ProjectSnapshot.created_at)))
    if not rows:
        return f"{p.name}: keine Snapshots in den letzten {args.days} Tagen."
    per_day: dict[str, ProjectSnapshot] = {}
    for s in rows:  # je Tag der letzte Snapshot
        per_day[_date(s.created_at)] = s
    days = list(per_day.items())
    if len(days) > 15:  # gleichmäßig ausdünnen, erster und letzter bleiben
        step = (len(days) - 1) / 14
        days = [days[round(i * step)] for i in range(15)]
    lines = [f"Verlauf {p.name} ({len(rows)} Snapshots in {args.days} Tagen; Commits = in den 30 Tagen davor):"]
    for day, s in days:
        f = projects.key_figures(s.data)
        v = {k: "–" if x is None else x for k, x in f.items()}
        lines.append(f"- {day}: Commits {v['commits_30d']}, Issues {v['open_issues']}, PRs {v['open_prs']}, "
                     f"veraltet {v['outdated_count']}, nicht committet {v['uncommitted_count']}, "
                     f"letzter Commit {_date(f['last_commit_at'])}")
    return "\n".join(lines)


class RepoTarget(BaseModel):
    project: str | None = Field(default=None, max_length=100,
                                description="Projektname (bevorzugt); alternativ connection + repo")
    connection: str | None = Field(default=None, max_length=100, description="Name der GitHub-/Forgejo-Verbindung")
    repo: str | None = Field(default=None, max_length=200, description="Repository „besitzer/name“")

    @model_validator(mode="after")
    def _target(self):
        if not self.project and not (self.connection and self.repo):
            raise ValueError("Entweder project oder connection und repo angeben.")
        return self


class CreateIssueArgs(RepoTarget):
    title: str = Field(min_length=1, max_length=256, description="Titel des Issues")
    body: str = Field(default="", max_length=65536, description="Beschreibung (Markdown)")
    labels: list[str] | None = Field(default=None, max_length=10, description="Optional: vorhandene Label-Namen")


class CommentArgs(RepoTarget):
    number: int = Field(ge=1, description="Nummer des Issues oder Pull Requests")
    body: str = Field(min_length=1, max_length=65536, description="Kommentartext (Markdown)")


async def _repo_target(args: RepoTarget, ctx: ToolContext) -> tuple[str, str]:
    """(Verbindung, besitzer/name); RepoHostError mit deutscher Meldung, wenn nicht auflösbar."""
    if not args.project:
        return args.connection, args.repo
    found = await _resolve(ctx, args.project)
    if isinstance(found, str):
        raise RepoHostError(found, 409)
    p = found[0]
    if not (p.connection and p.repo):
        raise RepoHostError(f"Projekt {p.name} hat kein GitHub-/Forgejo-Repository.", 409)
    return p.connection, p.repo


def _preview(text: str, n: int = 120) -> str:
    text = " ".join(text.split())
    return f"„{text[:n]}…“" if len(text) > n else f"„{text}“"


async def _where(args: RepoTarget, ctx: ToolContext) -> str:
    try:
        conn, repo = await _repo_target(args, ctx)
    except RepoHostError as exc:  # Zusammenfassung darf die Freigabe nicht verhindern; Ausführung meldet den Fehler
        return f"{args.project} ({exc})"
    return f"{repo} ({conn})"


async def _summarize_issue(a: CreateIssueArgs, ctx: ToolContext) -> str:
    extra = [f"Labels: {', '.join(a.labels)}"] if a.labels else []
    extra.append(f"Text: {_preview(a.body)}" if a.body.strip() else "ohne Text")
    return f"Issue „{a.title}“ in {await _where(a, ctx)} anlegen – {'; '.join(extra)}."


async def _summarize_comment(a: CommentArgs, ctx: ToolContext) -> str:
    return f"Kommentar zu #{a.number} in {await _where(a, ctx)} schreiben: {_preview(a.body)}."


async def _create_repo_issue(args: CreateIssueArgs, ctx: ToolContext) -> str:
    conn, repo = await _repo_target(args, ctx)
    issue = await (await get_repo_host(ctx.session, conn)).create_issue(repo, args.title, args.body, args.labels)
    return f"Issue #{issue.number} „{issue.title}“ in {repo} angelegt: {issue.url}"


async def _comment_repo_issue(args: CommentArgs, ctx: ToolContext) -> str:
    conn, repo = await _repo_target(args, ctx)
    url = await (await get_repo_host(ctx.session, conn)).comment(repo, args.number, args.body)
    return f"Kommentar zu #{args.number} in {repo} geschrieben: {url}"


TOOLS = [
    ToolSpec(
        name="list_projects",
        description="Listet die registrierten Softwareprojekte mit Kurzstatus (letzter Commit, offene Issues/PRs, "
                    "veraltete Abhängigkeiten).",
        args_model=NoArgs,
        execute=_list_projects,
    ),
    ToolSpec(
        name="get_project_status",
        description="Detaillierter Entwicklungsstand eines Projekts: Branches, Commits, nicht committete Änderungen, "
                    "Issues/PRs, CI, Release, Stack (Composer, Symfony, Contao, Python), veraltete Abhängigkeiten.",
        args_model=ProjectArgs,
        execute=_get_project_status,
    ),
    ToolSpec(
        name="get_open_items",
        description="Offene Aufgaben eines oder aller Projekte: offene Issues und Pull Requests sowie nicht "
                    "committete Änderungen.",
        args_model=OptionalProjectArgs,
        execute=_get_open_items,
    ),
    ToolSpec(
        name="get_outdated_dependencies",
        description="Veraltete direkte Abhängigkeiten (Composer/PyPI) eines oder aller Projekte mit aktueller und "
                    "neuester Version und Schweregrad (major/minor/patch).",
        args_model=OptionalProjectArgs,
        execute=_get_outdated_dependencies,
    ),
    ToolSpec(
        name="find_stale_projects",
        description="Findet Projekte, die längere Zeit nicht verändert wurden (Tage seit dem letzten Commit).",
        args_model=StaleArgs,
        execute=_find_stale_projects,
    ),
    ToolSpec(
        name="get_project_history",
        description="Verlauf eines Projekts aus den gespeicherten Snapshots (Commits, Issues, PRs, veraltete "
                    "Abhängigkeiten über die Zeit).",
        args_model=HistoryArgs,
        execute=_get_project_history,
    ),
    ToolSpec(
        name="create_repo_issue",
        description="Legt ein Issue in einem GitHub-/Forgejo-Repository an (per Projektname oder Verbindung + Repo). "
                    "Nur auf ausdrücklichen Wunsch des Benutzers. Erfordert Freigabe.",
        args_model=CreateIssueArgs,
        execute=_create_repo_issue,
        requires_approval=True,
        summarize=_summarize_issue,
    ),
    ToolSpec(
        name="comment_repo_issue",
        description="Schreibt einen Kommentar zu einem Issue oder Pull Request auf GitHub/Forgejo (per Projektname "
                    "oder Verbindung + Repo). Nur auf ausdrücklichen Wunsch des Benutzers. Erfordert Freigabe.",
        args_model=CommentArgs,
        execute=_comment_repo_issue,
        requires_approval=True,
        summarize=_summarize_comment,
    ),
]
