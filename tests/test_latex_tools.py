import json
import tempfile
import unittest
import os
from pathlib import Path
from latex_tools import load_library, load_libraries, declaration_lines, extra_preamble


class LatexToolTests(unittest.TestCase):
    def test_builtin_and_selection(self):
        library = load_library(Path(__file__).resolve().parents[1] / 'tool_libraries' / 'tikz_grundlagen.json')
        self.assertEqual(library.id, 'tikz_grundlagen')
        self.assertIn('Mein Text', library.tools[1].make_text('Mein Text'))
        self.assertIn('Text', library.tools[1].make_text(''))

    def test_validation_and_preamble(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test.json'
            obj = {'id':'test', 'name':'Test', 'pakete':['circuitikz'], 'tikz_bibliotheken':['arrows.meta'], 'werkzeuge':[{'id':'x', 'name':'X', 'vorlage':'{{auswahl}}'}]}
            path.write_text(json.dumps(obj), encoding='utf-8')
            library = load_library(path)
            marker = declaration_lines(library, '')
            self.assertEqual(declaration_lines(library, marker), '')
            self.assertIn('\\@ifpackageloaded{circuitikz}{}{\\usepackage{circuitikz}}', extra_preamble(marker))
            self.assertIn('\\usetikzlibrary{arrows.meta}', extra_preamble(marker))
            obj['pakete'] = ['x}\n\\input{evil']
            path.write_text(json.dumps(obj), encoding='utf-8')
            self.assertEqual(len(load_libraries(Path(directory))[1]), 1)

    def test_ui_insertion_and_undo(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QMainWindow, QPlainTextEdit, QTabWidget
        from PySide6.QtGui import QTextCursor
        from latex_library_ui import LibraryManager
        app = QApplication.instance() or QApplication([])
        window = QMainWindow(); source = QPlainTextEdit()
        manager = LibraryManager(window, source, Path(__file__).resolve().parents[1] / 'tool_libraries')
        ribbon = QTabWidget(); manager.mount(ribbon)
        self.assertEqual(ribbon.tabText(0), 'Bibliotheken')
        source.setPlainText('Mein Text')
        cursor = source.textCursor(); cursor.select(QTextCursor.Document); source.setTextCursor(cursor)
        manager.insert_tool(manager.libraries[0], manager.libraries[0].tools[1])
        self.assertIn('Mein Text', source.toPlainText())
        self.assertIn('\\node[draw', source.toPlainText())
        self.assertIn('% FORMELBLATT-BIBLIOTHEK: tikz_grundlagen', source.toPlainText())
        source.undo()
        self.assertEqual(source.toPlainText(), 'Mein Text')
        ribbon.close(); window.close()

    def test_preamble_is_added_in_both_document_modes(self):
        import main
        marker = '\n% FORMELBLATT-PAKET: xcolor\n'
        for source in ('Ein Text' + marker,
                       '\\documentclass{article}\n\\usepackage[dvipsnames]{xcolor}\n\\begin{document}\nText\n\\end{document}' + marker):
            generated = main.make_document(source, False, Path('.'))
            self.assertIn('\\@ifpackageloaded{xcolor}{}{\\usepackage{xcolor}}', generated)
            self.assertLess(generated.index('\\@ifpackageloaded{xcolor}'), generated.index('\\begin{document}'))


if __name__ == '__main__': unittest.main()
