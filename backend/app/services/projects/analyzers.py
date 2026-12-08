"""Stack-Analyse aus Dateien, ohne Code auszuführen (ADR-0007): composer.json/lock, pyproject.toml/uv.lock/poetry.lock,
Symfony (bundles.php, services.yaml, config/packages), Contao-DCA (Regex).

Manifeste werden im Root gesucht, sonst im ersten Unterordner (z. B. `backend/pyproject.toml`).
"""
import json
import re
import tomllib
from typing import Protocol

MAX_DCA = 200


class Files(Protocol):
    async def list_files(self) -> list[str]: ...
    async def read(self, rel: str) -> str | None: ...


def _find(files: list[str], name: str) -> str | None:
    """`name` im Root, sonst in einem Unterordner erster Ebene (alphabetisch)."""
    if name in files:
        return name
    nested = sorted(f for f in files if f.count("/") == 1 and f.endswith("/" + name))
    return nested[0] if nested else None


def _dir(path: str) -> str:
    return path.rsplit("/", 1)[0] + "/" if "/" in path else ""


# --- Composer / Symfony / Contao -------------------------------------------------------------------------------

PLATFORM = re.compile(r"^(php|php-64bit|hhvm|ext-.+|lib-.+|composer(-plugin|-runtime)?-api|composer)$")


def composer_lock_versions(text: str) -> dict[str, str]:
    data = json.loads(text)
    return {p["name"]: p["version"] for key in ("packages", "packages-dev") for p in data.get(key) or []
            if p.get("name") and p.get("version")}


def _bundles(text: str) -> list[str]:
    return list(dict.fromkeys(m.split("\\")[-1] for m in re.findall(r"([\w\\]+)::class\s*=>", text)))


def _skip_string(text: str, i: int) -> int:
    quote, i = text[i], i + 1
    while i < len(text) and text[i] != quote:
        i += 2 if text[i] == "\\" else 1
    return i + 1


def _array_keys(text: str, start: int) -> list[str]:
    """Schlüssel der ersten Ebene eines PHP-Arrays ab `[`/`array(` bei start (Strings/Kommentare berücksichtigt)."""
    keys, depth, i = [], 0, start
    while i < len(text):
        c = text[i]
        if c in "'\"":
            if depth == 1:
                m = re.match(r"(['\"])([\w-]+)\1\s*=>", text[i:])
                if m:
                    keys.append(m.group(2))
            i = _skip_string(text, i)
            continue
        if text.startswith("//", i) or c == "#":
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i)
            i = len(text) if end < 0 else end + 2
            continue
        if c in "[(":
            depth += 1
        elif c in "])":
            depth -= 1
            if depth == 0:
                break
        i += 1
    return keys


def dca_table(text: str, filename: str) -> dict:
    """Tabellenname und Feldanzahl einer DCA-Datei (beide Schreibweisen: verschachteltes Array und
    `$GLOBALS['TL_DCA']['tl_x']['fields']['name'] = …`)."""
    m = re.search(r"\$GLOBALS\[['\"]TL_DCA['\"]\]\[['\"]([\w-]+)['\"]\]", text)
    table = m.group(1) if m else filename.rsplit("/", 1)[-1].removesuffix(".php")
    fields = set(re.findall(r"\[['\"]fields['\"]\]\[['\"]([\w-]+)['\"]\]", text))
    for m in re.finditer(r"['\"]fields['\"]\s*=>\s*(\[|array\s*\()", text):
        fields.update(_array_keys(text, m.end() - 1))
    return {"table": table, "fields": len(fields), "file": filename}


async def _composer(files: list[str], repo: Files, stack: dict) -> None:
    path = _find(files, "composer.json")
    if not path or (text := await repo.read(path)) is None:
        return
    data = json.loads(text)
    require = {k: v for k, v in (data.get("require") or {}).items() if not PLATFORM.match(k)}
    require_dev = {k: v for k, v in (data.get("require-dev") or {}).items() if not PLATFORM.match(k)}
    stack["composer"] = {"name": data.get("name"), "php": (data.get("require") or {}).get("php"),
                         "require": require, "require_dev": require_dev, "path": path, "locked": {}}
    lock = await repo.read(_dir(path) + "composer.lock")
    if lock:
        stack["composer"]["locked"] = composer_lock_versions(lock)
    all_req = require | require_dev
    locked = stack["composer"]["locked"]
    root = _dir(path)

    # Version: installierte (composer.lock), sonst Constraint aus composer.json
    symfony_version = locked.get("symfony/framework-bundle") or all_req.get("symfony/framework-bundle") or ((data.get("extra") or {}).get("symfony") or {}).get(
        "require")
    bundles_text = await repo.read(root + "config/bundles.php")
    if symfony_version or bundles_text:
        stack["symfony"] = {
            "version": symfony_version, "bundles": _bundles(bundles_text) if bundles_text else [],
            "services_config": root + "config/services.yaml" in files,
            "packages": sorted(f.removeprefix(root + "config/packages/") for f in files
                               if f.startswith(root + "config/packages/") and f.endswith((".yaml", ".yml", ".php"))),
        }

    contao_version = next((locked.get(k) or all_req[k] for k in ("contao/core-bundle", "contao/manager-bundle") if k in all_req), None)
    dca_files = sorted(f for f in files if f.startswith(root) and re.search(r"(^|/)contao/dca/[^/]+\.php$", f)
                       and "/vendor/" not in f"/{f}")[:MAX_DCA]
    if contao_version or dca_files:
        tables = []
        for f in dca_files:
            if (t := await repo.read(f)) is not None:
                tables.append(dca_table(t, f))
        stack["contao"] = {"version": contao_version, "dca_tables": tables}


# --- Python ----------------------------------------------------------------------------------------------------

REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*(.*)$")


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_requirement(req: str) -> tuple[str, str] | None:
    """`"fastapi>=0.115 ; python_version<'3.13'"` → ("fastapi", ">=0.115")."""
    m = REQ_NAME.match(req.split(";", 1)[0])
    return (normalize(m.group(1)), m.group(3).strip().strip("()")) if m else None


def lock_versions(text: str) -> dict[str, str]:
    """uv.lock / poetry.lock: [[package]] name + version."""
    return {normalize(p["name"]): p["version"] for p in tomllib.loads(text).get("package", [])
            if "name" in p and "version" in p}


async def _pyproject(files: list[str], repo: Files, stack: dict) -> None:
    path = _find(files, "pyproject.toml")
    if not path or (text := await repo.read(path)) is None:
        return
    data = tomllib.loads(text)
    project = data.get("project") or {}
    poetry = (data.get("tool") or {}).get("poetry") or {}
    deps = list(project.get("dependencies") or [])
    dev = [d for group in (data.get("dependency-groups") or {}).values() for d in group if isinstance(d, str)]
    poetry_groups = [(poetry.get("dependencies"), deps), (poetry.get("dev-dependencies"), dev)]
    poetry_groups += [(g.get("dependencies"), dev) for g in (poetry.get("group") or {}).values()]
    for table, target in poetry_groups:
        for name, spec in (table or {}).items():
            if name.lower() != "python":
                version = spec if isinstance(spec, str) else (spec or {}).get("version", "")
                target.append(f"{name}{_poetry_spec(version)}")
    stack["pyproject"] = {
        "name": project.get("name") or poetry.get("name"), "requires_python": project.get("requires-python")
        or (poetry.get("dependencies") or {}).get("python"), "dependencies": deps, "dev_dependencies": dev,
        "path": path, "locked": {},
    }
    for lock in ("uv.lock", "poetry.lock"):
        if (text := await repo.read(_dir(path) + lock)) is not None:
            stack["pyproject"]["locked"] = lock_versions(text)
            stack["pyproject"]["lock_file"] = lock
            break


def _poetry_spec(version: str) -> str:
    version = version.strip()
    if not version or version == "*":
        return ""
    if version[0] in "^~":  # Poetry-Kurzform: untere Grenze reicht für den Abgleich
        return ">=" + version.lstrip("^~")
    return version if version[0] in "<>=!" else "==" + version


# --- Gesamt ----------------------------------------------------------------------------------------------------

LANGUAGE_MARKERS = {
    "composer.json": "php", "pyproject.toml": "python", "setup.py": "python", "requirements.txt": "python",
    "package.json": "javascript", "tsconfig.json": "typescript", "go.mod": "go", "Cargo.toml": "rust",
}


async def analyze_stack(repo: Files) -> dict:
    """`stack`-Teil des Snapshots. composer/pyproject/symfony/contao fehlen → None."""
    files = await repo.list_files()
    languages = []
    for f in files:
        if f.count("/") <= 1 and (lang := LANGUAGE_MARKERS.get(f.rsplit("/", 1)[-1])) and lang not in languages:
            languages.append(lang)
    stack: dict = {"languages": sorted(languages), "composer": None, "pyproject": None, "symfony": None,
                   "contao": None}
    errors = []
    for part in (_composer, _pyproject):
        try:
            await part(files, repo, stack)
        except (ValueError, tomllib.TOMLDecodeError, AttributeError, TypeError) as exc:
            errors.append(f"{part.__name__.strip('_')}: {exc}")
    stack["errors"] = errors or None
    return stack
