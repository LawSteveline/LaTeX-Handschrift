import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEventLoop, QTimer
import main


@unittest.skipUnless(main.shutil.which("lualatex"), "LuaLaTeX ist nicht installiert")
class LivePreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_auto_preview_and_error_keeps_previous_pdf(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(main, "STATE_FILE", root / "state"), patch.object(main, "WORKSPACE_FILE", root / "workspace"):
                window = main.MainWindow(); window.show(); window.project_file = root / "test.json"
                def wait_until(predicate):
                    loop = QEventLoop()
                    def check():
                        if predicate(): loop.quit()
                        else: QTimer.singleShot(100, check)
                    QTimer.singleShot(100, check); QTimer.singleShot(30000, loop.quit); loop.exec()
                    self.assertTrue(predicate())
                window.editor.setPlainText("Live $x=1$.")
                wait_until(window.clean_is_current)
                previous = window.clean_view.pdf_data
                window.editor.setPlainText(r"\nonexistentcommand")
                wait_until(lambda: bool(window.last_worker and not window.last_worker.isRunning() and "Fehler" in window.statusBar().currentMessage()))
                self.assertEqual(window.clean_view.pdf_data, previous)
                window.editor.document().setModified(False); window.close()


if __name__ == "__main__":
    unittest.main()
