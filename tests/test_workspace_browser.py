import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QInputDialog
from workspace_browser import CsvTable, WorkspaceBrowser, calculate_cell, column_name


class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def test_formula_arithmetic_and_cycles(self):
        self.assertEqual([column_name(i) for i in (0, 25, 26, 27)], ['A', 'Z', 'AA', 'AB'])
        rows = [['2', '3', '=A1+B1*2'], ['=C1/2', '=B2', '']]
        self.assertEqual(calculate_cell(rows, 0, 2), 8)
        self.assertEqual(calculate_cell(rows, 1, 0), 4)
        with self.assertRaises(ValueError): calculate_cell(rows, 1, 1)
        with self.assertRaises((ValueError, SyntaxError)): calculate_cell([['=__import__("os")']], 0, 0)

    def test_nested_folder_and_csv_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); browser = WorkspaceBrowser(root)
            with patch.object(QInputDialog, 'getText', return_value=('Studium', True)):
                path = browser.create_named('Ordner', folder=True)
            self.assertEqual(path, root / 'Studium'); self.assertTrue(path.is_dir())
            table_file = path / 'Daten.csv'; table_file.write_text('a,b\n1,2\n', encoding='utf-8')
            table = CsvTable(table_file); self.assertEqual(table.table.item(1, 1).text(), '2')
            table.table.item(1, 1).setText('3'); table.save()
            self.assertIn('1,3', table_file.read_text(encoding='utf-8-sig'))
            table.close(); browser.close()

    def test_create_project_inside_selected_folder(self):
        import main
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); group = root / 'projects' / 'Studium'; group.mkdir(parents=True)
            with patch.object(main, 'ROOT', root), patch.object(main, 'STATE_FILE', root / 'state.json'), patch.object(main, 'WORKSPACE_FILE', root / 'workspace.json'):
                window = main.MainWindow()
                with patch.object(window, 'confirm_discard', return_value=True), patch.object(window.project_browser, 'selected_directory', return_value=group), patch.object(QInputDialog, 'getItem', return_value=('Leeres Dokument', True)), patch.object(QInputDialog, 'getText', return_value=('Projekt', True)):
                    window.new_project()
                self.assertTrue((group / 'Projekt' / 'projekt.json').is_file())
                self.assertEqual(window.project_file, group / 'Projekt' / 'projekt.json')
                window.live_preview_check.setChecked(False); window.editor.document().setModified(False); window.close()


if __name__ == '__main__': unittest.main()
