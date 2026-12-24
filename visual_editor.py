"""Conservative, source-preserving visual editing for common LaTeX fragments."""
import hashlib
import html
import json
import re
from dataclasses import dataclass
from pathlib import Path
import sys
import weakref
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QTimer, QUrl, Slot, Signal
from PySide6.QtGui import QTextCursor, QColor
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QGroupBox, QHBoxLayout, QLabel, QPushButton, QTabWidget, QVBoxLayout, QWidget, QTextEdit
from sketch_document import find_blocks

SKETCH_PREVIEW_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix='sketch-preview')

TEXT_ESCAPES = {"\\": r"\textbackslash{}", "%": r"\%", "&": r"\&", "#": r"\#", "_": r"\_", "$": r"\$", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
TEXT_UNESCAPES = {encoded: char for char, encoded in TEXT_ESCAPES.items()}
TEXT_ESCAPES["\n"] = "\\mbox{}\\\\\n"
TEXT_UNESCAPES["\\mbox{}\\\\\n"] = "\n"
TEXT_UNESCAPES["\\par\n"] = "\n"
TEXT_UNESCAPES["\\leavevmode\\\\\n"] = "\n"
TEXT_UNESCAPES["\\\\\n"] = "\n"
TEXT_ESCAPE_RE = re.compile("|".join(re.escape(s) for s in sorted(TEXT_UNESCAPES, key=len, reverse=True)))


def escape_text(text):
    return "".join(TEXT_ESCAPES.get(char, char) for char in text)


def unescape_text(text):
    return TEXT_ESCAPE_RE.sub(lambda match: TEXT_UNESCAPES[match.group()], text)


def encoded_offset(text, character_count):
    position = 0
    for _ in range(character_count):
        match = TEXT_ESCAPE_RE.match(text, position)
        position = match.end() if match else position + 1
    return position


def balanced_group_end(source, start):
    """Find the matching TeX brace, ignoring escaped braces and comments."""
    depth = 0
    index = start
    while index < len(source):
        ch = source[index]
        if ch == "\\":
            index += 2
            continue
        if ch == "%":
            end = source.find("\n", index)
            index = len(source) if end < 0 else end
            continue
        if ch == "{": depth += 1
        if ch == "}":
            depth -= 1
            if depth == 0: return index
        index += 1
    return None


@dataclass
class Fragment:
    start: int
    end: int
    text: str
    kind: str
    style: str = ""
    opening: str = ""
    closing: str = ""


def split_latex(source, allow_page_break=True):
    """Never interpret unsupported TeX: retain it as an indivisible fragment."""
    out = []
    sketches = {start: end for _, start, end, _, _valid in find_blocks(source)}
    pos = 0
    special_env = re.compile(r"\\begin\{(tikzpicture|circuitikz|tabular|array|verbatim|lstlisting)\}")
    align_env = re.compile(r"\\begin\{(flushleft|center|flushright)\}")
    formatting = re.compile(r"\\(textbf|SheetBold|textit|emph|section|subsection|subsubsection|paragraph|textsf|texttt|textrm)\{([^{}\\%$]*)\}")
    color = re.compile(r"\\textcolor\{(red|blue|green|black)\}\{([^{}\\%$]*)\}")
    size = re.compile(r"\{\\(small|large|Large)\s+([^{}\\%$]*)\}")
    exact_size = re.compile(r"\{\\fontsize\{(\d+(?:\.\d+)?)pt\}\{\d+(?:\.\d+)?pt\}\\selectfont\s+([^{}\\%$]*)\}")
    # Known text wrappers are parsed recursively, while unknown commands stay protected.
    rgb_wrapper = re.compile(r"\\(textcolor|colorbox)\[HTML\]\{([0-9A-Fa-f]{6})\}\{")
    simple_wrapper = re.compile(r"\\(textbf|SheetBold|textit|emph|textnormal|section|subsection|subsubsection|paragraph|textsf|texttt|textrm)\*?\{")
    sized_wrapper = re.compile(r"\{\\fontsize\{(\d+(?:\.\d+)?)pt\}\{\d+(?:\.\d+)?pt\}\\selectfont\s+")
    command = re.compile(r"\\(?:[A-Za-z]+\*?|.)(?:\[[^\]\n]*\])?(?:\{[^{}\n]*\})*")
    page_break = re.compile(r"(?:\\null[ \t]*)?\\(?:SheetPage|newpage|clearpage)\b")
    # Unknown macros may have custom meanings; MathLive cannot safely round-trip them.
    known_math = set("frac dfrac tfrac sqrt sum prod int iint iiint lim inf sup log ln exp sin cos tan cot arcsin arccos arctan sinh cosh tanh min max det gcd alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi pi varpi rho varrho sigma varsigma tau upsilon phi varphi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega infty partial nabla pm mp times cdot div le leq ge geq ne neq approx sim equiv in notin subset subseteq cup cap forall exists emptyset to rightarrow leftarrow mapsto quad qquad text mathrm mathbf mathit mathbb mathcal operatorname left right big Big bigg Bigg dot ddot hat bar overline underline vec overbrace underbrace begin end matrix pmatrix bmatrix vmatrix Vmatrix cases aligned array phantom hspace vspace ldots cdots dots colon vert lvert rvert mid vert lVert rVert degree".split())
    known_math.update(("textcolor", "color"))
    while pos < len(source):
        start = pos
        sheet = re.match(r'\\begin\{Sheet(?:Wide)?Block\}\{[^{}]*\}\{([^{}]+)\}\{([^{}]+)\}\{([^{}]+)\}\{([^{}]+)\}', source[pos:])
        if sheet:
            try: coords = [float(value) for value in sheet.groups()]
            except ValueError: coords = None
            if coords is not None:
                pos += sheet.end(); out.append(Fragment(start, pos, source[start:pos], 'sheet_open', ','.join(map(str, coords)))); continue
        sheet_end = re.match(r'\\end\{Sheet(?:Wide)?Block\}', source[pos:])
        if sheet_end:
            pos += sheet_end.end(); out.append(Fragment(start, pos, source[start:pos], 'sheet_close')); continue
        par = re.match(r'\\par\b[ \t]*(?:\r?\n)?', source[pos:])
        if par:
            pos += par.end(); out.append(Fragment(start, pos, source[start:pos], 'paragraph_break')); continue
        styled = re.match(r'\\SheetColor\{(red|blue|green|orange|black)\}\{|\\(SheetMark|SheetFormula)\{|\{\\(small|large|Large)\s+', source[pos:])
        if styled:
            brace = pos if styled.group(3) else pos + styled.end() - 1
            end = balanced_group_end(source, brace)
            if end is not None:
                style = styled.group(1) or {'SheetMark':'mark', 'SheetFormula':'formula'}.get(styled.group(2)) or styled.group(3)
                token = {'red':'fg-FF0000', 'blue':'fg-0000FF', 'green':'fg-008000', 'orange':'fg-FF9900', 'black':'fg-000000', 'mark':'bg-FFFF00', 'formula':'framed', 'small':'pt-9', 'large':'pt-12', 'Large':'pt-14.4'}[style]
                begin = pos + styled.end(); out.append(Fragment(pos, begin, source[pos:begin], 'style_open', style))
                for part in split_latex(source[begin:end], allow_page_break=False):
                    part.start += begin; part.end += begin
                    if part.kind in ('text', 'math'): part.style = (token + ' ' + part.style).strip()
                    out.append(part)
                out.append(Fragment(end, end + 1, '}', 'style_close')); pos = end + 1; continue
        if pos in sketches:
            pos = sketches[pos]; out.append(Fragment(start, pos, source[start:pos], 'sketch')); continue
        alignment = align_env.match(source, pos)
        if alignment:
            ending = r'\end{' + alignment.group(1) + '}'
            end = source.find(ending, alignment.end())
            if end >= 0:
                out.append(Fragment(pos, alignment.end(), source[pos:alignment.end()], 'align_open', alignment.group(1)))
                for part in split_latex(source[alignment.end():end], allow_page_break=False):
                    part.start += alignment.end(); part.end += alignment.end()
                    if part.kind in ('text', 'math'): part.style = ('align-' + alignment.group(1) + ' ' + part.style).strip()
                    out.append(part)
                out.append(Fragment(end, end + len(ending), ending, 'align_close'))
                pos = end + len(ending); continue
        page = page_break.match(source, pos) if allow_page_break else None
        if page and not source[source.rfind('\n', 0, pos) + 1:pos].strip() and not source[page.end():source.find('\n', page.end()) if '\n' in source[page.end():] else len(source)].split('%', 1)[0].strip():
            last_break = next((i for i in range(len(out)-1, -1, -1) if out[i].kind == 'page_break'), -1)
            if not any(f.kind == 'text' for f in out[last_break+1:]):
                out.append(Fragment(pos, pos, '', 'text'))
            pos = page.end(); out.append(Fragment(start, pos, source[start:pos], 'page_break')); continue
        if source.startswith(r"\SheetBox{", pos):
            brace = pos + len(r"\SheetBox")
            end = balanced_group_end(source, brace)
            if end is not None:
                out.append(Fragment(start, brace + 1, source[start:brace + 1], "box_open"))
                for part in split_latex(source[brace + 1:end], allow_page_break=False):
                    part.start += brace + 1; part.end += brace + 1
                    if part.kind in ('text', 'math'): part.style = ('framed ' + part.style).strip()
                    out.append(part)
                out.append(Fragment(end, end + 1, "}", "box_close"))
                pos = end + 1
                continue
        rgb = rgb_wrapper.match(source, pos)
        simple = simple_wrapper.match(source, pos)
        exact = sized_wrapper.match(source, pos)
        match = rgb or simple or exact
        if match:
            brace = pos if exact else match.end() - 1
            end = balanced_group_end(source, brace)
            if end is not None:
                if rgb: style = ('fg-' if rgb.group(1) == 'textcolor' else 'bg-') + rgb.group(2).upper()
                elif exact: style = 'pt-' + exact.group(1)
                else:
                    style = {'section':'heading', 'subsection':'heading', 'subsubsection':'heading', 'paragraph':'heading', 'textbf':'bold', 'SheetBold':'bold', 'textit':'italic', 'emph':'italic', 'textnormal':'serif', 'textsf':'sans', 'texttt':'mono', 'textrm':'serif'}[simple.group(1)]
                out.append(Fragment(start, match.end(), source[start:match.end()], 'hidden'))
                for part in split_latex(source[match.end():end], allow_page_break=False):
                    part.start += match.end(); part.end += match.end()
                    if part.kind in ('text', 'math'): part.style = (style + ' ' + part.style).strip()
                    out.append(part)
                out.append(Fragment(end, end + 1, '}', 'hidden'))
                pos = end + 1
                continue
        escaped_text = TEXT_ESCAPE_RE.match(source, pos)
        if escaped_text:
            pos = escaped_text.end(); out.append(Fragment(start, pos, source[start:pos], "text")); continue
        env = special_env.match(source, pos)
        if env:
            ending = r"\end{" + env.group(1) + "}"
            finish = source.find(ending, env.end())
            pos = len(source) if finish < 0 else finish + len(ending)
            out.append(Fragment(start, pos, source[start:pos], "protected")); continue
        colored = color.match(source, pos)
        if colored:
            prefix_end, inner_end = colored.start(2), colored.end(2)
            out.append(Fragment(start, prefix_end, source[start:prefix_end], "hidden"))
            out.append(Fragment(prefix_end, inner_end, source[prefix_end:inner_end], "text", colored.group(1)))
            pos = colored.end(); out.append(Fragment(inner_end, pos, source[inner_end:pos], "hidden")); continue
        precise = exact_size.match(source, pos)
        if precise:
            prefix_end, inner_end = precise.start(2), precise.end(2)
            out.append(Fragment(start, prefix_end, source[start:prefix_end], "hidden"))
            out.append(Fragment(prefix_end, inner_end, source[prefix_end:inner_end], "text", "pt-" + precise.group(1)))
            pos = precise.end(); out.append(Fragment(inner_end, pos, source[inner_end:pos], "hidden")); continue
        sized = size.match(source, pos)
        if sized:
            prefix_end, inner_end = sized.start(2), sized.end(2)
            out.append(Fragment(start, prefix_end, source[start:prefix_end], "hidden"))
            out.append(Fragment(prefix_end, inner_end, source[prefix_end:inner_end], "text", sized.group(1)))
            pos = sized.end(); out.append(Fragment(inner_end, pos, source[inner_end:pos], "hidden")); continue
        fmt = formatting.match(source, pos)
        if fmt:
            prefix_end = fmt.start(2); inner_end = fmt.end(2)
            out.append(Fragment(start, prefix_end, source[start:prefix_end], "hidden"))
            style = {"section":"heading", "subsection":"heading", "subsubsection":"heading", "paragraph":"heading", "textbf":"bold", "SheetBold":"bold", "textit":"italic", "emph":"italic", "textsf":"sans", "texttt":"mono", "textrm":"serif"}[fmt.group(1)]
            out.append(Fragment(prefix_end, inner_end, source[prefix_end:inner_end], "text", style))
            pos = fmt.end(); out.append(Fragment(inner_end, pos, source[inner_end:pos], "hidden")); continue
        if source[pos] == "%":
            end = source.find("\n", pos); pos = len(source) if end < 0 else end
            line = source[start:pos]
            kind = 'hidden'
            if kind == 'hidden' and end >= 0: pos += 1
            out.append(Fragment(start, pos, source[start:pos], kind)); continue
        opener, closer = ("$$", "$$") if source.startswith("$$", pos) else (("$", "$") if source[pos] == "$" else ((r"\[", r"\]") if source.startswith(r"\[", pos) else ((r"\(", r"\)") if source.startswith(r"\(", pos) else (None, None))))
        if opener:
            end = source.find(closer, pos + len(opener))
            while end >= 0 and closer.startswith("$") and end > 0 and source[end-1] == "\\":
                end = source.find(closer, end + len(closer))
            if end >= 0:
                pos = end + len(closer)
                inner = source[start + len(opener):end]
                commands = re.findall(r"\\([A-Za-z]+)", inner)
                kind = "math" if all(name in known_math for name in commands) and inner.count("{") == inner.count("}") else "protected"
                out.append(Fragment(start, pos, source[start:pos], kind, opening=opener, closing=closer)); continue
        cmd = command.match(source, pos)
        if cmd:
            pos = cmd.end(); out.append(Fragment(start, pos, source[start:pos], "protected")); continue
        if source[pos] in "{}$&#_":
            pos += 1; out.append(Fragment(start, pos, source[start:pos], "protected")); continue
        while pos < len(source) and source[pos] not in "\\%{}$&#_": pos += 1
        if pos == start: pos += 1
        out.append(Fragment(start, pos, source[start:pos], "text"))
    merged = []
    for fragment in out:
        if merged and fragment.kind == "text" and not fragment.style and merged[-1].kind == "text" and not merged[-1].style and merged[-1].end == fragment.start:
            merged[-1].end = fragment.end; merged[-1].text += fragment.text
        else:
            merged.append(fragment)
    if not merged or merged[-1].kind != "text":
        merged.append(Fragment(len(source), len(source), "", "text"))
    return merged


class EditorBridge(QObject):
    def __init__(self, owner):
        super().__init__(owner); self.owner = owner

    @Slot()
    def ready(self):
        self.owner.ready = True; self.owner.refresh_from_source()

    @Slot(int, str, str)
    def edit(self, index, value, revision):
        self.owner.apply_fragment(index, value, revision)

    @Slot(int, str, str)
    def editSketch(self, index, value, revision):
        self.owner.apply_sketch_code(index, value, revision)

    @Slot(int, str)
    def finishSketch(self, index, revision):
        self.owner.finish_sketch_code(index, revision)

    @Slot(int, str, str, str, str, int, int)
    def wrap(self, index, value, revision, before, after, start, end):
        self.owner.apply_wrap(index, value, revision, before, after, start, end)

    @Slot(int, str, str, str)
    def wrapMath(self, index, value, revision, before):
        self.owner.apply_math_format(index, value, revision, before)

    @Slot(int, int, str)
    def locate(self, index, offset, revision):
        self.owner.locate_source(index, offset, revision)

    @Slot()
    def undo(self):
        self.owner.source_editor.undo()

    @Slot()
    def redo(self):
        self.owner.source_editor.redo()

    @Slot(int, int, int, int, str)
    def deleteRange(self, first, start, last, end, revision):
        self.owner.delete_range(first, start, last, end, revision)

    @Slot(int, float, float)
    def scrollAnchor(self, page, x, y):
        self.owner.scrollAnchorChanged.emit(page, x, y)

    @Slot(int, str)
    def deleteProtected(self, index, revision):
        self.owner.delete_protected(index, revision)


class VisualEditor(QWidget):
    scrollAnchorChanged = Signal(int, float, float)
    previewReady = Signal(str, str)
    def __init__(self, source_editor, asset_root):
        super().__init__()
        self.source_editor = source_editor; self.ready = False; self.applying = False
        self.fragments = []; self.revision = ""; self.source_digest = ""; self.asset_root = Path(asset_root)
        self.syncing_location = False; self.pending_deletion = None
        self.preview_cache = {}; self.preview_pending = set(); self.preview_waiting = {}; self.preview_code_pending = set(); self.previewReady.connect(self.finish_sketch_preview)
        layout = QVBoxLayout(self); layout.setContentsMargins(2, 2, 2, 2)
        ribbon = QTabWidget(); ribbon.setMaximumHeight(125)
        for title, buttons in (("Start", (("Fett", r"\textbf{", "}"), ("Kursiv", r"\textit{", "}"), ("Rot", r"\textcolor{red}{", "}"), ("Blau", r"\textcolor{blue}{", "}"), ("Überschrift", r"\section{", "}"))),
                               ("Einfügen", (("Formel", "$", "$"), ("Kasten", r"\SheetBox{", "}")))):
            panel = QWidget(); panel_row = QHBoxLayout(panel); panel_row.setContentsMargins(2, 2, 2, 2)
            font_group = QGroupBox("Schriftart" if title == "Start" else "Einfügen")
            row = QHBoxLayout(font_group); panel_row.addWidget(font_group)
            for label, before, after in buttons:
                button = QPushButton(label); row.addWidget(button)
                button.clicked.connect(lambda checked=False, a=before, b=after: self.wrap_selection(a, b))
            if title == "Start":
                sizes = QComboBox(); sizes.addItems(["Größe", "Klein", "Groß", "Sehr groß"])
                sizes.activated.connect(lambda index: self.wrap_selection(["", r"{\small ", r"{\large ", r"{\Large "][index], "}") if index else None)
                row.addWidget(sizes)
                fonts = QComboBox(); fonts.addItems(["Schrift", "Serif", "Sans Serif", "Schreibmaschine"])
                fonts.activated.connect(lambda index: self.wrap_selection(["", r"\textrm{", r"\textsf{", r"\texttt{"][index], "}") if index else None)
                row.addWidget(fonts)
                heading = QComboBox(); heading.addItems(["Überschrift", "Überschrift 1", "Überschrift 2", "Überschrift 3", "Überschrift 4"])
                heading.activated.connect(lambda index: self.wrap_selection(["", r"\section{", r"\subsection{", r"\subsubsection{", r"\paragraph{"][index], "}") if index else None)
                row.addWidget(heading)
                points = QDoubleSpinBox(); points.setRange(5, 72); points.setValue(11); points.setSuffix(" pt"); points.setDecimals(1)
                row.addWidget(points)
                apply_size = QPushButton("Größe anwenden"); row.addWidget(apply_size)
                apply_size.clicked.connect(lambda: self.wrap_selection("{\\fontsize{" + str(points.value()) + "pt}{" + str(round(points.value()*1.2, 1)) + "pt}\\selectfont ", "}"))
            if title == "Start":
                paragraph = QGroupBox("Absatz"); paragraph_row = QHBoxLayout(paragraph)
                for label, before in (("Links", r"\begin{flushleft}"), ("Zentriert", r"\begin{center}"), ("Rechts", r"\begin{flushright}")):
                    button = QPushButton(label); paragraph_row.addWidget(button)
                    ending = before.replace(r"\begin", r"\end")
                    button.clicked.connect(lambda checked=False, a=before, b=ending: self.wrap_selection(a, b))
                panel_row.addWidget(paragraph)
            panel_row.addStretch(); ribbon.addTab(panel, title)
        from style_controls import StyleControls
        start_index = ribbon.indexOf(ribbon.widget(0))
        old_start = ribbon.widget(start_index)
        ribbon.removeTab(start_index); old_start.deleteLater()
        self.style_controls = StyleControls(self)
        ribbon.insertTab(start_index, self.style_controls, "Start")
        self.ribbon = ribbon
        self.notice = QLabel("Text und Formeln anklicken. Graue LaTeX-Bereiche bleiben geschützt.")
        self.notice.setWordWrap(True); self.notice.hide(); layout.addWidget(self.notice, 0)
        self.view = QWebEngineView()
        self.view.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
        self.channel = QWebChannel(self.view.page()); self.bridge = EditorBridge(self)
        self.channel.registerObject("editorBridge", self.bridge); self.view.page().setWebChannel(self.channel)
        self.view.load(QUrl.fromLocalFile(str(self.asset_root / "editor.html")))
        layout.addWidget(self.view, 1)
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(350)
        self.timer.timeout.connect(self.refresh_from_source)
        self.source_editor.textChanged.connect(self.source_changed)
        self.source_editor.cursorPositionChanged.connect(self.locate_visual)

    def locate_source(self, index, offset, revision):
        if self.syncing_location or revision != self.revision or not 0 <= index < len(self.fragments): return
        source = self.source_editor.toPlainText()
        if hashlib.sha256(source.encode("utf-8")).hexdigest() != self.source_digest: return
        fragment = self.fragments[index]
        if fragment.kind in ('text', 'math'):
            styles = fragment.style.split()
            self.style_controls.bold.setChecked('bold' in styles)
            self.style_controls.italic.setChecked('italic' in styles)
            self.style_controls.frame.setChecked('framed' in styles)
            alignment = next((token[6:] for token in reversed(styles) if token.startswith('align-')), 'flushleft')
            for name, button in self.style_controls.alignment_buttons.items(): button.setChecked(name == alignment)
            fonts = {'sans': 'Sans Serif', 'mono': 'Schreibmaschine', 'serif': 'Serif'}
            font = next((fonts[token] for token in reversed(styles) if token in fonts), 'Serif')
            self.style_controls.font.setCurrentText(font)
            size = next((part[3:] for part in reversed(styles) if part.startswith('pt-')), '11')
            try: self.style_controls.size.setValue(float(size))
            except ValueError: pass
            for prefix, combo, default in (('fg-', self.style_controls.foreground, '000000'), ('bg-', self.style_controls.background, 'FFFFFF')):
                color = next((part[len(prefix):] for part in reversed(styles) if part.startswith(prefix)), default)
                if prefix == 'fg-' and not any(part.startswith('fg-') for part in styles):
                    color = next((value for name, value in (('red', 'FF0000'), ('blue', '0000FF'), ('green', '008000'), ('black', '000000')) if name in styles), default)
                found = combo.findData(color)
                if found < 0 and re.fullmatch(r'[0-9A-Fa-f]{6}', color):
                    combo.addItem('#' + color.upper(), color.upper()); found = combo.count()-1
                if found >= 0: combo.setCurrentIndex(found)
        if fragment.kind == "text":
            offset = encoded_offset(fragment.text, min(max(0, offset), len(unescape_text(fragment.text))))
        else:
            offset = min(max(0, offset), len(fragment.text))
        pos = fragment.start + offset
        cursor = self.source_editor.textCursor()
        cursor.setPosition(len(source[:pos].encode("utf-16-le")) // 2)
        self.syncing_location = True
        try:
            self.source_editor.setTextCursor(cursor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = QTextCursor(self.source_editor.document())
            selection.cursor.setPosition(len(source[:fragment.start].encode('utf-16-le')) // 2)
            selection.cursor.setPosition(len(source[:fragment.end].encode('utf-16-le')) // 2, QTextCursor.KeepAnchor)
            selection.format.setBackground(QColor('#516b88'))
            self.source_editor.setExtraSelections([selection])
            self.source_editor.ensureCursorVisible()
        finally: self.syncing_location = False

    def locate_visual(self, force=False):
        if self.syncing_location or not self.ready or (not force and not self.source_editor.hasFocus()): return
        source = self.source_editor.toPlainText()
        if hashlib.sha256(source.encode("utf-8")).hexdigest() != self.source_digest:
            if not force: return
            self.timer.stop(); self.refresh_from_source()
        utf16pos = self.source_editor.textCursor().position()
        position = len(source.encode('utf-16-le')[:utf16pos * 2].decode('utf-16-le', errors='ignore'))
        candidates = [(i, f) for i, f in enumerate(self.fragments) if f.kind != 'hidden']
        if not candidates: return
        index, _ = min(candidates, key=lambda pair: 0 if pair[1].start <= position < pair[1].end else min(abs(position-pair[1].start), abs(position-pair[1].end)))
        self.view.page().runJavaScript('window.locateFragment(' + str(index) + ')')

    def apply_scroll_anchor(self, anchor):
        if self.ready and anchor is not None:
            self.view.page().runJavaScript('window.applyScrollAnchor(' + json.dumps(list(anchor)) + ')')

    def source_changed(self):
        self.pending_deletion = None
        if not self.applying: self.timer.start()

    def delete_protected(self, index, revision):
        if revision != self.revision or not 0 <= index < len(self.fragments): return
        fragment = self.fragments[index]; source = self.source_editor.toPlainText()
        if hashlib.sha256(source.encode('utf-8')).hexdigest() != self.source_digest: self.timer.start(); return
        if fragment.kind != 'sketch' and (fragment.kind != 'protected' or not re.match(r'^\\begin\{(?:tabular|array|tikzpicture|circuitikz)\}', fragment.text)): return
        key = (revision, index)
        if self.pending_deletion != key:
            self.pending_deletion = key
            self.notice.setText('Tabelle oder Zeichnung markiert. Erneut Entfernen oder Rücktaste drücken, um sie zu löschen.')
            self.notice.show(); return
        cursor = self.source_editor.textCursor(); cursor.beginEditBlock()
        cursor.setPosition(len(source[:fragment.start].encode('utf-16-le')) // 2)
        cursor.setPosition(len(source[:fragment.end].encode('utf-16-le')) // 2, QTextCursor.KeepAnchor)
        cursor.removeSelectedText(); cursor.endEditBlock(); self.notice.hide()

    def refresh_from_source(self):
        if not self.ready: return
        source = self.source_editor.toPlainText()
        self.revision = hashlib.sha256(source.encode("utf-8")).hexdigest()
        self.source_digest = self.revision
        if len(source) > 250000:
            self.fragments = []
            self.notice.setText("Dieses umfangreiche Dokument bleibt zum Schutz im Quelltext bearbeitbar; die PDF-Vorschau bleibt verfügbar.")
            self.notice.show()
        else:
            self.fragments = split_latex(source)
            self.notice.hide()
        from sketch_preview import sketch_body, extract_code
        nodes = []
        for i, fragment in enumerate(self.fragments):
            if fragment.kind == "hidden": continue
            value = fragment.text
            if fragment.kind == "math": value = value[len(fragment.opening):len(value)-len(fragment.closing)]
            elif fragment.kind == "text": value = unescape_text(value)
            node = {"id": i, "kind": fragment.kind, "style": fragment.style, "value": value}
            body = sketch_body(value) if fragment.kind in ('sketch', 'protected') else None
            if fragment.kind == 'sketch' or body is not None or (fragment.kind == 'protected' and re.match(r'^\\begin\{(?:tikzpicture|circuitikz)\}', value)):
                key = hashlib.sha256(value.encode('utf-8')).hexdigest()
                blocks = find_blocks(value) if fragment.kind == 'sketch' else []
                node.update({'kind': 'sketch', 'previewKey': key, 'preview': self.preview_cache.get(key, ''), 'code': extract_code(value) or '', 'previewFailed': key in self.preview_cache and not self.preview_cache[key], 'pendingEdit': key in self.preview_code_pending, 'metadataDiverged': bool(blocks and not blocks[0][4])})
                if key not in self.preview_cache and key not in self.preview_pending and key not in self.preview_waiting: self.request_sketch_preview(key, value)
            nodes.append(node)
        payload = json.dumps({"revision": self.revision, "nodes": nodes}, ensure_ascii=True)
        self.view.page().runJavaScript("window.showDocument(" + payload + ")")

    def request_sketch_preview(self, key, value):
        self.preview_waiting[key] = value
        self.pump_sketch_previews()

    def pump_sketch_previews(self):
        from sketch_preview import render_sketch
        while self.preview_waiting and len(self.preview_pending) < 2:
            key = next(iter(self.preview_waiting)); value = self.preview_waiting.pop(key)
            self.preview_pending.add(key)
            owner_ref = weakref.ref(self)
            def finished(future, preview_key=key, ref=owner_ref):
                try: result = future.result() or ''
                except Exception: result = ''
                owner = ref()
                if owner is not None:
                    try: owner.previewReady.emit(preview_key, result)
                    except RuntimeError: pass
            SKETCH_PREVIEW_POOL.submit(render_sketch, value).add_done_callback(finished)

    @Slot(str, str)
    def finish_sketch_preview(self, key, value):
        self.preview_pending.discard(key); self.preview_cache[key] = value
        self.preview_code_pending.discard(key)
        if len(self.preview_cache) > 128: self.preview_cache.pop(next(iter(self.preview_cache)))
        if self.ready:
            self.view.page().runJavaScript('window.setSketchPreview(' + json.dumps(key) + ',' + json.dumps(value) + ')')
        self.pump_sketch_previews()

    def apply_sketch_code(self, index, value, revision):
        from sketch_document import MARKER
        if revision != self.revision or not 0 <= index < len(self.fragments): return
        fragment = self.fragments[index]
        if fragment.kind not in ('sketch', 'protected'): return
        source = self.source_editor.toPlainText()
        if hashlib.sha256(source.encode('utf-8')).hexdigest() != self.source_digest or source[fragment.start:fragment.end] != fragment.text:
            self.notice.setText('Der Quelltext wurde zwischenzeitlich geändert. Bitte die Zeichnung erneut öffnen.'); self.notice.show(); return
        match = MARKER.fullmatch(fragment.text) if fragment.kind == 'sketch' else None
        if match:
            if f'% FORMELBLATT-SKIZZE-ENDE {match.group(1)}' in value:
                self.notice.setText('Die interne Skizzenmarkierung darf nicht im Zeichnungscode stehen.'); self.notice.show(); return
            body = value if value.endswith('\n') else value + '\n'
            replacement = fragment.text[:match.start(4)] + body + fragment.text[match.end(4):]
        elif fragment.kind == 'protected' and re.match(r'^\\begin\{(?:tikzpicture|circuitikz)\}', fragment.text): replacement = value
        else: return
        if replacement == fragment.text: return
        cursor = self.source_editor.textCursor(); cursor.beginEditBlock()
        cursor.setPosition(len(source[:fragment.start].encode('utf-16-le')) // 2)
        cursor.setPosition(len(source[:fragment.end].encode('utf-16-le')) // 2, QTextCursor.KeepAnchor)
        self.applying = True
        try: cursor.insertText(replacement)
        finally: cursor.endEditBlock(); self.applying = False
        delta = len(replacement) - len(fragment.text)
        fragment.text = replacement; fragment.end += delta
        for other in self.fragments[index+1:]: other.start += delta; other.end += delta
        self.source_digest = hashlib.sha256(self.source_editor.toPlainText().encode('utf-8')).hexdigest()

    def finish_sketch_code(self, index, revision):
        if revision != self.revision or not 0 <= index < len(self.fragments): return
        fragment = self.fragments[index]
        if fragment.kind not in ('sketch', 'protected'): return
        key = hashlib.sha256(fragment.text.encode('utf-8')).hexdigest()
        if not self.preview_cache.get(key): self.preview_code_pending.add(key)
        self.timer.start()

    def apply_fragment(self, index, value, revision):
        if revision != self.revision or not 0 <= index < len(self.fragments): return
        fragment = self.fragments[index]
        if fragment.kind not in ("text", "math"): return
        if fragment.kind == "math" and r"\placeholder" in value:
            self.notice.setText("Die Formel ist noch unvollständig. Bitte alle Platzhalter in der Formel ausfüllen.")
            self.notice.show(); return
        if fragment.kind == "math": self.notice.hide()
        replacement = (fragment.opening + value + fragment.closing) if fragment.kind == "math" else escape_text(value)
        if replacement == fragment.text: return
        if fragment.kind == "math" and fragment.closing in value:
            self.notice.setText("Die Formel enthält ein schließendes Trennzeichen. Bitte den Quelltext verwenden.")
            self.notice.show()
            self.timer.start(); return
        source = self.source_editor.toPlainText()
        if hashlib.sha256(source.encode("utf-8")).hexdigest() != self.source_digest:
            self.timer.start(); return
        if source[fragment.start:fragment.end] != fragment.text:
            self.timer.start(); return
        if fragment.kind == "text" and not value and fragment.style and index > 0 and index + 1 < len(self.fragments):
            left, right = self.fragments[index-1], self.fragments[index+1]
            if left.kind == "hidden" and right.kind == "hidden" and left.end == fragment.start and right.start == fragment.end:
                cursor = self.source_editor.textCursor()
                cursor.setPosition(len(source[:left.start].encode("utf-16-le")) // 2)
                cursor.setPosition(len(source[:right.end].encode("utf-16-le")) // 2, QTextCursor.KeepAnchor)
                cursor.removeSelectedText(); return
        cursor = self.source_editor.textCursor()
        begin = len(source[:fragment.start].encode("utf-16-le")) // 2
        end = begin + len(fragment.text.encode("utf-16-le")) // 2
        cursor.beginEditBlock(); cursor.setPosition(begin); cursor.setPosition(end, QTextCursor.KeepAnchor)
        self.applying = True
        try: cursor.insertText(replacement)
        finally:
            cursor.endEditBlock()
            self.applying = False
        delta = len(replacement) - len(fragment.text)
        self.source_digest = hashlib.sha256(self.source_editor.toPlainText().encode("utf-8")).hexdigest()
        fragment.text = replacement; fragment.end += delta
        for other in self.fragments[index+1:]: other.start += delta; other.end += delta

    def wrap_selection(self, before, after):
        self.view.page().runJavaScript("window.wrapSelection(" + json.dumps(before) + "," + json.dumps(after) + ")")

    def apply_math_format(self, index, value, revision, before):
        wrappers = {r"\textbf{": r"\mathbf{", r"\textit{": r"\mathit{", r"\textcolor{red}{": r"\textcolor{red}{", r"\textcolor{blue}{": r"\textcolor{blue}{"}
        if re.fullmatch(r"\\textcolor\[HTML\]\{[0-9A-Fa-f]{6}\}\{", before): wrappers[before] = before
        if before not in wrappers: return
        if revision != self.revision or not 0 <= index < len(self.fragments): return
        fragment = self.fragments[index]
        if fragment.kind != "math": return
        self.apply_fragment(index, wrappers[before] + value + "}", revision)
        self.timer.start()

    def delete_range(self, first, start, last, end, revision):
        """Delete selected text and complete formulas without consuming structural TeX."""
        if revision != self.revision or not (0 <= first < last < len(self.fragments)): return
        source = self.source_editor.toPlainText()
        if hashlib.sha256(source.encode('utf-8')).hexdigest() != self.source_digest:
            self.timer.start(); return
        fragments = self.fragments
        if fragments[first].kind != 'text' or fragments[last].kind != 'text': return
        structures = []; safe = True
        for f in fragments[first:last+1]:
            if f.kind in ('text', 'hidden', 'math', 'sketch'): continue
            if f.kind in ('box_open', 'box_close'):
                if f.kind == 'box_open': structures.append('box')
                elif structures and structures[-1] == 'box': structures.pop()
                else: safe = False
                continue
            if f.kind == 'protected':
                if re.match(r'^\\begin\{(?:tabular|array|tikzpicture|circuitikz)\}', f.text): continue
                begin = re.match(r'^\\begin\{(Sheet(?:Wide)?Block)\}', f.text)
                end_env = re.fullmatch(r'\\end\{Sheet(?:Wide)?Block\}', f.text)
                if begin: structures.append('sheet')
                elif end_env and structures and structures[-1] == 'sheet': structures.pop()
                elif f.text in (r'\par',): pass
                else: safe = False
                continue
            safe = False
        if structures or not safe:
            self.notice.setText('Die Auswahl enthält geschützten LaTeX-Code oder einen Seitenumbruch. Bitte diesen Bereich im Quelltext bearbeiten.')
            self.notice.show(); return
        if not (0 <= start <= len(unescape_text(fragments[first].text)) and 0 <= end <= len(unescape_text(fragments[last].text))): return
        removals = []
        for i in range(first, last+1):
            f = fragments[i]
            if f.kind in ('math', 'protected', 'box_open', 'box_close', 'sketch'):
                removals.append((f.start, f.end)); continue
            if f.kind != 'text': continue
            length = len(unescape_text(f.text)); a = start if i == first else 0; b = end if i == last else length
            if a >= b: continue
            begin = f.start + encoded_offset(f.text, a); finish = f.start + encoded_offset(f.text, b)
            if a == 0 and b == length and f.style and i > 0 and i + 1 < len(fragments):
                left, right = fragments[i-1], fragments[i+1]
                if left.kind == right.kind == 'hidden' and left.end == f.start and right.start == f.end:
                    begin, finish = left.start, right.end
            removals.append((begin, finish))
        if not removals: return
        cursor = self.source_editor.textCursor(); cursor.beginEditBlock()
        try:
            for begin, finish in reversed(removals):
                cursor.setPosition(len(source[:begin].encode('utf-16-le')) // 2)
                cursor.setPosition(len(source[:finish].encode('utf-16-le')) // 2, QTextCursor.KeepAnchor)
                cursor.removeSelectedText()
        finally: cursor.endEditBlock()

    def apply_wrap(self, index, value, revision, before, after, start, end):
        # Formatting is inserted into the one verified text fragment only.
        if revision != self.revision or not 0 <= index < len(self.fragments): return
        fragment = self.fragments[index]
        if fragment.kind != "text" or value != unescape_text(fragment.text) or not (0 <= start <= end <= len(value)): return
        source = self.source_editor.toPlainText()
        if hashlib.sha256(source.encode("utf-8")).hexdigest() != self.source_digest:
            self.timer.start(); return
        if source[fragment.start:fragment.end] != fragment.text: self.timer.start(); return
        if start == 0 and end == len(value) and before in (r'\textbf{', r'\textit{') and index > 0 and index + 1 < len(self.fragments):
            left, right = self.fragments[index-1], self.fragments[index+1]
            allowed = (r'\textbf{', r'\SheetBold{') if before == r'\textbf{' else (r'\textit{', r'\emph{')
            if left.kind == right.kind == 'hidden' and left.text in allowed and right.text == '}' and left.end == fragment.start and right.start == fragment.end:
                cursor = self.source_editor.textCursor(); cursor.beginEditBlock()
                for a, b in ((right.start, right.end), (left.start, left.end)):
                    cursor.setPosition(len(source[:a].encode('utf-16-le')) // 2)
                    cursor.setPosition(len(source[:b].encode('utf-16-le')) // 2, QTextCursor.KeepAnchor)
                    cursor.removeSelectedText()
                cursor.endEditBlock(); return
        a = fragment.start + encoded_offset(fragment.text, start); b = fragment.start + encoded_offset(fragment.text, end)
        cursor = self.source_editor.textCursor()
        cursor.beginEditBlock(); cursor.setPosition(len(source[:a].encode("utf-16-le"))//2); cursor.setPosition(len(source[:b].encode("utf-16-le"))//2, QTextCursor.KeepAnchor)
        selected = source[a:b]
        if not selected:
            selected = "x" if before == "$" else ("" if before == r"\SheetBox{" else "Text")
        cursor.insertText(before + selected + after); cursor.endEditBlock()
