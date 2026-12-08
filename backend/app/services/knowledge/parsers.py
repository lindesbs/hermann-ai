"""Text aus Dateien extrahieren (ADR-0006) und überschriftenbasiert in Chunks teilen.

parse() liefert Blöcke (Überschriftenpfad, Seite, Text); chunk() teilt sie in ~1200 Zeichen mit ~150 Überlappung.
Nicht unterstützte Dateien erkennt supported() am Dateinamen – sie werden gar nicht erst indexiert.
"""
import io
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

HEADING_SEP = " › "
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 150
MIN_CHUNK = 200  # kürzere Abschnitte unter derselben Überschrift werden zusammengelegt

TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
    ".xml", ".html", ".htm", ".css", ".scss", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".vue", ".svelte", ".py",
    ".sh", ".bash", ".sql", ".java", ".kt", ".c", ".h", ".cpp", ".hpp", ".cs", ".go", ".rs", ".rb", ".php", ".lua",
    ".tex", ".org", ".adoc",
}
CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".md": "text/markdown", ".markdown": "text/markdown", ".html": "text/html", ".htm": "text/html",
    ".csv": "text/csv", ".json": "application/json", ".xml": "application/xml",
}
SUPPORTED = TEXT_EXTENSIONS | {".pdf", ".docx", ".odt", ".xlsx"}


class ParseError(Exception):
    """Datei lässt sich nicht lesen (deutsche Meldung, landet in Document.error)."""


@dataclass
class Block:
    text: str
    headings: list[str] = field(default_factory=list)
    page: int | None = None


@dataclass
class Parsed:
    title: str | None
    blocks: list[Block]


@dataclass
class Chunk:
    text: str
    heading: str | None
    page: int | None


def suffix(path: str) -> str:
    return PurePosixPath(path).suffix.lower()


def supported(path: str) -> bool:
    return suffix(path) in SUPPORTED


def content_type(path: str) -> str:
    ext = suffix(path)
    return CONTENT_TYPES.get(ext) or ("text/plain" if ext in TEXT_EXTENSIONS else "application/octet-stream")


def decode_text(data: bytes) -> str:
    if b"\x00" in data[:8192]:
        raise ParseError("Binärdatei, kein Text")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


# --- Formate ---------------------------------------------------------------------------------------------------


def _set_heading(stack: list[str], level: int, text: str) -> list[str]:
    return [*stack[: max(level - 1, 0)], text]


def parse_markdown(text: str) -> Parsed:
    blocks: list[Block] = []
    stack: list[str] = []
    buf: list[str] = []
    title = None
    fence = False

    def flush():
        if "".join(buf).strip():
            blocks.append(Block("\n".join(buf).strip(), list(stack)))
        buf.clear()

    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        m = None if fence else re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if m:
            flush()
            level, heading = len(m.group(1)), m.group(2).strip()
            if level == 1 and title is None:
                title = heading
            stack = _set_heading(stack, level, heading)
        else:
            buf.append(line)
    flush()
    return Parsed(title, blocks)


def parse_plain(text: str) -> Parsed:
    return Parsed(None, [Block(text.strip())] if text.strip() else [])


def parse_pdf(data: bytes) -> Parsed:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ParseError("PDF ist verschlüsselt")
        blocks = [
            Block(text.strip(), page=i)
            for i, page in enumerate(reader.pages, start=1)
            if (text := page.extract_text() or "").strip()
        ]
        title = (reader.metadata.title if reader.metadata else None) or None
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        raise ParseError(f"PDF nicht lesbar: {exc}") from exc
    return Parsed(str(title).strip() if title else None, blocks)


def _heading_level(style_name: str) -> int | None:
    """„Heading 2“/„Überschrift 2“ → 2, „Title“/„Titel“ → 0."""
    if style_name in ("Title", "Titel"):
        return 0
    m = re.match(r"^(Heading|Überschrift)\s*(\d)$", style_name or "")
    return int(m.group(2)) if m else None


def parse_docx(data: bytes) -> Parsed:
    import docx
    from docx.table import Table

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise ParseError(f"DOCX nicht lesbar: {exc}") from exc
    title = document.core_properties.title or None
    blocks: list[Block] = []
    stack: list[str] = []
    buf: list[str] = []

    def flush():
        if buf:
            blocks.append(Block("\n".join(buf), list(stack)))
            buf.clear()

    for item in document.iter_inner_content():
        if isinstance(item, Table):
            buf.extend(" | ".join(c.text.strip() for c in row.cells) for row in item.rows)
            continue
        text = item.text.strip()
        if not text:
            continue
        level = _heading_level(item.style.name if item.style is not None else "")
        if level is None:
            buf.append(text)
        elif level == 0:
            title = title or text
        else:
            flush()
            title = title or (text if level == 1 else None)
            stack = _set_heading(stack, level, text)
    flush()
    return Parsed(title, blocks)


def parse_odt(data: bytes) -> Parsed:
    from odf import opendocument, teletype
    from odf.namespaces import TEXTNS

    try:
        document = opendocument.load(io.BytesIO(data))
    except Exception as exc:
        raise ParseError(f"ODT nicht lesbar: {exc}") from exc
    blocks: list[Block] = []
    stack: list[str] = []
    buf: list[str] = []
    title: str | None = None

    def flush():
        if buf:
            blocks.append(Block("\n".join(buf), list(stack)))
            buf.clear()

    def walk(node):
        nonlocal stack, title
        for child in node.childNodes:
            qname = getattr(child, "qname", None)
            if qname == (TEXTNS, "h"):
                text = teletype.extractText(child).strip()
                if text:
                    flush()
                    level = int(child.getAttribute("outlinelevel") or 1)
                    title = title or (text if level == 1 else None)
                    stack = _set_heading(stack, level, text)
            elif qname == (TEXTNS, "p"):
                if text := teletype.extractText(child).strip():
                    buf.append(text)
            elif getattr(child, "childNodes", None):
                walk(child)

    walk(document.text)
    flush()
    return Parsed(title, blocks)


def parse_xlsx(data: bytes) -> Parsed:
    import openpyxl

    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise ParseError(f"XLSX nicht lesbar: {exc}") from exc
    blocks = []
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            cells = ["" if v is None else str(v) for v in row]
            if any(cells):
                rows.append(" | ".join(cells).rstrip(" |"))
        if rows:
            blocks.append(Block("\n".join(rows), [f"Tabelle {ws.title}"]))
    wb.close()
    return Parsed(wb.properties.title or None, blocks)


def parse(path: str, data: bytes) -> Parsed:
    """Wirft ParseError; leere Ergebnisse (z. B. gescanntes PDF) erkennt der Aufrufer an fehlenden Blöcken."""
    ext = suffix(path)
    if ext == ".pdf":
        return parse_pdf(data)
    if ext == ".docx":
        return parse_docx(data)
    if ext == ".odt":
        return parse_odt(data)
    if ext == ".xlsx":
        return parse_xlsx(data)
    if ext in (".md", ".markdown"):
        return parse_markdown(decode_text(data))
    if ext in TEXT_EXTENSIONS:
        return parse_plain(decode_text(data))
    raise ParseError("Dateityp wird nicht unterstützt")


# --- Chunking --------------------------------------------------------------------------------------------------


def _split_long(text: str, size: int) -> list[str]:
    """Teilt einen zu langen Absatz an Satz- bzw. Wortgrenzen."""
    parts, rest = [], text
    while len(rest) > size:
        window = rest[:size]
        cut = max(window.rfind(". "), window.rfind("\n"), window.rfind("! "), window.rfind("? "))
        if cut < size // 2:
            cut = window.rfind(" ")
        if cut < size // 2:
            cut = size - 1
        parts.append(rest[: cut + 1].strip())
        rest = rest[cut + 1:]
    if rest.strip():
        parts.append(rest.strip())
    return parts


def _tail(text: str, n: int) -> str:
    if len(text) <= n:
        return text
    tail = text[-n:]
    space = tail.find(" ")
    return tail[space + 1:] if 0 <= space < n // 2 else tail


def _merge_small(blocks: list[Block]) -> list[Block]:
    """Sehr kurze Unterabschnitte an den vorigen Block derselben Seite anhängen (Unterüberschrift wird Text)."""
    out: list[Block] = []
    last: list[str] = []  # zuletzt eingefügter Überschriftenpfad im aktuellen Block
    for b in blocks:
        prev = out[-1] if out else None
        if (prev and prev.page == b.page and len(prev.text) + len(b.text) < CHUNK_SIZE
                and (len(b.text) < MIN_CHUNK or len(prev.text) < MIN_CHUNK)
                and b.headings[: len(prev.headings)] == prev.headings):  # gleicher oder tieferer Abschnitt
            common = next((i for i, (x, y) in enumerate(zip(last, b.headings, strict=False)) if x != y),
                          min(len(last), len(b.headings)))
            prefix = "\n".join(b.headings[max(common, len(prev.headings)):])
            prev.text = f"{prev.text}\n\n{prefix + chr(10) if prefix else ''}{b.text}"
            last = b.headings
            continue
        out.append(Block(b.text, list(b.headings), b.page))
        last = b.headings
    return out


def chunk(blocks: list[Block], size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[Chunk]:
    """Chunks überschreiten keine Überschriften-/Seitengrenzen; innerhalb eines Blocks ~overlap Zeichen Überlappung."""
    chunks: list[Chunk] = []
    for block in _merge_small(blocks):
        heading = HEADING_SEP.join(block.headings) or None
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", block.text) if p.strip()]
        pieces = [piece for p in paragraphs for piece in _split_long(p, size - overlap)]
        current = ""
        for piece in pieces:
            if current and len(current) + len(piece) + 2 > size:
                chunks.append(Chunk(current, heading, block.page))
                current = _tail(current, overlap)
            current = f"{current}\n\n{piece}" if current else piece
        if current.strip():
            chunks.append(Chunk(current, heading, block.page))
    return chunks
