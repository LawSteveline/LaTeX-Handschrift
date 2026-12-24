import shutil
import tempfile
import time
import unittest
from pathlib import Path

from main import RenderWorker


@unittest.skipUnless(shutil.which("lualatex"), "LuaLaTeX ist nicht installiert")
class RenderProgressTests(unittest.TestCase):
    def test_reports_pages_from_actual_lualatex_output(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / "sheet.tex").write_text(
                r"\documentclass{article}\begin{document}One\newpage Two\newpage Three\end{document}",
                encoding="utf-8",
            )
            pages = []
            RenderWorker._compile(shutil.which("lualatex"), work, lambda: pages.append(1))
            self.assertEqual(len(pages), 3)
            self.assertTrue((work / "sheet.pdf").exists())

    def test_reports_pages_before_the_process_finishes(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            page = r"Page\directlua{local t=os.clock() while os.clock()-t<0.5 do end}\newpage" + "\n"
            source = r"\documentclass{article}\begin{document}" + "\n" + page * 3 + r"\end{document}"
            (work / "sheet.tex").write_text(source, encoding="utf-8")
            started = time.monotonic(); events = []
            RenderWorker._compile(shutil.which("lualatex"), work, lambda: events.append(time.monotonic() - started))
            elapsed = time.monotonic() - started
            self.assertGreaterEqual(len(events), 3)
            self.assertLess(events[0], elapsed - .2)


if __name__ == "__main__":
    unittest.main()
