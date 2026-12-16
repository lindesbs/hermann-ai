"""Wissensindex (Phase 4): Parser, Chunking, Indexierung, Suche, API, Chat-Tool, Pfadsicherheit."""
import json
import os
import time
import uuid
from pathlib import Path

import httpx
import pytest
from pydantic_ai.messages import ModelRequest, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from sqlalchemy import func, select

from app import worker
from app.agents.orchestrator import agent
from app.core import crypto
from app.integrations import ollama
from app.integrations.nextcloud import NextcloudAuth, webdav
from app.models import Connection, DataSource, Document, DocumentChunk, Message
from app.services import knowledge
from app.services.knowledge import files, parsers
from app.services.knowledge.indexer import SourceBusy, _lock_key, index_source
from tests.knowledge_fixtures import make_docx, make_odt, make_pdf, make_xlsx
from tests.test_chat import _tool_returned, parse_sse

# --- Parser & Chunking -----------------------------------------------------------------------------------------


def test_parse_markdown_headings_and_code_fence():
    p = parsers.parse("a.md", b"# Titel\nIntro\n```\n# kein Kapitel\n```\n## Teil A\ntext a\n### Unter\ntext u\n"
                              b"## Teil B\ntext b")
    assert p.title == "Titel"
    assert [(b.headings, b.text) for b in p.blocks] == [
        (["Titel"], "Intro\n```\n# kein Kapitel\n```"), (["Titel", "Teil A"], "text a"),
        (["Titel", "Teil A", "Unter"], "text u"), (["Titel", "Teil B"], "text b"),
    ]


def test_parse_pdf_pages_and_title():
    p = parsers.parse("x.pdf", make_pdf(["Seite eins über Größe (Test)\nZweite Zeile", "", "Dritte Seite"], "Mein PDF"))
    assert p.title == "Mein PDF"
    assert [(b.page, b.text) for b in p.blocks] == [(1, "Seite eins über Größe (Test)\nZweite Zeile"),
                                                    (3, "Dritte Seite")]
    assert parsers.parse("scan.pdf", make_pdf(["", ""])).blocks == []
    with pytest.raises(parsers.ParseError):
        parsers.parse("kaputt.pdf", b"%PDF-1.4 kaputt")


def test_parse_docx_headings_and_table():
    p = parsers.parse("h.docx", make_docx())
    assert p.title == "Handbuch Heizung"
    assert [b.headings for b in p.blocks] == [
        ["Handbuch Heizung"], ["Handbuch Heizung", "Wartung"], ["Handbuch Heizung", "Störungen"],
    ]
    assert "Filter | halbjährlich" in p.blocks[1].text
    with pytest.raises(parsers.ParseError):
        parsers.parse("x.docx", b"kein zip")


def test_parse_odt_and_xlsx():
    p = parsers.parse("r.odt", make_odt())
    assert p.title == "Reiseplanung"
    assert [(b.headings, b.text) for b in p.blocks] == [
        (["Reiseplanung"], "Wir fahren im Juni an die Ostsee."),
        (["Reiseplanung", "Packliste"], "Sonnencreme, Badehose und Fahrradhelm."),
    ]
    x = parsers.parse("b.xlsx", make_xlsx())
    assert [(b.headings, b.text) for b in x.blocks] == [
        (["Tabelle Budget"], "Posten | Betrag\nMiete | 950\nStrom | 80.5"),
        (["Tabelle Konten"], "Girokonto | Sparkasse"),
    ]


def test_parse_text_encodings_and_binary():
    assert parsers.parse("a.txt", "Grüße".encode("cp1252")).blocks[0].text == "Grüße"
    assert parsers.parse("a.py", "\ufeffx = 'ä'".encode()).blocks[0].text == "x = 'ä'"
    with pytest.raises(parsers.ParseError):
        parsers.parse("a.txt", b"\x00\x01\x02binary")
    assert parsers.supported("Doku/A.PDF") and parsers.supported("x.yaml")
    assert not parsers.supported("bild.png") and not parsers.supported("Makefile")
    assert parsers.content_type("a.md") == "text/markdown" and parsers.content_type("a.py") == "text/plain"


def test_chunking_size_overlap_and_headings():
    sentences = " ".join(f"Satz Nummer {i} handelt von der Heizung." for i in range(120))
    blocks = [parsers.Block(sentences, ["Kapitel", "Abschnitt"]), parsers.Block("Kurz.", ["Anderes Kapitel"])]
    chunks = parsers.chunk(blocks)
    assert len(chunks) > 3
    assert all(len(c.text) <= parsers.CHUNK_SIZE for c in chunks)
    assert chunks[0].heading == "Kapitel › Abschnitt" and chunks[-1].heading == "Anderes Kapitel"
    assert chunks[-1].text == "Kurz."  # keine Vermischung über Kapitelgrenzen
    tail = chunks[0].text[-60:]
    assert tail in chunks[1].text  # Überlappung
    # kurze Unterabschnitte werden zusammengelegt, Unterüberschrift wird Text
    merged = parsers.chunk([parsers.Block("a", ["T"]), parsers.Block("b", ["T", "U"]), parsers.Block("c", ["X"])])
    assert [(c.heading, c.text) for c in merged] == [("T", "a\n\nU\nb"), ("X", "c")]


# --- Indexierung -----------------------------------------------------------------------------------------------


def _write(root: Path, rel: str, data: bytes | str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


@pytest.fixture
def corpus(tmp_path) -> Path:
    root = tmp_path / "docs"
    _write(root, "notizen/heizung.md", "# Heizung\n\n## Wartung\nDer Brenner wird jährlich im Oktober gewartet.")
    _write(root, "garten.txt", "Die Tomaten werden im Mai ausgepflanzt.")
    _write(root, "handbuch.docx", make_docx())
    _write(root, "reise.odt", make_odt())
    _write(root, "budget.xlsx", make_xlsx())
    _write(root, "vertrag.pdf", make_pdf(["Mietvertrag Seite eins", "Kündigungsfrist drei Monate"], "Mietvertrag"))
    _write(root, "scan.pdf", make_pdf([""]))
    _write(root, "bild.png", b"\x89PNG\r\n")
    _write(root, ".geheim.md", "versteckt")
    _write(root, ".git/config", "[core]")
    _write(root, "node_modules/x/readme.md", "fremd")
    outside = _write(tmp_path, "outside.md", "Geheimnis außerhalb der Quelle")
    (root / "link.md").symlink_to(outside)
    return root


async def _source(session, root: Path, **kw) -> DataSource:
    source = DataSource(name=kw.pop("name", "docs"), kind="local", path=str(root), **kw)
    session.add(source)
    await session.commit()
    return source


async def _docs(session, source) -> dict[str, Document]:
    # populate_existing statt expire_all: frische Werte, ohne andere Objekte (source) ablaufen zu lassen
    q = select(Document).where(Document.source_id == source.id).execution_options(populate_existing=True)
    return {d.path: d for d in await session.scalars(q)}


async def test_index_local_source(session, corpus):
    source = await _source(session, corpus)
    stats = await index_source(session, source.id)
    docs = await _docs(session, source)
    assert set(docs) == {"notizen/heizung.md", "garten.txt", "handbuch.docx", "reise.odt", "budget.xlsx",
                         "vertrag.pdf", "scan.pdf"}  # ohne versteckte, .git, node_modules, png, Symlink nach außen
    assert stats.files == 7 and stats.indexed == 6 and stats.errors == 1
    assert docs["scan.pdf"].error == "Kein Text gefunden" and docs["scan.pdf"].chunk_count == 0
    assert docs["vertrag.pdf"].title == "Mietvertrag" and docs["notizen/heizung.md"].title == "Heizung"
    assert docs["handbuch.docx"].content_type.endswith("wordprocessingml.document")
    chunks = list(await session.scalars(select(DocumentChunk).join(Document).where(Document.path == "vertrag.pdf")
                                        .order_by(DocumentChunk.ord)))
    assert [c.page for c in chunks] == [1, 2]
    assert all(c.embedding is not None and c.embedding_model for c in chunks)
    await session.refresh(source)
    assert source.status == "idle" and source.last_indexed_at and source.last_error is None


async def test_change_detection(session, corpus):
    source = await _source(session, corpus)
    await index_source(session, source.id)
    before = {p: (d.id, d.sha256, d.indexed_at) for p, d in (await _docs(session, source)).items()}
    garten_chunks = set(await session.scalars(
        select(DocumentChunk.id).where(DocumentChunk.document_id == before["garten.txt"][0])))

    later = time.time() + 10
    _write(corpus, "notizen/heizung.md", "# Heizung\n\n## Wartung\nWartung jetzt im September.")  # geändert
    os.utime(corpus / "notizen/heizung.md", (later, later))
    os.utime(corpus / "reise.odt", (later, later))  # nur Zeitstempel
    (corpus / "budget.xlsx").unlink()  # gelöscht
    _write(corpus, "neu.md", "# Neu\nEin neues Dokument.")  # neu

    stats = await index_source(session, source.id)
    assert (stats.indexed, stats.unchanged, stats.removed) == (2, 5, 1)
    after = await _docs(session, source)
    assert "budget.xlsx" not in after and "neu.md" in after
    assert after["notizen/heizung.md"].sha256 != before["notizen/heizung.md"][1]
    assert after["reise.odt"].indexed_at == before["reise.odt"][2]  # nicht neu geparst
    assert set(await session.scalars(
        select(DocumentChunk.id).where(DocumentChunk.document_id == after["garten.txt"].id))) == garten_chunks
    assert (await session.scalar(select(func.count()).select_from(Document)
                                 .where(Document.path == "budget.xlsx"))) == 0

    full = await index_source(session, source.id, full=True)
    assert full.indexed == 6 and full.unchanged == 0


async def test_include_exclude(session, corpus):
    source = await _source(session, corpus, include=["*.md", "*.txt"], exclude=["notizen/*"])
    await index_source(session, source.id)
    assert set(await _docs(session, source)) == {"garten.txt"}


async def test_missing_embeddings_are_filled_later(session, corpus, monkeypatch):
    real = ollama.embed

    async def broken(texts):
        raise httpx.ConnectError("Ollama nicht erreichbar")

    monkeypatch.setattr(ollama, "embed", broken)
    source = await _source(session, corpus)
    stats = await index_source(session, source.id)
    assert stats.indexed == 6 and stats.embedded == 0
    assert await session.scalar(select(func.count()).where(DocumentChunk.embedding.is_(None))) > 0
    hits = await knowledge.search(session, "Kündigungsfrist")  # Volltext funktioniert ohne Ollama
    assert hits and hits[0].path == "vertrag.pdf"

    monkeypatch.setattr(ollama, "embed", real)
    stats = await index_source(session, source.id)
    assert stats.indexed == 0 and stats.embedded > 0
    assert await session.scalar(select(func.count()).where(DocumentChunk.embedding.is_(None))) == 0


async def test_missing_source_dir_keeps_index(session, corpus):
    source = await _source(session, corpus)
    await index_source(session, source.id)
    corpus.rename(corpus.with_name("weg"))
    await index_source(session, source.id)
    await session.refresh(source)
    assert source.status == "error" and "nicht lesbar" in source.last_error
    assert len(await _docs(session, source)) == 7


async def test_lock_one_run_per_source(session, corpus):
    source = await _source(session, corpus)
    from sqlalchemy import text

    async with session.bind.connect() as other:
        await other.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _lock_key(source.id)})
        with pytest.raises(SourceBusy):
            await index_source(session, source.id)
        await other.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _lock_key(source.id)})
    assert (await index_source(session, source.id)).indexed == 6


# --- Suche -----------------------------------------------------------------------------------------------------


async def test_search_limits_chunks_per_document(session, tmp_path):
    root = tmp_path / "p"
    sections = "\n\n".join(f"## Teil {i}\n" + f"Die Heizung Nummer {i} wird gewartet. " * 40 for i in range(5))
    _write(root, "lang.md", f"# Heizung\n{sections}")
    _write(root, "kurz.md", "# Heizung\nDie Heizung im Keller.")
    source = await _source(session, root)
    await index_source(session, source.id)
    paths = [h.path for h in await knowledge.search(session, "Heizung", limit=10)]
    assert paths.count("lang.md") == knowledge.PER_DOCUMENT and "kurz.md" in paths


async def test_search_ranking(session, tmp_path):
    root = tmp_path / "s"
    filler = " ".join(f"Füllwort{i}" for i in range(60))
    _write(root, "fusion.md", "# Steuer\nDie Steuererklärung macht Maria Schulz.")  # Vektor + Volltext
    _write(root, "vektor.md", "# Steuerberater\nTermine beim Finanzamt")  # nur Vektor (gleiche Wortanfänge, andere Stämme)
    _write(root, "volltext.md", f"# Notiz\n{filler} Steuererklärung {filler}")  # nur Volltext (Vektor zu verdünnt)
    _write(root, "anders.md", "# Garten\nTomaten im Mai pflanzen.")
    source = await _source(session, root)
    await index_source(session, source.id)

    vec = await knowledge._vector_ranks(session, "Steuererklärung", None)
    ft = await knowledge._fulltext_ranks(session, "Steuererklärung", None)
    path_of = {c.id: d.path for c, d in await session.execute(select(DocumentChunk, Document).join(Document))}
    assert {path_of[i] for i in vec} == {"fusion.md", "vektor.md"}
    assert {path_of[i] for i in ft} == {"fusion.md", "volltext.md"}

    hits = await knowledge.search(session, "Steuererklärung")
    assert hits[0].path == "fusion.md" and hits[0].score == 1.0
    assert {h.path for h in hits} == {"fusion.md", "vektor.md", "volltext.md"}
    assert all(0 < h.score <= 1 for h in hits) and [h.score for h in hits] == sorted([h.score for h in hits],
                                                                                     reverse=True)
    assert hits[0].heading == "Steuer" and hits[0].title == "Steuer" and "Maria Schulz" in hits[0].snippet
    assert await knowledge.search(session, "Quantenphysik Raumfahrt") == []
    # Filter: andere Quelle, deaktivierte Quelle
    assert await knowledge.search(session, "Steuererklärung", source_ids=[uuid.uuid4()]) == []
    source.enabled = False
    await session.commit()
    assert await knowledge.search(session, "Steuererklärung") == []


# --- Pfadsicherheit --------------------------------------------------------------------------------------------


def test_safe_local_path(tmp_path):
    root = tmp_path / "root"
    _write(root, "a/b.txt", "x")
    _write(tmp_path, "secret.txt", "geheim")
    (root / "esc.txt").symlink_to(tmp_path / "secret.txt")
    (root / "dirlink").symlink_to(tmp_path)
    assert files.safe_local_path(str(root), "a/b.txt") == (root / "a/b.txt").resolve()
    for bad in ("../secret.txt", "a/../../secret.txt", "esc.txt", "dirlink/secret.txt", "/etc/passwd", "", "."):
        with pytest.raises(ValueError):
            files.safe_local_path(str(root), bad)


def test_webdav_path():
    src = DataSource(kind="webdav", path="/Dokumente/Wissen")
    assert files.webdav_path(src, "a/b.pdf") == "/Dokumente/Wissen/a/b.pdf"
    for bad in ("../x.pdf", "a/../../x", ""):
        with pytest.raises(ValueError):
            files.webdav_path(src, bad)


async def test_document_file_endpoint(auth, session, corpus):
    source = await _source(session, corpus)
    await index_source(session, source.id)
    docs = await _docs(session, source)
    r = await auth.get(f"/documents/{docs['vertrag.pdf'].id}/file")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline") and r.content.startswith(b"%PDF")
    r = await auth.get(f"/documents/{docs['notizen/heizung.md'].id}/file")
    assert r.headers["content-type"].startswith("text/markdown") and "Brenner" in r.text
    _write(corpus, "seite.html", "<script>alert(1)</script>")
    await index_source(session, source.id)
    html = (await _docs(session, source))["seite.html"]
    r = await auth.get(f"/documents/{html.id}/file")
    assert r.headers["content-security-policy"] == "sandbox" and r.headers["x-content-type-options"] == "nosniff"
    # manipulierter Index-Eintrag: Pfad bzw. Symlink nach außen → 403
    for bad in ("../outside.md", "link.md"):
        doc = Document(source_id=source.id, path=bad, title="x", size=1)
        session.add(doc)
        await session.commit()
        assert (await auth.get(f"/documents/{doc.id}/file")).status_code == 403
    (corpus / "garten.txt").unlink()
    assert (await auth.get(f"/documents/{docs['garten.txt'].id}/file")).status_code == 404
    assert (await auth.get(f"/documents/{uuid.uuid4()}/file")).status_code == 404
    meta = (await auth.get(f"/documents/{docs['vertrag.pdf'].id}")).json()
    assert meta["title"] == "Mietvertrag" and meta["chunk_count"] == 2 and meta["source_id"] == str(source.id)


# --- API -------------------------------------------------------------------------------------------------------


@pytest.fixture
def enqueued(monkeypatch) -> list:
    calls = []

    async def fake(source_id, full=False):
        calls.append((source_id, full))

    monkeypatch.setattr(worker, "enqueue_index", fake)
    return calls


async def test_sources_crud_and_validation(auth, tmp_path, enqueued, corpus, session):
    for body, status in [
        ({"name": "x", "kind": "local", "path": "relativ/pfad"}, 422),
        ({"name": "x", "kind": "local", "path": str(tmp_path / "fehlt")}, 422),
        ({"name": "x", "kind": "local", "path": str(corpus / "garten.txt")}, 422),
        ({"name": "x", "kind": "webdav", "path": "/Dokumente"}, 422),
        ({"name": "x", "kind": "webdav", "path": "/Dokumente", "connection": "gibtsnicht"}, 422),
        ({"name": "x", "kind": "ftp", "path": "/"}, 422),
        ({"name": "", "kind": "local", "path": str(corpus)}, 422),
    ]:
        r = await auth.post("/sources", json=body)
        assert r.status_code == status, (body, r.text)
        assert isinstance(r.json()["detail"], (str, list))
    assert "absolut" in (await auth.post("/sources", json={"name": "x", "kind": "local", "path": "rel"})).json()[
        "detail"]

    r = await auth.post("/sources", json={"name": "Docs", "kind": "local", "path": str(corpus) + "/",
                                          "include": ["*.md", " ", "*.md"]})
    assert r.status_code == 201, r.text
    src = r.json()
    assert src["status"] == "queued" and src["path"] == str(corpus) and src["include"] == ["*.md"]
    assert enqueued == [(uuid.UUID(src["id"]), False)]
    assert (await auth.post("/sources", json={"name": "Docs", "kind": "local", "path": str(corpus)})).status_code == 409

    await index_source(session, uuid.UUID(src["id"]))  # wie der Worker
    listing = (await auth.get("/sources")).json()
    assert [(s["name"], s["document_count"], s["error_count"]) for s in listing] == [("Docs", 1, 0)]
    assert listing[0]["chunk_count"] >= 1 and listing[0]["status"] == "idle"

    r = await auth.patch(f"/sources/{src['id']}", json={"name": "Wissen", "include": []})
    assert r.status_code == 200 and r.json()["name"] == "Wissen" and r.json()["status"] == "queued"
    assert len(enqueued) == 2  # geänderte Filter → neu einreihen
    r = await auth.patch(f"/sources/{src['id']}", json={"enabled": False})
    assert r.json()["enabled"] is False and len(enqueued) == 2
    assert (await auth.post(f"/sources/{src['id']}/reindex")).status_code == 409
    await auth.patch(f"/sources/{src['id']}", json={"enabled": True})
    assert len(enqueued) == 3

    r = await auth.post(f"/sources/{src['id']}/reindex", params={"full": "true"})
    assert r.status_code == 202 and r.json() == {"status": "queued"}
    assert enqueued[-1] == (uuid.UUID(src["id"]), True)

    await index_source(session, uuid.UUID(src["id"]))
    docs = (await auth.get(f"/sources/{src['id']}/documents")).json()
    assert len(docs) == 7 and {"path", "title", "size", "chunk_count", "error", "indexed_at"} <= set(docs[0])
    assert [d["path"] for d in (await auth.get(f"/sources/{src['id']}/documents", params={"errors": "true"})).json()] \
        == ["scan.pdf"]
    assert [d["path"] for d in (await auth.get(f"/sources/{src['id']}/documents", params={"q": "MIETV"})).json()] \
        == ["vertrag.pdf"]

    hits = (await auth.post("/knowledge/search", json={"query": "Wann wird der Brenner gewartet?"})).json()
    assert hits[0]["path"] in ("notizen/heizung.md", "handbuch.docx") and hits[0]["source_name"] == "Wissen"
    assert set(hits[0]) == {"chunk_id", "document_id", "source_id", "source_name", "path", "title", "heading",
                            "page", "snippet", "score"}
    assert (await auth.post("/knowledge/search", json={"query": ""})).status_code == 422
    assert (await auth.post("/knowledge/search", json={"query": "x", "limit": 0})).status_code == 422
    r = await auth.post("/knowledge/search", json={"query": "Brenner", "source_ids": [str(uuid.uuid4())]})
    assert r.json() == []

    assert (await auth.get(f"/sources/{uuid.uuid4()}")).status_code == 404
    assert (await auth.get(f"/sources/{src['id']}")).json()["document_count"] == 7
    assert (await auth.delete(f"/sources/{src['id']}")).status_code == 204
    assert (corpus / "garten.txt").exists()  # Originaldateien bleiben
    assert await session.scalar(select(func.count()).select_from(DocumentChunk)) == 0
    assert (await auth.delete(f"/sources/{src['id']}")).status_code == 404


async def test_enqueue_failure(auth, corpus, monkeypatch):
    async def down(source_id, full=False):
        raise ConnectionError("Redis weg")

    monkeypatch.setattr(worker, "enqueue_index", down)
    r = await auth.post("/sources", json={"name": "d", "kind": "local", "path": str(corpus)})
    assert r.status_code == 201 and r.json()["status"] == "error" and "Redis" in r.json()["last_error"]
    assert (await auth.post(f"/sources/{r.json()['id']}/reindex")).status_code == 503


async def test_requires_token(client):
    assert (await client.get("/sources")).status_code == 401
    assert (await client.post("/knowledge/search", json={"query": "x"})).status_code == 401


async def test_worker_job(session, corpus):
    source = await _source(session, corpus)
    result = await worker.index_source({}, str(source.id))
    assert result["indexed"] == 6
    assert await worker.index_source({}, str(uuid.uuid4())) == {"status": "gelöscht"}


# --- Chat ------------------------------------------------------------------------------------------------------


def _tool_returns(messages) -> list[str]:
    return [p.content for m in messages if isinstance(m, ModelRequest) for p in m.parts
            if isinstance(p, ToolReturnPart)]


async def test_chat_knowledge_search_sources(auth, session, corpus):
    source = await _source(session, corpus)
    await index_source(session, source.id)
    seen = {}

    async def stream(messages, info: AgentInfo):
        returns = _tool_returns(messages)
        seen["instructions"] = info.instructions
        if not returns:
            yield {0: DeltaToolCall("knowledge_search", json.dumps({"query": "Brenner Wartung"}), tool_call_id="c1")}
        elif len(returns) == 1:
            yield {0: DeltaToolCall("knowledge_search", json.dumps({"query": "Kündigungsfrist", "source": "DOCS"}),
                                    tool_call_id="c2")}
        else:
            seen["returns"] = returns
            yield "Der Brenner wird im Oktober gewartet [1]."

    with agent.override(model=FunctionModel(stream_function=stream)):
        events = parse_sse((await auth.post("/chat", json={"message": "Wann wird der Brenner gewartet?"})).text)
    assert events[-1][0] == "done"
    batches = [d["items"] for e, d in events if e == "sources"]
    assert len(batches) == 2
    numbers = [i["n"] for b in batches for i in b]
    assert numbers == list(range(1, len(numbers) + 1))  # fortlaufend über beide Suchen
    first = batches[0][0]
    assert set(first) == {"n", "document_id", "title", "path", "heading", "page", "source_name"}
    assert first["source_name"] == "docs"
    assert any(i["path"] == "vertrag.pdf" and i["page"] == 2 for i in batches[1])
    assert seen["returns"][0].startswith("[1] ") and f"[{len(batches[0]) + 1}] " in seen["returns"][1]
    assert "(S. 2)" in seen["returns"][1]
    assert "knowledge_search" in seen["instructions"] and "[1]" in seen["instructions"]

    conv = (await auth.get(f"/conversations/{events[0][1]['id']}")).json()
    assert conv["messages"][0]["sources"] == []
    assert conv["messages"][1]["sources"] == [i for b in batches for i in b]
    msg = await session.get(Message, uuid.UUID(conv["messages"][1]["id"]))
    assert msg.meta["sources"][0]["n"] == 1

    # Folgefrage: Quellen der früheren Antwort stehen im Verlauf
    async def capture(messages, info):
        seen["history"] = str(messages)
        yield "ok"

    with agent.override(model=FunctionModel(stream_function=capture)):
        await auth.post("/chat", json={"conversation_id": events[0][1]["id"], "message": "Und weiter?"})
    assert "Quellen: [1]" in seen["history"]


async def test_chat_knowledge_search_no_hits_and_unknown_source(auth):
    seen = {}

    async def stream(messages, info: AgentInfo):
        returns = _tool_returns(messages)
        if not returns:
            yield {0: DeltaToolCall("knowledge_search", json.dumps({"query": "Quantenphysik"}), tool_call_id="c1")}
        elif len(returns) == 1:
            yield {0: DeltaToolCall("knowledge_search", json.dumps({"query": "x", "source": "nix"}), tool_call_id="c2")}
        else:
            seen["returns"] = returns
            yield "Dazu habe ich nichts gefunden."

    with agent.override(model=FunctionModel(stream_function=stream)):
        events = parse_sse((await auth.post("/chat", json={"message": "Was steht zu Quantenphysik drin?"})).text)
    assert events[-1][0] == "done" and not [e for e, _ in events if e == "sources"]
    assert seen["returns"][0].startswith("Keine passenden Dokumente gefunden")
    assert "nicht gefunden" in seen["returns"][1]
    conv = (await auth.get(f"/conversations/{events[0][1]['id']}")).json()
    assert conv["messages"][1]["sources"] == []


async def test_chat_survives_index_failure(auth, monkeypatch):
    async def broken(*a, **kw):
        raise RuntimeError("Index kaputt")

    monkeypatch.setattr(knowledge, "search", broken)

    async def stream(messages, info: AgentInfo):
        if not _tool_returned(messages):
            yield {0: DeltaToolCall("knowledge_search", json.dumps({"query": "x"}), tool_call_id="c1")}
        else:
            yield "Die Suche ist gerade nicht verfügbar."

    with agent.override(model=FunctionModel(stream_function=stream)):
        events = parse_sse((await auth.post("/chat", json={"message": "Suche x"})).text)
    assert events[-1][0] == "done"
    assert "".join(d["text"] for e, d in events if e == "token") == "Die Suche ist gerade nicht verfügbar."


# --- WebDAV-Quelle gegen die Testinstanz -----------------------------------------------------------------------

NC_ENV = ("HERMANN_TEST_NC_URL", "HERMANN_TEST_NC_USER", "HERMANN_TEST_NC_PASSWORD")


def _nc_reachable() -> bool:
    if not all(os.environ.get(k) for k in NC_ENV):
        return False
    try:
        return httpx.get(f"{os.environ['HERMANN_TEST_NC_URL']}/status.php", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.mark.skipif(not _nc_reachable(), reason="Nextcloud-Testinstanz (HERMANN_TEST_NC_*) nicht verfügbar")
async def test_webdav_source(auth, session, enqueued):
    nc = NextcloudAuth(*(os.environ[k] for k in NC_ENV))
    base = f"/hermann-wissen-{uuid.uuid4().hex[:8]}"
    session.add(Connection(type="nextcloud", name="nc-test", base_url=nc.base_url, username=nc.username,
                           secret_encrypted=crypto.encrypt(nc.password)))
    await session.commit()
    async with httpx.AsyncClient(auth=(nc.username, nc.password), timeout=20) as dav:
        for d in (base, f"{base}/Ärger Ordner", f"{base}/.versteckt"):
            (await dav.request("MKCOL", webdav.file_url(nc, d))).raise_for_status()
        for f, data in ((f"{base}/Über mich.md", "# Über mich\nIch wohne in Köln.".encode()),
                        (f"{base}/Ärger Ordner/vertrag.pdf", make_pdf(["Kündigungsfrist drei Monate"])),
                        (f"{base}/.versteckt/x.md", b"geheim"), (f"{base}/bild.png", b"\x89PNG")):
            (await dav.put(webdav.file_url(nc, f), content=data)).raise_for_status()
        try:
            r = await auth.post("/sources", json={"name": "nc", "kind": "webdav", "path": base + "/",
                                                  "connection": "nc-test"})
            assert r.status_code == 201, r.text
            sid = uuid.UUID(r.json()["id"])
            stats = await index_source(session, sid)
            assert (stats.files, stats.indexed, stats.errors) == (2, 2, 0)
            hits = (await auth.post("/knowledge/search", json={"query": "Kündigungsfrist"})).json()
            assert hits[0]["path"] == "Ärger Ordner/vertrag.pdf" and hits[0]["page"] == 1
            r = await auth.get(f"/documents/{hits[0]['document_id']}/file")
            assert r.status_code == 200 and r.content.startswith(b"%PDF") and r.headers["content-type"] == \
                "application/pdf"
            assert r.headers["content-disposition"].startswith("inline")

            await dav.delete(webdav.file_url(nc, f"{base}/Über mich.md"))
            stats = await index_source(session, sid)
            assert (stats.removed, stats.unchanged) == (1, 1)
        finally:
            await dav.delete(webdav.file_url(nc, base))


# --- Echte Embeddings ------------------------------------------------------------------------------------------


@pytest.mark.ollama
@pytest.mark.skipif(os.environ.get("HERMANN_TEST_OLLAMA") != "1", reason="HERMANN_TEST_OLLAMA=1 für echten Ollama-Test")
async def test_real_embeddings_german_corpus(session, tmp_path):
    root = tmp_path / "wissen"
    _write(root, "heizung.md", "# Heizung\n## Wartung\nDer Gasbrenner im Keller wird jedes Jahr im Oktober vom "
                               "Installateur Müller gewartet. Die Kosten liegen bei 180 Euro.")
    _write(root, "auto.md", "# Auto\nDer VW Golf muss im März 2027 zur Hauptuntersuchung beim TÜV.")
    _write(root, "garten.md", "# Garten\nTomaten erst nach den Eisheiligen Mitte Mai auspflanzen, "
                              "vorher im Gewächshaus vorziehen.")
    _write(root, "vertrag.pdf", make_pdf(["Mietvertrag Wohnung Lindenstraße 5",
                                          "Die Kündigungsfrist beträgt drei Monate zum Monatsende."]))
    source = await _source(session, root)
    await index_source(session, source.id)
    for query, expected in [
        ("Wann kommt der Techniker für die Heizung?", "heizung.md"),
        ("Wann muss das Fahrzeug zur Prüfung?", "auto.md"),
        ("Ab wann darf ich Gemüse ins Beet setzen?", "garten.md"),
        ("Wie lange vorher muss ich die Wohnung kündigen?", "vertrag.pdf"),
    ]:
        hits = await knowledge.search(session, query, limit=3)
        assert hits and hits[0].path == expected, (query, [(h.path, h.score) for h in hits])
    assert await knowledge._vector_ranks(session, "Wer gewann die Fußball-WM 1954?", None) == []


def test_glob_doppelstern_trifft_auch_wurzeldateien():
    assert files.wanted("heizung.md", 10, ["**/*.md"], [])
    assert files.wanted("a/b/heizung.md", 10, ["**/*.md"], [])
    assert not files.wanted("heizung.pdf", 10, ["**/*.md"], [])
    assert not files.wanted("heizung.md", 10, [], ["**/*.md"])
