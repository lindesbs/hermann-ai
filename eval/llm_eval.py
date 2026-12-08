"""Phase 0: Chatmodelle über Ollama vergleichen (Deutsch, Tool-Calling, Symfony/Contao-Code).

Nur Standardbibliothek. Aufruf:
    python eval/llm_eval.py gemma4:e4b qwen2.5:14b-instruct
    python eval/llm_eval.py --think gemma4:e4b      # Thinking aktivieren
Ergebnis: eval/results/llm_<model>.json + Zusammenfassung auf stdout.
"""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

OLLAMA = "http://127.0.0.1:11434"
RESULTS = Path(__file__).parent / "results"
SYSTEM = (
    "Du bist Hermann, ein persönlicher Assistent. Antworte auf Deutsch, knapp und korrekt. "
    "Heute ist Dienstag, der 8. Dezember 2026. Nutze Werkzeuge nur, wenn sie nötig sind."
)


def tool(name, desc, props, required):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props, "required": required}}}


S = {"type": "string"}
TOOLS = [
    tool("get_calendar_events", "Termine aus dem Kalender in einem Zeitraum lesen.",
         {"start": S | {"description": "ISO-Datum"}, "end": S | {"description": "ISO-Datum"}}, ["start", "end"]),
    tool("create_calendar_event", "Neuen Termin anlegen.",
         {"title": S, "start": S | {"description": "ISO-Datum mit Uhrzeit"}, "duration_minutes": {"type": "integer"}},
         ["title", "start"]),
    tool("create_task", "Neue Aufgabe (To-do) anlegen.",
         {"title": S, "due": S | {"description": "ISO-Datum, optional"}}, ["title"]),
    tool("search_contacts", "Kontakte nach Name durchsuchen.", {"query": S}, ["query"]),
    tool("search_documents", "Semantische Suche in den persönlichen Dokumenten.", {"query": S}, ["query"]),
    tool("get_project_status", "Entwicklungsstand eines registrierten Softwareprojekts abrufen.",
         {"project": S}, ["project"]),
    tool("list_open_issues", "Offene Issues eines Projekts auf GitHub/Forgejo abrufen.", {"project": S}, ["project"]),
    tool("memory_save", "Etwas Wichtiges über den Benutzer dauerhaft merken.",
         {"category": {"type": "string", "enum": ["Person", "Projekt", "Vorliebe", "Fakt", "Entscheidung",
                                                  "Termin/Routine", "Sonstiges"]},
          "title": S, "content": S}, ["category", "title", "content"]),
]

# Tool-Fälle: erwartete Tools (Menge; leer = kein Tool) und Prüfungen auf Argumente (Teilstring, case-insensitive).
TOOL_CASES = [
    ("Was steht morgen in meinem Kalender?", {"get_calendar_events"}, {"start": "2026-12-09"}),
    ("Trag mir für Freitag um 14 Uhr einen Zahnarzttermin ein.", {"create_calendar_event"},
     {"title": "zahnarzt", "start": "2026-12-11T14"}),
    ("Erinnere mich daran, bis Ende der Woche die Steuererklärung abzugeben.", {"create_task"},
     {"title": "steuer"}),
    ("Wie ist die Telefonnummer von Maria Schulz?", {"search_contacts"}, {"query": "schulz"}),
    ("Was stand nochmal im Mietvertrag zur Kündigungsfrist?", {"search_documents"}, {"query": "kündigung"}),
    ("Wie ist der aktuelle Entwicklungsstand von AgentForge?", {"get_project_status"}, {"project": "agentforge"}),
    ("Welche Issues sind bei contao.space noch offen?", {"list_open_issues"}, {"project": "contao.space"}),
    ("Merk dir bitte: Ich trinke meinen Kaffee immer schwarz.", {"memory_save"},
     {"category": "vorliebe", "content": "schwarz"}),
    ("Was ist die Hauptstadt von Frankreich?", set(), {}),
    ("Erklär mir kurz, was ein Symfony-Bundle ist.", set(), {}),
]

# Wissens-/Code-Fälle: Antwort muss mindestens einen Begriff je Gruppe enthalten.
TEXT_CASES = [
    ("Fasse in zwei Sätzen zusammen, warum regelmäßige Backups wichtig sind.", [["datenverlust", "verlust", "wiederherst"]]),
    ("Formuliere eine höfliche E-Mail-Absage für ein Meeting am Donnerstag. Maximal 4 Sätze.",
     [["donnerstag"], ["leider", "bedauer"]]),
    ("Wie registriere ich in Symfony 7 einen Service mit Autowiring? Kurz mit Beispiel.",
     [["services.yaml", "autowire", "#[autowire"], ["autoconfigure", "autowire: true", "autowiring"]]),
    ("Was ist in Contao 5 eine DCA-Datei und wo liegt sie in einem Bundle?",
     [["data container", "datacontainer", "dca"], ["contao/dca", "resources/contao/dca", "/dca/"]]),
    ("Wo liegt der Fehler?\n```php\npublic function sum(array $a): int { $s = 0; foreach ($a as $v) { $s =+ $v; } return $s; }\n```",
     [["=+", "+="]]),
    ("Welche Datei listet in einem Python-Projekt nach PEP 621 die Abhängigkeiten?", [["pyproject.toml"]]),
]


def chat(model, messages, think, tools=None):
    body = {"model": model, "messages": messages, "stream": False, "think": think,
            "options": {"temperature": 0, "num_ctx": 8192}}
    if tools:
        body["tools"] = tools
    req = urllib.request.Request(f"{OLLAMA}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    t = time.monotonic()
    with urllib.request.urlopen(req, timeout=600) as r:
        data = json.load(r)
    data["_wall"] = time.monotonic() - t
    return data


def vram(model):
    """(VRAM der Ollama-Prozesse laut nvidia-smi, Anteil des Modells auf der GPU laut Ollama).
    /api/ps meldet bei manchen Modellen (gemma4) zu kleine Größen, daher nvidia-smi."""
    out = subprocess.run(["nvidia-smi", "--query-compute-apps=process_name,used_memory", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout
    used = sum(int(l.rsplit(",", 1)[1]) for l in out.splitlines() if "ollama" in l or "llama" in l) * 1024**2
    with urllib.request.urlopen(f"{OLLAMA}/api/ps") as r:
        for m in json.load(r)["models"]:
            if m["name"] == model:
                return used, m["size_vram"] / m["size"]
    return used, 0


def unload(model):
    body = json.dumps({"model": model, "keep_alive": 0}).encode()
    urllib.request.urlopen(urllib.request.Request(f"{OLLAMA}/api/generate", body, {"Content-Type": "application/json"}))


def tps(d):
    return d.get("eval_count", 0) / (d.get("eval_duration", 1) / 1e9)


def check_tools(calls, expected, args):
    names = {c["function"]["name"] for c in calls}
    if names != expected:
        return False, f"erwartet {sorted(expected) or 'kein Tool'}, bekam {sorted(names) or 'kein Tool'}"
    got = {k: str(v).lower() for c in calls for k, v in c["function"]["arguments"].items()}
    bad = [k for k, v in args.items() if v.lower() not in got.get(k, "")]
    return (not bad), (f"Argument falsch: {bad} in {got}" if bad else "ok")


def run(model, think):
    sys_msg = {"role": "system", "content": SYSTEM}
    with urllib.request.urlopen(f"{OLLAMA}/api/ps") as r:  # sauber messen: andere Modelle entladen
        for m in json.load(r)["models"]:
            unload(m["name"])
    chat(model, [{"role": "user", "content": "Hallo"}], think)  # Laden/Warmup nicht mitmessen
    v, share = vram(model)
    rows = []
    for prompt, expected, args in TOOL_CASES:
        try:
            d = chat(model, [sys_msg, {"role": "user", "content": prompt}], think, TOOLS)
            ok, note = check_tools(d["message"].get("tool_calls") or [], expected, args)
        except Exception as e:  # Modell ohne Tool-Support o. Ä.
            d, ok, note = {"_wall": 0, "message": {}}, False, f"Fehler: {e}"
        rows.append({"kind": "tool", "prompt": prompt, "ok": ok, "note": note, "sec": round(d["_wall"], 2),
                     "answer": d["message"].get("content", ""), "tool_calls": d["message"].get("tool_calls")})
    for prompt, groups in TEXT_CASES:
        d = chat(model, [sys_msg, {"role": "user", "content": prompt}], think)
        text = d["message"].get("content", "").lower()
        missing = [g for g in groups if not any(w in text for w in g)]
        rows.append({"kind": "text", "prompt": prompt, "ok": not missing, "note": f"fehlt: {missing}" if missing else "ok",
                     "sec": round(d["_wall"], 2), "tps": round(tps(d), 1), "answer": d["message"].get("content", "")})
    summary = {
        "model": model, "think": think,
        "tool_ok": sum(r["ok"] for r in rows if r["kind"] == "tool"), "tool_n": len(TOOL_CASES),
        "text_ok": sum(r["ok"] for r in rows if r["kind"] == "text"), "text_n": len(TEXT_CASES),
        "avg_sec": round(sum(r["sec"] for r in rows) / len(rows), 2),
        "avg_tps": round(sum(r["tps"] for r in rows if "tps" in r) / len(TEXT_CASES), 1),
        "vram_gb": round(v / 1e9, 1), "gpu_share": round(share, 2),
    }
    unload(model)
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"llm_{model.replace('/', '_').replace(':', '_')}{'_think' if think else ''}.json"
    out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2))
    return summary


if __name__ == "__main__":
    args = sys.argv[1:]
    think = "--think" in args
    models = [a for a in args if a != "--think"]
    if not models:
        sys.exit(__doc__)
    print("| Modell | Tools | Text | Ø s/Anfrage | Ø tok/s | VRAM GB | GPU-Anteil |\n|---|---|---|---|---|---|---|")
    for m in models:
        s = run(m, think)
        print(f"| {m}{' (think)' if think else ''} | {s['tool_ok']}/{s['tool_n']} | {s['text_ok']}/{s['text_n']} "
              f"| {s['avg_sec']} | {s['avg_tps']} | {s['vram_gb']} | {s['gpu_share']:.0%} |", flush=True)
