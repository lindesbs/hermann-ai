"""Phase 0: Embedding-Modelle über Ollama vergleichen (deutsches Retrieval, Mix aus Alltag und Code).

Nur Standardbibliothek. Aufruf:
    python eval/embedding_eval.py bge-m3 qwen3-embedding:0.6b embeddinggemma nomic-embed-text
Misst Recall@1, MRR, Dimension und Zeit. Jede Frage hat genau ein passendes Dokument.
"""
import json
import math
import sys
import time
import urllib.request

OLLAMA = "http://127.0.0.1:11434"

DOCS = [
    "Mietvertrag Wohnung Lindenstraße 12: Die Kündigungsfrist beträgt drei Monate zum Monatsende. Kaution: drei Nettokaltmieten.",
    "Kfz-Versicherung 2026: Teilkasko mit 150 Euro Selbstbeteiligung, Beitrag jährlich fällig am 1. Januar.",
    "Rechnung Zahnarztpraxis Dr. Weber vom 14.10.2026 über 238,50 Euro für eine professionelle Zahnreinigung.",
    "Arbeitsvertrag: 30 Urlaubstage pro Jahr, Probezeit sechs Monate, Kündigungsfrist nach der Probezeit vier Wochen.",
    "Rezept Linsensuppe: rote Linsen, Karotten, Zwiebeln, Kreuzkümmel, 25 Minuten köcheln lassen.",
    "Garantieschein Waschmaschine: zwei Jahre Herstellergarantie ab Kaufdatum 3. März 2025, Seriennummer WM-88213.",
    "ADR-003 AgentForge: Wir verwenden PostgreSQL statt MongoDB, weil Transaktionen und relationale Abfragen benötigt werden.",
    "contao.space README: Das Bundle registriert eigene Inhaltselemente. DCA-Dateien liegen unter contao/dca, Templates unter contao/templates.",
    "Symfony services.yaml: _defaults mit autowire: true und autoconfigure: true; App\\ Namespace wird aus src/ geladen.",
    "Deployment-Notiz: Der Produktionsserver wird per GitHub Actions deployed; Secrets liegen im Repository-Environment 'production'.",
    "Python-Projekt hermann: Abhängigkeiten in pyproject.toml, Tests mit pytest, Formatierung mit ruff.",
    "Steuerbescheid 2025: Erstattung von 812 Euro, Einspruchsfrist ein Monat nach Bekanntgabe.",
]
QUERIES = [  # (Frage, Index des passenden Dokuments)
    ("Wie lange vorher muss ich meine Wohnung kündigen?", 0),
    ("Wie hoch ist meine Selbstbeteiligung beim Auto?", 1),
    ("Was hat die letzte Zahnreinigung gekostet?", 2),
    ("Wie viele Urlaubstage habe ich?", 3),
    ("Ich möchte etwas mit Hülsenfrüchten kochen.", 4),
    ("Ist das Haushaltsgerät für die Wäsche noch in der Garantie?", 5),
    ("Warum hat AgentForge sich für eine relationale Datenbank entschieden?", 6),
    ("Wo liegen die Data-Container-Arrays im contao.space-Bundle?", 7),
    ("Wie ist Dependency Injection im Symfony-Projekt konfiguriert?", 8),
    ("Wie kommt der Code auf den Live-Server?", 9),
    ("Mit welchem Tool laufen die Tests von hermann?", 10),
    ("Bis wann kann ich gegen den Steuerbescheid Einspruch einlegen?", 11),
    ("What is the notice period for my apartment?", 0),  # englische Frage, deutsches Dokument
]


def embed(model, texts):
    req = urllib.request.Request(f"{OLLAMA}/api/embed", json.dumps({"model": model, "input": texts}).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["embeddings"]


def cos(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def run(model):
    embed(model, ["warmup"])
    t = time.monotonic()
    d = embed(model, DOCS)
    q = embed(model, [x for x, _ in QUERIES])
    sec = time.monotonic() - t
    hits, rr, misses, margin = 0, 0.0, [], 0.0
    for (text, want), qv in zip(QUERIES, q):
        ranking = sorted(range(len(DOCS)), key=lambda i: -cos(qv, d[i]))
        rank = ranking.index(want) + 1
        best_wrong = max(cos(qv, d[i]) for i in range(len(DOCS)) if i != want)
        margin += cos(qv, d[want]) - best_wrong  # Trennschärfe: Abstand zum besten falschen Treffer
        hits += rank == 1
        rr += 1 / rank
        if rank != 1:
            misses.append(f"{text!r} → Rang {rank}")
    return {"model": model, "recall1": hits, "n": len(QUERIES), "mrr": round(rr / len(QUERIES), 3), "margin": round(margin / len(QUERIES), 3),
            "dim": len(d[0]), "sec": round(sec, 2), "misses": misses}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    print("| Modell | Recall@1 | MRR | Ø Abstand | Dimension | Zeit s |\n|---|---|---|---|---|---|")
    for m in sys.argv[1:]:
        r = run(m)
        print(f"| {m} | {r['recall1']}/{r['n']} | {r['mrr']} | {r['margin']} | {r['dim']} | {r['sec']} |")
        for x in r["misses"]:
            print(f"|  ↳ {x} | | | | | |")
