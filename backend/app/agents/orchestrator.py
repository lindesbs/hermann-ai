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
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Approval, Memory, Message
from app.services import memory as memory_service
from app.tools import TOOLS, WEEKDAYS, ToolSpec, call_tool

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


def _instructions(ctx: RunContext[ChatDeps]) -> str:
    now = datetime.now(ZoneInfo("Europe/Berlin"))
    text = (
        "Du bist Hermann, ein persönlicher, lokal laufender KI-Assistent. Antworte auf Deutsch, klar und knapp. "
        f"Heute ist {WEEKDAYS[now.weekday()]}, der {now:%d.%m.%Y}, es ist {now:%H:%M} Uhr (Europe/Berlin). "
        "Nutze die verfügbaren Werkzeuge, wenn sie helfen. Schreibende Aktionen werden dem Benutzer zur Freigabe "
        "vorgelegt; behaupte nie, eine solche Aktion sei bereits ausgeführt, solange sie nur zur Freigabe vorliegt.\n\n"
        + MEMORY_RULES + "\n\n" + NEXTCLOUD_RULES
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
                message_id=deps.message_id,
            )
        except ValidationError as exc:
            raise ModelRetry(f"Ungültige Argumente: {exc}") from exc
        if outcome.approval is not None:
            deps.new_approvals.append(outcome.approval)
        deps.events.extend(outcome.events)
        return outcome.result

    # sequential: alle Tools teilen sich eine DB-Session
    return Tool.from_schema(
        run, spec.name, spec.description, spec.args_model.model_json_schema(), takes_ctx=True, sequential=True
    )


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
            history.append(ModelResponse(parts=[TextPart(m.content)]))
        else:  # tool: Ergebnis einer freigegebenen Aktion
            history.append(ModelRequest(parts=[UserPromptPart(f"[Systemhinweis: freigegebene Aktion] {m.content}")]))
    return history


async def stream_reply(
    deps: ChatDeps, prompt: str, history: list[ModelMessage], mode: Mode
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Liefert SSE-Events (typ, daten): token, tool_call, approval_required, memory_saved."""
    deps.memories = await memory_service.relevant(deps.session, prompt)
    model_settings = {"openai_reasoning_effort": REASONING_EFFORT[mode]}
    async with agent.run_stream_events(
        prompt, message_history=history, deps=deps, model_settings=model_settings
    ) as events:
        async for event in events:
            if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart) and event.part.content:
                yield "token", {"text": event.part.content}
            elif isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
                if event.delta.content_delta:
                    yield "token", {"text": event.delta.content_delta}
            elif isinstance(event, FunctionToolCallEvent):
                spec = TOOLS.get(event.part.tool_name)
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
