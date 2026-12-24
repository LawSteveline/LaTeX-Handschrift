"""Local text-format controls and data-only reusable styles."""
import json
import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QGroupBox, QGridLayout, QHBoxLayout,
                               QInputDialog, QLabel, QMessageBox, QPushButton,
                               QVBoxLayout, QWidget)

COLORS = {'Schwarz': '000000', 'Weiß': 'FFFFFF', 'Rot': 'FF0000', 'Dunkelrot': '8B0000',
          'Blau': '0000FF', 'Dunkelblau': '003366', 'Grün': '008000', 'Gelb': 'FFFF00',
          'Orange': 'FF9900', 'Violett': '800080', 'Grau': '808080'}
FONTS = {'Serif': r'\textrm{', 'Sans Serif': r'\textsf{', 'Schreibmaschine': r'\texttt{'}
HEADINGS = {'Standard': r'\textnormal{', 'Titel': r'\section*{', 'Untertitel': r'\subsection*{', 'Formel im Kasten': r'\SheetBox{', 'Überschrift 1': r'\section{',
            'Überschrift 2': r'\subsection{', 'Überschrift 3': r'\subsubsection{',
            'Überschrift 4': r'\paragraph{'}


def style_wrapper(style):
    """Return scoped xcolor/font wrappers; all user supplied numbers are validated."""
    font = FONTS.get(style.get('font'), FONTS['Serif'])
    size = float(style.get('size', 11))
    if not 5 <= size <= 72: raise ValueError('Ungültige Schriftgröße')
    wrappers = [font, '{\\fontsize{' + f'{size:g}' + 'pt}{' + f'{size * 1.2:g}' + 'pt}\\selectfont ']
    if style.get('bold'): wrappers.append(r'\textbf{')
    if style.get('italic'): wrappers.append(r'\textit{')
    for key, command in (('foreground', r'\textcolor[HTML]{'), ('background', r'\colorbox[HTML]{')):
        value = style.get(key, '')
        if value:
            if not re.fullmatch(r'[0-9A-Fa-f]{6}', value): raise ValueError('Ungültiger RGB-Farbwert')
            wrappers.append(command + value.upper() + '}{')
    return ''.join(wrappers), '}' * len(wrappers)


class StyleControls(QWidget):
    def __init__(self, visual, store_path=None):
        super().__init__(); self.visual = visual
        self.path = Path(store_path) if store_path else Path(__file__).resolve().parent / '.formelblatt_styles.json'
        self.data = {'styles': {}, 'colors': {}}
        try:
            content = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(content, dict): self.data.update({k:v for k,v in content.items() if k in self.data and isinstance(v, dict)})
        except (OSError, ValueError): pass
        row = QHBoxLayout(self); row.setContentsMargins(2, 2, 2, 2)
        font_group = QGroupBox('Schriftart und Absatz'); grid = QGridLayout(font_group); grid.setContentsMargins(5, 3, 5, 3)
        first = QHBoxLayout(); second = QHBoxLayout(); grid.addLayout(first, 0, 0); grid.addLayout(second, 1, 0)
        font_row = first
        self.font = QComboBox(); self.font.addItems(FONTS); font_row.addWidget(self.font)
        self.font.activated.connect(lambda _i: self.visual.wrap_selection(FONTS[self.font.currentText()], '}'))
        self.size = QDoubleSpinBox(); self.size.setRange(5, 72); self.size.setDecimals(1); self.size.setValue(11); self.size.setSuffix(' pt'); font_row.addWidget(self.size)
        for label, amount in (('A−', -1), ('A+', 1)):
            button = QPushButton(label); button.setToolTip('Schrift verkleinern' if amount < 0 else 'Schrift vergrößern'); font_row.addWidget(button)
            button.clicked.connect(lambda checked=False, delta=amount: (self.size.setValue(self.size.value()+delta), self.apply_size()))
        apply_size = QPushButton('Größe'); font_row.addWidget(apply_size); apply_size.clicked.connect(self.apply_size)
        self.bold = QPushButton('F'); self.bold.setCheckable(True); self.bold.setToolTip('Fett'); font_row.addWidget(self.bold)
        self.bold.clicked.connect(lambda: self.visual.wrap_selection(r'\textbf{', '}'))
        self.italic = QPushButton('K'); self.italic.setCheckable(True); self.italic.setToolTip('Kursiv'); font_row.addWidget(self.italic)
        self.italic.clicked.connect(lambda: self.visual.wrap_selection(r'\textit{', '}'))
        self.frame = QPushButton('Kasten'); self.frame.setCheckable(True); self.frame.setToolTip('Auswahl einrahmen'); font_row.addWidget(self.frame)
        self.frame.clicked.connect(lambda: self.visual.wrap_selection(r'\SheetBox{', '}'))
        self.foreground = self.make_color(second, 'Textfarbe', '000000')
        self.background = self.make_color(second, 'Hintergrund', 'FFFFFF')
        self.alignment_buttons = {}
        for label, env in (('Links', 'flushleft'), ('Mitte', 'center'), ('Rechts', 'flushright')):
            button = QPushButton(label); button.setCheckable(True); self.alignment_buttons[env] = button; second.addWidget(button)
            button.clicked.connect(lambda checked=False, name=env: self.visual.wrap_selection('\\begin{' + name + '}', '\\end{' + name + '}'))
        row.addWidget(font_group)
        styles_group = QGroupBox('Formatvorlagen'); styles_row = QVBoxLayout(styles_group)
        self.styles = QComboBox(); styles_row.addWidget(self.styles)
        self.update_styles(); self.styles.activated.connect(self.apply_selected_style)
        save = QPushButton('Aktuelle Einstellungen speichern…'); save.clicked.connect(self.save_style); styles_row.addWidget(save)
        row.addWidget(styles_group); row.addStretch()

    def persist(self):
        try: self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding='utf-8')
        except OSError as exc: QMessageBox.warning(self, 'Speichern fehlgeschlagen', str(exc))

    def make_color(self, row, label, default):
        box = QComboBox(); box.setToolTip(label + ': Farbe wählen oder RGB als #RRGGBB eingeben'); box.setEditable(True)
        color_column = QVBoxLayout(); color_column.setContentsMargins(0, 0, 0, 0); color_column.setSpacing(0)
        color_column.addWidget(QLabel(label))
        for name, value in {**COLORS, **self.data['colors']}.items():
            if isinstance(value, str) and re.fullmatch(r'[0-9A-Fa-f]{6}', value): box.addItem(name, value.upper())
        if label == 'Hintergrund': box.addItem('Keine Füllung', '')
        box.setCurrentIndex(max(0, box.findData(default)))
        box.activated.connect(lambda _i, widget=box, bg=label == 'Hintergrund': self.apply_color(widget, bg))
        box.lineEdit().returnPressed.connect(lambda widget=box, bg=label == 'Hintergrund': self.custom_color(widget, bg))
        color_column.addWidget(box); row.addLayout(color_column); return box

    def custom_color(self, box, background):
        value = box.currentText().strip().lstrip('#').upper()
        if not re.fullmatch(r'[0-9A-F]{6}', value):
            QMessageBox.warning(self, 'RGB-Farbe', 'Bitte den Farbwert als #RRGGBB eingeben.'); return
        name = '#' + value; self.data['colors'][name] = value; self.persist()
        for widget in (self.foreground, self.background):
            if widget.findData(value) < 0: widget.addItem(name, value)
        box.setCurrentIndex(box.findData(value)); self.apply_color(box, background)

    def apply_color(self, box, background):
        value = box.currentData()
        if value:
            command = r'\colorbox[HTML]{' if background else r'\textcolor[HTML]{'
            self.visual.wrap_selection(command + value + '}{', '}')

    def apply_size(self):
        size = self.size.value()
        self.visual.wrap_selection('{\\fontsize{' + f'{size:g}' + 'pt}{' + f'{size*1.2:g}' + 'pt}\\selectfont ', '}')

    def update_styles(self):
        self.styles.blockSignals(True); self.styles.clear(); self.styles.addItem('Formatvorlage wählen', None)
        for name in HEADINGS: self.styles.addItem(name, ('builtin', name))
        for name in sorted(self.data['styles'], key=str.casefold): self.styles.addItem(name, ('custom', name))
        self.styles.blockSignals(False)

    def save_style(self):
        name, ok = QInputDialog.getText(self, 'Formatvorlage speichern', 'Name der Formatvorlage:')
        name = name.strip()
        if not ok or not name: return
        if name in HEADINGS:
            QMessageBox.warning(self, 'Formatvorlage', 'Bitte einen anderen Namen wählen.'); return
        self.data['styles'][name] = {'font': self.font.currentText(), 'size': self.size.value(),
            'bold': self.bold.isChecked(), 'italic': self.italic.isChecked(),
            'foreground': self.foreground.currentData() or '', 'background': self.background.currentData() or ''}
        self.persist(); self.update_styles(); self.styles.setCurrentIndex(self.styles.findText(name))

    def apply_selected_style(self, _index):
        choice = self.styles.currentData()
        if not choice: return
        if choice[0] == 'builtin': self.visual.wrap_selection(HEADINGS[choice[1]], '}'); return
        try: before, after = style_wrapper(self.data['styles'][choice[1]])
        except (KeyError, TypeError, ValueError):
            QMessageBox.warning(self, 'Formatvorlage', 'Diese Formatvorlage ist ungültig.'); return
        self.visual.wrap_selection(before, after)
