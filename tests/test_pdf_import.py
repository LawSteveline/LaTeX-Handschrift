import tempfile
import unittest
from pathlib import Path

import fitz

import document_import
import main


class PositionedPdfImportTests(unittest.TestCase):
    def test_import_keeps_color_width_and_handwriting_conversion(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "example.pdf"
            with fitz.open() as pdf:
                page = pdf.new_page()
                page.insert_text((72, 72), "Roter Text", color=(1, 0, 0))
                pdf.save(path)
            source, _ = document_import.import_pdf(path)
        self.assertIn(r"\FBSpan{", source)
        self.assertIn("text={rgb,255:red,255;green,0;blue,0}", source)
        converted = main.handwriting_source(source)
        self.assertIn(r"\def\HandInk{pdf_ff0000}", converted)
        self.assertIn(r"\HandAuto{R}", converted)

    def test_old_positioned_nodes_keep_color_support(self):
        source = (r"\begin{tikzpicture}" "\n" +
                  r"\node[text={rgb,255:red,255;green,0;blue,0}] at (1,2) {Rot};" "\n" +
                  r"\end{tikzpicture}")
        converted = main.handwriting_source(source)
        self.assertIn(r"\def\HandInk{pdf_ff0000}", converted)
        self.assertIn(r"\HandAuto{R}", converted)

    def test_old_nodes_upgrade_without_overwriting_user_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "example.pdf"
            with fitz.open() as pdf:
                pdf.new_page().insert_text((72, 72), "One Two")
                pdf.save(path)
            with fitz.open(path) as pdf:
                page = pdf[0]
                span = page.get_text("dict")["blocks"][0]["lines"][0]["spans"][0]
                x, y = span["origin"]
                sx, sy = 595.2756 / page.rect.width, 841.8898 / page.rect.height
                node = (r"\node[" + document_import._span_options(span, sy)
                        + f"] at ({x*sx:.2f},{y*sy:.2f}) {{" + document_import.latex_escape(span["text"]) + "};")
            source = "% FORMELBLATT_POSITIONIERTER_PDF_IMPORT_V1\n" + node + "\n" + node.replace("One", "Custom") + "\n"
            updated, count = document_import.upgrade_positioned_pdf_source(source, path.read_bytes())
        self.assertEqual(count, 1)
        self.assertIn(r"\FBSpan{", updated)
        self.assertIn("Custom Two", updated)


if __name__ == "__main__":
    unittest.main()
