"""Orchestrator: Pydantic-AI-Agent mit gemma4 über Ollamas OpenAI-kompatiblen Endpunkt.

Thinking: Ollama (/v1/chat/completions) wertet `reasoning_effort` aus. "none" schaltet Thinking bei gemma4 ab,
jeder andere Wert ("medium") schaltet es ein. Ohne Angabe denkt gemma4 über /v1 NICHT.
"""
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from pydantic_ai import (
    Agent,
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelRetry,
    PartDeltaEvent,
    PartStartEvent,
    RunContext,
    TextPartDelta,
    Tool,
)
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, UserPromptPart
from pydantic_ai.models.ollama import OllamaModel
from pydantic_ai.providers.ollama import OllamaProvider
from pydantic_ai.toolsets import FunctionToolset
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Approval, Memory, Message
from app.services import memory as memory_service
from app.tools import TOOLS, WEEKDAYS, ToolSpec, call_tool
from app.tools.mcp import mcp_specs

Mode = Literal["think", "fast"]
REASONING_EFFORT: dict[str, str] = {"think": "medium", "fast": "none"}


@dataclass
class ChatDeps:
    session: AsyncSession
    conversation_id: uuid.UUID
    actor: str
    message_id: uuid.UUID | None = None  # aktuelle Benutzernachricht (Quelle für Memories)
    new_approvals: list[Approval] = field(default_factory=list)
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)  # zusätzliche SSE-Events der Tools
    memories: list[Memory] = field(default_factory=list)  # relevante Memories für diese Antwort
    sources: list[dict[str, Any]] = field(default_factory=list)  # Fundstellen (knowledge_search), fortlaufend [n]


MEMORY_RULES = (
    "Du hast ein Langzeitgedächtnis. Speichere mit memory_save von dir aus dauerhafte Informationen über den "
    "Benutzer: persönliche Fakten, Vorlieben, Entscheidungen, Personen in seinem Umfeld, Projekte, Termine und "
    "Routinen – und immer, wenn er dich bittet, dir etwas zu merken. Speichere KEINE einmaligen Fragen, "
    "Allgemeinwissen, Smalltalk oder Dinge, die schon unten bei den bekannten Informationen stehen. "
    "Kategorie ist genau eine von: " + ", ".join(memory_service.CATEGORIES) + ". "
    "Ändert sich eine bekannte Information, nutze memory_update mit ihrer ID. "
    "Bestätige gespeicherte Informationen kurz in einem Satz."
)

NEXTCLOUD_RULES = (
    "Kalender, Aufgaben und Kontakte des Benutzers liegen in Nextcloud. Termine liest du mit get_calendar_events, "
    "Fragen wie „Was steht heute/morgen/diese Woche an?“ beantwortest du mit get_overview (period day oder week). "
    "Neue Termine legst du mit create_calendar_event an, Aufgaben mit create_task; Aufgaben ändern oder als "
    "erledigt markieren mit update_task (die UID vorher mit list_tasks ermitteln). Kontaktdaten (Telefon, E-Mail, "
    "Adresse, Geburtstag) suchst du mit search_contacts. "
    "Rechne relative Angaben wie „morgen“, „übermorgen“ oder „nächsten Freitag“ anhand des heutigen Datums in "
    "konkrete Daten um und übergib sie im ISO-Format in Ortszeit ohne Zeitzone (YYYY-MM-DD oder "
    "YYYY-MM-DDTHH:MM); im Zweifel prüfe das Datum mit get_current_datetime. Ein Termin nur mit Datum ist "
    "ganztägig; ohne Angabe dauert ein Termin 60 Minuten. Ist Datum oder Uhrzeit unklar, frage nach. "
    "Termine und Aufgaben, die der Benutzer eintragen lassen will, gehören in den Kalender bzw. die Aufgaben, "
    "nicht ins Gedächtnis. Nenne Termine mit Wochentag, Datum und Uhrzeit. Meldet ein Werkzeug einen Fehler "
    "(z. B. Nextcloud nicht erreichbar), gib die Meldung verständlich weiter und erfinde keine Termine."
)


KNOWLEDGE_RULES = (
    "Der Benutzer hat eine Wissensbasis aus eigenen Dokumenten (Notizen, PDFs, Office-Dateien, Projektunterlagen, "
    "auch die Planung und Dokumentation von Hermann selbst). "
    "Fragt er nach Inhalten seiner Dokumente, Unterlagen, Projekte, nach Hermanns Technik oder Planung oder nach "
    "Fakten, die dort stehen könnten, suche mit knowledge_search, bevor du antwortest; formuliere die Suchanfrage "
    "mit den wichtigsten Begriffen. Im Zweifel suche – sage nie, du hättest keinen Zugriff oder wüsstest es nicht, "
    "ohne vorher gesucht zu haben. Für Allgemeinwissen, Smalltalk, Termine oder Kontakte brauchst du sie nicht. "
    "Antworte nur mit dem, was in den Fundstellen steht, und belege jede Aussage mit der Nummer der Fundstelle "
    "in eckigen Klammern, z. B. [1] oder [2][3]. Steht die Antwort nicht in den Fundstellen oder findet die Suche "
    "nichts, sage das ehrlich, statt zu raten – erfinde keine Inhalte und keine Quellen."
)

PROJECT_RULES = (
    "Der Benutzer hat Softwareprojekte registriert (Git-Repos, ggf. mit GitHub/Forgejo). Fragen zum "
    "Entwicklungsstand eines Projekts beantwortest du mit get_project_status, offene Aufgaben mit get_open_items, "
    "veraltete Abhängigkeiten mit get_outdated_dependencies, lange nicht veränderte Projekte mit "
    "find_stale_projects, Entwicklungen über die Zeit mit get_project_history; welche Projekte es gibt, zeigt "
    "list_projects. Projektnamen dürfen ungefähr sein. Architekturentscheidungen (ADRs) und Dokumentation eines "
    "Projekts suchst du mit knowledge_search und source=<Projektname>. "
    "Fasse den Status verständlich zusammen (letzte Aktivität, offene Arbeit, Risiken) statt Rohdaten aufzuzählen. "
    "Empfiehlst du nächste Schritte, begründe jeden mit den Daten: offene Pull Requests prüfen/mergen, rote CI "
    "reparieren, nicht committete Änderungen committen, Branches mit vielen Commits Vorsprung zusammenführen, "
    "Major-Updates einplanen, lange inaktive Projekte bewusst pausieren oder abschließen. Nenne nur, was die Werkzeuge "
    "geliefert haben; meldet ein Werkzeug „noch nicht analysiert“ oder einen Fehler, sage das. "
    "Issues anlegen (create_repo_issue) oder Issues/Pull Requests kommentieren (comment_repo_issue) nur, wenn der "
    "Benutzer es ausdrücklich verlangt – nie von dir aus, auch nicht als Folge einer Analyse; Titel und Text "
    "formulierst du aus seinen Angaben. Beides wird erst nach seiner Freigabe ausgeführt."
)

AUTOMATION_RULES = (
    "Wiederkehrende Abläufe (Workflows, z. B. tägliche Kalenderübersicht, Projektbericht, Git-Überwachung) zeigt "
    "list_workflows; „Führe … aus“ startet run_workflow, das Ergebnis erscheint als Benachrichtigung – erfinde es "
    "nicht. Aktivieren oder deaktivieren geht mit set_workflow_enabled (Freigabe nötig). Neue Workflows, Zeitpläne "
    "und automatische Aktionen richtet der Benutzer in der Ansicht „Automatisierung“ bzw. den Einstellungen ein. "
    "Nach Benachrichtigungen oder Neuigkeiten fragt er mit list_notifications."
)


def _instructions(ctx: RunContext[ChatDeps]) -> str:
    now = datetime.now(ZoneInfo("Europe/Berlin"))
    text = (
        "Du bist Hermann, ein persönlicher, lokal laufender KI-Assistent. Antworte auf Deutsch, klar und knapp. "
        f"Heute ist {WEEKDAYS[now.weekday()]}, der {now:%d.%m.%Y}, es ist {now:%H:%M} Uhr (Europe/Berlin). "
        "Nutze die verfügbaren Werkzeuge, wenn sie helfen. Schreibende Aktionen werden dem Benutzer zur Freigabe "
        "vorgelegt; behaupte nie, eine solche Aktion sei bereits ausgeführt, solange sie nur zur Freigabe vorliegt.\n\n"
        + MEMORY_RULES + "\n\n" + NEXTCLOUD_RULES + "\n\n" + KNOWLEDGE_RULES
        + "\n\n" + PROJECT_RULES + "\n\n" + AUTOMATION_RULES
    )
    if ctx.deps.memories:
        known = "\n".join(f"- [{m.id}] {m.category}: {m.title} – {m.content}" for m in ctx.deps.memories)
        text += (
            "\n\nBekannte Informationen über den Benutzer (aus deinem Gedächtnis, nutze sie in deiner Antwort, "
            f"wenn sie passen):\n{known}"
        )
    return text


def _make_tool(spec: ToolSpec) -> Tool[ChatDeps]:
    async def run(ctx: RunContext[ChatDeps], **kwargs: Any) -> str:
        deps = ctx.deps
        try:
            outcome = await call_tool(
                deps.session, spec.name, kwargs, actor=deps.actor, conversation_id=deps.conversation_id,
                message_id=deps.message_id, sources=deps.sources,
            )
        except ValidationError as exc:
            raise ModelRetry(f"Ungültige Argumente: {exc}") from exc
        if outcome.approval is not None:
            deps.new_approvals.append(outcome.approval)
        deps.events.extend(outcome.events)
        return outcome.result

    # sequential: alle Tools teilen sich eine DB-Session
    schema = spec.json_schema or spec.args_model.model_json_schema()
    return Tool.from_schema(run, spec.name, spec.description, schema, takes_ctx=True, sequential=True)


def _model() -> OllamaModel:
    return OllamaModel(settings.chat_model, provider=OllamaProvider(base_url=f"{settings.ollama_url}/v1"))


agent = Agent(
    _model(),
    deps_type=ChatDeps,
    instructions=_instructions,
    tools=[_make_tool(spec) for spec in TOOLS.values()],
)


def to_history(messages: list[Message]) -> list[ModelMessage]:
    history: list[ModelMessage] = []
    for m in messages:
        if m.role == "user":
            history.append(ModelRequest(parts=[UserPromptPart(m.content)]))
        elif m.role == "assistant":
            content = m.content
            if m.sources:  # damit [n] in Folgefragen verständlich bleibt
                content += "\n\nQuellen: " + "; ".join(
                    f"[{s['n']}] {s['title']}" + (f" – {s['heading']}" if s.get("heading") else "") for s in m.sources
                )
            history.append(ModelResponse(parts=[TextPart(content)]))
        else:  # tool: Ergebnis einer freigegebenen Aktion
            history.append(ModelRequest(parts=[UserPromptPart(f"[Systemhinweis: freigegebene Aktion] {m.content}")]))
    return history


async def stream_reply(
    deps: ChatDeps, prompt: str, history: list[ModelMessage], mode: Mode
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Liefert SSE-Events (typ, daten): token, tool_call, approval_required, memory_saved, sources."""
    deps.memories = await memory_service.relevant(deps.session, prompt)
    model_settings = {"openai_reasoning_effort": REASONING_EFFORT[mode]}
    mcp = await mcp_specs(deps.session)  # Werkzeuge externer MCP-Server, laufen über call_tool (ADR-0012)
    toolsets = [FunctionToolset([_make_tool(s) for s in mcp.values()])] if mcp else None
    async with agent.run_stream_events(
        prompt, message_history=history, deps=deps, model_settings=model_settings, toolsets=toolsets
    ) as events:
        async for event in events:
            if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart) and event.part.content:
                yield "token", {"text": event.part.content}
            elif isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
                if event.delta.content_delta:
                    yield "token", {"text": event.delta.content_delta}
            elif isinstance(event, FunctionToolCallEvent):
                spec = TOOLS.get(event.part.tool_name) or mcp.get(event.part.tool_name)
                if spec and not spec.requires_approval:
                    yield "tool_call", {"name": spec.name, "args": event.part.args_as_dict()}
            elif isinstance(event, FunctionToolResultEvent):
                for a in deps.new_approvals:
                    yield "approval_required", {
                        "approval_id": str(a.id), "tool": a.tool, "args": a.args, "summary": a.summary,
                    }
                deps.new_approvals.clear()
                for e in deps.events:
                    yield e
                deps.events.clear()
