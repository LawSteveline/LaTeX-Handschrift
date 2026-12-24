import os
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QPlainTextEdit
from visual_editor import VisualEditor, split_latex, escape_text, unescape_text


class VisualEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for(self, predicate, timeout=15000):
        loop = QEventLoop()
        def check():
            if predicate(): loop.quit()
            else: QTimer.singleShot(30, check)
        QTimer.singleShot(30, check)
        QTimer.singleShot(timeout, loop.quit)
        loop.exec()
        self.assertTrue(predicate())

    def test_roundtrip_protected_and_formatted(self):
        source = "Hallo \\textbf{Welt} $x^2$\\n\\begin{tikzpicture}\\draw (0,0)--(1,1);\\end{tikzpicture}"
        parts = split_latex(source)
        self.assertEqual(''.join(p.text for p in parts), source)
        self.assertIn(('Welt', 'text', 'bold'), [(p.text, p.kind, p.style) for p in parts])
        self.assertTrue(any(p.kind == 'protected' and 'tikzpicture' in p.text for p in parts))
        self.assertEqual(split_latex(r'$\eigenerBefehl{x}$')[0].kind, 'protected')
        self.assertTrue(any(p.style == 'pt-13.5' and p.text == 'Text' for p in split_latex(r'{\fontsize{13.5pt}{16.2pt}\selectfont Text}')))

    def test_internal_markers_are_hidden_but_preserved(self):
        source = 'Text\n% FORMELBLATT-BIBLIOTHEK: mindmap\n% FORMELBLATT-TIKZ: mindmap\n% FORMELBLATT-PAKET: circuitikz\n'
        parts = split_latex(source)
        self.assertEqual(''.join(f.text for f in parts), source)
        self.assertEqual(sum(f.kind == 'hidden' and 'FORMELBLATT-' in f.text for f in parts), 3)

    def test_example_blocks_are_presented_without_latex_tokens(self):
        source = (Path(__file__).resolve().parents[1] / 'Beispiel_Testprojekt.tex').read_text(encoding='utf-8')
        parts = split_latex(source)
        self.assertEqual(''.join(f.text for f in parts), source)
        self.assertEqual(sum(f.kind == 'sheet_open' for f in parts), 8)
        self.assertTrue(any(f.kind == 'style_open' and f.style == 'red' for f in parts))
        self.assertTrue(any(f.kind == 'style_open' and f.style == 'formula' for f in parts))
        self.assertFalse(any(f.kind == 'protected' and 'tikzpicture' not in f.text for f in parts))

    def test_selected_text_updates_format_controls(self):
        value = r'\SheetColor{red}{Rot} \SheetColor{blue}{Blau} \SheetBox{\textbf{Kasten}}'
        source = QPlainTextEdit(); source.setPlainText(value)
        editor = VisualEditor(source, Path(__file__).resolve().parents[1] / 'vendor' / 'mathlive'); editor.show()
        self.wait_for(lambda: editor.ready and bool(editor.fragments))
        def locate(text):
            index = next(i for i, f in enumerate(editor.fragments) if f.kind == 'text' and f.text == text)
            editor.bridge.locate(index, 0, editor.revision)
        locate('Rot'); self.assertEqual(editor.style_controls.foreground.currentData(), 'FF0000')
        locate('Blau'); self.assertEqual(editor.style_controls.foreground.currentData(), '0000FF')
        locate('Kasten'); self.assertEqual(editor.style_controls.foreground.currentData(), '000000')
        self.assertTrue(editor.style_controls.bold.isChecked()); self.assertTrue(editor.style_controls.frame.isChecked())
        self.assertEqual(source.toPlainText(), value); editor.close()

    def test_text_special_characters_roundtrip(self):
        value = r'50% & Preis_1 # $ {x} ~ ^ \ Ende'
        encoded = escape_text(value)
        self.assertEqual(unescape_text(encoded), value)
        fragments = split_latex(encoded)
        self.assertEqual(len(fragments), 1)
        self.assertEqual(unescape_text(fragments[0].text), value)
        self.assertEqual(escape_text('erste\nzweite'), 'erste\\mbox{}\\\\\nzweite')
        self.assertEqual(unescape_text(escape_text('erste\nzweite')), 'erste\nzweite')

    def test_saved_sketch_is_atomic_and_uses_vector_preview(self):
        import shutil
        if not shutil.which('lualatex'): self.skipTest('LuaLaTeX fehlt')
        from sketch_document import make_block
        from diagram_editor import sketch_latex
        state = {'version': 1, 'nodes': [['mass', 'm', 80, 80, 0, 1], ['spring', 'c', 200, 80, 0, 1]], 'edges': [[0, 1, 1, -1, '', 0, 0, 'solid']]}
        code, _ = sketch_latex(state['nodes'], state['edges']); _, block = make_block(state, code)
        source_text = block + 'Text'
        parts = split_latex(source_text)
        self.assertEqual(''.join(f.text for f in parts), source_text)
        self.assertEqual([f.kind for f in parts], ['sketch', 'text'])
        source = QPlainTextEdit(); source.setPlainText(source_text)
        editor = VisualEditor(source, Path(__file__).resolve().parents[1] / 'vendor' / 'mathlive'); editor.show()
        self.wait_for(lambda: editor.ready and bool(editor.fragments))
        self.wait_for(lambda: bool(editor.preview_cache), timeout=30000)
        self.assertTrue(next(iter(editor.preview_cache.values())).startswith('data:image/svg+xml;base64,'))
        result = []
        editor.view.page().runJavaScript("JSON.stringify([document.querySelectorAll('.sketch-preview').length,document.querySelector('.sketch-preview img').src.startsWith('data:image/svg+xml'),document.querySelector('.sketch-preview textarea').value.includes('FORMELBLATT-SKIZZE')])", result.append)
        self.wait_for(lambda: bool(result)); self.assertEqual(result[0], '[1,true,false]')
        editor.view.page().runJavaScript("document.querySelector('.sketch-preview').click()")
        shown = []
        editor.view.page().runJavaScript("document.querySelector('.sketch-preview').classList.contains('editing')", shown.append)
        self.wait_for(lambda: bool(shown)); self.assertTrue(shown[0])
        editor.view.page().runJavaScript("let area=document.querySelector('.sketch-preview textarea'); area.focus(); area.value=area.value.replace('{m}', '{q}'); area.dispatchEvent(new Event('input',{bubbles:true}));")
        self.wait_for(lambda: '{q}' in source.toPlainText())
        from sketch_document import find_blocks
        self.assertFalse(find_blocks(source.toPlainText())[0][4])
        editor.view.page().runJavaScript("document.querySelector('.sketch-preview textarea').blur()")
        self.wait_for(lambda: len(editor.preview_cache) >= 2, timeout=30000)
        status = []
        editor.view.page().runJavaScript("document.querySelector('.sketch-preview').classList.contains('editing')", status.append)
        self.wait_for(lambda: bool(status)); self.assertFalse(status[0])
        editor.view.page().runJavaScript("document.querySelector('.sketch-preview').click(); let bad=document.querySelector('.sketch-preview textarea'); bad.focus(); bad.value=bad.value.replace('\\\\end{tikzpicture}', ''); bad.dispatchEvent(new Event('input',{bubbles:true})); bad.blur();")
        self.wait_for(lambda: len(editor.preview_cache) >= 3, timeout=30000)
        status.clear(); editor.view.page().runJavaScript("document.querySelector('.sketch-preview').classList.contains('editing')", status.append)
        self.wait_for(lambda: bool(status)); self.assertTrue(status[0])
        self.assertTrue(source.toPlainText().endswith('Text'))
        editor.view.page().runJavaScript("let fixed=document.querySelector('.sketch-preview textarea'); fixed.focus(); fixed.value += '\\\\end{tikzpicture}\\n'; fixed.dispatchEvent(new Event('input',{bubbles:true})); fixed.blur();")
        self.wait_for(lambda: len(editor.preview_cache) >= 4, timeout=30000)
        status.clear(); editor.view.page().runJavaScript("document.querySelector('.sketch-preview').classList.contains('editing')", status.append)
        self.wait_for(lambda: bool(status)); self.assertFalse(status[0])
        plain = r'\begin{tikzpicture}\draw (0,0) -- (1,1);\end{tikzpicture}'
        source.setPlainText(plain); self.wait_for(lambda: editor.source_digest == __import__('hashlib').sha256(plain.encode()).hexdigest())
        self.wait_for(lambda: len(editor.preview_cache) >= 5, timeout=30000)
        self.assertTrue(any(value for value in editor.preview_cache.values()))
        from sketch_preview import sketch_body
        self.assertIsNone(sketch_body(r'\begin{tikzpicture}\input{secret}\end{tikzpicture}'))
        editor.close()

    def test_alignment_and_format_status_in_editor(self):
        value = r'\begin{center}\textbf{\textit{Hallo}}\end{center}'
        fragments = split_latex(value)
        self.assertEqual(''.join(f.text for f in fragments), value)
        part = next(f for f in fragments if f.text == 'Hallo')
        self.assertTrue({'align-center', 'bold', 'italic'}.issubset(set(part.style.split())))
        source = QPlainTextEdit(); source.setPlainText(value)
        editor = VisualEditor(source, Path(__file__).resolve().parents[1] / 'vendor' / 'mathlive'); editor.show()
        self.wait_for(lambda: editor.ready and bool(editor.fragments))
        index = next(i for i, f in enumerate(editor.fragments) if f.text == 'Hallo')
        editor.locate_source(index, 1, editor.revision)
        self.assertTrue(editor.style_controls.bold.isChecked()); self.assertTrue(editor.style_controls.italic.isChecked())
        self.assertTrue(editor.style_controls.alignment_buttons['center'].isChecked())
        self.assertFalse(editor.style_controls.alignment_buttons['flushright'].isChecked())
        result = []
        editor.view.page().runJavaScript("getComputedStyle(document.querySelector('.text').parentElement).textAlign", result.append)
        self.wait_for(lambda: bool(result)); self.assertEqual(result[0], 'center')
        editor.close()

    def test_browser_and_bidirectional_edits(self):
        source = QPlainTextEdit(); source.setPlainText('Hallo $x^2$.')
        editor = VisualEditor(source, Path(__file__).resolve().parents[1] / 'vendor' / 'mathlive')
        editor.show()
        self.wait_for(lambda: editor.ready and bool(editor.fragments))
        result = []
        editor.view.page().runJavaScript("JSON.stringify([document.querySelectorAll('math-field').length, !!customElements.get('math-field')])", result.append)
        self.wait_for(lambda: bool(result))
        self.assertEqual(result[0], '[1,true]')
        options = []
        editor.view.page().runJavaScript("JSON.stringify((()=>{const m=document.querySelector('math-field'); return {shortcuts:Object.values(m.inlineShortcuts).filter(Boolean).length, smartFence:m.smartFence, keys:m.keybindings.map(x=>x.key)}})())", options.append)
        self.wait_for(lambda: bool(options))
        import json
        options = json.loads(options[0])
        self.assertEqual(options['shortcuts'], 0)
        self.assertFalse(options['smartFence'])
        self.assertNotIn('/', options['keys'])
        self.assertNotIn('alt+p', options['keys'])
        self.assertIn('[Backspace]', options['keys'])
        text_index = next(i for i, f in enumerate(editor.fragments) if f.kind == 'text')
        editor.bridge.locate(text_index, 3, editor.revision)
        self.assertEqual(source.textCursor().position(), 3)
        self.assertTrue(source.extraSelections())
        located = []
        editor.view.page().runJavaScript("window.locateFragment(" + str(text_index) + "); document.querySelector('.linked-fragment').dataset.fragment", located.append)
        self.wait_for(lambda: bool(located))
        self.assertEqual(located[0], str(text_index))
        cursor = source.textCursor(); cursor.setPosition(7); source.setTextCursor(cursor)
        with patch.object(source, 'hasFocus', return_value=True):
            editor.locate_visual()
        located.clear()
        editor.view.page().runJavaScript("document.querySelector('.linked-fragment').dataset.fragment", located.append)
        self.wait_for(lambda: bool(located))
        self.assertEqual(located[0], str(next(i for i, f in enumerate(editor.fragments) if f.kind == 'math')))
        math_index = next(i for i, f in enumerate(editor.fragments) if f.kind == 'math')
        editor.apply_fragment(math_index, r'\frac{1}{\placeholder{}}', editor.revision)
        self.assertEqual(source.toPlainText(), 'Hallo $x^2$.')
        self.assertFalse(editor.notice.isHidden())
        index = next(i for i, f in enumerate(editor.fragments) if f.kind == 'text')
        editor.apply_fragment(index, 'Guten Tag ', editor.revision)
        self.assertEqual(source.toPlainText(), 'Guten Tag $x^2$.')
        self.assertFalse(editor.timer.isActive(), 'Visuelle Eingaben dürfen die Ansicht nicht neu aufbauen')
        editor.apply_wrap(index, 'Guten Tag ', editor.revision, r'\textbf{', '}', 0, 5)
        self.assertEqual(source.toPlainText(), r'\textbf{Guten} Tag $x^2$.')
        self.wait_for(lambda: any(f.style == 'bold' for f in editor.fragments))
        bold_index = next(i for i, f in enumerate(editor.fragments) if f.style == 'bold')
        editor.locate_source(bold_index, 0, editor.revision)
        self.assertTrue(editor.style_controls.bold.isChecked())
        editor.apply_wrap(bold_index, 'Guten', editor.revision, r'\textbf{', '}', 0, 5)
        self.assertEqual(source.toPlainText(), 'Guten Tag $x^2$.')
        source.undo(); self.wait_for(lambda: source.toPlainText() == r'\textbf{Guten} Tag $x^2$.')
        editor.refresh_from_source(); bold_index = next(i for i, f in enumerate(editor.fragments) if f.style == 'bold')
        editor.apply_fragment(bold_index, '', editor.revision)
        self.assertEqual(source.toPlainText(), ' Tag $x^2$.')
        source.setPlainText('Neue Quelle $y$.')
        self.wait_for(lambda: any('Neue Quelle' in f.text for f in editor.fragments))
        editor.view.page().runJavaScript("let s=document.querySelector('.text'); s.innerText='Direkt '; s.dispatchEvent(new Event('input',{bubbles:true}));")
        self.wait_for(lambda: source.toPlainText().startswith('Direkt '))
        editor.view.page().runJavaScript("let m=document.querySelector('math-field'); m.value='z^2'; m.dispatchEvent(new Event('input',{bubbles:true}));")
        self.wait_for(lambda: 'z^2' in source.toPlainText())
        editor.view.page().runJavaScript("let t=document.querySelector('.text'); t.innerText='50% & x_1'; t.dispatchEvent(new Event('input',{bubbles:true}));")
        self.wait_for(lambda: source.toPlainText().startswith(r'50\% \& x\_1'))
        editor.close()

    def test_visual_dock_loads_from_main_window(self):
        import main
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(main, 'STATE_FILE', root / 'state'), patch.object(main, 'WORKSPACE_FILE', root / 'workspace'):
                window = main.MainWindow(); window.show()
                window.editor.setPlainText('Test $x$.')
                window.visual_dock.show(); window.visual_dock.raise_()
                self.wait_for(lambda: window.visual_editor is not None and window.visual_editor.ready)
                self.assertTrue(any(f.kind == 'math' for f in window.visual_editor.fragments))
                tabs = [window.editor_ribbon.tabText(i) for i in range(window.editor_ribbon.count())]
                self.assertEqual(tabs, ['Datei', 'Aktualisieren', 'Start', 'Einfügen', 'Navigation', 'Format', 'Zeichnen', 'Schriftprofile', 'Ansicht', 'Bibliotheken'])
                for title in ('Datei', 'Start', 'Einfügen', 'Aktualisieren', 'Navigation', 'Schriftprofile', 'Ansicht'):
                    self.assertIn(title, tabs)
                self.assertGreaterEqual(window.editor_ribbon.indexOf(window.top_panel), 0)
                self.assertTrue(window.visual_editor.notice.isHidden())
                window.editor.setPlainText('\\section{Einleitung}\n\\subsection{Details}')
                window.update_outline()
                self.assertEqual(window.outline_list.count(), 2)
                with patch.object(window.visual_editor, 'locate_visual') as locate:
                    window.goto_outline(window.outline_list.item(1))
                    locate.assert_called_with(force=True)
                with patch.object(window.clean_view, 'pdf_data', b'pdf'), patch.object(window.clean_view, 'apply_anchor') as apply:
                    window.visual_editor.scrollAnchorChanged.emit(0, .4, .6)
                    apply.assert_called_with((0, .4, .6))
                window.page_header.setText('Kopf {Seite}'); window.page_margin.setValue(15); window.apply_page_panel()
                self.assertIn('FORMELBLATT_LAYOUT', window.editor.toPlainText())
                self.assertEqual(window.page_header.text(), 'Kopf {Seite}')
                from PySide6.QtWidgets import QToolButton
                buttons = window.page_panel.findChildren(QToolButton)
                numbers = [b for b in buttons if b.toolTip() == 'Automatische Seitenzahl einfügen']
                dates = [b for b in buttons if b.toolTip() == 'Aktuelles Datum beim Setzen einfügen']
                self.assertEqual((len(numbers), len(dates)), (2, 2))
                window.page_header.setText('Seite '); numbers[0].click(); dates[1].click()
                self.assertEqual(window.page_header.text(), 'Seite {Seite}')
                self.assertEqual(window.page_footer.text(), '{Datum}')
                window.apply_page_panel()
                self.assertIn('Seite {Seite}', window.editor.toPlainText())
                window.editor.setPlainText('abc'); window.editor.moveCursor(QTextCursor.End)
                window.editor.insertPlainText('d')
                undo_button = next(w for w in window.findChildren(__import__('PySide6.QtWidgets', fromlist=['QToolButton']).QToolButton) if w.toolTip().startswith('Rückgängig'))
                undo_button.click(); self.assertEqual(window.editor.toPlainText(), 'abc')
                window.editor.setPlainText('Rahmen'); cursor = window.editor.textCursor(); cursor.select(QTextCursor.Document); window.editor.setTextCursor(cursor)
                window._active_dock = window.source_dock; window.frame_selection()
                self.assertEqual(window.editor.toPlainText(), r'\SheetBox{Rahmen}')
                previous = window.editor.toPlainText()
                window.insert_sheet_block(r'\begin{SheetBlock}{b}{0}{0}{92}{45}x\end{SheetBlock}')
                self.assertEqual(window.editor.toPlainText(), previous)
                window.live_preview_check.setChecked(False)
                window.editor.document().setModified(False); window.close()
                self.assertFalse(window.live_preview_timer.isActive())
                self.assertFalse(window.outline_timer.isActive())
                self.assertFalse(window.visual_editor.timer.isActive())

if __name__ == '__main__': unittest.main()
