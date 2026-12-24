import unittest
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QWidget

from style_controls import StyleControls, style_wrapper
from visual_editor import split_latex


class StyleControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_custom_style_can_be_read_and_edited(self):
        before, after = style_wrapper({'font': 'Sans Serif', 'size': 13.5, 'bold': True,
                                       'italic': True, 'foreground': 'FF1199', 'background': 'FFEEDD'})
        source = before + 'Hallo' + after
        parts = split_latex(source)
        self.assertEqual(''.join(f.text for f in parts), source)
        text = next(f for f in parts if f.text == 'Hallo')
        self.assertEqual(text.kind, 'text')
        for token in ('sans', 'pt-13.5', 'bold', 'italic', 'fg-FF1199', 'bg-FFEEDD'):
            self.assertIn(token, text.style.split())
        self.assertFalse(any(f.kind == 'protected' for f in parts))

    def test_invalid_user_values_are_rejected(self):
        with self.assertRaises(ValueError): style_wrapper({'foreground': 'not-valid'})
        with self.assertRaises(ValueError): style_wrapper({'size': 300})

    def test_sheet_styles_are_inherited_by_text_and_math(self):
        parts = split_latex(r'\SheetColor{red}{\SheetBold{Rot} und \SheetColor{blue}{Blau}} \SheetBox{\textit{Kasten}} \SheetFormula{$x$}')
        def fragment(value): return next(f for f in parts if f.text == value)
        self.assertIn('fg-FF0000', fragment('Rot').style.split())
        self.assertIn('bold', fragment('Rot').style.split())
        self.assertEqual([x for x in fragment('Blau').style.split() if x.startswith('fg-')], ['fg-FF0000', 'fg-0000FF'])
        self.assertIn('framed', fragment('Kasten').style.split())
        self.assertIn('italic', fragment('Kasten').style.split())
        self.assertIn('framed', fragment('$x$').style.split())

    def test_custom_rgb_and_styles_are_saved_and_restored(self):
        class FakeVisual(QWidget):
            def __init__(self): super().__init__(); self.calls = []
            def wrap_selection(self, before, after): self.calls.append((before, after))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'styles.json'; visual = FakeVisual()
            controls = StyleControls(visual, path)
            self.assertEqual(controls.foreground.currentData(), '000000')
            self.assertEqual(controls.background.currentData(), 'FFFFFF')
            controls.foreground.setEditText('#123ABC')
            controls.custom_color(controls.foreground, False)
            self.assertEqual(visual.calls[-1], (r'\textcolor[HTML]{123ABC}{', '}'))
            controls.size.setValue(13.5); controls.bold.setChecked(True)
            with patch('style_controls.QInputDialog.getText', return_value=('Meine Vorlage', True)):
                controls.save_style()
            restored = StyleControls(visual, path)
            restored.styles.setCurrentIndex(restored.styles.findText('Meine Vorlage'))
            restored.apply_selected_style(restored.styles.currentIndex())
            self.assertIn(r'\textcolor[HTML]{123ABC}{', visual.calls[-1][0])
            self.assertIn(r'\textbf{', visual.calls[-1][0])
            self.assertIn(r'\fontsize{13.5pt}{16.2pt}', visual.calls[-1][0])


if __name__ == '__main__': unittest.main()
