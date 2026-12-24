"""Ribbon interface for data-only LaTeX tool libraries."""
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF, QTextCursor
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QApplication, QMessageBox, QPushButton, QScrollArea, QToolButton, QWidget)
from shiboken6 import isValid

from latex_tools import LIBRARY_RE, declaration_lines, load_libraries, load_library


def tool_icon(name: str) -> QIcon:
    """Draw simple vector previews locally; unknown icons have a neutral placeholder."""
    canvas = QPixmap(72, 48); canvas.fill(Qt.transparent)
    p = QPainter(canvas); p.setRenderHint(QPainter.Antialiasing)
    dark = QApplication.palette().color(QPalette.Window).lightness() < 128
    p.setPen(QPen(QColor('#8dd0ff' if dark else '#174c75'), 2.5)); p.setBrush(Qt.NoBrush)
    if name in ('table', 'table_lines'):
        p.drawRect(QRectF(9, 6, 54, 35))
        for x in (27, 45): p.drawLine(QPointF(x, 6), QPointF(x, 41))
        for y in (17, 29): p.drawLine(QPointF(9, y), QPointF(63, y))
    elif name == 'matrix':
        p.drawPolyline(QPolygonF([QPointF(20, 6), QPointF(15, 6), QPointF(15, 42), QPointF(20, 42)]))
        p.drawPolyline(QPolygonF([QPointF(52, 6), QPointF(57, 6), QPointF(57, 42), QPointF(52, 42)]))
        for x in (28, 42):
            for y in (15, 31): p.drawEllipse(QPointF(x, y), 2, 2)
    elif name in ('resistor', 'capacitor', 'inductor', 'circuit'):
        p.drawLine(4, 24, 21, 24); p.drawLine(51, 24, 68, 24)
        if name == 'resistor': p.drawRect(QRectF(21, 16, 30, 16))
        elif name == 'capacitor':
            p.drawLine(21, 24, 31, 24); p.drawLine(41, 24, 51, 24)
            p.drawLine(31, 12, 31, 36); p.drawLine(41, 12, 41, 36)
        elif name == 'inductor':
            for x in (21, 31, 41): p.drawArc(QRectF(x, 18, 10, 12), 0, 180 * 16)
        else:
            p.drawLine(21, 24, 21, 10); p.drawLine(21, 10, 51, 10); p.drawLine(51, 10, 51, 24)
            p.drawRect(QRectF(28, 19, 16, 10))
    elif name in ('lever', 'force', 'spring', 'mass'):
        if name == 'spring':
            p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in ((5, 24), (15, 24), (19, 13), (25, 35), (31, 13), (37, 35), (43, 13), (49, 35), (54, 24), (67, 24))]))
        elif name == 'force':
            p.drawRect(QRectF(12, 15, 25, 22)); p.drawLine(37, 26, 63, 26)
            p.drawLine(63, 26, 55, 20); p.drawLine(63, 26, 55, 32)
        elif name == 'mass': p.drawRect(QRectF(17, 10, 38, 28)); p.drawText(QRectF(17, 10, 38, 28), Qt.AlignCenter, 'm')
        else:
            p.drawLine(12, 31, 61, 14); p.drawPolygon(QPolygonF([QPointF(30, 25), QPointF(22, 38), QPointF(38, 38)]))
    elif name in ('axes', 'chart'):
        p.drawLine(12, 39, 62, 39); p.drawLine(12, 39, 12, 7)
        p.drawPolyline(QPolygonF([QPointF(16, 35), QPointF(25, 30), QPointF(34, 32), QPointF(44, 18), QPointF(60, 12)]))
    elif name == 'arrow':
        p.drawLine(10, 24, 61, 24); p.drawLine(61, 24, 50, 16); p.drawLine(61, 24, 50, 32)
    elif name == 'box': p.drawRect(QRectF(11, 8, 50, 32))
    else: p.drawRoundedRect(QRectF(12, 8, 48, 32), 3, 3); p.drawText(QRectF(12, 8, 48, 32), Qt.AlignCenter, 'TeX')
    p.end(); return QIcon(canvas)


class LibraryManager(QObject):
    def __init__(self, owner, editor, directory: Path):
        super().__init__(owner)
        self.owner, self.editor, self.directory = owner, editor, Path(directory)
        self.libraries = []; self.combo = None; self.buttons = None
        self.current_id = None; self.marker_state = None; self.label_input = None
        self.reload()
        self.editor.textChanged.connect(self.source_changed)

    def reload(self):
        self.libraries, errors = load_libraries(self.directory)
        if errors: self.owner.statusBar().showMessage('Bibliothek konnte nicht geladen werden: ' + '; '.join(errors), 15000)
        self.update_combo()

    def mount(self, ribbon):
        panel = QWidget(); outer = QHBoxLayout(panel)
        outer.addWidget(QLabel('Bibliothek:'))
        self.combo = QComboBox(panel); self.combo.setMinimumWidth(140)
        self.combo.currentIndexChanged.connect(self.library_changed); outer.addWidget(self.combo)
        self.label_input = QLineEdit(panel); self.label_input.setPlaceholderText('Beschriftung')
        self.label_input.setToolTip('Optionaler Inhalt für das nächste Werkzeug; eine Quelltextauswahl hat Vorrang.')
        self.label_input.setMaximumWidth(140); outer.addWidget(self.label_input)
        install = QPushButton('JSON importieren…'); install.clicked.connect(self.import_library); outer.addWidget(install)
        info = QPushButton('Format und Beispiel'); info.clicked.connect(self.show_help); outer.addWidget(info)
        sketch = QPushButton('Skizze zeichnen…'); sketch.clicked.connect(self.create_sketch); outer.addWidget(sketch)
        edit_sketch = QPushButton('Skizze bearbeiten…'); edit_sketch.clicked.connect(lambda: self.owner.open_sketch_editor(edit=True)); outer.addWidget(edit_sketch)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setVerticalScrollBarPolicy(__import__('PySide6.QtCore', fromlist=['Qt']).Qt.ScrollBarAlwaysOff)
        holder = QWidget(); self.buttons = QHBoxLayout(holder); self.buttons.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(holder); outer.addWidget(scroll, 1)
        ribbon.addTab(panel, 'Bibliotheken')
        self.update_combo()
        self.source_changed(force=True)

    def show_help(self):
        QMessageBox.information(self.owner, 'Bibliotheken erweitern',
            'Bibliotheken sind JSON-Dateien mit Name, optionalen LaTeX-Paketen und Werkzeugen. '
            'Jedes Werkzeug enthält eine LaTeX-Vorlage; {{auswahl}} steht für die markierte Quelle. '
            'Ein Beispiel liegt in tool_libraries/tikz_grundlagen.json im Programmordner. '
            'Eigene JSON-Dateien über „JSON importieren“ hinzufügen. '
            'Die Werkzeuge fügen Quelltext ein; die Bibliothek ist kein grafischer Zeicheneditor.')

    def create_sketch(self):
        self.owner.open_sketch_editor()

    def update_combo(self):
        if self.combo is None or not isValid(self.combo): return
        self.combo.blockSignals(True); self.combo.clear()
        for library in self.libraries: self.combo.addItem(library.title, library.id)
        index = self.combo.findData(self.current_id)
        self.combo.setCurrentIndex(index if index >= 0 else (0 if self.libraries else -1))
        self.combo.blockSignals(False); self.library_changed(self.combo.currentIndex())

    def library_changed(self, index):
        if self.combo is None or not isValid(self.combo): return
        self.current_id = self.combo.itemData(index) if index >= 0 else None
        if self.buttons is None: return
        while self.buttons.count():
            item = self.buttons.takeAt(0)
            if item.widget(): item.widget().deleteLater()
        library = next((item for item in self.libraries if item.id == self.current_id), None)
        if library:
            for tool in library.tools:
                button = QToolButton(); button.setText(tool.title)
                button.setIcon(tool_icon(tool.icon)); button.setIconSize(QSize(72, 48))
                button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
                button.setMinimumWidth(94)
                button.setToolTip(tool.description or library.description)
                if library.id == 'mindmap' and tool.id == 'mindmap':
                    button.clicked.connect(self.create_mindmap)
                else:
                    button.clicked.connect(lambda checked=False, lib=library, entry=tool: self.insert_tool(lib, entry))
                self.buttons.addWidget(button)
        self.buttons.addStretch()

    def create_mindmap(self):
        if self.owner.open_sketch_editor():
            value = self.editor.textCursor().selectedText().replace('\u2029', ' ').strip()
            if not value and self.label_input is not None: value = self.label_input.text().strip()
            self.owner.sketch_editor.label.setText(value)
            self.owner.sketch_editor.add_mindmap_node()
            self.owner.sketch_editor.label.clear()

    def source_changed(self, force=False):
        if self.combo is None or not isValid(self.combo): return
        markers = tuple(LIBRARY_RE.findall(self.editor.toPlainText()))
        if not force and markers == self.marker_state: return
        self.marker_state = markers
        if markers:
            index = self.combo.findData(markers[-1])
            if index >= 0: self.combo.setCurrentIndex(index)
            else: self.owner.statusBar().showMessage('Bibliothek im Projekt fehlt: ' + markers[-1], 10000)

    def insert_tool(self, library, tool):
        source = self.editor.toPlainText()
        declarations = declaration_lines(library, source)
        cursor = self.editor.textCursor()
        selected = cursor.selectedText().replace('\u2029', '\n')
        if not selected and self.label_input is not None and isValid(self.label_input):
            selected = self.label_input.text()
        cursor.beginEditBlock()
        cursor.insertText(tool.make_text(selected))
        position = cursor.position()
        if declarations:
            cursor.movePosition(QTextCursor.End)
            current = self.editor.toPlainText()
            cursor.insertText(('' if not current or current.endswith('\n') else '\n') + declarations)
        cursor.setPosition(position); cursor.endEditBlock(); self.editor.setTextCursor(cursor)
        self.owner.statusBar().showMessage(f'{tool.title} eingefügt. Fehlende LaTeX-Pakete müssen installiert sein.', 8000)

    def import_library(self):
        path, _ = QFileDialog.getOpenFileName(self.owner, 'LaTeX-Bibliothek importieren', '', 'JSON (*.json)')
        if not path: return
        try:
            library = load_library(Path(path))
            self.directory.mkdir(parents=True, exist_ok=True)
            if any(item.id.casefold() == library.id.casefold() for item in self.libraries):
                raise ValueError('Eine Bibliothek mit dieser ID ist bereits vorhanden.')
            destination = self.directory / (library.id + '.json')
            with destination.open('xb') as output: output.write(Path(path).read_bytes())
            self.current_id = library.id; self.reload()
            self.owner.statusBar().showMessage('Bibliothek importiert: ' + library.title, 8000)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.owner, 'Bibliothek nicht importiert', str(exc))
