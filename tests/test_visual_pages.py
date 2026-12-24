import os
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX', '1')
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QPlainTextEdit
from visual_editor import VisualEditor, split_latex


class VisualPagesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def wait_for(self, condition):
        loop = QEventLoop()
        def check():
            if condition(): loop.quit()
            else: QTimer.singleShot(30, check)
        QTimer.singleShot(30, check); QTimer.singleShot(10000, loop.quit); loop.exec()
        self.assertTrue(condition())

    def make_editor(self, text):
        source = QPlainTextEdit(); source.setPlainText(text)
        editor = VisualEditor(source, Path(__file__).resolve().parents[1] / 'vendor' / 'mathlive')
        editor.show(); self.wait_for(lambda: editor.ready and bool(editor.fragments))
        return source, editor

    def js(self, editor, code):
        result = []; editor.view.page().runJavaScript(code, result.append)
        self.wait_for(lambda: len(result) > 0)
        return result[0]

    def test_page_breaks_roundtrip_and_render(self):
        text = 'Erste\n\\SheetPage\nZweite\n\\newpage\nDritte'
        fragments = split_latex(text)
        self.assertEqual(''.join(f.text for f in fragments), text)
        self.assertEqual([f.text for f in fragments if f.kind == 'page_break'], [r'\SheetPage', r'\newpage'])
        self.assertFalse(any(f.kind == 'page_break' for f in split_latex('% \\SheetPage\nText')))
        empty_page = split_latex('\\SheetPage\nText')
        self.assertEqual(empty_page[0].kind, 'text')
        self.assertEqual(empty_page[0].text, '')
        circuit = split_latex(r'\begin{circuitikz}\draw (0,0) to[R] (2,0);\end{circuitikz}')
        self.assertEqual(circuit[0].kind, 'protected')
        source, editor = self.make_editor(text)
        self.assertEqual(self.js(editor, "document.querySelectorAll('.page').length"), 3)
        self.assertEqual(self.js(editor, "document.querySelectorAll('.page-break-label').length"), 2)
        anchors = []; editor.scrollAnchorChanged.connect(lambda page, x, y: anchors.append((page, x, y)))
        editor.resize(400, 300)
        self.js(editor, 'window.scrollTo(0, document.body.scrollHeight); true')
        self.wait_for(lambda: bool(anchors))
        self.assertEqual(anchors[-1][0], 2)
        self.js(editor, 'window.applyScrollAnchor([0, 0.5, 0.5]); true')
        self.assertLess(self.js(editor, 'window.scrollY'), self.js(editor, 'document.body.scrollHeight / 2'))
        editor.close()

    def test_delete_selected_fragments_and_preserve_protected(self):
        source, editor = self.make_editor(r'Alpha \textbf{Beta} Gamma')
        result = self.js(editor, """(()=>{let s=document.querySelectorAll('.text'); let r=document.createRange(); r.setStart(s[0].firstChild,2); r.setEnd(s[2].firstChild,3); let sel=window.getSelection();sel.removeAllRanges();sel.addRange(r);return document.dispatchEvent(new KeyboardEvent('keydown',{key:'Delete',bubbles:true,cancelable:true}));})()""")
        self.assertFalse(result)
        self.wait_for(lambda: source.toPlainText() == 'Almma')
        source.undo(); self.wait_for(lambda: source.toPlainText() == r'Alpha \textbf{Beta} Gamma')
        editor.refresh_from_source()
        source.setPlainText('Links $x$ Rechts'); editor.refresh_from_source()
        first = next(i for i, f in enumerate(editor.fragments) if f.kind == 'text')
        last = max(i for i, f in enumerate(editor.fragments) if f.kind == 'text')
        editor.delete_range(first, 1, last, 2, editor.revision)
        self.assertEqual(source.toPlainText(), 'Lechts')
        source.setPlainText(r'Links \eigenerBefehl{x} Rechts'); editor.refresh_from_source()
        first = next(i for i, f in enumerate(editor.fragments) if f.kind == 'text')
        last = max(i for i, f in enumerate(editor.fragments) if f.kind == 'text')
        editor.delete_range(first, 1, last, 2, editor.revision)
        self.assertEqual(source.toPlainText(), r'Links \eigenerBefehl{x} Rechts')
        self.assertFalse(editor.notice.isHidden())
        editor.close()

    def test_table_requires_two_keypresses_and_undo(self):
        text = r'Vor \begin{tabular}{c}A\end{tabular}Nach'
        source, editor = self.make_editor(text)
        index = next(i for i, f in enumerate(editor.fragments) if f.kind == 'protected')
        editor.delete_protected(index, editor.revision)
        self.assertEqual(source.toPlainText(), text)
        editor.delete_protected(index, editor.revision)
        self.assertEqual(source.toPlainText(), 'Vor Nach')
        source.undo(); self.assertEqual(source.toPlainText(), text)
        editor.close()

    def test_backspace_after_table_uses_two_presses(self):
        text = r'Vor \begin{tabular}{c}A\end{tabular}Nach'
        source, editor = self.make_editor(text)
        code = """(()=>{let s=Array.from(document.querySelectorAll('.text')).find(n=>n.textContent==='Nach'); let r=document.createRange();r.setStart(s.firstChild,0);r.collapse(true);let sel=window.getSelection();sel.removeAllRanges();sel.addRange(r);return document.dispatchEvent(new KeyboardEvent('keydown',{key:'Backspace',bubbles:true,cancelable:true}));})()"""
        self.assertFalse(self.js(editor, code))
        self.wait_for(lambda: editor.pending_deletion is not None)
        self.assertEqual(source.toPlainText(), text)
        self.assertFalse(self.js(editor, code))
        self.wait_for(lambda: source.toPlainText() == 'Vor Nach')
        editor.close()

    def test_selected_complete_block_is_removed(self):
        text = r'Vor \begin{SheetBlock}{a}{0}{0}{92}{20}Inhalt\end{SheetBlock} Nach'
        source, editor = self.make_editor(text)
        first = next(i for i, f in enumerate(editor.fragments) if f.kind == 'text')
        last = max(i for i, f in enumerate(editor.fragments) if f.kind == 'text')
        editor.delete_range(first, 4, last, 0, editor.revision)
        self.assertEqual(source.toPlainText(), 'Vor  Nach')
        editor.close()


if __name__ == '__main__': unittest.main()
