"""Chat-Modell für Projektbericht und Aufgabenerkennung (ADR-0008: LLM nur wo nötig). Ohne Thinking, ohne Tools."""
from datetime import date

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.models.ollama import OllamaModel
from pydantic_ai.providers.ollama import OllamaProvider

from app.core.config import settings

MODEL_SETTINGS = {"openai_reasoning_effort": "none"}  # siehe app.agents.orchestrator


def _model() -> OllamaModel:
    return OllamaModel(settings.chat_model, provider=OllamaProvider(base_url=f"{settings.ollama_url}/v1"))


report_agent = Agent(_model(), output_type=str, instructions=(
    "Du schreibst einen kurzen wöchentlichen Statusbericht über Softwareprojekte auf Deutsch in Markdown. "
    "Je Projekt eine Überschrift (### Name) und 2–4 Stichpunkte: Aktivität, offene Arbeit, Risiken (rote CI, "
    "veraltete Major-Versionen, nicht committete Änderungen, lange inaktiv) und ein konkreter nächster Schritt. "
    "Nutze ausschließlich die gelieferten Daten und erfinde nichts."
))


class TaskSuggestion(BaseModel):
    title: str = Field(min_length=1, max_length=200, description="Kurzer Titel der Aufgabe")
    due: date | None = Field(default=None, description="Fälligkeit YYYY-MM-DD, nur wenn genannt")
    description: str | None = Field(default=None, max_length=1000, description="Kurze Notiz mit Kontext")


class TaskList(BaseModel):
    tasks: list[TaskSuggestion] = Field(default=[], max_length=10)


task_agent = Agent(_model(), output_type=TaskList, instructions=(
    "Du liest Ausschnitte aus Gesprächen zwischen dem Benutzer und seinem Assistenten Hermann. Finde Aufgaben, "
    "die der Benutzer selbst erledigen will oder muss (z. B. „ich muss noch …“, „erinnere mich an …“, "
    "„bis Freitag … erledigen“). Keine Aufgaben für den Assistenten, keine bereits erledigten, keine Termine "
    "und nichts, was schon als Aufgabe angelegt wurde. Relative Daten rechnest du anhand des heutigen Datums um. "
    "Findest du keine Aufgabe, gib eine leere Liste zurück."
))


async def project_report(data: str) -> str:
    """Markdown-Bericht. Wirft bei nicht erreichbarem Ollama."""
    return (await report_agent.run(data, model_settings=MODEL_SETTINGS)).output


async def extract_tasks(conversations: str, today: date) -> list[TaskSuggestion]:
    prompt = f"Heute ist der {today:%d.%m.%Y} ({today.isoformat()}).\n\nGespräche:\n{conversations}"
    return (await task_agent.run(prompt, model_settings=MODEL_SETTINGS)).output.tasks
