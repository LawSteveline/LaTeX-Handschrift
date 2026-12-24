"""Data-only LaTeX tool libraries; no Python or shell code is loaded."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

ID_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{0,49}$")
PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,79}$")
MARKER_RE = re.compile(r"(?m)^% FORMELBLATT-PAKET: ([A-Za-z][A-Za-z0-9_.-]{0,79})\s*$")
TIKZ_RE = re.compile(r"(?m)^% FORMELBLATT-TIKZ: ([A-Za-z][A-Za-z0-9_.-]{0,79})\s*$")
LIBRARY_RE = re.compile(r"(?m)^% FORMELBLATT-BIBLIOTHEK: ([A-Za-z][A-Za-z0-9_-]{0,49})\s*$")
MAX_BYTES = 100_000


@dataclass(frozen=True)
class LatexTool:
    id: str
    title: str
    description: str
    template: str
    default: str
    icon: str = "generic"

    def make_text(self, selected: str) -> str:
        return self.template.replace("{{auswahl}}", selected if selected else self.default)


@dataclass(frozen=True)
class LatexLibrary:
    id: str
    title: str
    description: str
    packages: tuple[str, ...]
    tikz_libraries: tuple[str, ...]
    tools: tuple[LatexTool, ...]


def _field(data, key, *, limit=160, optional=False):
    value = data.get(key, "" if optional else None)
    if not isinstance(value, str) or (not optional and not value.strip()) or len(value) > limit or "\x00" in value:
        raise ValueError(f"Ungültiges Feld: {key}")
    return value


def _names(data, key):
    values = data.get(key, [])
    if not isinstance(values, list) or len(values) > 30 or any(not isinstance(n, str) or not PACKAGE_RE.fullmatch(n) for n in values):
        raise ValueError(f"Ungültige Einträge: {key}")
    return tuple(dict.fromkeys(values))


def load_library(path: Path) -> LatexLibrary:
    raw = Path(path).read_bytes()
    if len(raw) > MAX_BYTES: raise ValueError("Bibliotheksdatei ist zu groß")
    try: data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError) as exc: raise ValueError("Keine gültige UTF-8-JSON-Datei") from exc
    if not isinstance(data, dict): raise ValueError("Die Bibliothek muss ein JSON-Objekt sein")
    identifier = _field(data, "id", limit=50)
    if not ID_RE.fullmatch(identifier): raise ValueError("Ungültige Bibliotheks-ID")
    tools = data.get("werkzeuge")
    if not isinstance(tools, list) or not 1 <= len(tools) <= 40: raise ValueError("Eine Bibliothek benötigt 1 bis 40 Werkzeuge")
    result = []
    seen = set()
    for item in tools:
        if not isinstance(item, dict): raise ValueError("Werkzeug muss ein Objekt sein")
        tool_id = _field(item, "id", limit=50)
        if not ID_RE.fullmatch(tool_id) or tool_id in seen: raise ValueError("Ungültige oder doppelte Werkzeug-ID")
        seen.add(tool_id)
        template = _field(item, "vorlage", limit=12000)
        if template.count("{{auswahl}}") > 1: raise ValueError("{{auswahl}} darf höchstens einmal vorkommen")
        icon = _field(item, "symbol", limit=30, optional=True) or "generic"
        if not ID_RE.fullmatch(icon): raise ValueError("Ungültiger Symbolname")
        result.append(LatexTool(tool_id, _field(item, "name"), _field(item, "beschreibung", limit=1000, optional=True), template, _field(item, "standard", limit=2000, optional=True), icon))
    return LatexLibrary(identifier, _field(data, "name"), _field(data, "beschreibung", limit=1000, optional=True), _names(data, "pakete"), _names(data, "tikz_bibliotheken"), tuple(result))


def load_libraries(directory: Path):
    libraries, errors, seen = [], [], set()
    if not directory.exists(): return libraries, errors
    for path in sorted(directory.glob('*.json')):
        try:
            library = load_library(path)
            if library.id.casefold() in seen: raise ValueError("Doppelte Bibliotheks-ID")
            seen.add(library.id.casefold()); libraries.append(library)
        except (OSError, ValueError) as exc:
            errors.append(f"{path.name}: {exc}")
    return libraries, errors


def declaration_lines(library: LatexLibrary, source: str) -> str:
    packages = set(MARKER_RE.findall(source))
    tikz = set(TIKZ_RE.findall(source))
    libraries = set(LIBRARY_RE.findall(source))
    return (('' if library.id in libraries else f"% FORMELBLATT-BIBLIOTHEK: {library.id}\n")
            + ''.join(f"% FORMELBLATT-PAKET: {name}\n" for name in library.packages if name not in packages)
            + ''.join(f"% FORMELBLATT-TIKZ: {name}\n" for name in library.tikz_libraries if name not in tikz))


def extra_preamble(source: str) -> str:
    packages = dict.fromkeys(MARKER_RE.findall(source))
    tikz = dict.fromkeys(TIKZ_RE.findall(source))
    package_setup = ''.join(f"\\@ifpackageloaded{{{name}}}{{}}{{\\usepackage{{{name}}}}}\n" for name in packages)
    if package_setup: package_setup = '\\makeatletter\n' + package_setup + '\\makeatother\n'
    return package_setup + ''.join(f"\\usetikzlibrary{{{name}}}\n" for name in tikz)
