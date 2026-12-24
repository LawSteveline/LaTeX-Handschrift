import os
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX', '1')
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QPlainTextEdit
from visual_editor import VisualEditor, split_latex


class VisualBoxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for(self, condition):
        loop = QEventLoop()
        def check():
            if condition(): loop.quit()
            else: QTimer.singleShot(30, check)
        QTimer.singleShot(30, check); QTimer.singleShot(10000, loop.quit); loop.exec()
        self.assertTrue(condition())

    def test_box_preserves_nested_tex(self):
        source = r'vor \SheetBox{Hallo \textbf{Welt} $x$} danach'
        fragments = split_latex(source)
        self.assertEqual(''.join(f.text for f in fragments), source)
        self.assertEqual(sum(f.kind == 'box_open' for f in fragments), 1)
        self.assertTrue(any(f.text == 'Welt' and f.style == 'bold' for f in fragments))
        self.assertTrue(any(f.kind == 'math' for f in fragments))

    def test_selected_text_is_editable_in_box(self):
        source = QPlainTextEdit(); source.setPlainText('eins zwei drei')
        editor = VisualEditor(source, Path(__file__).resolve().parents[1] / 'vendor' / 'mathlive')
        editor.show(); self.wait_for(lambda: editor.ready and bool(editor.fragments))
        editor.apply_wrap(0, 'eins zwei drei', editor.revision, r'\SheetBox{', '}', 5, 9)
        self.assertEqual(source.toPlainText(), r'eins \SheetBox{zwei} drei')
        self.wait_for(lambda: any(f.kind == 'box_open' for f in editor.fragments))
        result = []
        editor.view.page().runJavaScript("document.querySelector('.visual-box .text').textContent", result.append)
        self.wait_for(lambda: bool(result)); self.assertEqual(result[0], 'zwei')
        index = next(i for i, f in enumerate(editor.fragments) if f.text == 'zwei')
        editor.apply_fragment(index, 'zwei neu', editor.revision)
        self.assertEqual(source.toPlainText(), r'eins \SheetBox{zwei neu} drei')
        event = []
        editor.view.page().runJavaScript("document.dispatchEvent(new KeyboardEvent('keydown',{key:'z',ctrlKey:true,cancelable:true,bubbles:true}))", event.append)
        self.wait_for(lambda: source.toPlainText() == r'eins \SheetBox{zwei} drei')
        self.wait_for(lambda: bool(event)); self.assertFalse(event[0])
        editor.close()


if __name__ == '__main__': unittest.main()
