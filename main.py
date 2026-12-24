from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import sys
import tempfile
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from pathlib import Path

import fitz
from PIL import Image
from PySide6.QtCore import Qt, QThread, Signal, QEvent, QTimer, QByteArray, QSettings, QSize
from PySide6.QtGui import QImage, QPixmap, QShortcut, QKeySequence, QTextCursor
from shiboken6 import getCppPointer
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QFormLayout, QDoubleSpinBox, QInputDialog,
    QGroupBox, QHBoxLayout, QLabel, QListWidget, QMainWindow,
    QMessageBox, QPushButton, QPlainTextEdit, QSplitter, QTabWidget, QVBoxLayout,
    QWidget, QScrollArea, QSizePolicy, QSpinBox, QCheckBox, QDockWidget, QComboBox, QMenu, QTabBar, QToolButton, QProgressBar, QLineEdit, QButtonGroup,
)
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from document_import import import_document, upgrade_positioned_pdf_source
from latex_tools import extra_preamble
from page_layout import PageLayoutDialog, read_layout, write_layout, layout_tex
from ink import InkDocument, overlay_pdf, validate_ink
from ink_page import InkPage
from flow_layout import prepare_flow_document, measured_flow_heights, measured_flow_positions, BOX as FLOW_BOX
from quick_icons import quick_icon

APP_NAME = "Formelblatt"
ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
if getattr(sys, "frozen", False) and ROOT.name == "Formelblatt" and ROOT.parent.name == "dist" and (ROOT.parent.parent / "main.py").exists():
    ROOT = ROOT.parent.parent  # Development build shares existing projects and profiles.
INK_COLORS = {"red": (180, 35, 35), "blue": (25, 70, 170), "green": (25, 120, 65), "orange": (190, 95, 15)}
PDF_COLOR_RE = re.compile(r"text=\{rgb,255:red,(\d+);green,(\d+);blue,(\d+)\}")


def pdf_text_colors(source: str) -> dict:
    result = {}
    for match in PDF_COLOR_RE.finditer(source):
        rgb = tuple(min(255, int(value)) for value in match.groups())
        if rgb != (0, 0, 0): result["pdf_%02x%02x%02x" % rgb] = rgb
    for value in re.findall(r'\\textcolor\s*\[HTML\]\s*\{([0-9A-Fa-f]{6})\}', source):
        rgb = tuple(int(value[i:i+2], 16) for i in (0, 2, 4))
        if rgb != (0, 0, 0): result['pdf_' + value.lower()] = rgb
    return result
STATE_FILE = ROOT / ".formelblatt_state.json"
WORKSPACE_FILE = ROOT / ".formelblatt_workspace.json"
RENDER_VERSION = 14


def source_digest(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def root_hook_fraction(path: Path) -> float:
    """Keep the rising hook of a root sample, excluding its handwritten bar."""
    try:
        with Image.open(path) as image:
            image = image.convert('RGBA')
            pixels = image.load(); width, height = image.size
            ink = [(x, y) for y in range(height) for x in range(width)
                   if pixels[x, y][3] > 30 and min(pixels[x, y][:3]) < 220]
        if not ink or width < 2: return .4
        top = min(y for _, y in ink); bottom = max(y for _, y in ink)
        threshold = top + max(1, (bottom - top) * .18)
        corner = min(x for x, y in ink if y <= threshold)
        return max(.15, min(.95, (corner + max(2, width * .04)) / width))
    except (OSError, ValueError):
        return .4


def profile_digest(directory: Path) -> str:
    digest = hashlib.sha256()
    if directory.is_dir():
        for path in sorted(directory.iterdir()):
            if path.is_file() and (path.name == "metrics.json" or re.fullmatch(r"char_\d+_v[123]\.(?:png|pdf)", path.name)):
                stat = path.stat()
                digest.update(f"{path.name}:{stat.st_size}:{stat.st_mtime_ns}\n".encode("utf-8"))
    return digest.hexdigest()
TEMPLATE_CHARS = list("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyzÄÖÜäöüß0123456789.,:;!?+-=*/()[]{}<>|_`'\"%&") + [
    "Delta", "lambda", "beta", "gamma", "pm", "infty", "nabla", "theta", "mu", "sigma", "omega", "partial", "rightarrow", "leq", "geq", "neq", "approx", "cdot", "times", "sum", "int", "sqrt", "pi", "alpha", "epsilon", "phi", "rho", "tau", "xi", "zeta", "eta", "kappa", "nu", "chi", "psi", "Gamma", "Lambda", "Omega", "Sigma", "Theta", "Phi", "Pi", "in", "subset", "forall", "exists", "emptyset", "ell", "hbar", "degree"
]
SYMBOL_LABELS = dict(zip(
    TEMPLATE_CHARS[-50:],
    ["Δ", "λ", "β", "γ", "±", "∞", "∇", "θ", "μ", "σ", "ω", "∂", "→", "≤", "≥", "≠", "≈", "⋅", "×", "∑", "∫", "√", "π", "α", "ε", "φ", "ρ", "τ", "ξ", "ζ", "η", "κ", "ν", "χ", "ψ", "Γ", "Λ", "Ω", "Σ", "Θ", "Φ", "Π", "∈", "⊂", "∀", "∃", "∅", "ℓ", "ℏ", "°"]
))
BLOCK_RE = re.compile(r"\\begin\{Sheet(Block|WideBlock)\}\{([^{}]+)\}\{([^{}]+)\}\{([^{}]+)\}\{([^{}]+)\}\{([^{}]+)\}(.*?)\\end\{Sheet(?:Wide)?Block\}", re.S)
PAGE_BREAK_RE = re.compile(r"(?m)^[ \t]*(?:\\null[ \t]*)?\\(?:SheetPage|clearpage|newpage)\b[ \t]*(?:%[^\r\n]*)?\r?$")


def automatic_metrics(key: str) -> dict:
    """Assign typographic zones independently of the size of the written sample."""
    if key in ("g", "j", "p", "q", "y"):
        height, baseline = .76, .23
    elif key in "bdfhkltABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÜ0123456789":
        height, baseline = .76, .03
    elif key in "äöü":
        height, baseline = .75, .03
    elif key in "abcdefghijklmnopqrstuvwxyzß":
        height, baseline = .53, .03
    elif key in ("-", "="):
        height, baseline = (.10 if key == "-" else .30), -.23
    elif key in ("+", "pm"):
        height, baseline = .48, -.10
    elif key in ",;":
        height, baseline = .25, .12
    elif key in ".:":
        height, baseline = (.12 if key == "." else .38), .02
    else:
        height, baseline = .72, .08
    return {"height": height, "baseline": baseline, "spacing": .03}


def crop_ink(image: Image.Image, with_bounds: bool = False):
    gray = image.convert("L")
    margin = max(3, round(min(gray.size) * .035))
    if min(gray.size) <= 2 * margin:
        return None
    gray = gray.crop((margin, margin, gray.width - margin, gray.height - margin))
    mask = gray.point(lambda p: 255 if p < 175 else 0)
    bbox = mask.getbbox()
    if not bbox:
        return None
    mask = mask.crop(bbox)
    result = Image.new("RGBA", mask.size, (0, 0, 0, 0))
    result.putalpha(mask)
    if with_bounds:
        return result, (bbox[0] + margin, bbox[1] + margin, bbox[2] + margin, bbox[3] + margin)
    return result


@dataclass
class Block:
    kind: str
    name: str
    x: float
    y: float
    w: float
    h: float
    body: str


def read_blocks(source: str) -> list[Block]:
    found = []
    for m in BLOCK_RE.finditer(source):
        try:
            found.append(Block(m.group(1), m.group(2), *(float(m.group(i)) for i in (3, 4, 5, 6)), m.group(7)))
        except ValueError:
            continue
    return found


def read_pages(source: str) -> list[list[Block]]:
    pages = [read_blocks(part) for part in PAGE_BREAK_RE.split(source)]
    return [page for page in pages if page] or [[]]


def page_source(blocks: list[Block]) -> str:
    return "\n".join(
        rf"\begin{{Sheet{b.kind}}}{{{b.name}}}{{{b.x:g}}}{{{b.y:g}}}{{{b.w:g}}}{{{b.h:g}}}"
        + b.body + rf"\end{{Sheet{b.kind}}}" for b in blocks
    )


def can_render_pages_independently(source: str) -> bool:
    if read_layout(source) is not None: return False
    if not read_blocks(source):
        return False  # Ordinary LaTeX may have arbitrary cross-page state and automatic breaks.
    # References, external inputs and global state can make one page depend on another.
    risky = r"\\(?:ref|eqref|pageref|label|cite|bibliography|footnote|input|include|includegraphics|newcommand|renewcommand|providecommand|def|gdef|xdef|global|newcounter|setcounter|stepcounter|refstepcounter|addtocounter|value|thepage|theequation|thesection|section|subsection|subsubsection|chapter|part|caption|arabic|roman|Roman|alph|Alph|fnsymbol|pagestyle|pagenumbering|directlua|write|openin|read|externaldocument|tikzset|pgfkeys|pgfmathsetmacro|csname|today|year|month|day|time|fontspec|setmainfont)\b|\\begin\s*\{(?:equation|align|gather|multline|flalign|eqnarray)\*?\}|remember\s+picture|\boverlay\b"
    return re.search(risky, source, re.IGNORECASE) is None


def compact_blocks(blocks: list[Block], gap: float = 1.5, heights: list[float] | None = None) -> list[Block]:
    """Pack using measured heights while retaining the original column relationships."""
    ordered = sorted(enumerate(blocks), key=lambda item: (item[1].y, item[1].x))
    placed = []
    result = list(blocks)
    for index, block in ordered:
        relevant = [(original, moved, used_height) for original, moved, used_height in placed
                    if block.x < original.x + original.w and block.x + block.w > original.x]
        overlaps = any(original.y < block.y + block.h and original.y + original.h > block.y
                       for original, _, _ in relevant)
        preceding = [moved.y + used_height for original, moved, used_height in relevant if original.y + original.h <= block.y + 1e-6]
        desired = max(preceding) + gap if preceding else min(block.y, gap)
        y = block.y if overlaps else desired
        moved = replace(block, y=y)
        result[index] = moved
        placed.append((block, moved, heights[index] if heights is not None else block.h))
    return result


def set_block_values(source: str, block: Block, x: float, y: float, w: float, h: float, index: int = 0) -> str:
    needle = re.escape(rf"\begin{{Sheet{block.kind}}}{{{block.name}}}")
    pat = re.compile(needle + r"\{[^{}]+\}\{[^{}]+\}\{[^{}]+\}\{[^{}]+\}")
    matches = list(BLOCK_RE.finditer(source))
    if not 0 <= index < len(matches): return source
    m = matches[index]
    original = m.group(0)
    replacement = pat.sub(lambda _: rf"\begin{{Sheet{block.kind}}}{{{block.name}}}{{{x:g}}}{{{y:g}}}{{{w:g}}}{{{h:g}}}", original, count=1)
    return source[:m.start()] + replacement + source[m.end():]


def handwriting_source(source: str) -> str:
    """Mark ordinary characters while leaving TeX commands and drawing syntax intact."""
    out = []
    i = 0
    math = False
    while i < len(source):
        drawing_environment = next((name for name in ("tikzpicture", "circuitikz") if source.startswith(r"\begin{" + name + "}", i)), None)
        if drawing_environment:
            ending = r"\end{" + drawing_environment + "}"
            end = source.find(ending, i)
            if end != -1:
                end += len(ending)
                drawing = source[i:end]
                def foreach_labels(match):
                    labels = re.sub(r'(\/\{)([^{}]+)(\})', lambda m: m.group(1) + handwriting_source('$' + m.group(2) + '$')[1:-1] + m.group(3), match.group(2))
                    return match.group(1) + labels + match.group(3)
                drawing = re.sub(r'(\\foreach\s+\\[A-Za-z]+\s*/\s*\\lab\s+in\s*\{)(.*?)(\}\s*\{)', foreach_labels, drawing, flags=re.S)
                def node_text(match):
                    color = PDF_COLOR_RE.search(match.group(1))
                    ink = ""
                    if color:
                        rgb = tuple(min(255, int(value)) for value in color.groups())
                        if rgb != (0, 0, 0): ink = r"\def\HandInk{" + ("pdf_%02x%02x%02x" % rgb) + "}"
                    return match.group(1) + '{' + ink + handwriting_source(match.group(2)) + '}'
                def sized_node_text(match):
                    color = PDF_COLOR_RE.search(match.group(1))
                    ink = ""
                    if color:
                        rgb = tuple(min(255, int(value)) for value in color.groups())
                        if rgb != (0, 0, 0): ink = r"\def\HandInk{" + ("pdf_%02x%02x%02x" % rgb) + "}"
                    return match.group(1) + r"{\FBSpan{" + match.group(2) + "}{" + ink + handwriting_source(match.group(3)) + "}}"
                drawing = re.sub(r'(\bnode(?:\s*\[[^\]]*\])?(?:\s+at\s*\([^)]*\))?\s*)\{\\FBSpan\{([\d.]+)\}\{([^{}]*)\}\}', sized_node_text, drawing)
                drawing = re.sub(r'(\bnode(?:\s*\[[^\]]*\])?(?:\s+at\s*\([^)]*\))?\s*)\{([^{}]*)\}', node_text, drawing)
                out.append(drawing); i = end; continue
        ch = source[i]
        if ch == "%":
            end = source.find("\n", i)
            end = len(source) if end < 0 else end
            out.append(source[i:end]); i = end; continue
        if ch == "\\":
            match = re.match(r"\\([A-Za-z]+|.)", source[i:])
            if match:
                command = match.group(1); token = match.group(0); i += len(token)
                if command == "includegraphics":
                    arg = re.match(r"\s*(?:\[[^\]]*\])?\s*\{(?:\\detokenize\{[^{}]*\}|[^{}]*)\}", source[i:])
                    if arg: token += arg.group(0); i += len(arg.group(0))
                    out.append(token); continue
                if command in ('href', 'url'):
                    address = re.match(r'\s*\{[^{}\n]*\}', source[i:])
                    if address: token += address.group(0); i += len(address.group(0))
                    out.append(token); continue
                if command in ("textcolor", "colorbox", "color"):
                    spec = re.match(r"\s*(?:\[[^\]\n]*\]\s*)?\{[^{}\n]*\}", source[i:])
                    if spec: token += spec.group(0); i += len(spec.group(0))
                    if command == 'color' and spec:
                        named = re.fullmatch(r'\s*\{(red|blue|green|orange|black)\}', spec.group(0))
                        if named: token += r'\def\HandInk{' + named.group(1) + '}'
                    if command == 'textcolor' and spec:
                        rgb = re.fullmatch(r'\s*\[HTML\]\s*\{([0-9A-Fa-f]{6})\}', spec.group(0))
                        body = re.match(r'\s*\{', source[i:])
                        if rgb and body:
                            ink = 'black' if rgb.group(1) == '000000' else 'pdf_' + rgb.group(1).lower()
                            token += body.group(0) + r'\def\HandInk{' + ink + '}'
                            i += len(body.group(0))
                    out.append(token); continue
                if command == "." and i >= 3 and source[i-3].isdigit() and (i == len(source) or source[i].isspace()):
                    out.append(r"\HandAuto{.}"); continue
                if command in ("[", "("): math = True
                elif command in ("]", ")"): math = False
                if command in ("setlength", "addtolength", "fontsize", "vspace", "hspace", "rule", "kern", "resizebox", "scalebox"):
                    if source[i:i+1] == "*": token += "*"; i += 1
                    optional = re.match(r"\s*\[[^\]]*\]", source[i:])
                    if optional: token += optional.group(0); i += len(optional.group(0))
                    for _ in range(2 if command in ("setlength", "addtolength", "fontsize", "rule", "resizebox") else 1):
                        arg = re.match(r"\s*\{[^{}]*\}", source[i:])
                        if not arg: break
                        token += arg.group(0); i += len(arg.group(0))
                    out.append(token); continue
                if math and command in ("ln", "log", "exp", "sin", "cos", "tan", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh"):
                    word = "".join(rf"\HandChar{{{letter}}}" for letter in command)
                    out.append(rf"\mathop{{\text{{{word}}}}}\nolimits"); continue
                if math and command in ("mathrm", "operatorname"):
                    starred = command == "operatorname" and source[i:i+1] == "*"
                    if starred: token += "*"; i += 1
                    arg = re.match(r"\s*(?:\{([A-Za-zÄÖÜäöüß0-9 .,\/+\-]+)\}|([A-Za-z]))", source[i:])
                    if arg:
                        word = arg.group(1) or arg.group(2); i += len(arg.group(0))
                        written = "".join(rf"\HandChar{{{letter}}}" if letter != " " else " " for letter in word)
                        limits = r"\displaylimits" if starred else r"\nolimits"
                        token = (rf"{{\mathop{{\text{{{written}}}}}{limits}}}" if command == "operatorname" else rf"{{\text{{{written}}}}}")
                    else:
                        arg = re.match(r"\s*\{[^{}]*\}", source[i:])
                        if arg: token += arg.group(0); i += len(arg.group(0))
                elif command in ("begin", "end", "HandChar", "HandMath", "SheetColor", "color", "mathrm", "mathbf", "mathit", "mathsf", "mathtt", "operatorname"):
                    arg = re.match(r"\s*(?:\{[^{}]*\}|[A-Za-z])", source[i:])
                    if arg:
                        token += arg.group(0); i += len(arg.group(0))
                        env = arg.group(0).strip().strip("{}")
                        if command == "begin" and env == "minipage":
                            while True:
                                option = re.match(r"\s*\[[^\]]*\]", source[i:])
                                if not option: break
                                token += option.group(0); i += len(option.group(0))
                            width = re.match(r"\s*\{[^{}]*\}", source[i:])
                            if width: token += width.group(0); i += len(width.group(0))
                        if command == "begin" and env == "multicols":
                            spec = re.match(r"\s*\{\d+\}", source[i:])
                            if spec: token += spec.group(0); i += len(spec.group(0))
                        if command == "begin" and env in ("tabular", "array"):
                            option = re.match(r"\s*\[[^\]]*\]", source[i:])
                            if option: token += option.group(0); i += len(option.group(0))
                            spec = re.match(r"\s*\{", source[i:])
                            if spec:
                                start = i; i += len(spec.group(0)); depth = 1
                                while i < len(source) and depth:
                                    if source[i] == "{": depth += 1
                                    elif source[i] == "}": depth -= 1
                                    i += 1
                                token += source[start:i]
                elif command == "textbf":
                    token = r"\SheetBold"
                elif math and (command in ("left", "right", "middle") or re.fullmatch(r"(?:big|Big)g?[lrm]?", command)):
                    # Scalable TeX delimiters must stay attached to their command.
                    delimiter = re.match(r"\s*(?:\\[A-Za-z]+|\\.|[().\[\]|])", source[i:])
                    if delimiter: token += delimiter.group(0); i += len(delimiter.group(0))
                elif math and command == "sqrt":
                    optional = re.match(r"\s*\[[^\]]*\]", source[i:])
                    if optional:
                        token += optional.group(0); i += len(optional.group(0))
                    else:
                        token = r"\HandSqrt"
                elif math and command in ("frac", "dfrac", "tfrac"):
                    token = {"frac": r"\HandFrac", "dfrac": r"\HandDFrac", "tfrac": r"\HandTFrac"}[command]
                elif command in ("{", "}"):
                    token = r"\HandBraceOpen" if command == "{" else r"\HandBraceClose"
                elif math and command == "cdot":
                    token = r"\mathbin{\HandDotOperator}"
                elif math and command == "infty":
                    token = r"{\HandInfinity}"
                elif math and command in ("sum", "int"):
                    token = r"\HandSum" if command == "sum" else r"\HandIntegral"
                elif math and command in ("le", "ge", "ne", "to"):
                    alias = {"le": "leq", "ge": "geq", "ne": "neq", "to": "rightarrow"}[command]
                    token = rf"{{\HandCompare{{{alias}}}}}"
                elif math and command in SYMBOL_LABELS and command not in ("sqrt", "sum", "int"):
                    if command in ("leq", "geq", "neq", "approx", "in", "subset", "rightarrow"):
                        token = rf"{{\HandCompare{{{command}}}}}"
                    else:
                        token = rf"{{\HandMath{{{command}}}}}"
                elif math and command == "dot":
                    token = r"\HandDot"
                out.append(token); continue
        if ch == "$": math = not math; out.append(ch)
        elif math and ch in "()[]":
            kind = "HandOpen" if ch in "([" else "HandClose"
            out.append(rf"\{kind}{{{ch}}}")
        elif math and ch in "+-=":
            kind = "HandRelation" if ch == "=" else "HandBinary"
            out.append(rf"\{kind}{{{ch}}}")
        elif (ch.isalnum() or (not math and ch in ".,:;!?()[]")) and ch in TEMPLATE_CHARS:
            out.append(rf"{{\HandAuto{{{ch}}}}}" if math else rf"\HandAuto{{{ch}}}")
        else: out.append(ch)
        i += 1
    result = "".join(out)
    # Replace innermost supported pairs first; leave \middle and unfamiliar
    # delimiters to TeX, including invisible delimiters.
    pair = re.compile(r"\\left\s*(\(|\[|\\\{)(?P<body>(?:(?!\\(?:left|right|middle)\b)[\s\S])*?)\\right\s*(\)|\]|\\\})")
    keys = {"(": "(", "[": "[", r"\{": "lbrace", ")": ")", "]": "]", r"\}": "rbrace"}
    while True:
        updated = pair.sub(lambda m: r"\HandDelimited{" + keys[m.group(1)] + "}{" + keys[m.group(3)] + "}{" + m.group(1) + "}{" + m.group(3) + "}{" + m.group('body') + "}", result)
        if updated == result: break
        result = updated
    return result


def make_document(source: str, handwriting: bool, glyph_dir: Path, compact: bool = False,
                  layout: list[list[Block]] | None = None, measure: bool = False,
                  letter_spacing: float = 0.0, word_spacing: float = 0.0, handwriting_scale: float = 1.0) -> str:
    page_layout = read_layout(source)
    if page_layout and read_blocks(source):
        raise ValueError("Seitenformat und Kopf-/Fußzeilen sind für SheetBlock-Projekte noch nicht verfügbar.")
    layout_preamble, layout_setup = layout_tex(page_layout, handwriting_source if handwriting else None)
    sheets = []
    for page_index, original_blocks in enumerate(read_pages(source)):
        blocks = layout[page_index] if layout is not None else (compact_blocks(original_blocks) if compact else original_blocks)
        nodes = []
        for block_index, b in enumerate(blocks):
            content = handwriting_source(b.body.strip()) if handwriting else b.body.strip()
            width = rf"\dimexpr{b.w:g}mm-2\fboxsep-2\fboxrule\relax"
            measurement = rf"\typeout{{FBHEIGHT:{page_index}:{block_index}:\the\dimexpr\ht\SheetFrameBox+\dp\SheetFrameBox\relax}}" if measure else ""
            nodes.append(rf"\put({b.x+7:g},-{b.y+7:g}){{\makebox(0,0)[lt]{{\begingroup\setlength{{\fboxsep}}{{1mm}}\setlength{{\fboxrule}}{{0.25pt}}\setbox\SheetFrameBox=\hbox{{\fbox{{\begin{{minipage}}[t]{{{width}}}{content}\end{{minipage}}}}}}{measurement}\box\SheetFrameBox\endgroup}}}}")
        sheets.append("\\AddToShipoutPictureFG*{\\AtPageUpperLeft{%\n\\setlength{\\unitlength}{1mm}%\n" + "\n".join(nodes) + "\n}}\n\\null\\clearpage")
    core = "\n".join(sheets)
    free_source = not read_blocks(source)
    if free_source:
        if re.search(r"\\(?:begin|end)\s*\{Sheet(?:Wide)?Block\}", source):
            raise ValueError("Ungültiger SheetBlock: Bitte alle fünf Argumente und die schließende Umgebung prüfen.")
        document = re.search(r"\\begin\s*\{document\}", source)
        if document:
            end = re.search(r"\\end\s*\{document\}", source[document.end():])
            if not end:
                raise ValueError("Das LaTeX-Dokument benötigt ein \\end{document}.")
            body = source[document.end():document.end()+end.start()]
        else:
            body = source
        body = re.sub(r"(?m)^[ \t]*\\SheetPage\b[^\S\r\n]*(?:%[^\r\n]*)?", r"\\clearpage", body)
        core = handwriting_source(body) if handwriting else body
    if handwriting:
        map_defs = []
        metric_path = glyph_dir / "metrics.json"
        metrics = json.loads(metric_path.read_text(encoding="utf-8")) if metric_path.exists() else {}
        extra_inks = pdf_text_colors(source)
        for char_id, key in enumerate(TEMPLATE_CHARS):
            for variant in range(1, 4):
                file = glyph_dir / f"char_{char_id:03d}_v{variant}.pdf"
                if not file.exists(): file = file.with_suffix(".png")
                if file.exists():
                    m = metrics.get(str(char_id), {})
                    height, baseline, spacing = (float(m.get("height", 1.05)) * handwriting_scale, float(m.get("baseline", .15)) * handwriting_scale, float(m.get("spacing", 0)))
                    for ink in ("black", *INK_COLORS, *extra_inks):
                        ink_file = file if ink == "black" else file.with_name(file.stem + "_" + ink + file.suffix)
                        if ink_file.exists():
                            map_defs.append(rf"\expandafter\def\csname HandGlyph@{char_id}@{variant}@{ink}\endcsname{{\hspace{{{spacing:g}em}}\raisebox{{-{baseline:g}em}}{{\includegraphics[clip,height={height:g}em]{{\detokenize{{{ink_file.as_posix()}}}}}}}}}")
        glyph_defs = "\n".join(map_defs)
        for variant in range(1, 4):
            sample = glyph_dir / f"char_{TEMPLATE_CHARS.index('sqrt'):03d}_v{variant}.png"
            fraction = root_hook_fraction(sample)
            glyph_defs += "\n" + rf"\expandafter\def\csname HandRootCut@{variant}\endcsname{{{fraction:.4f}}}"
        key_defs = "\n".join(rf"\expandafter\def\csname HandKey@{key}\endcsname{{{i}}}" for i, key in enumerate(TEMPLATE_CHARS) if key.isalnum() or key in ".,:;!?+-=()[]")
        key_defs += "\n" + rf"\expandafter\def\csname HandKey@lbrace\endcsname{{{TEMPLATE_CHARS.index('{')}}}\expandafter\def\csname HandKey@rbrace\endcsname{{{TEMPLATE_CHARS.index('}')}}}"
        hand_cmds = (r"\newcount\HandGlyphCount\HandGlyphCount=0\relax\newif\ifHandBold\def\HandInk{black}\newdimen\HandSize\newbox\HandBoxA\newbox\HandBoxB" + "\n" + key_defs + "\n" +
                     r"\newcommand{\HandDraw}[1]{\ifHandBold\rlap{\kern.035em#1}\fi#1}" + "\n" +
                     rf"\newcommand{{\HandChar}}[1]{{\ifcsname HandKey@#1\endcsname\global\advance\HandGlyphCount by 1\relax\ifnum\HandGlyphCount>3\relax\global\HandGlyphCount=1\relax\fi\edef\HandVariant{{\number\HandGlyphCount}}\ifcsname HandGlyph@\csname HandKey@#1\endcsname @\HandVariant @\HandInk\endcsname\HandDraw{{\csname HandGlyph@\csname HandKey@#1\endcsname @\HandVariant @\HandInk\endcsname}}\else\ifcsname HandGlyph@\csname HandKey@#1\endcsname @1@\HandInk\endcsname\HandDraw{{\csname HandGlyph@\csname HandKey@#1\endcsname @1@\HandInk\endcsname}}\else#1\fi\fi\else#1\fi\kern{letter_spacing:g}em\relax}}" + "\n" +
                     r"\DeclareRobustCommand{\HandAuto}[1]{\ifmmode\mathord{\text{\HandChar{#1}}}\else\HandChar{#1}\fi}" + "\n" +
                     r"\newcommand{\HandOperator}[1]{\text{\resizebox{.48em}{!}{\HandChar{#1}}}}" + "\n" +
                     rf"\newcommand{{\HandMinus}}{{\ifcsname HandGlyph@{TEMPLATE_CHARS.index('-')}@1@\HandInk\endcsname\vcenter{{\hbox{{\resizebox{{.5em}}{{.10em}}{{\HandChar{{-}}}}}}}}\else-\fi}}" + "\n" +
                     r"\newcommand{\HandOpen}[1]{\ifmmode\mathopen{\text{\HandChar{#1}}}\else\HandChar{#1}\fi}\newcommand{\HandClose}[1]{\ifmmode\mathclose{\text{\HandChar{#1}}}\else\HandChar{#1}\fi}" + "\n" +
                     rf"\newcommand{{\HandBraceOpen}}{{\ifcsname HandGlyph@{TEMPLATE_CHARS.index('{')}@1@black\endcsname\HandOpen{{lbrace}}\else\ifmmode\lbrace\else\{{\fi\fi}}\newcommand{{\HandBraceClose}}{{\ifcsname HandGlyph@{TEMPLATE_CHARS.index('}')}@1@black\endcsname\HandClose{{rbrace}}\else\ifmmode\rbrace\else\}}\fi\fi}}" + "\n" +
                     r"\newcommand{\HandBinary}[1]{\ifmmode\mathbin{\if\relax\detokenize{#1}\relax\else\if-#1\HandMinus\else\HandOperator{#1}\fi\fi}\else\HandChar{#1}\fi}\newcommand{\HandRelation}[1]{\ifmmode\mathrel{\HandOperator{#1}}\else\HandChar{#1}\fi}" + "\n" +
                     r"\newcommand{\HandDotOperator}{\vcenter{\hbox{\resizebox{.16em}{!}{\HandChar{cdot}}}}}" + "\n" +
                     rf"\newcommand{{\HandInfinity}}{{\ifcsname HandGlyph@{TEMPLATE_CHARS.index('infty')}@1@black\endcsname\mathord{{\text{{\resizebox{{.6em}}{{!}}{{\HandChar{{infty}}}}}}}}\else\infty\fi}}" + "\n" +
                     r"\newcommand{\HandMath}[1]{\ifcsname HandKey@#1\endcsname\ifcsname HandGlyph@\csname HandKey@#1\endcsname @1@\HandInk\endcsname\mathord{\text{\HandChar{#1}}}\else\csname #1\endcsname\fi\else\csname #1\endcsname\fi}" + "\n" +
                     r"\newcommand{\HandCompare}[1]{\ifmmode\mathrel{\HandMath{#1}}\else\HandChar{#1}\fi}" + "\n" +
                     rf"\newcommand{{\HandSqrt}}[1]{{\ifcsname HandGlyph@{TEMPLATE_CHARS.index('sqrt')}@1@\HandInk\endcsname\mathpalette\HandRootAux{{#1}}\else\sqrt{{#1}}\fi}}" + "\n" +
                     r"\newcommand{\HandRootAux}[2]{\setbox\HandBoxA=\hbox{$#1\overline{#2}$}\HandSize=\dimexpr\ht\HandBoxA+\dp\HandBoxA\relax\setbox\HandBoxB=\hbox{\HandChar{sqrt}}\mathord{\raisebox{-\dp\HandBoxA}{\resizebox{!}{\HandSize}{\begin{tikzpicture}[baseline=(root.base)]\clip (0,-\dp\HandBoxB) rectangle ({\csname HandRootCut@\number\HandGlyphCount\endcsname\wd\HandBoxB},\ht\HandBoxB);\node[anchor=base west,inner sep=0pt,outer sep=0pt] (root) at (0,0) {\box\HandBoxB};\end{tikzpicture}}}\kern-.04em\box\HandBoxA}}" + "\n" +
                     r"\newcommand{\HandDelimited}[5]{\ifcsname HandGlyph@\csname HandKey@#1\endcsname @1@\HandInk\endcsname\ifcsname HandGlyph@\csname HandKey@#2\endcsname @1@\HandInk\endcsname\mathpalette\HandDelimAux{{#1}{#2}{#5}}\else\left#3#5\right#4\fi\else\left#3#5\right#4\fi}" + "\n" +
                     r"\newcommand{\HandDelimAux}[2]{\HandDelimParts#1#2}\newcommand{\HandDelimParts}[4]{\setbox\HandBoxA=\hbox{$#1#4$}\HandSize=\dimexpr\ht\HandBoxA+\dp\HandBoxA+2pt\relax\mathopen{\vcenter{\hbox{\resizebox{.35em}{\HandSize}{\HandChar{#2}}}}}\box\HandBoxA\mathclose{\vcenter{\hbox{\resizebox{.35em}{\HandSize}{\HandChar{#3}}}}}}" + "\n" +
                     rf"\newcommand{{\HandFrac}}[2]{{\ifcsname HandGlyph@{TEMPLATE_CHARS.index('-')}@1@\HandInk\endcsname\mathpalette\HandFracAux{{{{#1}}{{#2}}}}\else\frac{{#1}}{{#2}}\fi}}" + "\n" +
                     r"\newcommand{\HandDFrac}[2]{{\displaystyle\HandFrac{#1}{#2}}}\newcommand{\HandTFrac}[2]{{\textstyle\HandFrac{#1}{#2}}}" + "\n" +
                     r"\newcommand{\HandFracAux}[2]{\HandFracParts#1#2}\newcommand{\HandFracParts}[3]{\setbox\HandBoxA=\hbox{$\scriptstyle#2$}\setbox\HandBoxB=\hbox{$\scriptstyle#3$}\HandSize=\wd\HandBoxA\ifdim\wd\HandBoxB>\HandSize\HandSize=\wd\HandBoxB\fi\advance\HandSize by .25em\relax\mathord{\vcenter{\offinterlineskip\vbox{\hbox to \HandSize{\hfil\box\HandBoxA\hfil}\kern.1em\hbox{\resizebox{\HandSize}{.08em}{\HandChar{-}}}\kern.1em\hbox to \HandSize{\hfil\box\HandBoxB\hfil}}}}}" + "\n" +
                     rf"\newcommand{{\HandSum}}{{\ifcsname HandGlyph@{TEMPLATE_CHARS.index('sum')}@1@black\endcsname\mathop{{\text{{\large\HandChar{{sum}}}}}}\displaylimits\else\sum\fi}}\newcommand{{\HandIntegral}}{{\ifcsname HandGlyph@{TEMPLATE_CHARS.index('int')}@1@black\endcsname\mathop{{\text{{\large\HandChar{{int}}}}}}\nolimits\else\int\fi}}" + "\n" +
                     r"\newcommand{\HandDot}[1]{\overset{\text{\scriptsize\HandChar{.}}}{#1}}" + "\n" +
                     r"\RenewDocumentEnvironment{pmatrix}{+b}{\HandDelimited{(}{)}{(}{)}{\begin{matrix}#1\end{matrix}}}{}" + "\n" +
                     r"\RenewDocumentEnvironment{bmatrix}{+b}{\HandDelimited{[}{]}{[}{]}{\begin{matrix}#1\end{matrix}}}{}")
    else:
        glyph_defs = ""
        hand_cmds = r"\newif\ifHandBold\def\HandInk{black}\newcommand{\HandChar}[1]{#1}\newcommand{\HandMath}[1]{\csname #1\endcsname}"
    space_setup = rf"\spaceskip=.333em plus .167em minus .111em\relax\advance\spaceskip by {word_spacing:g}em\relax" if handwriting else ""
    generated = rf"""\documentclass[10pt,a4paper]{{article}}
\usepackage[margin=7mm]{{geometry}}
\usepackage{{fontspec,amsmath,amssymb,tikz,graphicx,xcolor,eso-pic}}
{layout_preamble}
\usetikzlibrary{{calc,positioning,arrows.meta}}
{extra_preamble(source)}
\pagestyle{{empty}}
\setlength{{\parindent}}{{0pt}}
\setlength{{\parskip}}{{1pt}}
\newbox\SheetFrameBox
{hand_cmds}
{glyph_defs}
\newcommand{{\SheetBold}}[1]{{{{\HandBoldtrue\textbf{{#1}}}}}}
\newcommand{{\SheetColor}}[2]{{{{\def\HandInk{{#1}}\color{{#1}}#2}}}}
\newcommand{{\SheetMark}}[1]{{\colorbox{{yellow!30}}{{#1}}}}
\newcommand{{\SheetFormula}}[1]{{\fbox{{#1}}}}
\newcommand{{\SheetBox}}[1]{{\noindent\fbox{{\parbox{{\dimexpr\linewidth-2\fboxsep-2\fboxrule\relax}}{{#1}}}}}}
\newcommand{{\SheetPage}}{{\clearpage}}
\newsavebox{{\FBSpanBox}}
\newcommand{{\FBSpan}}[2]{{\sbox{{\FBSpanBox}}{{#2}}\ifdim\wd\FBSpanBox>0pt\ifdim\dimexpr\ht\FBSpanBox+\dp\FBSpanBox\relax>0pt\resizebox{{#1pt}}{{\height}}{{\usebox{{\FBSpanBox}}}}\else\resizebox{{#1pt}}{{!}}{{\usebox{{\FBSpanBox}}}}\fi\else\usebox{{\FBSpanBox}}\fi}}
\begin{{document}}
{layout_setup}
{space_setup}
{core}
\end{{document}}
"""
    if free_source and document:
        # Preserve the user's document class and package options. Load our supporting
        # packages only when their preamble has not already loaded them.
        preamble = source[:document.start()]
        support = r"""
\makeatletter
\@ifpackageloaded{geometry}{}{\usepackage[margin=7mm]{geometry}}
\@ifpackageloaded{fontspec}{}{\usepackage{fontspec}}
\@ifpackageloaded{amsmath}{}{\usepackage{amsmath}}
\@ifpackageloaded{amssymb}{}{\usepackage{amssymb}}
\@ifpackageloaded{tikz}{}{\usepackage{tikz}}
\@ifpackageloaded{graphicx}{}{\usepackage{graphicx}}
\@ifpackageloaded{xcolor}{}{\usepackage{xcolor}}
\@ifpackageloaded{eso-pic}{}{\usepackage{eso-pic}}
\makeatother
\usetikzlibrary{calc,positioning,arrows.meta}
"""
        definitions = generated[generated.index(r"\newbox\SheetFrameBox"):generated.index(r"\begin{document}")]
        return preamble + support + extra_preamble(source) + layout_preamble + definitions + "\n\\begin{document}\n" + layout_setup + "\n" + space_setup + "\n" + core + "\n\\end{document}\n"
    return generated


def prepare_colored_glyphs(source: str, glyph_dir: Path, work: Path) -> Path:
    colors = {name: INK_COLORS[name] for name in set(re.findall(r"\\SheetColor\s*\{(red|blue|green|orange)\}", source))}
    colors.update({name: INK_COLORS[name] for name in set(re.findall(r"\\color\s*\{(red|blue|green|orange)\}", source))})
    colors.update(pdf_text_colors(source))
    if not colors:
        return glyph_dir
    required = {}
    for line in source.splitlines():
        color = PDF_COLOR_RE.search(line)
        if color and "\\node[" in line:
            rgb = tuple(min(255, int(value)) for value in color.groups())
            ink = "pdf_%02x%02x%02x" % rgb
            required.setdefault(ink, set()).update(line.partition(") {")[2])
    destination = work / "glyphs"
    def link_or_copy(src, dst):
        # Rendering only reads source glyphs; hard links avoid copying large vector files.
        try: os.link(src, dst)
        except OSError: shutil.copy2(src, dst)
        return dst
    shutil.copytree(glyph_dir, destination, copy_function=link_or_copy)
    for char_id in range(len(TEMPLATE_CHARS)):
        for variant in range(1, 4):
            stem = f"char_{char_id:03d}_v{variant}"
            original = destination / (stem + ".pdf")
            if not original.exists(): original = destination / (stem + ".png")
            if not original.exists(): continue
            for color, rgb in colors.items():
                if color in required and TEMPLATE_CHARS[char_id] not in required[color]: continue
                target = destination / (stem + "_" + color + original.suffix)
                # Never overwrite a hard-linked file from the original profile.
                if target.exists(): target.unlink()
                if original.suffix == ".pdf":
                    with fitz.open(original) as document:
                        vals = " ".join(f"{v/255:.4f}" for v in rgb).encode("ascii")
                        for page in document:
                            for xref in page.get_contents():
                                data = document.xref_stream(xref)
                                data = re.sub(rb"\b0(?:\.0+)?\s+0(?:\.0+)?\s+0(?:\.0+)?\s+(RG|rg)\b", lambda m: vals + b" " + m.group(1), data)
                                document.update_stream(xref, data)
                        document.save(target)
                else:
                    with Image.open(original) as picture:
                        picture = picture.convert("RGBA")
                        tinted = Image.new("RGBA", picture.size, (*rgb, 0))
                        tinted.putalpha(picture.getchannel("A"))
                        tinted.save(target)
    return destination


class RenderWorker(QThread):
    done = Signal(object, object, str)
    progress = Signal(str)
    progress_units = Signal(int, int, str)

    def __init__(self, source: str, glyph_dir: Path, compact: bool = False,
                 letter_spacing: float = 0.0, word_spacing: float = 0.0, cache_dir: Path | None = None, handwriting_scale: float = 1.0):
        super().__init__()
        self.source, self.glyph_dir = source, glyph_dir
        self.compact = compact
        self.letter_spacing = letter_spacing
        self.word_spacing = word_spacing
        self.handwriting_scale = handwriting_scale
        self.cache_dir = cache_dir
        self.cache_reused = 0
        self.cache_rendered = 0
        self.cache_fallback = False
        self.expected_pages = 0

    def _render_document(self, source: str, work: Path, exe: str, prepared_glyphs: Path, on_step=None, on_page=None):
        flow_counts = {}
        def compile_version(handwriting, layout=None, flow_heights=None):
            directory = work / ("hand" if handwriting else "clean")
            directory.mkdir(parents=True, exist_ok=True)
            document = make_document(
                source, handwriting, prepared_glyphs if handwriting else self.glyph_dir,
                layout=layout, measure=self.compact and layout is None,
                letter_spacing=self.letter_spacing, word_spacing=self.word_spacing, handwriting_scale=self.handwriting_scale)
            if not read_blocks(source): document, flow_counts[handwriting] = prepare_flow_document(document, flow_heights)
            (directory / "sheet.tex").write_text(document, encoding="utf-8")
            project = getattr(self, 'project_file', None)
            log = self._compile(exe, directory, (lambda: on_page(handwriting)) if on_page else None, Path(project).parent if project else None)
            return (directory / "sheet.pdf").read_bytes(), log
        def compile_pair(layout=None, flow_heights=None):
            with ThreadPoolExecutor(max_workers=2) as executor:
                clean_future = executor.submit(compile_version, False, layout, flow_heights)
                hand_future = executor.submit(compile_version, True, layout, flow_heights)
                results = {}
                for future in as_completed({clean_future: False, hand_future: True}):
                    hand = future is hand_future
                    results[hand] = future.result()
                    if on_step:
                        with fitz.open(stream=results[hand][0], filetype="pdf") as pdf:
                            on_step("Handschrift gesetzt" if hand else "LaTeX gesetzt", len(pdf))
                return results[False], results[True]
        (clean, clean_log), (hand, hand_log) = compile_pair()
        overflow, overlap = [], []
        if not read_blocks(source) and flow_counts.get(False, 0) != flow_counts.get(True, 0):
            raise ValueError('Die umrahmten Blöcke stimmen zwischen den Ansichten nicht überein.')
        if not read_blocks(source) and flow_counts.get(False, 0):
            count = flow_counts[False]
            clean_heights = measured_flow_heights(clean_log, count)
            hand_heights = measured_flow_heights(hand_log, count)
            (clean, clean_log), (hand, hand_log) = compile_pair(flow_heights=[max(a, b) for a, b in zip(clean_heights, hand_heights)])
            clean_positions = measured_flow_positions(clean_log, count)
            hand_positions = measured_flow_positions(hand_log, count)
            mismatch = next((i for i, (a, b) in enumerate(zip(clean_positions, hand_positions), 1)
                             if a[0] != b[0] or abs(a[1]-b[1]) > 65536), None)
            if mismatch is not None:
                raise ValueError(f'Block {mismatch} liegt trotz gemeinsamer Höhen in unterschiedlichen Spalten oder auf unterschiedlichen Seiten. Bitte den ungerahmten Inhalt und Seitenumbrüche vor diesem Block prüfen.')
        if self.compact and read_blocks(source):
            pages = read_pages(source)
            def measurements(log):
                return {(int(p), int(b)): float(value) * 25.4 / 72.27 for p, b, value in re.findall(r"FBHEIGHT:(\d+):(\d+):([\d.]+)pt", log)}
            clean_heights, hand_heights = measurements(clean_log), measurements(hand_log)
            layout = []
            for page_index, blocks in enumerate(pages):
                heights = []
                for block_index, block in enumerate(blocks):
                    key = (page_index, block_index)
                    if key not in clean_heights or key not in hand_heights:
                        raise RuntimeError(f"Die Höhe von Block {block.name} auf Seite {page_index+1} konnte nicht gemessen werden.")
                    heights.append(max(clean_heights[key], hand_heights[key]))
                packed = compact_blocks(blocks, heights=heights)
                if any(block.y + height > 283 for block, height in zip(packed, heights)):
                    overflow.append(page_index + 1)
                if any(a.x < b.x+b.w and a.x+a.w > b.x and a.y < b.y+heights[j] and a.y+heights[i] > b.y
                       for i, a in enumerate(packed) for j, b in enumerate(packed) if i < j):
                    overlap.append(page_index + 1)
                layout.append(packed)
            (clean, _), (hand, _) = compile_pair(layout)
        return clean, hand, overflow, overlap

    @staticmethod
    def _read_cached_page(directory: Path, key: str):
        try:
            meta = json.loads((directory / (key + ".json")).read_text(encoding="utf-8"))
            clean = (directory / (key + ".clean.pdf")).read_bytes()
            hand = (directory / (key + ".hand.pdf")).read_bytes()
            if meta.get("clean_hash") != hashlib.sha256(clean).hexdigest() or meta.get("hand_hash") != hashlib.sha256(hand).hexdigest():
                return None
            with fitz.open(stream=clean, filetype="pdf") as a, fitz.open(stream=hand, filetype="pdf") as b:
                if len(a) != 1 or len(b) != 1: return None
            return clean, hand, bool(meta.get("overflow")), bool(meta.get("overlap"))
        except (OSError, ValueError, RuntimeError, TypeError):
            return None

    @staticmethod
    def _write_cached_page(directory: Path, key: str, clean: bytes, hand: bytes, overflow: bool, overlap: bool):
        try:
            directory.mkdir(parents=True, exist_ok=True)
            for suffix, content in ((".clean.pdf", clean), (".hand.pdf", hand)):
                target = directory / (key + suffix)
                tmp = directory / (key + suffix + ".tmp")
                tmp.write_bytes(content); tmp.replace(target)
            meta = {"clean_hash": hashlib.sha256(clean).hexdigest(), "hand_hash": hashlib.sha256(hand).hexdigest(), "overflow": overflow, "overlap": overlap}
            tmp = directory / (key + ".json.tmp")
            tmp.write_text(json.dumps(meta), encoding="utf-8"); tmp.replace(directory / (key + ".json"))
        except OSError:
            pass  # A failed cache write must never prevent PDF generation.

    @staticmethod
    def _combine_pages(pages: list[bytes]) -> bytes:
        with fitz.open() as result:
            for data in pages:
                with fitz.open(stream=data, filetype="pdf") as page:
                    if len(page) != 1: raise ValueError("Eine zwischengespeicherte Seite ist ungültig.")
                    result.insert_pdf(page)
            return result.tobytes(garbage=3, deflate=True)

    def run(self):
        try:
            import shutil
            exe = shutil.which("lualatex")
            if not exe:
                raise RuntimeError("LuaLaTeX wurde nicht gefunden. Installiere MiKTeX oder TeX Live und füge lualatex zum PATH hinzu.")
            with tempfile.TemporaryDirectory(prefix="formelblatt-") as td:
                work = Path(td)
                self.layout_warnings, self.overlap_warnings = [], []
                if self.cache_dir is None or not can_render_pages_independently(self.source):
                    self.cache_fallback = self.cache_dir is not None
                    self.progress.emit("Dokument wird vollständig gesetzt…")
                    passes = 4 if (self.compact and read_blocks(self.source)) or (FLOW_BOX.search(self.source) and (r'\twocolumn' in self.source or 'twocolumn' in self.source)) else 2
                    total = passes + 1
                    completed = [0]
                    page_lock = threading.Lock()
                    page_counts = {False: 0, True: 0}
                    expected = self.expected_pages
                    if not expected and PAGE_BREAK_RE.search(self.source):
                        expected = len(PAGE_BREAK_RE.findall(self.source)) + 1
                    self.progress_units.emit(0, expected*passes+1 if expected else 0, "Seitenläufe (ca.)" if expected else "Seiten gezählt")
                    def page_done(handwriting):
                        with page_lock:
                            page_counts[handwriting] += 1
                            count = sum(page_counts.values())
                            if expected:
                                self.progress_units.emit(min(count, expected*passes), expected*passes+1, "Seitenläufe (ca.)")
                            else:
                                self.progress_units.emit(count, 0, "Seiten gezählt")
                                self.progress.emit(f"{count} Seitenläufe gesetzt; Gesamtzahl noch unbekannt…")
                    def step(label, page_total):
                        nonlocal expected
                        completed[0] += 1
                        with page_lock:
                            if not expected and page_total:
                                expected = page_total
                                self.progress_units.emit(min(sum(page_counts.values()), expected*passes), expected*passes+1, "Seitenläufe (ca.)")
                        self.progress.emit(label + " – weitere Verarbeitung läuft…")
                    glyphs = prepare_colored_glyphs(self.source, self.glyph_dir, work)
                    clean, hand, self.layout_warnings, self.overlap_warnings = self._render_document(self.source, work, exe, glyphs, step, page_done)
                    self.cache_rendered = len(read_pages(self.source))
                else:
                    pages = read_pages(self.source)
                    fingerprint = profile_digest(self.glyph_dir)
                    binary = Path(exe).stat()
                    implementation = Path(sys.executable) if getattr(sys, "frozen", False) else Path(__file__)
                    common = {"version": RENDER_VERSION, "implementation": hashlib.sha256(implementation.read_bytes()).hexdigest(), "profile": fingerprint,
                              "compact": self.compact, "letter_spacing": self.letter_spacing, "word_spacing": self.word_spacing, "handwriting_scale": self.handwriting_scale,
                              "engine": [str(Path(exe).resolve()), binary.st_size, binary.st_mtime_ns]}
                    page_entries = []
                    for blocks in pages:
                        src = page_source(blocks)
                        key = source_digest(json.dumps({**common, "page": src}, ensure_ascii=False, sort_keys=True))
                        page_entries.append((src, key, self._read_cached_page(self.cache_dir, key)))
                    glyphs = prepare_colored_glyphs(self.source, self.glyph_dir, work) if any(entry[2] is None for entry in page_entries) else self.glyph_dir
                    missing = {}
                    for index, (src, key, cached) in enumerate(page_entries, 1):
                        if cached is None and key not in missing:
                            missing[key] = (index, src)
                    calculated = {}
                    self.progress_units.emit(0, len(missing) + 1, "Seiten")
                    if missing:
                        # Each page gets a separate working directory; each page runs
                        # clean and handwriting LuaLaTeX in parallel as well.
                        workers = min(len(missing), max(1, min(4, (os.cpu_count() or 2) // 2)))
                        self.progress.emit(f"{len(missing)} Seiten werden mit bis zu {workers * 2} Satzprozessen gesetzt…")
                        def render_page(index, src):
                            directory = work / f"page-{index}"
                            directory.mkdir()
                            try:
                                c, h, over, overlaps = self._render_document(src, directory, exe, glyphs)
                                return c, h, bool(over), bool(overlaps)
                            except Exception as exc:
                                raise RuntimeError(f"Fehler auf Seite {index}:\n{exc}") from exc
                        with ThreadPoolExecutor(max_workers=workers) as pool:
                            futures = {pool.submit(render_page, index, src): key for key, (index, src) in missing.items()}
                            for future in as_completed(futures):
                                key = futures[future]
                                calculated[key] = future.result()
                                self.progress_units.emit(len(calculated), len(missing) + 1, "Seiten")
                                self.progress.emit(f"{len(calculated)} von {len(missing)} Seiten fertig…")
                        if profile_digest(self.glyph_dir) != fingerprint:
                            raise RuntimeError("Das Schriftprofil wurde während des Renderns geändert. Bitte erneut aktualisieren.")
                        for key, cached in calculated.items():
                            self._write_cached_page(self.cache_dir, key, *cached)
                        self.cache_rendered = len(calculated)
                    clean_pages, hand_pages = [], []
                    for index, (src, key, cached) in enumerate(page_entries, 1):
                        if cached is None:
                            cached = calculated[key]
                        else:
                            self.cache_reused += 1
                            self.progress.emit(f"Seite {index} von {len(pages)} aus dem Zwischenspeicher…")
                        c, h, over, overlaps = cached
                        clean_pages.append(c); hand_pages.append(h)
                        if over: self.layout_warnings.append(index)
                        if overlaps: self.overlap_warnings.append(index)
                    clean = self._combine_pages(clean_pages)
                    hand = self._combine_pages(hand_pages)
                pdf = hand
            self.pdf_bytes = pdf
            self.progress_units.emit(1, 1, "Fertig")
            self.done.emit(clean, hand, "")
        except Exception as e:
            self.done.emit(None, None, str(e))

    @staticmethod
    def _compile(exe: str, work: Path, on_page=None, resource_root=None):
        import subprocess
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        command = [exe, "-interaction=nonstopmode", "-halt-on-error", "sheet.tex"]
        env = os.environ.copy()
        if resource_root is not None:
            env['TEXINPUTS'] = str(resource_root) + os.pathsep + env.get('TEXINPUTS', '')
        if on_page:
            process = subprocess.Popen(command, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags, env=env)
            output = bytearray()
            def read_output():
                pending = b""
                while True:
                    chunk = process.stdout.read1(4096)
                    if not chunk: break
                    output.extend(chunk)
                    pending += chunk
                    for match in re.finditer(rb"\[(\d+)(?=[\s\]{<])", pending): on_page()
                    pending = re.sub(rb"\[\d+(?=[\s\]{<])", b"", pending)[-32:]
            reader = threading.Thread(target=read_output, daemon=True); reader.start()
            try: process.wait(timeout=600)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait(); reader.join(); process.stdout.close(); raise
            reader.join()
            process.stdout.close()
            returncode, stderr = process.returncode, output.decode("utf-8", errors="replace")
        else:
            p = subprocess.run(command, cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, creationflags=flags, env=env)
            returncode, stderr = p.returncode, p.stderr
        if returncode:
            log = (work / "sheet.log").read_text(encoding="utf-8", errors="replace") if (work / "sheet.log").exists() else stderr
            lines = log.splitlines()
            error_line = next((i for i, line in enumerate(lines) if line.startswith("! ")), None)
            detail = lines[max(0, error_line-2):error_line+12] if error_line is not None else lines[-18:]
            raise RuntimeError("LuaLaTeX-Fehler:\n" + "\n".join(detail))
        return (work / "sheet.log").read_text(encoding="utf-8", errors="replace")

    @staticmethod
    def _image(path: Path):
        doc = fitz.open(path)
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
        image = QImage()
        image.loadFromData(pix.tobytes("png"))
        return image


class CleanRenderWorker(QThread):
    done = Signal(object, object, str)
    progress = Signal(str)
    progress_units = Signal(int, int, str)

    def __init__(self, source: str, glyph_dir: Path, compact: bool, letter_spacing: float, word_spacing: float, cache_dir: Path, handwriting_scale: float = 1.0):
        super().__init__()
        self.source, self.glyph_dir, self.compact = source, glyph_dir, compact
        self.letter_spacing, self.word_spacing, self.cache_dir = letter_spacing, word_spacing, cache_dir
        self.handwriting_scale = handwriting_scale
        self.cache_reused = 0; self.cache_rendered = 0; self.cache_fallback = False
        self.used_clean_only = False; self.used_pair = False
        self.expected_pages = 0
        self.layout_warnings = []; self.overlap_warnings = []

    def _render_clean(self, source: str, work: Path, exe: str, on_step=None, on_page=None):
        texfile = work / "sheet.tex"
        texfile.write_text(make_document(source, False, self.glyph_dir, measure=self.compact), encoding="utf-8")
        project = getattr(self, 'project_file', None)
        log = RenderWorker._compile(exe, work, on_page, Path(project).parent if project else None)
        clean = (work / "sheet.pdf").read_bytes()
        if on_step: on_step()
        overflow, overlap = [], []
        if self.compact and read_blocks(source):
            heights_by_block = {(int(p), int(b)): float(value)*25.4/72.27 for p,b,value in re.findall(r"FBHEIGHT:(\d+):(\d+):([\d.]+)pt", log)}
            layout = []
            for page_index, blocks in enumerate(read_pages(source)):
                heights = []
                for block_index, block in enumerate(blocks):
                    key = (page_index, block_index)
                    if key not in heights_by_block: raise RuntimeError(f"Die Höhe von Block {block.name} auf Seite {page_index+1} konnte nicht gemessen werden.")
                    heights.append(heights_by_block[key])
                packed = compact_blocks(blocks, heights=heights)
                if any(block.y+height > 283 for block,height in zip(packed,heights)): overflow.append(page_index+1)
                if any(a.x < b.x+b.w and a.x+a.w > b.x and a.y < b.y+heights[j] and a.y+heights[i] > b.y for i,a in enumerate(packed) for j,b in enumerate(packed) if i<j): overlap.append(page_index+1)
                layout.append(packed)
            texfile.write_text(make_document(source, False, self.glyph_dir, layout=layout), encoding="utf-8")
            RenderWorker._compile(exe, work, on_page, Path(project).parent if project else None); clean = (work / "sheet.pdf").read_bytes()
            if on_step: on_step()
        return clean, overflow, overlap

    def run(self):
        try:
            exe = shutil.which("lualatex")
            if not exe: raise RuntimeError("LuaLaTeX wurde nicht gefunden. Installiere MiKTeX oder TeX Live und füge lualatex zum PATH hinzu.")
            with tempfile.TemporaryDirectory(prefix="formelblatt-sauber-") as td:
                work = Path(td)
                if not can_render_pages_independently(self.source):
                    self.cache_fallback = True; self.used_clean_only = True; self.progress.emit("LaTeX-Dokument wird vollständig gesetzt…")
                    total = (2 if self.compact and read_blocks(self.source) else 1) + 1
                    completed = [0]
                    expected = self.expected_pages
                    if not expected and PAGE_BREAK_RE.search(self.source): expected = len(PAGE_BREAK_RE.findall(self.source)) + 1
                    self.progress_units.emit(0, expected * (total-1) + 1 if expected else 0, "Seitenläufe (ca.)" if expected else "Seiten gezählt")
                    pages_done = [0]
                    def page_done():
                        pages_done[0] += 1
                        if expected:
                            self.progress_units.emit(min(pages_done[0], expected * (total-1)), expected * (total-1) + 1, "Seitenläufe (ca.)")
                        else:
                            self.progress_units.emit(pages_done[0], 0, "Seiten gezählt")
                            self.progress.emit(f"{pages_done[0]} Seiten gesetzt; Gesamtzahl noch unbekannt…")
                    def step():
                        completed[0] += 1
                        pass
                    clean, self.layout_warnings, self.overlap_warnings = self._render_clean(self.source, work, exe, step, page_done)
                    self.cache_rendered = len(read_pages(self.source))
                else:
                    pages = read_pages(self.source); binary = Path(exe).stat()
                    self.progress_units.emit(0, len(pages) + 1, "Seiten")
                    implementation = Path(sys.executable) if getattr(sys, "frozen", False) else Path(__file__)
                    common = {"version": RENDER_VERSION, "implementation": hashlib.sha256(implementation.read_bytes()).hexdigest(), "compact": self.compact,
                              "engine": [str(Path(exe).resolve()), binary.st_size, binary.st_mtime_ns]}
                    pair_common = {**common, "profile": profile_digest(self.glyph_dir), "letter_spacing": self.letter_spacing, "word_spacing": self.word_spacing, "handwriting_scale": self.handwriting_scale}
                    results = []
                    for index, blocks in enumerate(pages, 1):
                        src = page_source(blocks)
                        pair_key = source_digest(json.dumps({**pair_common, "page": src}, ensure_ascii=False, sort_keys=True))
                        pair = RenderWorker._read_cached_page(self.cache_dir, pair_key)
                        key = source_digest(json.dumps({**common, "mode": "clean-only", "page": src}, ensure_ascii=False, sort_keys=True))
                        clean_only_path = self.cache_dir / (key + ".cleanonly.pdf")
                        meta_path = self.cache_dir / (key + ".cleanonly.json")
                        cached = None
                        if pair:
                            self.used_pair = True
                            cached = (pair[0], pair[2], pair[3])
                        else:
                            try:
                                meta = json.loads(meta_path.read_text(encoding="utf-8")); blob = clean_only_path.read_bytes()
                                if meta.get("hash") == hashlib.sha256(blob).hexdigest():
                                    with fitz.open(stream=blob, filetype="pdf") as doc:
                                        if len(doc) == 1: cached = (blob, bool(meta.get("overflow")), bool(meta.get("overlap")))
                            except (OSError, ValueError, RuntimeError, TypeError): pass
                        if cached:
                            self.cache_reused += 1; self.progress.emit(f"LaTeX: Seite {index} von {len(pages)} aus dem Zwischenspeicher…")
                        else:
                            self.progress.emit(f"LaTeX: Seite {index} von {len(pages)} wird neu gesetzt…")
                            try: blob, overflow, overlap = self._render_clean(src, work, exe)
                            except Exception as exc: raise RuntimeError(f"Fehler auf Seite {index}:\n{exc}") from exc
                            cached = (blob, bool(overflow), bool(overlap)); self.cache_rendered += 1
                            try:
                                self.cache_dir.mkdir(parents=True, exist_ok=True)
                                tmp = clean_only_path.with_suffix(".pdf.tmp"); tmp.write_bytes(blob); tmp.replace(clean_only_path)
                                meta = {"hash": hashlib.sha256(blob).hexdigest(), "overflow": bool(overflow), "overlap": bool(overlap)}
                                tmp = meta_path.with_suffix(".json.tmp"); tmp.write_text(json.dumps(meta), encoding="utf-8"); tmp.replace(meta_path)
                            except OSError: pass
                        if not pair: self.used_clean_only = True
                        blob, overflow, overlap = cached; results.append(blob)
                        self.progress_units.emit(index, len(pages) + 1, "Seiten")
                        if overflow: self.layout_warnings.append(index)
                        if overlap: self.overlap_warnings.append(index)
                    clean = RenderWorker._combine_pages(results)
            self.progress_units.emit(1, 1, "Fertig")
            self.done.emit(clean, None, "")
        except Exception as exc:
            self.done.emit(None, None, str(exc))


class PageView(QWidget):
    zoomChanged = Signal(float, object)
    pageChanged = Signal(int, int)

    def __init__(self, ink=None):
        super().__init__()
        self.ink = ink
        self.pdf_data = None
        self.zoom = 1.0
        self.page_count = 0
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        for label, factor in (("−", .8), ("100 %", 0), ("+", 1.25)):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, f=factor: self.change_zoom(f))
            bar.addWidget(button)
        self.zoom_label = QLabel("100 %"); bar.addWidget(self.zoom_label); bar.addSpacing(18)
        prev = QPushButton("‹ Zurück"); prev.setToolTip("Vorherige Seite"); prev.clicked.connect(lambda: self.page_number.setValue(self.page_number.value()-1)); bar.addWidget(prev)
        bar.addWidget(QLabel("Seite")); self.page_number = QSpinBox(); self.page_number.setMinimum(1); self.page_number.setMaximum(1); self.page_number.valueChanged.connect(self.go_to_page); bar.addWidget(self.page_number)
        self.page_total = QLabel("/ 0"); bar.addWidget(self.page_total)
        next_button = QPushButton("Weiter ›"); next_button.setToolTip("Nächste Seite"); next_button.clicked.connect(lambda: self.page_number.setValue(self.page_number.value()+1)); bar.addWidget(next_button); bar.addStretch()
        self.local_controls = QWidget(); self.local_controls.setLayout(bar); self.local_controls.hide(); layout.addWidget(self.local_controls)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(False)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.container = QWidget()
        self.pages_layout = QVBoxLayout(self.container)
        self.pages_layout.setContentsMargins(12, 12, 12, 12)
        self.pages_layout.setSpacing(18)
        self.pages_layout.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.pages = []
        self.page_sizes = []
        self.scroll.setWidget(self.container); layout.addWidget(self.scroll)
        self.scroll.verticalScrollBar().valueChanged.connect(self.update_visible_pages)

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == QEvent.Wheel and event.modifiers() & Qt.ControlModifier:
            self.change_zoom(1.25 if event.angleDelta().y() > 0 else .8)
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def set_image(self, image):
        for page in self.pages:
            if isinstance(page, InkPage): page.commit_pending()
        self.pdf_data = image
        with fitz.open(stream=image, filetype="pdf") as document:
            self.page_count = len(document)
            self.page_sizes = [(page.rect.width, page.rect.height) for page in document]
        while self.pages:
            page = self.pages.pop(); self.pages_layout.removeWidget(page); page.deleteLater()
        for index in range(self.page_count):
            page = InkPage(self.ink, index, self.page_sizes[index]) if self.ink is not None else QLabel()
            page.setAlignment(Qt.AlignCenter)
            if self.ink is not None and self.ink.mode != 'view': page.setCursor(Qt.CrossCursor)
            page.setStyleSheet("background: white; color: black;")
            self.pages_layout.addWidget(page); self.pages.append(page)
        self.page_number.blockSignals(True)
        self.page_number.setMaximum(max(1, self.page_count)); self.page_number.setValue(1)
        self.page_number.blockSignals(False)
        self.page_total.setText(f"/ {self.page_count}")
        self.pageChanged.emit(1, self.page_count)
        self.refresh()

    def clear_document(self):
        self.pdf_data = None
        self.page_count = 0
        self.page_sizes = []
        while self.pages:
            page = self.pages.pop(); self.pages_layout.removeWidget(page); page.deleteLater()
        self.page_number.blockSignals(True); self.page_number.setMaximum(1); self.page_number.setValue(1); self.page_number.blockSignals(False)
        self.page_total.setText("/ 0")
        self.pageChanged.emit(1, 0)
        self.container.setFixedSize(1, 1)

    def change_zoom(self, factor):
        anchor = self.visible_anchor()
        zoom = max(.25, min(4., self.zoom * factor)) if factor else 1.
        self.set_zoom(zoom, anchor)
        self.zoomChanged.emit(zoom, anchor)

    def set_zoom(self, zoom, anchor=None):
        self.zoom = zoom
        self.refresh()
        if anchor is not None: self.apply_anchor(anchor)

    def visible_anchor(self):
        if not self.pages: return None
        x = self.scroll.horizontalScrollBar().value() + self.scroll.viewport().width() / 2
        y = self.scroll.verticalScrollBar().value() + self.scroll.viewport().height() / 2
        index = min(range(len(self.pages)), key=lambda i: abs(y - (self.pages[i].y() + self.pages[i].height()/2)))
        page = self.pages[index]
        return (index, (x-page.x()) / max(1, page.width()), (y-page.y()) / max(1, page.height()))

    def apply_anchor(self, anchor):
        if not self.pages or anchor is None: return
        index, x, y = anchor
        if index >= len(self.pages): return
        self.pages_layout.activate()
        page = self.pages[index]
        self.scroll.horizontalScrollBar().setValue(round(page.x() + x*page.width() - self.scroll.viewport().width()/2))
        self.scroll.verticalScrollBar().setValue(round(page.y() + y*page.height() - self.scroll.viewport().height()/2))

    def refresh(self):
        self.zoom_label.setText(f"{self.zoom * 100:.0f} %")
        if self.pdf_data is not None:
            for label, (width, height) in zip(self.pages, self.page_sizes):
                label.clear()
                label.setFixedSize(max(1, round(width*1.5*self.zoom)), max(1, round(height*1.5*self.zoom)))
            width = max((page.width() for page in self.pages), default=1) + 24
            height = sum(page.height() for page in self.pages) + max(0, len(self.pages)-1)*18 + 24
            self.container.setFixedSize(width, height)
            self.pages_layout.activate()
            QTimer.singleShot(0, self.update_visible_pages)

    def go_to_page(self, number):
        if 1 <= number <= len(self.pages):
            self.pages_layout.activate()
            self.scroll.verticalScrollBar().setValue(self.pages[number-1].y())
            self.update_visible_pages()

    def update_visible_pages(self, *_args):
        if not self.pdf_data or not self.pages: return
        top = self.scroll.verticalScrollBar().value()
        bottom = top + self.scroll.viewport().height()
        visible = [i for i, page in enumerate(self.pages) if page.y() < bottom + 150 and page.y() + page.height() > top - 150]
        current = next((i for i, page in enumerate(self.pages) if page.y() + page.height() > top + 30), len(self.pages)-1)
        self.page_number.blockSignals(True); self.page_number.setValue(current + 1); self.page_number.blockSignals(False)
        self.pageChanged.emit(current + 1, self.page_count)
        with fitz.open(stream=self.pdf_data, filetype="pdf") as doc:
            for i, page in enumerate(self.pages):
                if i in visible:
                    if page.pixmap().isNull():
                        raster = doc[i].get_pixmap(matrix=fitz.Matrix(1.5*self.zoom, 1.5*self.zoom), alpha=False)
                        image = QImage(); image.loadFromData(raster.tobytes("png"))
                        page.setPixmap(QPixmap.fromImage(image))
                else:
                    if not page.pixmap().isNull(): page.clear()
                    if isinstance(page, InkPage): page.clear_ink_cache()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Formelblatt — Handschriftliche Formelsammlungen")
        self.resize(1500, 930)
        self.project_dir = ROOT / "project"
        self.projects_root = ROOT / "projects"
        self.profiles_root = ROOT / "profiles"
        self.projects_root.mkdir(exist_ok=True); self.profiles_root.mkdir(exist_ok=True)
        self.project_file = None
        self.active_profile = None
        self.letter_spacing = 0.0
        self.word_spacing = 0.0
        self.handwriting_scale = 1.0
        self.glyph_dir = self.project_dir / "glyphs"
        self.glyph_dir.mkdir(parents=True, exist_ok=True)
        existing_profiles = [p for p in self.profiles_root.iterdir() if p.is_dir() and any(p.glob("char_*_v*.png"))]
        if len(existing_profiles) == 1:
            self.active_profile = existing_profiles[0].name
            self.glyph_dir = existing_profiles[0]
        self.last_worker = None
        self.preview_meta = None
        self.clean_meta = None
        self.original_pdf = None
        self.ink = InkDocument(self); self._loading_ink = False; self._saved_ink = self.ink.state()
        self._ink_widths = {'pen': 1.5, 'marker': 9.0}
        self._build_ui()
        example_folder = self.projects_root / "Testprojekt"
        example_file = example_folder / "projekt.json"
        try:
            if not example_file.exists():
                example_folder.mkdir(parents=True, exist_ok=True)
                example_source = (ROOT / "Beispiel_Testprojekt.tex").read_text(encoding="utf-8")
                example_file.write_text(json.dumps({"version": 1, "source": example_source, "profile": self.active_profile}, ensure_ascii=False, indent=2), encoding="utf-8")
            last_file = None
            if STATE_FILE.exists():
                state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                candidate = Path(state.get("last_project", ""))
                if candidate.is_file(): last_file = candidate
            if last_file is None:
                candidates = [p for p in self.projects_root.glob("*/projekt.json") if p != example_file]
                last_file = max(candidates, key=lambda p: p.stat().st_mtime) if candidates else example_file
            restored = self.load_project_file(last_file)
        except (OSError, ValueError, KeyError) as exc:
            self.editor.setPlainText(self._starter())
            self.statusBar().showMessage(f"Testprojekt konnte nicht geladen werden: {exc}")
        self.editor.document().setModified(False)
        if not locals().get("restored", False):
            self.statusBar().showMessage("Projekt geladen. Klicke auf LaTeX aktualisieren, um die Vorschau zu erzeugen.")

    @staticmethod
    def _starter():
        return r"""% A4, zwei Spalten; Maße in mm ab der nutzbaren Blattkante.
\begin{SheetBlock}{erklaerung}{0}{0}{92}{42}
\textbf{Zweitanksystem}\par
Zwei gekoppelte Tanks: Der Zufluss $u(t)$ verändert die Füllstände $x_1$ und $x_2$. Die folgenden Gleichungen beschreiben kleine Abweichungen um den Arbeitspunkt.
\end{SheetBlock}
\begin{SheetBlock}{gleichung}{0}{45}{92}{38}
\textbf{Linearisierung}\par
$\Delta \dot{x}_1 = -a_{11}\Delta x_1 + a_{12}\Delta x_2 + b_1\Delta u$
\end{SheetBlock}
\begin{SheetBlock}{matrix}{0}{86}{92}{52}
\textbf{Zustandsraum}\par
\[
\Delta\dot{x}=\begin{bmatrix}-a_{11}&a_{12}\\a_{21}&-a_{22}\end{bmatrix}\Delta x+\begin{bmatrix}b_1\\0\end{bmatrix}\Delta u
\]
\end{SheetBlock}
\begin{SheetBlock}{hinweis}{101}{0}{92}{46}
\textbf{Handschrift}\par
In der Hand-Ansicht können Zeichen mit $\HandMath{Delta}$ sowie Text mit \HandChar{e} ausgezeichnet werden. Noch nicht importierte Glyphen bleiben lesbar in LaTeX-Schrift.
\end{SheetBlock}
\begin{SheetWideBlock}{skizze}{0}{144}{194}{125}
\textbf{Skizze}\par
\begin{tikzpicture}[scale=.72, every node/.style={font=\small}]
  \draw[very thick] (0,0)--(0,2.3)--(3,2.3)--(3,0);
  \draw[very thick] (4,0)--(4,1.6)--(7,1.6)--(7,0);
  \draw[->,thick] (-1,2)--(0,2) node[midway,above] {$u(t)$};
  \draw[->,thick] (3,1.7)--(4,1.7);
  \draw[dashed] (0,1)--(3,1); \draw[dashed] (4,.7)--(7,.7);
  \node at (1.5,1.3) {$x_1$}; \node at (5.5,1) {$x_2$};
  \node[below] at (1.5,0) {Tank 1}; \node[below] at (5.5,0) {Tank 2};
\end{tikzpicture}
\end{SheetBlock}
"""

    def _build_ui(self):
        file_menu = self.menuBar().addMenu("Datei")
        for text, fn, shortcut in [("Neues Projekt", self.new_project, "Ctrl+N"), ("Projekt öffnen…", self.open_project, "Ctrl+O"), ("LaTeX-Textdatei öffnen…", self.open_latex, None), ("Word- oder PDF-Datei importieren…", self.open_document, None), ("Projekt speichern", self.save_project, "Ctrl+S"), ("Projekt speichern unter…", self.save_project_as, "Ctrl+Shift+S")]:
            action = file_menu.addAction(text); action.triggered.connect(fn)
            if shortcut:
                action.setShortcut(shortcut); self.addAction(action)
        profile_menu = self.menuBar().addMenu("Schriftprofile")
        for text, fn in [("Aktuelle Schrift als Profil speichern…", self.save_profile), ("Schriftprofil auswählen…", self.select_profile), ("Schriftabstände einstellen…", self.configure_spacing), ("Zeichen prüfen…", self.review_glyphs), ("Schriftvorlage erzeugen…", self.create_template), ("Schriftvorlage importieren…", self.import_template)]:
            profile_menu.addAction(text).triggered.connect(fn)
        format_menu = self.menuBar().addMenu("Format einfügen")
        for title, snippet in [
            ("Neue Seite", "\n\\SheetPage\n"),
            ("Fett", r"\SheetBold{Wichtiger Text}"),
            ("Farbige Schrift", r"\SheetColor{red}{Wichtiger Text}"),
            ("Text markieren", r"\SheetMark{Merksatz}"),
            ("Formel einrahmen", r"\SheetFormula{$a^2+b^2=c^2$}"),
            ("Block einrahmen", r"\SheetBox{Überschrift\par Inhalt des Blocks}"),
            ("Formelsammlungsblock", "\n\\begin{SheetBlock}{block}{0}{0}{92}{45}\nText\n\\end{SheetBlock}\n"),
            ("Breiter Formelsammlungsblock", "\n\\begin{SheetWideBlock}{block}{0}{0}{194}{45}\nText\n\\end{SheetBlock}\n"),
            ("Zwei Spalten", "\n\\noindent\\begin{minipage}[t]{0.48\\linewidth}\nLinke Spalte\n\\end{minipage}\\hfill\n\\begin{minipage}[t]{0.48\\linewidth}\nRechte Spalte\n\\end{minipage}\n")]:
            action = format_menu.addAction(title)
            if title in ("Formelsammlungsblock", "Breiter Formelsammlungsblock"):
                action.triggered.connect(lambda checked=False, text=snippet: self.insert_sheet_block(text))
            elif title == "Block einrahmen":
                action.triggered.connect(self.frame_selection)
            else:
                action.triggered.connect(lambda checked=False, text=snippet: self.editor.insertPlainText(text))
        root = QWidget(); outer = QVBoxLayout(root)
        quick = QHBoxLayout(); quick.setContentsMargins(0, 0, 0, 0)
        for symbol, tip, fn in (("undo", "Rückgängig (Strg+Z)", lambda: self.editor.undo()), ("redo", "Wiederholen (Strg+Y)", lambda: self.editor.redo()), ("copy", "Kopieren (Strg+C)", lambda: self.clipboard_action('copy')), ("paste", "Einfügen (Strg+V)", lambda: self.clipboard_action('paste')), ("💾", "Projekt speichern (Strg+S)", self.save_project), ("render", "LaTeX aktualisieren", self.render_clean), ("search", "Suchen und ersetzen (Strg+F)", self.find_replace)):
            button = QToolButton(); button.setToolTip(tip); button.setAccessibleName(tip)
            if symbol == '💾': button.setText(symbol); button.setStyleSheet("font-size: 19px;")
            else: button.setIcon(quick_icon(symbol)); button.setIconSize(QSize(26, 26))
            button.setMinimumSize(40, 36); button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(fn); quick.addWidget(button)
        quick.addStretch(); outer.addLayout(quick)
        hand_quick = QToolButton(); hand_quick.setText('✍'); hand_quick.setToolTip('Handschrift aktualisieren'); hand_quick.setAccessibleName('Handschrift aktualisieren')
        hand_quick.setMinimumSize(40, 36); hand_quick.setStyleSheet('font-size: 19px;'); hand_quick.setFocusPolicy(Qt.NoFocus)
        hand_quick.clicked.connect(self.render_handwriting); quick.insertWidget(6, hand_quick)
        self.editor_ribbon = QTabWidget()
        for title in ("Start", "Einfügen"):
            panel = QWidget(); row = QHBoxLayout(panel)
            row.addWidget(QLabel("Visuellen Editor öffnen, um diese Werkzeuge zu verwenden.")); row.addStretch()
            self.editor_ribbon.addTab(panel, title)
        outer.addWidget(self.editor_ribbon, 0)
        self.top_panel = QWidget(); top = QHBoxLayout(self.top_panel)
        for label, fn in [("LaTeX aktualisieren", self.render_clean), ("Handschrift aktualisieren", self.render_handwriting)]:
            b = QPushButton(label); b.clicked.connect(fn); top.addWidget(b)
        export_menu = file_menu.addMenu("Exportieren")
        format_menu.addAction("Bild einfügen…").triggered.connect(self.insert_image)
        for title, fn in [("Handschrift als PDF…", self.export_pdf), ("LaTeX-Ansicht als PDF…", self.export_clean_pdf), ("LaTeX-Quelltext als .tex…", self.export_source), ("Original-PDF…", self.export_original_pdf)]:
            export_menu.addAction(title).triggered.connect(fn)
        self.render_progress = QProgressBar(); self.render_progress.setMinimumWidth(220); self.render_progress.setMaximumWidth(260); self.render_progress.hide()
        self.statusBar().addPermanentWidget(self.render_progress)
        self.compact_check = QCheckBox("Abstände verkleinern")
        self.compact_check.setChecked(True)
        self.compact_check.setToolTip("Reduziert freie Lücken zwischen den angegebenen Blockflächen. Ausschalten, um die y-Positionen unverändert zu verwenden.")
        self.compact_check.toggled.connect(lambda _checked: (self.editor.document().setModified(True), self.refresh_preview_titles()))
        top.addWidget(self.compact_check)
        self.profile_combo = QComboBox(); self.profile_combo.setMinimumWidth(150)
        self.profile_combo.currentIndexChanged.connect(self.profile_changed)
        self.profile_panel = QWidget(); self.profile_row = QHBoxLayout(self.profile_panel)
        self.profile_row.addWidget(QLabel("Schriftprofil:")); self.profile_row.addWidget(self.profile_combo)
        top.addWidget(QLabel("Schriftgröße:"))
        self.hand_scale = QSpinBox(); self.hand_scale.setRange(50, 150); self.hand_scale.setValue(100); self.hand_scale.setSuffix(" %"); self.hand_scale.setSingleStep(5)
        self.hand_scale.valueChanged.connect(self.handwriting_scale_changed); top.addWidget(self.hand_scale)
        spacing_button = QPushButton("Schriftabstände…"); spacing_button.clicked.connect(self.configure_spacing); top.addWidget(spacing_button)
        self.update_profile_label()
        self.hand_status = QLabel("Handschrift: noch nicht erstellt")
        top.addWidget(self.hand_status)
        self.navigation_panel = QWidget(); navigation = QHBoxLayout(self.navigation_panel)
        self.ink_panel = QWidget(); ink_row = QHBoxLayout(self.ink_panel); ink_row.setContentsMargins(2, 2, 2, 2)
        self.ink_modes = QButtonGroup(self.ink_panel); self.ink_modes.setExclusive(True)
        for title, mode in (('Navigieren', 'view'), ('Stift', 'pen'), ('Textmarker', 'marker'), ('Radierer', 'eraser'), ('Auswählen', 'select')):
            button = QPushButton(title); button.setCheckable(True); button.setChecked(mode == 'view')
            button.setToolTip('Freihand auf den Seiten „LaTeX sauber“ oder „Meine Handschrift“')
            button.clicked.connect(lambda _checked=False, value=mode: self.set_ink_mode(value))
            self.ink_modes.addButton(button); ink_row.addWidget(button)
        ink_row.addWidget(QLabel('Farbe:')); self.ink_color = QComboBox()
        for title, color in (('Schwarz', '#000000'), ('Rot', '#D00000'), ('Blau', '#0055CC'), ('Grün', '#008000'), ('Gelb', '#FFDD00')): self.ink_color.addItem(title, color)
        self.ink_color.currentIndexChanged.connect(lambda _index: self.configure_ink(change='color'))
        ink_row.addWidget(self.ink_color); ink_row.addWidget(QLabel('Stärke:'))
        self.ink_width = QDoubleSpinBox(); self.ink_width.setRange(.3, 25); self.ink_width.setSingleStep(.5); self.ink_width.setValue(1.5); self.ink_width.setSuffix(' pt')
        self.ink_width.valueChanged.connect(lambda _value: self.configure_ink(change='width')); ink_row.addWidget(self.ink_width)
        ink_undo = QPushButton('↶'); ink_undo.setToolTip('Letzten Freihandstrich rückgängig'); ink_undo.clicked.connect(self.ink.undo); ink_row.addWidget(ink_undo)
        ink_redo = QPushButton('↷'); ink_redo.setToolTip('Freihandstrich wiederholen'); ink_redo.clicked.connect(self.ink.redo); ink_row.addWidget(ink_redo)
        ink_row.addStretch()
        self.page_panel = QWidget(); page_grid = QVBoxLayout(self.page_panel); page_grid.setContentsMargins(2, 1, 2, 1)
        page_row = QHBoxLayout(); field_row = QHBoxLayout(); page_grid.addLayout(page_row); page_grid.addLayout(field_row)
        self.page_paper = QComboBox(); self.page_paper.addItem('DIN A4', 'a4paper'); self.page_paper.addItem('DIN A5', 'a5paper'); self.page_paper.addItem('US Letter', 'letterpaper')
        self.page_margins = {}
        for side in ('top', 'bottom', 'left', 'right'):
            spin = QDoubleSpinBox(); spin.setRange(5, 60); spin.setValue(20); spin.setSuffix(' mm'); self.page_margins[side] = spin
        self.page_margin = self.page_margins['top']
        self.margin_presets = QComboBox(); self.margin_presets.addItems(['Eigene Ränder', 'Schmal (10 mm)', 'Mittel (20 mm)', 'Breit (30 mm)'])
        self.margin_presets.activated.connect(lambda index: [spin.setValue({1:10, 2:20, 3:30}[index]) for spin in self.page_margins.values()] if index else None)
        self.page_background = QComboBox()
        for label, key in (('Weiß', 'none'), ('Kariert', 'grid'), ('Liniert', 'ruled'), ('Punktiert', 'dots')): self.page_background.addItem(label, key)
        self.page_header = QLineEdit(); self.page_header.setPlaceholderText('Kopfzeile')
        self.page_footer = QLineEdit(); self.page_footer.setPlaceholderText('Fußzeile')
        for label, widget in (('Papier', self.page_paper), ('Vorlage', self.margin_presets), ('Oben', self.page_margins['top']), ('Unten', self.page_margins['bottom']), ('Links', self.page_margins['left']), ('Rechts', self.page_margins['right']), ('Hintergrund', self.page_background)):
            page_row.addWidget(QLabel(label)); page_row.addWidget(widget)
        default_button = QPushButton('Als Standard speichern'); default_button.clicked.connect(self.save_page_defaults); page_row.addWidget(default_button)
        for label, field in (('Kopf', self.page_header), ('Fuß', self.page_footer)):
            field_row.addWidget(QLabel(label)); field_row.addWidget(field)
            for title, token, tip in (('Nr.', '{Seite}', 'Automatische Seitenzahl einfügen'), ('Datum', '{Datum}', 'Aktuelles Datum beim Setzen einfügen')):
                button = QToolButton(); button.setText(title); button.setToolTip(tip)
                button.setFocusPolicy(Qt.NoFocus)
                button.clicked.connect(lambda checked=False, target=field, value=token: target.insert(value))
                field_row.addWidget(button)
        self.page_header.setToolTip('Platzhalter: {Seite}, {Datum}'); self.page_footer.setToolTip('Platzhalter: {Seite}, {Datum}')
        page_apply = QPushButton('Übernehmen'); page_apply.clicked.connect(self.apply_page_panel); field_row.addWidget(page_apply)
        for label, factor in (("−", .8), ("100 %", 0), ("+", 1.25)):
            button = QPushButton(label); button.clicked.connect(lambda checked=False, f=factor: self.global_zoom(f)); navigation.addWidget(button)
        self.global_zoom_label = QLabel("100 %"); navigation.addWidget(self.global_zoom_label)
        previous = QPushButton("‹ Zurück"); previous.clicked.connect(lambda: self.global_page.setValue(self.global_page.value()-1)); navigation.addWidget(previous)
        navigation.addWidget(QLabel("Seite")); self.global_page = QSpinBox(); self.global_page.setMinimum(1); self.global_page.valueChanged.connect(self.go_to_global_page); navigation.addWidget(self.global_page)
        self.global_total = QLabel("/ 0"); navigation.addWidget(self.global_total)
        following = QPushButton("Weiter ›"); following.clicked.connect(lambda: self.global_page.setValue(self.global_page.value()+1)); navigation.addWidget(following); navigation.addStretch()
        self.workspace = QMainWindow()
        self.workspace.setDockNestingEnabled(True)
        self.workspace.setDockOptions(QMainWindow.AllowNestedDocks | QMainWindow.AllowTabbedDocks | QMainWindow.AnimatedDocks)
        self.workspace.setTabPosition(Qt.AllDockWidgetAreas, QTabWidget.North)
        self.workspace.setStyleSheet("QDockWidget::title { background: palette(button); padding: 4px; } QTabBar::tab { background: palette(button); padding: 4px 9px; } QTabBar::tab:selected { background: palette(mid); }")
        outer.addWidget(self.workspace, 1)
        left = QWidget(); ll = QVBoxLayout(left)
        self.editor = QPlainTextEdit(); self.editor.setPlaceholderText("LaTeX-Code oder vollständiges LaTeX-Dokument eingeben…")
        self._page_layout_state = object()
        self.editor.textChanged.connect(self.sync_page_panel)
        from latex_library_ui import LibraryManager
        self.library_manager = LibraryManager(self, self.editor, ROOT / 'tool_libraries')
        self.find_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self.find_shortcut.setContext(Qt.ApplicationShortcut); self.find_shortcut.activated.connect(self.find_replace)
        self.editor_base_font_size = self.editor.font().pointSizeF()
        if self.editor_base_font_size <= 0: self.editor_base_font_size = 10.0
        self.editor.viewport().installEventFilter(self)
        self.editor.setTabStopDistance(28); ll.addWidget(self.editor, 3)
        self.block_list = QListWidget(); self.block_list.currentRowChanged.connect(self.select_block)
        group = QGroupBox("Blockposition und Größe (mm)"); form = QFormLayout(group)
        self.spins = []
        for label in ("x", "y", "Breite", "Höhe"):
            s = QDoubleSpinBox(); s.setRange(0, 285); s.setDecimals(1); s.setSingleStep(1); self.spins.append(s); form.addRow(label, s)
        apply_btn = QPushButton("Blockwerte in Quelltext übernehmen"); apply_btn.clicked.connect(self.apply_block_values)
        ll.addWidget(self.block_list, 1); ll.addWidget(group); ll.addWidget(apply_btn)
        self.block_list.hide(); group.hide(); apply_btn.hide()
        self.clean_view = PageView(self.ink); self.hand_view = PageView(self.ink)
        self.ink.changed.connect(self.ink_changed)
        self.source_dock = QDockWidget("LaTeX-Quelle", self.workspace); self.source_dock.setObjectName("source")
        self.visual_dock = QDockWidget("Visueller Editor", self.workspace); self.visual_dock.setObjectName("visual_editor")
        self.visual_dock.setAllowedAreas(Qt.AllDockWidgetAreas)
        self.visual_dock.setWidget(QLabel("Visueller Editor wird geladen …"))
        self.visual_editor = None
        self.visual_dock.visibilityChanged.connect(self.load_visual_editor)
        self.clean_dock = QDockWidget("LaTeX sauber", self.workspace); self.clean_dock.setObjectName("clean")
        self.hand_dock = QDockWidget("Meine Handschrift", self.workspace); self.hand_dock.setObjectName("hand")
        self.original_view = PageView()
        self.original_dock = QDockWidget("Original-PDF", self.workspace); self.original_dock.setObjectName("original_pdf")
        for dock, content in ((self.source_dock, left), (self.clean_dock, self.clean_view), (self.hand_dock, self.hand_view)):
            dock.setAllowedAreas(Qt.AllDockWidgetAreas)
            dock.setWidget(content)
            self.workspace.addDockWidget(Qt.LeftDockWidgetArea, dock)
        self.original_dock.setWidget(self.original_view)
        self.original_dock.setAllowedAreas(Qt.AllDockWidgetAreas)
        self.workspace.addDockWidget(Qt.RightDockWidgetArea, self.original_dock)
        self.original_dock.hide()
        self.outline_dock = QDockWidget("Dokumentnavigation", self.workspace); self.outline_dock.setObjectName("outline")
        self.outline_list = QListWidget(); self.outline_dock.setWidget(self.outline_list)
        self.workspace.addDockWidget(Qt.LeftDockWidgetArea, self.outline_dock); self.outline_dock.hide()
        self.outline_list.itemClicked.connect(self.goto_outline)
        self.outline_timer = QTimer(self); self.outline_timer.setSingleShot(True); self.outline_timer.setInterval(350)
        self.outline_timer.timeout.connect(self.update_outline)
        self.editor.textChanged.connect(self.outline_timer.start)
        from workspace_browser import WorkspaceBrowser
        self.project_browser = WorkspaceBrowser(self.projects_root)
        self.project_browser.openRequested.connect(self.open_workspace_path)
        self.project_browser.newProjectRequested.connect(self.new_project)
        self.project_browser_dock = QDockWidget('Projekte und Dateien', self.workspace); self.project_browser_dock.setObjectName('project_browser')
        self.project_browser_dock.setWidget(self.project_browser)
        self.workspace.addDockWidget(Qt.LeftDockWidgetArea, self.project_browser_dock); self.project_browser_dock.hide()
        from diagram_editor import DiagramEditor
        self.sketch_editor = DiagramEditor(self.workspace); self.sketch_editor.setWindowFlags(Qt.Widget); self.sketch_editor.embedded = True
        self.sketch_editor.applyRequested.connect(self.apply_sketch)
        self.sketch_dock = QDockWidget('Skizze', self.workspace); self.sketch_dock.setObjectName('sketch')
        self.sketch_dock.setWidget(self.sketch_editor); self.workspace.addDockWidget(Qt.RightDockWidgetArea, self.sketch_dock); self.sketch_dock.hide()
        self._sketch_source_hash = None; self._sketch_initial_state = None; self._sketch_id = None
        self.workspace.addDockWidget(Qt.LeftDockWidgetArea, self.visual_dock)
        self.docks = (self.source_dock, self.visual_dock, self.clean_dock, self.hand_dock, self.original_dock, self.outline_dock, self.project_browser_dock, self.sketch_dock)
        self._empty_dock_titlebars = {}
        for dock in self.docks:
            titlebar = QWidget(dock); titlebar.setFixedHeight(0)
            self._empty_dock_titlebars[dock] = titlebar
            dock.dockLocationChanged.connect(self.schedule_dock_title_update)
            dock.topLevelChanged.connect(self.schedule_dock_title_update)
            dock.visibilityChanged.connect(self.schedule_dock_title_update)
        self.workspace.tabifiedDockWidgetActivated.connect(self.schedule_dock_title_update)
        self._active_dock = None
        self.workspace.tabifiedDockWidgetActivated.connect(self.remember_active_dock)
        QApplication.instance().focusChanged.connect(self.remember_focused_dock)
        self.close_tab_shortcut = QShortcut(QKeySequence("Ctrl+W"), self)
        self.close_tab_shortcut.setContext(Qt.ApplicationShortcut)
        self.close_tab_shortcut.activated.connect(self.close_active_dock)
        self._tab_drag = None
        self._drag_detached = None
        self._tab_group_controls = {}
        self.workspace.splitDockWidget(self.source_dock, self.clean_dock, Qt.Horizontal)
        self.workspace.splitDockWidget(self.clean_dock, self.hand_dock, Qt.Horizontal)
        self.workspace.tabifyDockWidget(self.source_dock, self.visual_dock)
        self.workspace.tabifyDockWidget(self.clean_dock, self.sketch_dock)
        self.clean_dock.raise_()
        self.source_dock.raise_()
        self.workspace.resizeDocks([self.source_dock, self.clean_dock, self.hand_dock], [430, 530, 530], Qt.Horizontal)
        view_menu = self.menuBar().addMenu("Ansicht")
        for dock in self.docks:
            view_menu.addAction(dock.toggleViewAction())
        view_menu.addSeparator()
        view_menu.addAction("Anordnung zurücksetzen").triggered.connect(self.reset_workspace)
        view_menu.addAction('Aktuelle Ansicht als Standard speichern').triggered.connect(lambda: self.save_workspace_preset('standard'))
        presets_menu = view_menu.addMenu('Gespeicherte Ansichten')
        for number in (1, 2, 3):
            group = presets_menu.addMenu(f'Ansicht {number}')
            group.addAction('Speichern').triggered.connect(lambda checked=False, n=number: self.save_workspace_preset(str(n)))
            group.addAction('Laden').triggered.connect(lambda checked=False, n=number: self.load_workspace_preset(str(n)))
        self.insert_menu = format_menu
        self.ribbon_menus = (("Datei", file_menu), ("Schriftprofile", profile_menu), ("Ansicht", view_menu))
        self.populate_menu_ribbon(self.editor_ribbon)
        self.menuBar().hide()
        self._syncing_scroll = False
        self._navigation_view = self.clean_view
        for view in (self.clean_view, self.hand_view, self.original_view):
            view.scroll.verticalScrollBar().valueChanged.connect(lambda _value, v=view: self.sync_previews(v))
            view.scroll.horizontalScrollBar().valueChanged.connect(lambda _value, v=view: self.sync_previews(v))
            view.zoomChanged.connect(lambda zoom, anchor, v=view: self.sync_zoom(v, zoom, anchor))
            view.pageChanged.connect(lambda page, total, v=view: self.update_global_page(v, page, total))
        self.editor.verticalScrollBar().valueChanged.connect(self.sync_from_editor)
        self.editor.textChanged.connect(self.refresh_preview_titles)
        self.live_preview_check = QCheckBox("Live-Vorschau")
        self.live_preview_check.setChecked(True)
        self.live_preview_check.setToolTip("Setzt die saubere LaTeX-Ansicht nach einer Schreibpause neu.")
        top.addWidget(self.live_preview_check)
        self.live_preview_timer = QTimer(self); self.live_preview_timer.setSingleShot(True); self.live_preview_timer.setInterval(1200)
        self.live_preview_timer.timeout.connect(self.update_live_preview)
        self.editor.textChanged.connect(self.schedule_live_preview)
        self.live_preview_check.toggled.connect(lambda enabled: self.schedule_live_preview() if enabled else self.live_preview_timer.stop())
        self.setCentralWidget(root)
        QApplication.instance().installEventFilter(self)
        try:
            saved = json.loads(WORKSPACE_FILE.read_text(encoding="utf-8"))
            self.workspace.restoreState(QByteArray.fromBase64(saved["state"].encode("ascii")))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self.schedule_dock_title_update()

    def schedule_dock_title_update(self, *_args):
        QTimer.singleShot(0, self.update_dock_titlebars)

    def update_dock_titlebars(self):
        for dock in self.docks:
            grouped = bool(self.workspace.tabifiedDockWidgets(dock)) and not dock.isFloating()
            custom = dock.titleBarWidget()
            if grouped and custom is None:
                dock.setTitleBarWidget(self._empty_dock_titlebars[dock])
            elif not grouped and custom is self._empty_dock_titlebars[dock]:
                dock.setTitleBarWidget(None)
        for bar in self.workspace.findChildren(QTabBar):
            if not bar.property("formelblatt_configured"):
                bar.setProperty("formelblatt_configured", True)
                bar.setTabsClosable(True)
                bar.tabCloseRequested.connect(lambda index, tabbar=bar: self.close_dock_tab(tabbar, index))
                bar.installEventFilter(self)
                detach = QToolButton(bar); detach.setText("↗"); detach.setToolTip("Aktiven Tab als Fenster lösen")
                close = QToolButton(bar); close.setText("×"); close.setToolTip("Alle Tabs dieser Gruppe schließen")
                detach.clicked.connect(lambda _checked=False, tabbar=bar: self.detach_active_tab(tabbar))
                close.clicked.connect(lambda _checked=False, tabbar=bar: self.close_tab_group(tabbar))
                self._tab_group_controls[bar] = (detach, close)
            self.position_tab_group_controls(bar)

    def position_tab_group_controls(self, bar):
        controls = self._tab_group_controls.get(bar)
        if not controls: return
        detach, close = controls
        width = 24
        for i, button in enumerate((detach, close)):
            button.setGeometry(max(0, bar.width()-2*width)+i*width, 0, width, bar.height())
            button.setVisible(bar.count() > 1)
            button.raise_()

    def detach_dock(self, dock, position=None):
        if dock.titleBarWidget() is self._empty_dock_titlebars[dock]:
            dock.setTitleBarWidget(None)
        dock.setFloating(True)
        dock.resize(800, 700)
        if position is not None: dock.move(position)
        dock.show()

    def detach_active_tab(self, bar):
        dock = self.dock_for_tab(bar, bar.currentIndex())
        if dock: self.detach_dock(dock)

    def close_tab_group(self, bar):
        docks = [self.dock_for_tab(bar, index) for index in range(bar.count())]
        for dock in docks:
            if dock: dock.close()

    def dock_for_tab(self, bar, index):
        if index < 0: return None
        pointer = bar.tabData(index)
        return next((dock for dock in self.docks if getCppPointer(dock)[0] == pointer), None)

    def close_dock_tab(self, bar, index):
        dock = self.dock_for_tab(bar, index)
        if dock: dock.close()

    def remember_active_dock(self, dock):
        if dock in self.docks: self._active_dock = dock

    def remember_focused_dock(self, _old, current):
        while current is not None:
            if current in self.docks:
                self._active_dock = current; return
            if isinstance(current, QTabBar):
                dock = self.dock_for_tab(current, current.currentIndex())
                if dock: self._active_dock = dock
                return
            current = current.parentWidget()

    def close_active_dock(self):
        if QApplication.activeModalWidget() is not None: return
        dock = self._active_dock
        if dock is not None and dock.isVisible():
            dock.close()
            self._active_dock = None

    def reset_workspace(self):
        if self.load_workspace_preset('standard', quiet=True): return
        for dock in self.docks:
            if dock.titleBarWidget() is self._empty_dock_titlebars[dock]: dock.setTitleBarWidget(None)
            dock.setFloating(False)
            self.workspace.removeDockWidget(dock)
            self.workspace.addDockWidget(Qt.LeftDockWidgetArea, dock)
            dock.setVisible(dock not in (self.outline_dock, self.project_browser_dock, self.sketch_dock) and (dock is not self.original_dock or self.original_pdf is not None))
        self.workspace.splitDockWidget(self.source_dock, self.clean_dock, Qt.Horizontal)
        self.workspace.splitDockWidget(self.clean_dock, self.hand_dock, Qt.Horizontal)
        self.workspace.tabifyDockWidget(self.source_dock, self.visual_dock)
        self.source_dock.raise_()
        self.workspace.tabifyDockWidget(self.clean_dock, self.original_dock)
        self.workspace.resizeDocks([self.source_dock, self.clean_dock, self.hand_dock], [430, 530, 530], Qt.Horizontal)

    def save_workspace_preset(self, name):
        settings = QSettings('Formelblatt', 'Formelblatt')
        settings.setValue('ansichten/' + name, self.workspace.saveState().toBase64().data().decode('ascii'))
        settings.sync()
        self.statusBar().showMessage('Ansicht gespeichert.', 5000)

    def load_workspace_preset(self, name, quiet=False):
        state = QSettings('Formelblatt', 'Formelblatt').value('ansichten/' + name, '')
        if state and self.workspace.restoreState(QByteArray.fromBase64(str(state).encode('ascii'))):
            self.schedule_dock_title_update(); return True
        if not quiet: self.statusBar().showMessage('Für diese Ansicht ist noch keine Anordnung gespeichert.', 5000)
        return False

    def load_visual_editor(self, visible):
        if not visible or self.visual_editor is not None:
            return
        from visual_editor import VisualEditor
        asset_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "vendor" / "mathlive"
        self.visual_editor = VisualEditor(self.editor, asset_root)
        self.visual_editor.scrollAnchorChanged.connect(self.sync_from_visual)
        old_ribbon = self.editor_ribbon
        layout = old_ribbon.parentWidget().layout()
        for panel in (self.top_panel, self.navigation_panel, self.page_panel, self.profile_panel, self.ink_panel):
            index = old_ribbon.indexOf(panel)
            if index >= 0: old_ribbon.removeTab(index)
            panel.setParent(None)
        layout.replaceWidget(old_ribbon, self.visual_editor.ribbon)
        self.editor_ribbon = self.visual_editor.ribbon
        self.populate_menu_ribbon(self.editor_ribbon)
        old_ribbon.deleteLater()
        self.visual_dock.setWidget(self.visual_editor)

    def populate_menu_ribbon(self, ribbon):
        insert_index = next((i for i in range(ribbon.count()) if ribbon.tabText(i) == "Einfügen"), -1)
        if insert_index >= 0:
            panel = ribbon.widget(insert_index)
            scroll = QScrollArea(panel); scroll.setWidgetResizable(True); scroll.setFrameShape(QScrollArea.NoFrame)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff); scroll.setMaximumHeight(80)
            tools_widget = QWidget(); tools_row = QHBoxLayout(tools_widget); tools_row.setContentsMargins(0, 0, 0, 0)
            for action in self.insert_menu.actions():
                button = QToolButton(); button.setDefaultAction(action); tools_row.addWidget(button)
            scroll.setWidget(tools_widget); panel.layout().insertWidget(0, scroll, 1)
        ribbon.insertTab(0, self.top_panel, "Aktualisieren")
        ribbon.addTab(self.navigation_panel, "Navigation")
        ribbon.addTab(self.page_panel, "Format")
        ribbon.addTab(self.ink_panel, "Zeichnen")
        for title, menu in self.ribbon_menus:
            panel = self.profile_panel if title == "Schriftprofile" else QWidget()
            if title == 'Ansicht':
                outer = QHBoxLayout(panel); outer.setContentsMargins(0, 0, 0, 0)
                scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QScrollArea.NoFrame)
                scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
                holder = QWidget(); row = QHBoxLayout(holder); scroll.setWidget(holder); outer.addWidget(scroll)
            else:
                row = self.profile_row if title == "Schriftprofile" else QHBoxLayout(panel)
            if title == "Schriftprofile":
                while row.count() > 2:
                    item = row.takeAt(2)
                    if item.widget(): item.widget().deleteLater()
            for action in menu.actions():
                if action.isSeparator(): continue
                if title == "Schriftprofile" and action.text().startswith("Schriftprofil auswählen"): continue
                button = QToolButton(); button.setDefaultAction(action)
                if action.menu(): button.setPopupMode(QToolButton.InstantPopup)
                row.addWidget(button)
            row.addStretch()
            if title == "Datei": ribbon.insertTab(0, panel, title)
            else: ribbon.addTab(panel, title)
        self.library_manager.mount(ribbon)

    def clipboard_action(self, action):
        if self.visual_editor is not None and self._active_dock is self.visual_dock and self.visual_dock.isVisible():
            from PySide6.QtWebEngineCore import QWebEnginePage
            self.visual_editor.view.page().triggerAction(QWebEnginePage.Copy if action == 'copy' else QWebEnginePage.Paste)
        else:
            self.editor.copy() if action == 'copy' else self.editor.paste()

    def update_outline(self):
        source = self.editor.toPlainText(); self.outline_list.clear()
        pattern = r'\\(section|subsection|subsubsection|paragraph)\*?\{([^{}\n]+)\}|\\begin\{Sheet(?:Wide)?Block\}\{([^{}]+)\}'
        for match in re.finditer(pattern, source):
            title = match.group(2) or match.group(3)
            level = {'section': 0, 'subsection': 1, 'subsubsection': 2, 'paragraph': 3}.get(match.group(1), 0)
            self.outline_list.addItem('    ' * level + title)
            self.outline_list.item(self.outline_list.count()-1).setData(Qt.UserRole, len(source[:match.start()].encode('utf-16-le')) // 2)

    def goto_outline(self, item):
        cursor = self.editor.textCursor(); cursor.setPosition(item.data(Qt.UserRole)); self.editor.setTextCursor(cursor)
        if self.visual_editor is not None and self.visual_dock.isVisible():
            self.visual_editor.locate_visual(force=True)
        else:
            self.source_dock.show(); self.source_dock.raise_(); self.editor.setFocus(); self.editor.centerCursor()

    def apply_page_panel(self):
        source = self.editor.toPlainText()
        if read_blocks(source) or 'FORMELBLATT_POSITIONIERTER_PDF_IMPORT_V1' in source:
            self.statusBar().showMessage('Seitenformat für fest positionierte Seiten nicht verfügbar.', 8000); return
        data = {'paper': self.page_paper.currentData(), 'background': self.page_background.currentData(), 'header': self.page_header.text(), 'footer': self.page_footer.text()}
        data.update({'margin_' + side + '_mm': spin.value() for side, spin in self.page_margins.items()})
        result = write_layout(source, data)
        if result != source:
            cursor = self.editor.textCursor(); cursor.beginEditBlock(); cursor.select(QTextCursor.Document); cursor.insertText(result); cursor.endEditBlock()

    def save_page_defaults(self):
        data = {'paper': self.page_paper.currentData(), 'background': self.page_background.currentData(), 'header': '', 'footer': ''}
        data.update({'margin_' + side + '_mm': spin.value() for side, spin in self.page_margins.items()})
        settings = QSettings('Formelblatt', 'Formelblatt'); settings.setValue('seitenformat/standard', json.dumps(data)); settings.sync()
        self.statusBar().showMessage('Standard für neue Fließtextprojekte gespeichert.', 5000)

    def sync_page_panel(self):
        layout = read_layout(self.editor.toPlainText())
        if layout == self._page_layout_state: return
        self._page_layout_state = layout
        layout = layout or {}
        self.page_paper.setCurrentIndex(max(0, self.page_paper.findData(layout.get('paper', 'a4paper'))))
        for side, spin in self.page_margins.items(): spin.setValue(float(layout.get('margin_' + side + '_mm', layout.get('margin_mm', 20))))
        self.page_background.setCurrentIndex(max(0, self.page_background.findData(layout.get('background', 'none'))))
        self.page_header.setText(str(layout.get('header', '')))
        self.page_footer.setText(str(layout.get('footer', '')))

    def insert_sheet_block(self, snippet):
        source = self.editor.toPlainText()
        if source.strip() and not read_blocks(source):
            self.statusBar().showMessage("Formelsammlungsblöcke sind nur in leeren oder bestehenden SheetBlock-Projekten verfügbar. Für Fließtext: Block einrahmen verwenden.", 10000)
            return
        cursor = self.editor.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(("\n\\SheetPage\n" if source.strip() else "") + snippet)
        self.editor.setTextCursor(cursor)

    def open_sketch_editor(self, edit=False):
        from sketch_document import find_blocks
        if self._sketch_source_hash is not None and self._sketch_initial_state != self.sketch_editor.state():
            if QMessageBox.question(self, 'Skizze', 'Die aktuelle Skizze hat nicht übernommene Änderungen. Verwerfen?', QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes: return
        source = self.editor.toPlainText(); blocks = find_blocks(source); chosen = None
        if edit:
            if not blocks:
                QMessageBox.information(self, 'Skizze bearbeiten', 'In diesem Projekt ist keine mit dem neuen Skizzeneditor gespeicherte Zeichnung vorhanden. Älterer TikZ-Code bleibt im Quelltext bearbeitbar.'); return
            names = [f'Skizze {i+1} – Zeile {source.count(chr(10), 0, block[1]) + 1}' for i, block in enumerate(blocks)]
            name, ok = QInputDialog.getItem(self, 'Skizze öffnen', 'Zeichnung auswählen:', names, 0, False)
            if not ok: return
            chosen = blocks[names.index(name)]
            if not chosen[4]:
                QMessageBox.warning(self, 'Skizze geändert', 'Der erzeugte LaTeX-Code wurde außerhalb des Skizzeneditors verändert. Damit diese Änderungen nicht verloren gehen, kann die Skizze nicht automatisch überschrieben werden.'); return
        try:
            self.sketch_editor.load_state(chosen[3] if chosen else {'version': 1, 'nodes': [], 'edges': []})
        except (ValueError, TypeError) as exc:
            self.show_error('Skizze konnte nicht geöffnet werden', str(exc)); return
        self._sketch_id = chosen[0] if chosen else None
        self._sketch_source_hash = source_digest(source); self._sketch_project = self.project_file
        self._sketch_insert_position = self.editor.textCursor().position()
        self._sketch_initial_state = self.sketch_editor.state()
        self.sketch_dock.show(); self.sketch_dock.raise_()
        return True

    def apply_sketch(self):
        from sketch_document import find_blocks, make_block
        source = self.editor.toPlainText()
        if self._sketch_source_hash is None or self.project_file != self._sketch_project or source_digest(source) != self._sketch_source_hash:
            QMessageBox.warning(self, 'Dokument geändert', 'Das Projekt oder der Quelltext wurde seit dem Öffnen der Skizze geändert. Bitte zuerst die Skizze kopieren oder das ursprüngliche Dokument wiederherstellen; es wird nichts überschrieben.')
            return False
        state = self.sketch_editor.state(); code, electrical = self.sketch_editor.latex()
        identifier, block = make_block(state, code, self._sketch_id)
        cursor = self.editor.textCursor(); cursor.beginEditBlock()
        if self._sketch_id:
            found = next((item for item in find_blocks(source) if item[0] == self._sketch_id), None)
            if not found or not found[4]:
                cursor.endEditBlock(); QMessageBox.warning(self, 'Skizze geändert', 'Die vorhandene Skizze wurde im Quelltext verändert und wird nicht überschrieben.'); return False
            start = len(source[:found[1]].encode('utf-16-le')) // 2
            end = len(source[:found[2]].encode('utf-16-le')) // 2
            cursor.setPosition(start); cursor.setPosition(end, QTextCursor.KeepAnchor); cursor.insertText(block)
        else:
            cursor.setPosition(min(self._sketch_insert_position, len(source.encode('utf-16-le')) // 2)); cursor.insertText('\n' + block)
        if electrical and '% FORMELBLATT-PAKET: circuitikz' not in self.editor.toPlainText():
            cursor.movePosition(QTextCursor.End); cursor.insertText('\n% FORMELBLATT-PAKET: circuitikz\n')
        cursor.endEditBlock(); self.editor.setTextCursor(cursor)
        self._sketch_id = identifier; self._sketch_source_hash = source_digest(self.editor.toPlainText())
        self._sketch_initial_state = state
        self.statusBar().showMessage('Skizze übernommen und im Projekt erneut bearbeitbar. Bitte das Projekt speichern.', 8000)
        return True

    def frame_selection(self):
        if self.visual_editor is not None and self.visual_dock.isVisible() and self._active_dock is self.visual_dock:
            self.visual_editor.wrap_selection(r"\SheetBox{", "}")
            return
        cursor = self.editor.textCursor()
        if not cursor.hasSelection():
            self.statusBar().showMessage("Bitte zuerst den Text zum Einrahmen markieren.", 6000); return
        selected = cursor.selectedText().replace('\u2029', '\n')
        cursor.insertText(r"\SheetBox{" + selected + "}")

    def find_replace(self):
        dialog = QDialog(self); dialog.setWindowTitle("Suchen und Ersetzen")
        layout = QFormLayout(dialog)
        search = QLineEdit(); replacement = QLineEdit()
        layout.addRow("Suchen:", search); layout.addRow("Ersetzen durch:", replacement)
        status = QLabel(); layout.addRow(status)
        buttons = QWidget(); row = QHBoxLayout(buttons); row.setContentsMargins(0, 0, 0, 0)
        def find_next():
            if not search.text(): return False
            if not self.editor.find(search.text()):
                cursor = self.editor.textCursor(); cursor.movePosition(QTextCursor.Start); self.editor.setTextCursor(cursor)
                if not self.editor.find(search.text()): status.setText("Nicht gefunden"); return False
            status.setText("Treffer markiert"); return True
        def replace_one():
            cursor = self.editor.textCursor()
            if cursor.hasSelection() and cursor.selectedText().casefold() == search.text().casefold() and search.text():
                cursor.insertText(replacement.text())
            find_next()
        def replace_all():
            term = search.text()
            if not term: return
            document = self.editor.document(); edit_block = QTextCursor(document); edit_block.beginEditBlock(); cursor = QTextCursor(document); count = 0
            while True:
                cursor = document.find(term, cursor)
                if cursor.isNull(): break
                cursor.insertText(replacement.text()); count += 1
            edit_block.endEditBlock()
            status.setText(f"{count} Treffer ersetzt")
        for label, fn in (("Weitersuchen", find_next), ("Ersetzen", replace_one), ("Alle ersetzen", replace_all)):
            button = QPushButton(label); button.clicked.connect(fn); row.addWidget(button)
        layout.addRow(buttons); dialog.exec()

    def configure_page_layout(self):
        source = self.editor.toPlainText()
        if "FORMELBLATT_POSITIONIERTER_PDF_IMPORT_V1" in source:
            QMessageBox.information(self, "Seitenformat", "Bei positionsbasiert importierten PDF-Seiten bleibt das Format der Originalseite erhalten.")
            return
        if read_blocks(source):
            QMessageBox.information(self, "Seitenformat", "Bei Formelsammlungen mit SheetBlock gelten feste A4-Positionen. Seitenformat und Kopf-/Fußzeilen sind für diese Projekte noch nicht verfügbar.")
            return
        dialog = PageLayoutDialog(self, read_layout(source))
        if dialog.exec():
            new_source = write_layout(source, dialog.value())
            if new_source != source:
                cursor = self.editor.textCursor(); cursor.beginEditBlock(); cursor.select(QTextCursor.Document); cursor.insertText(new_source); cursor.endEditBlock()
                self.statusBar().showMessage("Seitenformat geändert. Vorschau aktualisieren und Projekt speichern.")

    def insert_image(self):
        if not self.project_file:
            QMessageBox.information(self, "Bild einfügen", "Bitte zuerst ein Projekt speichern, damit das Bild im Projektordner abgelegt werden kann.")
            return
        selected, _ = QFileDialog.getOpenFileName(self, "Bild auswählen", "", "Bilder und PDF (*.png *.jpg *.jpeg *.pdf)")
        if not selected: return
        try:
            image = Path(selected)
            data = image.read_bytes()
            digest = hashlib.sha256(data).hexdigest()[:16]
            assets = self.project_file.parent / "assets"; assets.mkdir(parents=True, exist_ok=True)
            target = assets / ("bild_" + digest + image.suffix.lower())
            if not target.exists(): target.write_bytes(data)
            path = "assets/" + target.name
            self.editor.insertPlainText("\\includegraphics[width=0.8\\linewidth]{\\detokenize{" + path + "}}")
            self.statusBar().showMessage("Bild im Projektordner gespeichert und eingefügt.")
        except (OSError, ValueError) as exc:
            self.show_error("Bild konnte nicht eingefügt werden", str(exc))

    def sync_previews(self, source):
        if self._syncing_scroll or not source.pdf_data: return
        self._navigation_view = source
        self.update_global_page(source, source.page_number.value(), source.page_count)
        anchor = source.visible_anchor()
        self._syncing_scroll = True
        try:
            for target in (self.clean_view, self.hand_view, self.original_view):
                if target is not source and target.pdf_data: target.apply_anchor(anchor)
            if self.visual_editor is not None: self.visual_editor.apply_scroll_anchor(anchor)
            self.sync_editor_to_page(anchor[0] if anchor else 0)
        finally:
            self._syncing_scroll = False

    def sync_from_visual(self, page, x, y):
        if self._syncing_scroll: return
        self._syncing_scroll = True
        try:
            anchor = (page, x, y)
            for target in (self.clean_view, self.hand_view, self.original_view):
                if target.pdf_data: target.apply_anchor(anchor)
            self.sync_editor_to_page(page)
        finally: self._syncing_scroll = False

    def sync_zoom(self, source, zoom, anchor):
        if self._syncing_scroll: return
        self._syncing_scroll = True
        try:
            self._navigation_view = source
            self.global_zoom_label.setText(f"{zoom * 100:.0f} %")
            for target in (self.clean_view, self.hand_view, self.original_view):
                if target is not source: target.set_zoom(zoom, anchor)
            font = self.editor.font(); font.setPointSizeF(self.editor_base_font_size * zoom); self.editor.setFont(font)
        finally:
            self._syncing_scroll = False

    def global_zoom(self, factor):
        self._navigation_view.change_zoom(factor)

    def go_to_global_page(self, number):
        if not self._syncing_scroll:
            self._navigation_view.go_to_page(number)

    def update_global_page(self, view, page, total):
        if self._syncing_scroll and view is not self._navigation_view: return
        if view is self._navigation_view and view.pdf_data is None:
            replacement = next((candidate for candidate in (self.clean_view, self.hand_view, self.original_view) if candidate.pdf_data is not None), None)
            if replacement:
                self._navigation_view = replacement
                view, page, total = replacement, replacement.page_number.value(), replacement.page_count
        if view.pdf_data is None and self._navigation_view is not view: return
        if self._navigation_view.pdf_data is None and view.pdf_data is not None: self._navigation_view = view
        if view is not self._navigation_view: return
        self.global_page.blockSignals(True); self.global_page.setMaximum(max(1, total)); self.global_page.setValue(page); self.global_page.blockSignals(False)
        self.global_total.setText(f"/ {total}")

    def sync_editor_to_page(self, index):
        source = self.editor.toPlainText()
        breaks = list(PAGE_BREAK_RE.finditer(source))
        if not breaks: return
        position = 0 if index == 0 else (breaks[index-1].end() if index <= len(breaks) else len(source))
        block = self.editor.document().findBlock(position)
        if block.isValid(): self.editor.verticalScrollBar().setValue(block.blockNumber())

    def sync_from_editor(self, _value):
        if self._syncing_scroll: return
        QTimer.singleShot(0, self._sync_from_editor_after_scroll)

    def _sync_from_editor_after_scroll(self):
        if self._syncing_scroll: return
        source = self.editor.toPlainText()
        if not PAGE_BREAK_RE.search(source): return
        position = self.editor.firstVisibleBlock().position()
        page = sum(1 for match in PAGE_BREAK_RE.finditer(source) if match.end() <= position)
        self._syncing_scroll = True
        try:
            for target in (self.clean_view, self.hand_view, self.original_view):
                if target.pdf_data: target.go_to_page(page + 1)
        finally:
            self._syncing_scroll = False

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Wheel and isinstance(watched, (QSpinBox, QDoubleSpinBox, QComboBox)) and not watched.hasFocus():
            event.ignore(); return True
        if getattr(self, "_drag_detached", None) is not None and event.type() == QEvent.MouseMove and not (event.buttons() & Qt.LeftButton):
            self._drag_detached = None
        if getattr(self, "_drag_detached", None) is not None and event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            dock = self._drag_detached; self._drag_detached = None
            position = event.globalPosition().toPoint()
            target = next((item for item in self.docks if item is not dock and item.isVisible() and not item.isFloating() and item.rect().contains(item.mapFromGlobal(position))), None)
            if target:
                dock.setFloating(False)
                self.workspace.tabifyDockWidget(target, dock)
                dock.show(); dock.raise_(); self.schedule_dock_title_update()
            return True
        if isinstance(watched, QTabBar) and watched.property("formelblatt_configured"):
            if event.type() == QEvent.Resize:
                self.position_tab_group_controls(watched)
            if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                dock = self.dock_for_tab(watched, watched.tabAt(event.position().toPoint()))
                if dock:
                    self._active_dock = dock
                    self._tab_drag = (watched, dock, event.globalPosition().toPoint())
            elif event.type() == QEvent.MouseMove and self._tab_drag and self._tab_drag[0] is watched:
                bar, dock, start = self._tab_drag
                pos = event.globalPosition().toPoint()
                local = bar.mapFromGlobal(pos)
                if not bar.rect().adjusted(-20, -20, 20, 20).contains(local) and (pos-start).manhattanLength() >= QApplication.startDragDistance():
                    self._tab_drag = None
                    self.detach_dock(dock, pos)
                    self._drag_detached = dock
                    return True
            elif event.type() == QEvent.MouseButtonRelease:
                self._tab_drag = None
        if hasattr(self, "editor") and watched is self.editor.viewport() and event.type() == QEvent.Wheel and event.modifiers() & Qt.ControlModifier:
            source = next((view for view in (self.clean_view, self.hand_view, self.original_view) if view.pdf_data), self.clean_view)
            source.change_zoom(1.25 if event.angleDelta().y() > 0 else .8)
            event.accept(); return True
        return super().eventFilter(watched, event)

    def toggle_panel(self, panel, button, left):
        visible = panel.isHidden(); panel.setVisible(visible)
        button.setText(("◀" if visible else "▶") if left else ("▶" if visible else "◀"))

    def update_profile_label(self):
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItem("Nicht ausgewählt", None)
        for path in sorted(self.profiles_root.iterdir(), key=lambda p: p.name.casefold()):
            if path.is_dir(): self.profile_combo.addItem(path.name, path.name)
        index = self.profile_combo.findData(self.active_profile)
        self.profile_combo.setCurrentIndex(max(0, index))
        self.profile_combo.blockSignals(False)

    def profile_changed(self, index):
        name = self.profile_combo.itemData(index)
        if name == self.active_profile: return
        self.active_profile = name
        self.glyph_dir = self.profiles_root / name if name else self.project_dir / "glyphs"
        self.editor.document().setModified(True)
        self.refresh_preview_titles()
        self.statusBar().showMessage("Schriftprofil geändert. Bitte Handschrift aktualisieren.")

    def handwriting_scale_changed(self, value):
        self.handwriting_scale = value / 100
        self.editor.document().setModified(True)
        self.refresh_preview_titles()

    def configure_spacing(self):
        dialog = QDialog(self); dialog.setWindowTitle("Abstände der Handschrift")
        layout = QFormLayout(dialog)
        letters = QDoubleSpinBox(); letters.setRange(-.05, .30); letters.setDecimals(2); letters.setSingleStep(.01); letters.setSuffix(" em"); letters.setValue(self.letter_spacing)
        words = QDoubleSpinBox(); words.setRange(-.10, .50); words.setDecimals(2); words.setSingleStep(.01); words.setSuffix(" em"); words.setValue(self.word_spacing)
        layout.addRow("Zusätzlicher Abstand zwischen Zeichen", letters)
        layout.addRow("Zusätzlicher Abstand zwischen Wörtern", words)
        layout.addRow(QLabel("0,05 em ist ein kleiner zusätzlicher Abstand.\nDie Einstellung gilt für dieses Projekt."))
        apply_button = QPushButton("Übernehmen"); apply_button.clicked.connect(dialog.accept); layout.addRow(apply_button)
        if dialog.exec():
            new_letter, new_word = letters.value(), words.value()
            if (new_letter, new_word) != (self.letter_spacing, self.word_spacing):
                self.letter_spacing, self.word_spacing = new_letter, new_word
                self.editor.document().setModified(True)
                self.refresh_preview_titles()
                self.statusBar().showMessage("Schriftabstände geändert. Bitte Handschrift aktualisieren und Projekt speichern.")

    def confirm_discard(self):
        discard_sketch = False
        if self._sketch_source_hash is not None and self._sketch_initial_state != self.sketch_editor.state():
            choice = QMessageBox.question(self, 'Nicht übernommene Skizze', 'Skizze vor dem Fortfahren ins Dokument übernehmen?', QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if choice == QMessageBox.Cancel: return False
            if choice == QMessageBox.Save and not self.apply_sketch(): return False
            discard_sketch = choice == QMessageBox.Discard
        if not self.editor.document().isModified() and self.ink.state() == self._saved_ink:
            if discard_sketch: self._sketch_source_hash = None
            return True
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Ungespeicherte Änderungen")
        dialog.setIcon(QMessageBox.Warning)
        dialog.setText("Möchtest du die Änderungen an diesem Projekt speichern?")
        dialog.setInformativeText("Ohne Speichern gehen die Änderungen seit dem letzten Speichern verloren.")
        dialog.setStandardButtons(QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        dialog.button(QMessageBox.Save).setText("Speichern")
        dialog.button(QMessageBox.Discard).setText("Nicht speichern")
        dialog.button(QMessageBox.Cancel).hide()
        dialog.setDefaultButton(QMessageBox.Save)
        dialog.setEscapeButton(dialog.button(QMessageBox.Cancel))
        choice = dialog.exec()
        accepted = bool(self.save_project()) if choice == QMessageBox.Save else choice == QMessageBox.Discard
        if accepted and discard_sketch: self._sketch_source_hash = None
        return accepted

    def remember_project(self):
        if self.project_file:
            try:
                STATE_FILE.write_text(json.dumps({"last_project": str(self.project_file.resolve())}, ensure_ascii=False, indent=2), encoding="utf-8")
            except OSError as exc:
                self.statusBar().showMessage(f"Zuletzt geöffnetes Projekt konnte nicht gemerkt werden: {exc}")

    def clear_preview(self):
        self._loading_ink = True
        try: self.ink.load(None)
        finally: self._loading_ink = False
        self._saved_ink = self.ink.state()
        self.preview_meta = None
        self.clean_meta = None
        self.clean_view.clear_document(); self.hand_view.clear_document()
        self.original_pdf = None
        self.original_view.clear_document(); self.original_dock.hide()
        self.block_list.clear(); self.listed_blocks = []
        self.refresh_preview_titles()

    def set_ink_mode(self, mode):
        if self.ink.mode in self._ink_widths: self._ink_widths[self.ink.mode] = self.ink_width.value()
        self.ink.mode = mode
        if mode in self._ink_widths:
            old = self.ink_width.blockSignals(True); self.ink_width.setValue(self._ink_widths[mode]); self.ink_width.blockSignals(old)
        self.configure_ink()
        self.ink.set_selection(set())
        if hasattr(self, 'sketch_editor'):
            self.sketch_editor.view.ink_selected = None; self.sketch_editor.view.ink_selection = set()
            self.sketch_editor.view.setCursor(Qt.OpenHandCursor if mode == 'view' else Qt.CrossCursor); self.sketch_editor.view.viewport().update()
        for view in (self.clean_view, self.hand_view):
            for page in view.pages: page.setCursor(Qt.OpenHandCursor if mode == 'view' else Qt.CrossCursor)
        self.statusBar().showMessage('Freihand auf PDF-Seiten und Skizzen; Seitennotizen bleiben an ihrer Position auf der Seite.' if mode != 'view' else 'Navigation aktiviert.', 7000)

    def configure_ink(self, change=None):
        self.ink.color = self.ink_color.currentData(); self.ink.width = self.ink_width.value()
        if hasattr(self, 'sketch_editor'):
            self.sketch_editor.ink_mode = self.ink.mode; self.sketch_editor.ink_color = self.ink.color; self.sketch_editor.ink_width = self.ink.width * 40 * 2.54 / 72
        if change and self.ink.mode == 'select':
            if hasattr(self, 'sketch_editor') and self._active_dock is self.sketch_dock:
                self.sketch_editor.view.style_selected_strokes(color=self.ink.color if change == 'color' else None, width=self.sketch_editor.ink_width if change == 'width' else None)
            else:
                self.ink.style_selection(color=self.ink.color if change == 'color' else None, width=self.ink.width if change == 'width' else None)

    def ink_changed(self):
        if not self._loading_ink and hasattr(self, 'editor'):
            self.editor.document().setModified(True)

    def preview_is_current(self):
        meta = self.preview_meta
        return bool(meta and self.hand_view.pdf_data and not meta.get("layout_invalid") and
                    meta.get("render_version") == RENDER_VERSION and
                    meta.get("source_hash") == source_digest(self.editor.toPlainText()) and
                    meta.get("profile") == self.active_profile and
                    meta.get("profile_hash") == profile_digest(self.glyph_dir) and
                    meta.get("compact") == self.compact_check.isChecked() and
                    meta.get("letter_spacing", 0.0) == self.letter_spacing and
                    meta.get("word_spacing", 0.0) == self.word_spacing and meta.get("handwriting_scale", 1.0) == self.handwriting_scale)

    def clean_is_current(self):
        meta = self.clean_meta
        if not (meta and self.clean_view.pdf_data and meta.get("render_version") == RENDER_VERSION and
                meta.get("source_hash") == source_digest(self.editor.toPlainText()) and
                meta.get("compact") == self.compact_check.isChecked()): return False
        if meta.get("paired"):
            return bool(meta.get("profile") == self.active_profile and meta.get("profile_hash") == profile_digest(self.glyph_dir) and
                        meta.get("letter_spacing", 0.0) == self.letter_spacing and meta.get("word_spacing", 0.0) == self.word_spacing and meta.get("handwriting_scale", 1.0) == self.handwriting_scale)
        return True

    def refresh_preview_titles(self):
        if not hasattr(self, "clean_dock"): return
        for dock, view, title, current in ((self.clean_dock, self.clean_view, "LaTeX sauber", self.clean_is_current), (self.hand_dock, self.hand_view, "Meine Handschrift", self.preview_is_current)):
            dock.setWindowTitle(title + (" (veraltet)" if view.pdf_data and not current() else ""))
        if not self.active_profile:
            status = "Handschrift: Profil auswählen"
        elif not self.hand_view.pdf_data:
            status = "Handschrift: noch nicht erstellt"
        elif self.preview_is_current():
            status = "Handschrift: aktuell"
        else:
            status = "Handschrift: Aktualisierung nötig"
        self.hand_status.setText(status)

    def load_project_file(self, path):
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        source = data["source"]
        if not isinstance(source, str): raise ValueError("Der Projekttext ist ungültig.")
        ink_data = {'version': 1, 'strokes': validate_ink(data.get('ink'))}
        self.clear_preview()
        self._loading_ink = True
        try: self.ink.load(ink_data)
        finally: self._loading_ink = False
        self._saved_ink = self.ink.state()
        upgraded_nodes = 0
        if data.get("original_pdf_hash"):
            try:
                original = (path.parent / "original.pdf").read_bytes()
                if hashlib.sha256(original).hexdigest() != data["original_pdf_hash"]:
                    raise ValueError("Die gespeicherte Original-PDF stimmt nicht mit dem Projekt überein.")
                with fitz.open(stream=original, filetype="pdf") as doc:
                    if doc.needs_pass or len(doc) < 1: raise ValueError("Die Original-PDF kann nicht angezeigt werden.")
                self.original_pdf = original
                self.original_view.set_image(original); self.original_dock.show()
            except (OSError, ValueError, RuntimeError) as exc:
                QMessageBox.warning(self, "Original-PDF nicht verfügbar", str(exc))
        if self.original_pdf and "FORMELBLATT_POSITIONIERTER_PDF_IMPORT_V1" in source:
            source, upgraded_nodes = upgrade_positioned_pdf_source(source, self.original_pdf)
        self.project_file = path
        self.editor.setPlainText(source)
        self.letter_spacing = float(data.get("letter_spacing", 0.0))
        self.word_spacing = float(data.get("word_spacing", 0.0))
        self.handwriting_scale = float(data.get("handwriting_scale", 1.0))
        self.hand_scale.blockSignals(True); self.hand_scale.setValue(round(self.handwriting_scale * 100)); self.hand_scale.blockSignals(False)
        self.compact_check.blockSignals(True); self.compact_check.setChecked(data.get("compact", True)); self.compact_check.blockSignals(False)
        profile = data.get("profile")
        if profile and (self.profiles_root / profile).is_dir():
            self.active_profile = profile; self.glyph_dir = self.profiles_root / profile
        else:
            self.active_profile = None; self.glyph_dir = self.project_dir / "glyphs"
        self.update_profile_label()
        self.editor.document().setModified(False)
        self.setWindowTitle(f"Formelblatt — {path.parent.name}")
        self.remember_project()
        legacy = data.get("preview") if isinstance(data.get("preview"), dict) else {}
        clean_meta = data.get("clean_preview") or legacy
        hand_meta = data.get("hand_preview") or legacy
        loaded = False
        for mode, meta, filename, hash_key, view in (("clean", clean_meta, "vorschau_sauber.pdf", "clean_hash", self.clean_view), ("hand", hand_meta, "vorschau_handschrift.pdf", "hand_hash", self.hand_view)):
            if not isinstance(meta, dict) or not meta: continue
            try:
                blob = (path.parent / filename).read_bytes()
                if meta.get(hash_key) != hashlib.sha256(blob).hexdigest(): raise ValueError("Vorschaudatei passt nicht zum gespeicherten Stand.")
                with fitz.open(stream=blob, filetype="pdf") as doc:
                    if len(doc) < 1: raise ValueError("Vorschaudatei ist leer.")
                view.set_image(blob); loaded = True
                if mode == "clean":
                    self.clean_meta = dict(meta)
                    if meta is legacy: self.clean_meta["paired"] = True
                else: self.preview_meta = dict(meta)
            except (OSError, ValueError, RuntimeError): pass
        if loaded:
            self.refresh_block_list(); self.refresh_preview_titles()
            if (self.clean_view.pdf_data and not self.clean_is_current()) or (self.hand_view.pdf_data and not self.preview_is_current()):
                self.statusBar().showMessage("Gespeicherte Vorschau geladen; veraltete Ansichten bitte einzeln aktualisieren.")
            else: self.statusBar().showMessage("Gespeicherte Vorschau geladen.")
        else: self.statusBar().showMessage("Projekt geladen. Bitte LaTeX aktualisieren, um die Vorschau zu erzeugen.")
        if upgraded_nodes:
            self.editor.document().setModified(True)
            self.statusBar().showMessage(f"Abstände für {upgraded_nodes} unveränderte PDF-Textstellen verbessert. Bitte Vorschauen aktualisieren und Projekt speichern.")
        self.refresh_preview_titles()
        return loaded

    def new_project(self):
        if not self.confirm_discard(): return
        templates = {
            "Formelsammlung": self._starter(),
            "Wissenschaftliche Arbeit": "\\section{Einleitung}\nHier beginnt deine Arbeit.\n\n\\section{Grundlagen}\n\n\\section{Ergebnisse}\n\n\\section{Fazit}\n",
            "Skript und Lernnotizen": "\\section{Thema}\n\\subsection{Grundlagen}\nHier stehen deine Notizen.\n",
            "Übungsblatt": "\\section{Übungsblatt}\n\\subsection{Aufgabe 1}\nAufgabenstellung und Lösung.\n",
            "Präsentation (PDF-Folien 16:9)": "\\documentclass{article}\n\\usepackage[paperwidth=160mm,paperheight=90mm,margin=8mm]{geometry}\n\\pagestyle{empty}\n\\begin{document}\n\\section*{Titel}\nUntertitel\n\\newpage\n\\section*{Thema}\nErster Inhalt.\n\\end{document}\n",
            "Leeres Dokument": "",
        }
        template, accepted = QInputDialog.getItem(self, "Vorlage auswählen", "Vorlage für das neue Projekt:", list(templates), 0, False)
        if not accepted: return
        name, ok = QInputDialog.getText(self, "Neues Projekt speichern", "Projektname:")
        if not ok: return
        name = name.strip()
        if (not name or name in (".", "..") or name.endswith(".") or
                re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or
                re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", name, re.IGNORECASE)):
            self.show_error("Ungültiger Name", "Bitte einen gültigen Windows-Dateinamen eingeben."); return
        folder = self.project_browser.selected_directory() / name
        target = folder / "projekt.json"
        try:
            folder.mkdir(exist_ok=False)
            initial_source = templates[template]
            saved_defaults = QSettings('Formelblatt', 'Formelblatt').value('seitenformat/standard', '')
            if saved_defaults and not read_blocks(initial_source) and r'\documentclass' not in initial_source:
                try:
                    defaults = json.loads(str(saved_defaults))
                    if isinstance(defaults, dict): initial_source = write_layout(initial_source, defaults)
                except (TypeError, ValueError): pass
            data = {"version": 1, "source": initial_source, "profile": self.active_profile,
                    "compact": self.compact_check.isChecked(), "letter_spacing": self.letter_spacing,
                    "word_spacing": self.word_spacing, "handwriting_scale": self.handwriting_scale}
            with target.open("x", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=2)
            self.load_project_file(target)
            self.statusBar().showMessage(f"Neues Projekt gespeichert: {target}")
        except FileExistsError:
            self.show_error("Projekt vorhanden", "Ein Ordner mit diesem Namen existiert bereits. Bitte einen anderen Namen wählen.")
        except OSError as exc:
            self.show_error("Speichern fehlgeschlagen", str(exc))

    def open_latex(self, path=None):
        if not self.confirm_discard(): return
        if not isinstance(path, str) or not path:
            path, _ = QFileDialog.getOpenFileName(self, "LaTeX-Textdatei öffnen", str(ROOT / "data"), "LaTeX und Text (*.tex *.txt);;Alle Dateien (*)")
        if not path: return
        try:
            self.clear_preview(); self.editor.setPlainText(Path(path).read_text(encoding="utf-8-sig"))
            self.project_file = None; self.editor.document().setModified(True)
            self.statusBar().showMessage(f"LaTeX-Datei geöffnet: {path}. Als Projekt speichern, um sie später zu bearbeiten.")
        except (OSError, UnicodeError) as e: self.show_error("Datei konnte nicht geöffnet werden", str(e))

    def open_document(self, path=None):
        if not self.confirm_discard(): return
        if not isinstance(path, str) or not path:
            path, _ = QFileDialog.getOpenFileName(self, "Word oder PDF importieren", str(ROOT / "data"), "Word und PDF (*.docx *.pdf);;Word (*.docx);;PDF (*.pdf)")
        if not path: return
        try:
            source, warnings = import_document(path)
            original = Path(path).read_bytes() if Path(path).suffix.lower() == ".pdf" else None
        except Exception as exc:
            self.show_error("Import fehlgeschlagen", str(exc)); return
        self.clear_preview()
        if original is not None:
            self.original_pdf = original
            self.original_view.set_image(original); self.original_dock.show(); self.original_dock.raise_()
        self.editor.setPlainText(source)
        self.project_file = None
        self.editor.document().setModified(True)
        self.setWindowTitle("Formelblatt — Importiertes Dokument")
        self.statusBar().showMessage("Dokument importiert. Text prüfen, LaTeX aktualisieren und als Projekt speichern.")
        QMessageBox.information(self, "Dokument importiert", "Der Text wurde in den Editor übernommen." + (" Die unveränderte PDF ist im Bereich Original-PDF sichtbar und wird beim Speichern mit dem Projekt gesichert." if original else "") + "\n\n" + "\n\n".join(warnings) + "\n\nBitte prüfen und als Projekt speichern.")

    def open_workspace_path(self, path):
        from workspace_browser import CsvTable, open_external
        file = Path(path); suffix = file.suffix.lower()
        try:
            if file.name.lower() == 'projekt.json':
                if self.confirm_discard(): self.load_project_file(file)
            elif suffix in ('.tex', '.txt'): self.open_latex(str(file))
            elif suffix in ('.pdf', '.docx'): self.open_document(str(file))
            elif suffix == '.csv': CsvTable(file, self).exec()
            elif suffix in ('.xlsx', '.pptx') and not open_external(file):
                self.show_error('Öffnen fehlgeschlagen', 'Für diesen Dateityp ist kein Programm zum Öffnen verfügbar.')
        except (OSError, ValueError, UnicodeError, KeyError) as exc:
            self.show_error('Datei konnte nicht geöffnet werden', str(exc))

    def export_original_pdf(self):
        if self.original_pdf is None:
            QMessageBox.information(self, "Keine Original-PDF", "Dieses Projekt enthält keine importierte Original-PDF."); return
        path, _ = QFileDialog.getSaveFileName(self, "Original-PDF speichern", "original.pdf", "PDF (*.pdf)")
        if not path: return
        try:
            Path(path).write_bytes(self.original_pdf)
        except OSError as exc:
            self.show_error("Speichern fehlgeschlagen", str(exc))

    def open_project(self):
        if not self.confirm_discard(): return
        path, _ = QFileDialog.getOpenFileName(self, "Projekt öffnen", str(self.projects_root), "Formelblatt (*.json)")
        if not path: return
        try:
            self.load_project_file(path)
        except (OSError, ValueError, KeyError) as e: self.show_error("Projekt konnte nicht geöffnet werden", str(e))

    def save_project(self):
        if self.project_file is None: return self.save_project_as()
        try:
            data = {"version": 1, "source": self.editor.toPlainText(), "profile": self.active_profile, "compact": self.compact_check.isChecked(), "letter_spacing": self.letter_spacing, "word_spacing": self.word_spacing, "handwriting_scale": self.handwriting_scale, "ink": self.ink.state()}
            if self.original_pdf is not None:
                target = self.project_file.parent / "original.pdf"
                temporary = target.with_suffix(".pdf.tmp"); temporary.write_bytes(self.original_pdf); temporary.replace(target)
                data["original_pdf_hash"] = hashlib.sha256(self.original_pdf).hexdigest()
            for name, meta, content, filename, hash_key in (("clean_preview", self.clean_meta, self.clean_view.pdf_data, "vorschau_sauber.pdf", "clean_hash"), ("hand_preview", self.preview_meta, self.hand_view.pdf_data, "vorschau_handschrift.pdf", "hand_hash")):
                if meta and content:
                    saved_meta = dict(meta); saved_meta[hash_key] = hashlib.sha256(content).hexdigest()
                    target = self.project_file.parent / filename
                    temporary = target.with_suffix(".pdf.tmp"); temporary.write_bytes(content); temporary.replace(target)
                    data[name] = saved_meta
            temporary = self.project_file.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"); temporary.replace(self.project_file)
            self.remember_project()
            self._saved_ink = self.ink.state()
            self.editor.document().setModified(False)
            suffix = " mit aktuellen Vorschauen" if self.clean_is_current() and self.preview_is_current() else "; veraltete Ansichten bei Bedarf aktualisieren"
            self.statusBar().showMessage(f"Projekt gespeichert{suffix}: {self.project_file}")
            return True
        except OSError as e:
            self.show_error("Speichern fehlgeschlagen", str(e)); return False

    def save_project_as(self):
        name, ok = QInputDialog.getText(self, "Projekt speichern", "Projektname:")
        if not ok: return False
        name = name.strip()
        if not name or name in (".", "..") or re.search(r'[<>:"/\\|?*]', name):
            self.show_error("Ungültiger Name", "Bitte einen gültigen Windows-Dateinamen eingeben."); return False
        folder = self.projects_root / name
        target = folder / "projekt.json"
        if target.exists() and QMessageBox.question(self, "Projekt vorhanden", "Das Projekt überschreiben?") != QMessageBox.Yes: return False
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.show_error("Speichern fehlgeschlagen", str(exc)); return False
        previous = self.project_file
        if previous and previous.parent.resolve() != folder.resolve():
            try:
                names = set(re.findall(r'assets/(bild_[0-9a-f]{16}\.(?:png|jpg|jpeg|pdf))', self.editor.toPlainText(), re.IGNORECASE))
                if names:
                    destination = folder / 'assets'; destination.mkdir(exist_ok=True)
                    for asset_name in names:
                        source_asset = previous.parent / 'assets' / asset_name
                        target_asset = destination / asset_name
                        if target_asset.exists() and target_asset.read_bytes() != source_asset.read_bytes():
                            raise ValueError(f'Bilddatei {asset_name} ist am Ziel bereits mit anderem Inhalt vorhanden.')
                        if not target_asset.exists(): shutil.copy2(source_asset, target_asset)
            except (OSError, ValueError) as exc:
                self.show_error("Bilder konnten nicht kopiert werden", str(exc)); return False
        self.project_file = target
        if self.save_project(): return True
        self.project_file = previous
        return False

    def save_profile(self):
        name, ok = QInputDialog.getText(self, "Schriftprofil speichern", "Name des Schriftprofils:")
        if not ok: return
        name = name.strip()
        if not name or name in (".", "..") or re.search(r'[<>:"/\\|?*]', name):
            self.show_error("Ungültiger Name", "Bitte einen gültigen Windows-Dateinamen eingeben."); return
        target = self.profiles_root / name
        if target.exists() and target != self.glyph_dir and QMessageBox.question(self, "Profil vorhanden", "Vorhandene Dateien im Profil überschreiben?") != QMessageBox.Yes: return
        target.mkdir(parents=True, exist_ok=True)
        if target.resolve() != self.glyph_dir.resolve():
            for p in self.glyph_dir.iterdir():
                if p.is_file() and (p.name == "metrics.json" or re.fullmatch(r"char_\d+_v[123]\.(?:png|pdf)", p.name)): shutil.copy2(p, target / p.name)
        self.glyph_dir = target; self.active_profile = name
        self.update_profile_label()
        self.editor.document().setModified(True)
        self.refresh_preview_titles()
        self.statusBar().showMessage(f"Schriftprofil gespeichert: {name}")

    def select_profile(self):
        profiles = sorted(p.name for p in self.profiles_root.iterdir() if p.is_dir())
        if not profiles: QMessageBox.information(self, "Schriftprofile", "Noch kein Schriftprofil vorhanden. Importiere eine Schrift und speichere sie als Profil."); return
        name, ok = QInputDialog.getItem(self, "Schriftprofil auswählen", "Profil:", profiles, 0, False)
        if ok:
            self.active_profile = name; self.glyph_dir = self.profiles_root / name; self.editor.document().setModified(True)
            self.update_profile_label()
            self.refresh_preview_titles()
            self.statusBar().showMessage(f"Schriftprofil ausgewählt: {name}. Bitte Handschrift aktualisieren.")

    def closeEvent(self, event):
        if self.last_worker and self.last_worker.isRunning():
            self.statusBar().showMessage("Bitte warten, bis der laufende Satzvorgang beendet ist, und dann schließen.")
            event.ignore(); return
        if self.confirm_discard():
            try:
                state = bytes(self.workspace.saveState().toBase64()).decode("ascii")
                WORKSPACE_FILE.write_text(json.dumps({"state": state}), encoding="utf-8")
            except OSError:
                pass
            self.live_preview_timer.stop(); self.outline_timer.stop()
            if self.visual_editor is not None: self.visual_editor.timer.stop()
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
                try: app.focusChanged.disconnect(self.remember_focused_dock)
                except (RuntimeError, TypeError): pass
            event.accept()
        else: event.ignore()

    def show_error(self, title, message): QMessageBox.critical(self, title, message)

    def refresh_block_list(self):
        self.block_list.clear()
        self.listed_blocks = []
        for page_number, blocks in enumerate(read_pages(self.editor.toPlainText()), 1):
          for i, b in enumerate(blocks):
            problems = []
            max_w, max_h = 196, 283
            if b.x < 0 or b.y < 0 or b.x+b.w > max_w or b.y+b.h > max_h: problems.append("Überlauf")
            for other in blocks[:i]:
                if b.x < other.x+other.w and b.x+b.w > other.x and b.y < other.y+other.h and b.y+b.h > other.y:
                    problems.append("Überschneidung"); break
            suffix = ("  ⚠ " + ", ".join(problems)) if problems else ""
            self.listed_blocks.append((page_number, b))
            self.block_list.addItem(f"Seite {page_number}  ·  {b.name}  ·  {b.kind}  ·  x={b.x:g}, y={b.y:g}{suffix}")

    def schedule_live_preview(self):
        if self.live_preview_check.isChecked() and self.isVisible(): self.live_preview_timer.start()

    def update_live_preview(self):
        if not self.live_preview_check.isChecked(): return
        if self.last_worker and self.last_worker.isRunning():
            self.live_preview_timer.start(); return
        if not self.clean_is_current(): self.render_clean(automatic=True)

    def render_clean(self, automatic=False):
        if self.last_worker and self.last_worker.isRunning():
            self.statusBar().showMessage("Die Vorschau wird bereits aktualisiert."); return
        self.refresh_block_list()
        cache_dir = (self.project_file.parent if self.project_file else ROOT) / ".seiten_cache"
        self.last_worker = CleanRenderWorker(self.editor.toPlainText(), self.glyph_dir, self.compact_check.isChecked(), self.letter_spacing, self.word_spacing, cache_dir, self.handwriting_scale)
        self.last_worker.automatic = automatic
        self.last_worker.expected_pages = self.clean_view.page_count or self.hand_view.page_count
        self.last_worker.preview_meta = {"render_version": RENDER_VERSION, "source_hash": source_digest(self.editor.toPlainText()), "profile": self.active_profile, "profile_hash": profile_digest(self.glyph_dir), "compact": self.compact_check.isChecked(), "letter_spacing": self.letter_spacing, "word_spacing": self.word_spacing, "handwriting_scale": self.handwriting_scale}
        self.last_worker.project_file = self.project_file
        self.last_worker.started_at = time.monotonic()
        self.last_worker.progress.connect(self.render_progress_message)
        self.last_worker.progress_units.connect(self.render_progress_update)
        self.render_progress.setRange(0, 1); self.render_progress.setValue(0); self.render_progress.setFormat("Vorbereitung"); self.render_progress.show()
        self.last_worker.finished.connect(self.render_progress_finished)
        self.last_worker.done.connect(self.render_clean_done); self.last_worker.start()
        self.statusBar().showMessage("LuaLaTeX rendert die saubere Ansicht…")

    def render_handwriting(self):
        if self.last_worker and self.last_worker.isRunning():
            self.statusBar().showMessage("Die Vorschau wird bereits aktualisiert."); return
        self.refresh_block_list()
        cache_dir = (self.project_file.parent if self.project_file else ROOT) / ".seiten_cache"
        self.last_worker = RenderWorker(self.editor.toPlainText(), self.glyph_dir, self.compact_check.isChecked(), self.letter_spacing, self.word_spacing, cache_dir, self.handwriting_scale)
        self.last_worker.expected_pages = self.hand_view.page_count or self.clean_view.page_count
        self.last_worker.preview_meta = {"render_version": RENDER_VERSION, "source_hash": source_digest(self.editor.toPlainText()), "profile": self.active_profile, "profile_hash": profile_digest(self.glyph_dir), "compact": self.compact_check.isChecked(), "letter_spacing": self.letter_spacing, "word_spacing": self.word_spacing, "handwriting_scale": self.handwriting_scale}
        self.last_worker.project_file = self.project_file
        self.last_worker.started_at = time.monotonic()
        self.last_worker.progress.connect(self.render_progress_message)
        self.last_worker.progress_units.connect(self.render_progress_update)
        self.render_progress.setRange(0, 1); self.render_progress.setValue(0); self.render_progress.setFormat("Vorbereitung"); self.render_progress.show()
        self.last_worker.finished.connect(self.render_progress_finished)
        self.last_worker.done.connect(self.render_done); self.last_worker.start()
        self.statusBar().showMessage("Handschrift wird gesetzt; das gemeinsame Layout wird geprüft…")

    def render_progress_message(self, message):
        self.statusBar().showMessage(message)

    def render_progress_update(self, completed, total, unit):
        if total == 0:
            self.render_progress.setRange(0, 1); self.render_progress.setValue(0)
            self.render_progress.setFormat(f"{completed} Seiten · Gesamtzahl unbekannt")
            return
        self.render_progress.setRange(0, total)
        self.render_progress.setValue(completed)
        self.render_progress.setFormat("Fertig" if unit == "Fertig" else f"{completed}/{max(0, total-1)} {unit}")

    def render_progress_finished(self):
        worker = self.sender()
        def hide_if_same():
            if self.last_worker is worker and not worker.isRunning(): self.render_progress.hide()
        QTimer.singleShot(2000, hide_if_same)

    def render_clean_done(self, clean, _hand, error):
        worker = self.sender()
        automatic = getattr(worker, "automatic", False)
        if worker.project_file != self.project_file or (automatic and worker.preview_meta["source_hash"] != source_digest(self.editor.toPlainText())):
            if automatic: self.schedule_live_preview()
            return
        if error:
            if not automatic: self.show_error("LaTeX-Rendering fehlgeschlagen", error)
            self.statusBar().showMessage("Live-Vorschau: LaTeX-Fehler; letzte gültige Ansicht bleibt erhalten." if automatic else "LaTeX-Rendering fehlgeschlagen")
            return
        if worker.project_file != self.project_file:
            self.statusBar().showMessage("Das Projekt wurde während des Renderns gewechselt; die alte Vorschau wurde verworfen."); return
        notes_may_shift = bool(self.ink.strokes and self.clean_meta and self.clean_meta.get('source_hash') != worker.preview_meta.get('source_hash'))
        self.clean_meta = dict(worker.preview_meta, paired=worker.used_pair,
                               overflow_pages=worker.layout_warnings, overlap_pages=worker.overlap_warnings)
        if worker.used_clean_only and self.preview_meta:
            self.preview_meta = dict(self.preview_meta, layout_invalid=True)
        anchor = self.clean_view.visible_anchor() if automatic else None
        self.clean_view.set_image(clean)
        if anchor is not None: self.clean_view.apply_anchor(anchor)
        self.refresh_preview_titles()
        if not automatic: self.clean_dock.show(); self.clean_dock.raise_()
        if worker.layout_warnings or worker.overlap_warnings:
            self.statusBar().showMessage("LaTeX aktualisiert; Seitenrand oder Überschneidungen bitte in der Vorschau prüfen.")
        elif not self.clean_is_current():
            self.statusBar().showMessage("LaTeX gesetzt; der Quelltext wurde inzwischen geändert.")
        elif worker.cache_fallback:
            self.statusBar().showMessage(f"LaTeX vollständig aktualisiert in {time.monotonic()-worker.started_at:.1f} s; Handschrift bleibt unverändert.")
        else:
            self.statusBar().showMessage(f"LaTeX in {time.monotonic()-worker.started_at:.1f} s: {worker.cache_rendered} Seiten neu, {worker.cache_reused} wiederverwendet. Handschrift bleibt unverändert.")
        if notes_may_shift: self.statusBar().showMessage(self.statusBar().currentMessage() + ' Freihandnotizen sind seitenfest; Positionen prüfen.', 12000)

    def render_done(self, clean, hand, error):
        if error: self.show_error("Rendering fehlgeschlagen", error); self.statusBar().showMessage("Rendering fehlgeschlagen"); return
        worker = self.sender()
        if worker.project_file != self.project_file:
            self.statusBar().showMessage("Das Projekt wurde während des Renderns gewechselt; die alte Vorschau wurde verworfen."); return
        notes_may_shift = bool(self.ink.strokes and self.clean_meta and self.clean_meta.get('source_hash') != worker.preview_meta.get('source_hash'))
        self.preview_meta = worker.preview_meta
        self.preview_meta["overflow_pages"] = getattr(worker, "layout_warnings", [])
        self.preview_meta["overlap_pages"] = getattr(worker, "overlap_warnings", [])
        self.clean_meta = dict(self.preview_meta, paired=True)
        self.clean_view.set_image(clean)
        self.hand_view.set_image(hand)
        self.refresh_preview_titles()
        self.hand_dock.show(); self.hand_dock.raise_()
        if self.preview_meta["overflow_pages"] or self.preview_meta["overlap_pages"]:
            warnings = []
            if self.preview_meta["overflow_pages"]: warnings.append("Seitenrand: " + ", ".join(map(str, self.preview_meta["overflow_pages"])))
            if self.preview_meta["overlap_pages"]: warnings.append("Überschneidungen: " + ", ".join(map(str, self.preview_meta["overlap_pages"])))
            self.statusBar().showMessage("Warnung – " + "; ".join(warnings) + ". Vorschau prüfen.")
        else:
            if not self.preview_is_current():
                message = "Vorschau erzeugt; Text oder Schriftprofil wurden inzwischen geändert."
            elif worker.cache_fallback:
                message = "Dokument vollständig gesetzt (seitenübergreifende Befehle). Projekt speichern."
            else:
                message = f"Vorschauen aktualisiert: {worker.cache_rendered} Seiten neu, {worker.cache_reused} wiederverwendet. Projekt speichern."
            self.statusBar().showMessage(f"{message} Dauer: {time.monotonic()-worker.started_at:.1f} s.")
        if notes_may_shift: self.statusBar().showMessage(self.statusBar().currentMessage() + ' Freihandnotizen sind seitenfest; Positionen prüfen.', 12000)

    def select_block(self, row):
        blocks = getattr(self, "listed_blocks", [])
        if 0 <= row < len(blocks):
            page_number, b = blocks[row]
            self.clean_view.page_number.setValue(page_number)
            self.hand_view.page_number.setValue(page_number)
            for s, val in zip(self.spins, (b.x, b.y, b.w, b.h)): s.setValue(val)

    def apply_block_values(self):
        row = self.block_list.currentRow(); blocks = read_blocks(self.editor.toPlainText())
        if not 0 <= row < len(blocks): return
        block = blocks[row]
        src = set_block_values(self.editor.toPlainText(), block, *(s.value() for s in self.spins), index=row)
        self.editor.setPlainText(src); self.render_clean()

    def export_pdf(self):
        if not self.hand_view.pdf_data:
            QMessageBox.information(self, "Noch kein PDF", "Bitte zuerst die Handschrift aktualisieren."); return
        if not self.preview_is_current():
            QMessageBox.information(self, "Vorschau veraltet", "Bitte zuerst die Handschrift aktualisieren, damit die aktuellen Änderungen exportiert werden."); return
        path, _ = QFileDialog.getSaveFileName(self, "Handschrift-PDF speichern", "Formelsammlung.pdf", "PDF (*.pdf)")
        if path:
            try: Path(path).write_bytes(overlay_pdf(self.hand_view.pdf_data, self.ink.strokes))
            except (OSError, ValueError, RuntimeError) as exc: self.show_error('PDF-Export fehlgeschlagen', str(exc))

    def export_clean_pdf(self):
        if not self.clean_is_current():
            QMessageBox.information(self, "LaTeX-Ansicht nicht aktuell", "Bitte zuerst LaTeX aktualisieren."); return
        path, _ = QFileDialog.getSaveFileName(self, "LaTeX-PDF speichern", "Formelsammlung_LaTeX.pdf", "PDF (*.pdf)")
        if path:
            try: Path(path).write_bytes(overlay_pdf(self.clean_view.pdf_data, self.ink.strokes))
            except (OSError, ValueError, RuntimeError) as exc: self.show_error('PDF-Export fehlgeschlagen', str(exc))

    def export_source(self):
        path, _ = QFileDialog.getSaveFileName(self, "LaTeX-Quelltext speichern", "Formelsammlung.tex", "LaTeX (*.tex)")
        if path: Path(path).write_text(self.editor.toPlainText(), encoding="utf-8")

    def create_template(self):
        path, _ = QFileDialog.getSaveFileName(self, "Schriftvorlage speichern", "Schriftvorlage.pdf", "PDF (*.pdf)")
        if not path: return
        font_path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "seguisym.ttf"
        if not font_path.exists():
            self.show_error("Schrift fehlt", "Die Windows-Schrift Segoe UI Symbol wird für die Symbolvorlage benötigt.")
            return
        pdfmetrics.registerFont(TTFont("TemplateSymbols", str(font_path)))
        c = canvas.Canvas(path, pagesize=A4); W, H = A4
        cols, rows, per_page = 6, 10, 60
        for start in range(0, len(TEMPLATE_CHARS) * 3, per_page):
            c.setFont("Helvetica-Bold", 13); c.drawString(30, H-30, "Formelblatt — Handschriftproben")
            c.setFont("Helvetica", 7); c.drawString(30, H-43, "Pro Feld genau ein Zeichen mit Stift schreiben. Drei Varianten je Zeichen.")
            for ix in range(start, min(start+per_page, len(TEMPLATE_CHARS)*3)):
                char_ix, variant = divmod(ix, 3); col = (ix-start) % cols; row = (ix-start) // cols
                x = 25 + col*91; y = H-67-row*72
                key = TEMPLATE_CHARS[char_ix]
                c.setFont("TemplateSymbols", 12); c.drawString(x, y, SYMBOL_LABELS.get(key, key))
                c.setFont("Helvetica", 8); c.drawString(x+29, y, f"·  {variant+1}")
                c.setStrokeColorRGB(0,0,0); c.setLineWidth(.45); c.rect(x, y-46, 78, 36)
            c.showPage()
        c.save(); self.statusBar().showMessage(f"Vorlage gespeichert: {path}")

    def import_template(self):
        path, _ = QFileDialog.getOpenFileName(self, "Ausgefüllte Vorlage importieren", "", "PDF oder Bild (*.pdf *.png *.jpg *.jpeg)")
        if not path: return
        try:
            doc = fitz.open(path)
            if doc.is_pdf:
                if doc.needs_pass:
                    doc.close(); raise ValueError("Die Schriftvorlage ist passwortgeschützt.")
                first_page_text = doc[0].get_text().strip() if len(doc) else ""
                if first_page_text and "Handschriftproben" not in first_page_text:
                    doc.close()
                    raise ValueError("Diese PDF ist keine erkannte Formelblatt-Schriftvorlage. Zum Einlesen normaler Dokumente bitte Datei → Word- oder PDF-Datei importieren verwenden. Das Schriftprofil wurde nicht verändert.")
                if not first_page_text:
                    answer = QMessageBox.question(self, "Schriftvorlage prüfen", "Der Vorlagentitel konnte nicht erkannt werden. Ist dies wirklich die ausgefüllte Formelblatt-Schriftvorlage? Das ausgewählte Schriftprofil wird beim Import verändert.")
                    if answer != QMessageBox.Yes:
                        doc.close(); return
            self.glyph_dir.mkdir(parents=True, exist_ok=True)
            # The template grid geometry is intentionally fixed so samples are mapped by their printed labels.
            cols, per_page = 6, 60
            count = len(TEMPLATE_CHARS)*3
            vector_pages = [page.get_drawings() for page in doc] if doc.is_pdf else []
            metrics_path = self.glyph_dir / "metrics.json"
            metrics = json.loads(metrics_path.read_text(encoding="utf-8")) if metrics_path.exists() else {}
            imported, empty = 0, 0
            for idx in range(count):
                page_no = idx // per_page
                if page_no >= len(doc): break
                ix = idx % per_page; col, row = ix % cols, ix // cols
                # ReportLab coordinates from top-left: x=25+91c, y=page-height+?; crop the labeled writing box.
                page = doc[page_no]
                sx, sy = page.rect.width/595.2756, page.rect.height/841.8898
                rect = fitz.Rect((25+91*col)*sx, (67+72*row+10)*sy, (25+91*col+78)*sx, (67+72*row+46)*sy)
                pix = doc[page_no].get_pixmap(matrix=fitz.Matrix(3,3), clip=rect, alpha=False)
                image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
                result = crop_ink(image, with_bounds=True)
                if result is None:
                    empty += 1
                    continue
                cropped, bounds = result
                cropped.save(self.glyph_dir / f"char_{idx//3:03d}_v{idx%3+1}.png")
                # Keep the actual pen paths from vector PDFs; the PNG remains as a preview and scan fallback.
                vector_file = self.glyph_dir / f"char_{idx//3:03d}_v{idx%3+1}.pdf"
                if doc.is_pdf and vector_pages[page_no]:
                    px0, py0, px1, py1 = bounds
                    clip = fitz.Rect(rect.x0 + px0/3, rect.y0 + py0/3, rect.x0 + px1/3, rect.y0 + py1/3)
                    clip = (clip + (-1, -1, 1, 1)) & rect
                    glyph_pdf = fitz.open()
                    glyph_page = glyph_pdf.new_page(width=clip.width, height=clip.height)
                    selected = [d for d in vector_pages[page_no] if clip.contains(d["rect"]) and d["rect"].width < rect.width*.9 and d["rect"].height < rect.height*.9]
                    for drawing in selected:
                        shape = glyph_page.new_shape()
                        def point(p): return fitz.Point(p.x-clip.x0, p.y-clip.y0)
                        for item in drawing["items"]:
                            if item[0] == "l": shape.draw_line(point(item[1]), point(item[2]))
                            elif item[0] == "c": shape.draw_bezier(*(point(p) for p in item[1:]))
                            elif item[0] == "re":
                                rr = item[1]; shape.draw_rect(fitz.Rect(rr.x0-clip.x0, rr.y0-clip.y0, rr.x1-clip.x0, rr.y1-clip.y0))
                        # A stroke's final width should depend on its rendered em size,
                        # not on the physical size of the sample in the template.
                        glyph_height = automatic_metrics(TEMPLATE_CHARS[idx//3])["height"]
                        normalized_width = max(.15, clip.height * .045 / glyph_height)
                        shape.finish(color=(0,0,0) if drawing["color"] is not None else None,
                                     fill=(0,0,0) if drawing["fill"] is not None else None,
                                     width=normalized_width if drawing["fill"] is None else (drawing["width"] or .5), closePath=drawing.get("closePath", False),
                                     lineCap=1, lineJoin=1)
                        shape.commit()
                    if selected:
                        glyph_pdf.save(str(vector_file))
                    elif vector_file.exists():
                        vector_file.unlink()
                    glyph_pdf.close()
                elif vector_file.exists():
                    vector_file.unlink()
                metrics[str(idx//3)] = automatic_metrics(TEMPLATE_CHARS[idx//3])
                imported += 1
            metrics_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
            self.statusBar().showMessage(f"{imported} Felder importiert, {empty} leere Felder übersprungen. Bitte Zeichen prüfen.")
            self.review_glyphs()
        except Exception as e: self.show_error("Import fehlgeschlagen", str(e))

    def review_glyphs(self):
        dlg = QDialog(self); dlg.setWindowTitle("Importierte Handschrift prüfen"); dlg.resize(700, 560)
        lay = QVBoxLayout(dlg); listing = QListWidget(); lay.addWidget(listing)
        preview = QLabel("Wähle ein Feld aus"); preview.setMinimumHeight(130); preview.setAlignment(Qt.AlignCenter); lay.addWidget(preview)
        metrics_path = self.glyph_dir / "metrics.json"
        metrics = json.loads(metrics_path.read_text(encoding="utf-8")) if metrics_path.exists() else {}
        metric_form = QFormLayout(); height_spin = QDoubleSpinBox(); height_spin.setRange(.3, 2.5); height_spin.setSingleStep(.05); height_spin.setValue(1.05)
        baseline_spin = QDoubleSpinBox(); baseline_spin.setRange(-1, 1); baseline_spin.setSingleStep(.05); baseline_spin.setValue(.15)
        spacing_spin = QDoubleSpinBox(); spacing_spin.setRange(-.5, .8); spacing_spin.setSingleStep(.02)
        metric_form.addRow("Höhe (em)", height_spin); metric_form.addRow("Grundlinienversatz (em)", baseline_spin); metric_form.addRow("Abstand danach (em)", spacing_spin); lay.addLayout(metric_form)
        items = []
        for char_id, key in enumerate(TEMPLATE_CHARS):
            for var in range(1,4):
                p = self.glyph_dir / f"char_{char_id:03d}_v{var}.png"
                if p.exists(): items.append((key,var,p)); listing.addItem(f"{key} — Variante {var}")
        def show(row):
            if 0 <= row < len(items):
                key,var,p=items[row]; preview.setPixmap(QPixmap(str(p)).scaled(preview.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
                char_id = str(TEMPLATE_CHARS.index(key)); m = metrics.get(char_id, {})
                for control in (height_spin, baseline_spin, spacing_spin): control.blockSignals(True)
                height_spin.setValue(float(m.get("height",1.05))); baseline_spin.setValue(float(m.get("baseline",.15))); spacing_spin.setValue(float(m.get("spacing",0)))
                for control in (height_spin, baseline_spin, spacing_spin): control.blockSignals(False)
        listing.currentRowChanged.connect(show)
        def save_metrics(row):
            if 0 <= row < len(items):
                key,_,_ = items[row]; metrics[str(TEMPLATE_CHARS.index(key))] = {"height":height_spin.value(),"baseline":baseline_spin.value(),"spacing":spacing_spin.value()}
                metrics_path.write_text(json.dumps(metrics,ensure_ascii=False,indent=2),encoding="utf-8")
        for control in (height_spin, baseline_spin, spacing_spin): control.valueChanged.connect(lambda _v, rowfn=lambda: listing.currentRow(): save_metrics(rowfn()))
        btn = QPushButton("Ausgewähltes Feld ersetzen…"); lay.addWidget(btn)
        assign = QPushButton("Zeichen neu zuordnen…"); lay.addWidget(assign)
        def reassign():
            row = listing.currentRow()
            if not 0 <= row < len(items): return
            old_key, var, old_path = items[row]
            new_key, accepted = QInputDialog.getItem(dlg, "Zeichen zuordnen", "Zielzeichen auswählen", TEMPLATE_CHARS, TEMPLATE_CHARS.index(old_key), False)
            if accepted:
                import shutil
                target = self.glyph_dir / f"char_{TEMPLATE_CHARS.index(new_key):03d}_v{var}.png"
                shutil.copy2(old_path, target)
                vector_source, vector_target = old_path.with_suffix(".pdf"), target.with_suffix(".pdf")
                if vector_source.exists(): shutil.copy2(vector_source, vector_target)
                elif vector_target.exists(): vector_target.unlink()
                QMessageBox.information(dlg, "Zuordnung gespeichert", f"Die Probe wurde {new_key}, Variante {var} zugeordnet.")
        assign.clicked.connect(reassign)
        def replace():
            row=listing.currentRow()
            if not 0 <= row < len(items): return
            src, _=QFileDialog.getOpenFileName(dlg,"Glyphenbild auswählen","","Bild (*.png *.jpg *.jpeg)")
            if src:
                key,var,dest=items[row]; Image.open(src).convert("L").save(dest)
                if dest.with_suffix(".pdf").exists(): dest.with_suffix(".pdf").unlink()
                show(row)
        btn.clicked.connect(replace); dlg.exec()

if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--diagnose-render":
        from PySide6.QtCore import QEventLoop
        result_path = Path(sys.argv[3])
        try:
            project = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
            app = QApplication([sys.argv[0]])
            profile = ROOT / "profiles" / project["profile"]
            worker = RenderWorker(project["source"], profile, project.get("compact", True),
                                  project.get("letter_spacing", 0), project.get("word_spacing", 0),
                                  None, project.get("handwriting_scale", 1))
            loop = QEventLoop(); result = []
            worker.done.connect(lambda clean, hand, error: (result.append((clean, hand, error)), loop.quit()))
            worker.start(); QTimer.singleShot(600000, loop.quit); loop.exec(); worker.wait()
            if not result or result[0][2]: raise RuntimeError(result[0][2] if result else "Zeitüberschreitung")
            counts = []
            for data in result[0][:2]:
                with fitz.open(stream=data, filetype="pdf") as pdf: counts.append(len(pdf))
            result_path.write_text(json.dumps({"ok": True, "pages": counts}), encoding="utf-8")
            sys.exit(0)
        except Exception as exc:
            result_path.write_text(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), encoding="utf-8")
            sys.exit(1)
    app=QApplication(sys.argv); window=MainWindow(); window.show(); sys.exit(app.exec())
