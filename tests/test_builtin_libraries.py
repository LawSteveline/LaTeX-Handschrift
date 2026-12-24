import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from latex_tools import declaration_lines, load_libraries

ROOT = Path(__file__).resolve().parents[1]


class BuiltinLibraryTests(unittest.TestCase):
    def test_graphical_icons_and_custom_labels(self):
        from PySide6.QtWidgets import QApplication, QMainWindow, QPlainTextEdit, QTabWidget, QToolButton
        from latex_library_ui import LibraryManager
        app = QApplication.instance() or QApplication([])
        owner = QMainWindow(); source = QPlainTextEdit(); ribbon = QTabWidget()
        manager = LibraryManager(owner, source, ROOT / 'tool_libraries'); manager.mount(ribbon)
        self.assertGreaterEqual(len(manager.libraries), 4)
        self.assertTrue(all(tool.icon != 'generic' for lib in manager.libraries for tool in lib.tools if tool.id in ('kraft', 'widerstand', 'tabelle2')))
        button = next(b for b in ribbon.findChildren(QToolButton) if b.text() == 'Kasten mit Text')
        self.assertFalse(button.icon().isNull())
        manager.label_input.setText('Testbezeichnung'); button.click()
        self.assertIn('Testbezeichnung', source.toPlainText())
        source.undo(); self.assertEqual(source.toPlainText(), '')
        ribbon.close(); owner.close()

    def test_mindmap_button_opens_graphical_editor(self):
        from PySide6.QtWidgets import QApplication, QMainWindow, QPlainTextEdit, QTabWidget
        from diagram_editor import DiagramEditor
        from latex_library_ui import LibraryManager
        app = QApplication.instance() or QApplication([])
        owner = QMainWindow(); source = QPlainTextEdit(); ribbon = QTabWidget()
        owner.sketch_editor = DiagramEditor(); owner.open_sketch_editor = lambda: True
        manager = LibraryManager(owner, source, ROOT / 'tool_libraries'); manager.mount(ribbon)
        manager.combo.setCurrentIndex(manager.combo.findData('mindmap'))
        manager.label_input.setText('Projekt')
        button = next(manager.buttons.itemAt(i).widget() for i in range(manager.buttons.count()) if manager.buttons.itemAt(i).widget() and manager.buttons.itemAt(i).widget().text() == 'Mindmap')
        button.click()
        self.assertEqual(len(owner.sketch_editor.components), 1)
        self.assertEqual(owner.sketch_editor.components[0].label, 'Projekt')
        self.assertEqual(source.toPlainText(), '')
        owner.sketch_editor.close(); ribbon.close(); owner.close()

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_all_builtins_compile_in_both_modes(self):
        from main import make_document
        libraries, errors = load_libraries(ROOT / 'tool_libraries')
        self.assertFalse(errors)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            for library in libraries:
                source = '\n\n'.join(tool.make_text('') for tool in library.tools) + '\n' + declaration_lines(library, '')
                for handwriting in (False, True):
                    with self.subTest(library=library.id, handwriting=handwriting):
                        (path / 'test.tex').write_text(make_document(source, handwriting, path), encoding='utf-8')
                        result = subprocess.run(['lualatex', '-interaction=nonstopmode', '-halt-on-error', 'test.tex'], cwd=path, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                        self.assertEqual(result.returncode, 0, result.stdout.decode(errors='replace')[-4000:])


if __name__ == '__main__': unittest.main()
