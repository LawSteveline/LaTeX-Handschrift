"""Page layout configuration stored in the project's LaTeX source."""
import json
import re

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel, QLineEdit

PREFIX = '% FORMELBLATT_LAYOUT '


def read_layout(source):
    for line in source.splitlines():
        if line.startswith(PREFIX):
            try:
                value = json.loads(line[len(PREFIX):])
                if isinstance(value, dict): return value
            except (ValueError, TypeError):
                pass
    return None


def write_layout(source, layout):
    rest = '\n'.join(line for line in source.split('\n') if not line.startswith(PREFIX))
    return PREFIX + json.dumps(layout, ensure_ascii=False, separators=(',', ':')) + '\n' + rest


def escape_label(text):
    specials = {'\\': r'\textbackslash{}', '{': r'\{', '}': r'\}', '%': r'\%', '#': r'\#', '&': r'\&', '_': r'\_', '$': r'\$', '~': r'\textasciitilde{}', '^': r'\textasciicircum{}'}
    parts = re.split(r'(\{Seite\}|\{Datum\})', text)
    return ''.join(r'\thepage' if part == '{Seite}' else r'\today' if part == '{Datum}' else ''.join(specials.get(c, c) for c in part) for part in parts)


def layout_tex(layout, text_transform=None):
    if not layout: return '', ''
    paper = layout.get('paper', 'a4paper')
    if paper not in ('a4paper', 'a5paper', 'letterpaper'): raise ValueError('Ungültiges Papierformat')
    margins = {side: float(layout.get('margin_' + side + '_mm', layout.get('margin_mm', 20))) for side in ('top', 'bottom', 'left', 'right')}
    if any(not 5 <= value <= 60 for value in margins.values()): raise ValueError('Ungültiger Seitenrand')
    head = escape_label(str(layout.get('header', ''))[:300])
    foot = escape_label(str(layout.get('footer', ''))[:300])
    if text_transform:
        head, foot = text_transform(head), text_transform(foot)
    geometry = r'\geometry{' + paper + ',' + ','.join(side + '=' + str(value) + 'mm' for side, value in margins.items()) + '}'
    preamble = r'\usepackage{fancyhdr}' + '\n' + geometry + '\n'
    background = layout.get('background', 'none')
    if background not in ('none', 'grid', 'ruled', 'dots'): raise ValueError('Ungültiger Hintergrund')
    if background != 'none':
        marks = {'grid': r'\draw[step=5mm,gray!25,very thin] (current page.south west) grid (current page.north east);',
                 'ruled': r'\foreach \y in {0,5,...,300} \draw[gray!25,very thin] ([yshift=\y mm]current page.south west) -- ([yshift=\y mm]current page.south east);',
                 'dots': r'\foreach \x in {0,5,...,215} \foreach \y in {0,5,...,300} \fill[gray!35] ([shift={(\x mm,\y mm)}]current page.south west) circle (0.25pt);'}[background]
        preamble += r'\AddToShipoutPictureBG{\begin{tikzpicture}[remember picture,overlay]\clip (current page.south west) rectangle (current page.north east);' + marks + r'\end{tikzpicture}}' + '\n'
    # Keep the footer baseline inside the paper even with very narrow margins.
    footskip = max(4.3, min(10., margins['bottom'] - 3.))
    if foot and margins['bottom'] < 10:
        # fancyhdr requires a minimum footskip; lift a smaller footer inside
        # the physical sheet instead of allowing that minimum to clip it.
        lift = (10. - margins['bottom']) * .4
        foot = r'\smash{\raisebox{' + f'{lift:g}' + r'mm}{\fontsize{8}{9}\selectfont ' + foot + r'}}'
    fields = r'\fancyhf{}\fancyhead[C]{' + head + r'}\fancyfoot[C]{' + foot + r'}\renewcommand{\headrulewidth}{0pt}\renewcommand{\footrulewidth}{0pt}'
    setup = r'\setlength{\footskip}{' + f'{footskip:g}' + r'mm}\fancypagestyle{plain}{' + fields + r'}\pagestyle{fancy}' + fields
    return preamble, setup


class PageLayoutDialog(QDialog):
    def __init__(self, parent, current):
        super().__init__(parent)
        self.setWindowTitle('Seitenformat, Kopf- und Fußzeile')
        form = QFormLayout(self); current = current or {}
        self.paper = QComboBox(); self.paper.addItem('DIN A4', 'a4paper'); self.paper.addItem('DIN A5', 'a5paper'); self.paper.addItem('US Letter', 'letterpaper')
        self.paper.setCurrentIndex(max(0, self.paper.findData(current.get('paper', 'a4paper'))))
        self.margin = QDoubleSpinBox(); self.margin.setRange(5, 60); self.margin.setDecimals(1); self.margin.setSuffix(' mm'); self.margin.setValue(float(current.get('margin_mm', 20)))
        self.header = QLineEdit(str(current.get('header', ''))); self.footer = QLineEdit(str(current.get('footer', '')))
        form.addRow('Papierformat', self.paper); form.addRow('Seitenrand', self.margin)
        form.addRow('Kopfzeile', self.header); form.addRow('Fußzeile', self.footer)
        form.addRow(QLabel('Platzhalter: {Seite} für die Seitenzahl, {Datum} für das Tagesdatum.'))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); form.addRow(buttons)

    def value(self):
        return {'paper': self.paper.currentData(), 'margin_mm': self.margin.value(), 'header': self.header.text(), 'footer': self.footer.text()}
