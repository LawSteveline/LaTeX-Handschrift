import shutil
import tempfile
import unittest
from pathlib import Path

import fitz
from PIL import Image

from main import RenderWorker, can_render_pages_independently, make_document
from page_layout import read_layout, write_layout


class PageLayoutTests(unittest.TestCase):
    def test_roundtrip_and_paper_safety(self):
        layout = {'paper': 'a5paper', 'margin_mm': 15, 'header': 'Titel', 'footer': 'Seite {Seite}'}
        source = write_layout('Text', layout)
        self.assertEqual(read_layout(source), layout)
        self.assertEqual(write_layout(source, layout), source)
        self.assertFalse(can_render_pages_independently(source))
        with self.assertRaises(ValueError):
            make_document(write_layout(r'\begin{SheetBlock}{a}{0}{0}{92}{20}x\end{SheetBlock}', layout), False, Path('.'))

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_backgrounds_and_individual_margins(self):
        for background in ('grid', 'ruled', 'dots'):
            with self.subTest(background=background), tempfile.TemporaryDirectory() as d:
                root = Path(d); glyphs = root / 'glyphs'; glyphs.mkdir(); work = root / 'work'; work.mkdir()
                layout = {'paper': 'a5paper', 'margin_top_mm': 11, 'margin_bottom_mm': 22, 'margin_left_mm': 13, 'margin_right_mm': 24, 'background': background}
                source = write_layout('Text', layout)
                self.assertIn('top=11.0mm,bottom=22.0mm,left=13.0mm,right=24.0mm', make_document(source, False, glyphs))
                worker = RenderWorker(source, glyphs)
                clean, hand, _, _ = worker._render_document(source, work, shutil.which('lualatex'), glyphs)
                self.assertTrue(clean.startswith(b'%PDF')); self.assertTrue(hand.startswith(b'%PDF'))

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_layout_and_relative_images_in_both_pdfs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); project = root / 'Projekt mit Leerzeichen'; project.mkdir()
            (project / 'assets').mkdir(); Image.new('RGB', (12, 12), 'red').save(project / 'assets' / 'bild.png')
            glyphs = root / 'glyphs'; glyphs.mkdir(); work = root / 'work'; work.mkdir()
            source = write_layout(r'Text \includegraphics[width=2cm]{\detokenize{assets/bild.png}}', {'paper': 'a5paper', 'margin_mm': 15, 'header': 'Kopf', 'footer': 'Seite {Seite}'})
            worker = RenderWorker(source, glyphs); worker.project_file = project / 'projekt.json'
            clean, hand, _, _ = worker._render_document(source, work, shutil.which('lualatex'), glyphs)
            for content in (clean, hand):
                with fitz.open(stream=content, filetype='pdf') as pdf:
                    self.assertAlmostEqual(pdf[0].rect.width, 419.53, delta=1)
                    self.assertIn('Kopf', pdf[0].get_text())
                    self.assertIn('Seite 1', pdf[0].get_text())
                    self.assertEqual(len(pdf[0].get_images()), 1)

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_automatic_page_numbers_on_multiple_pages(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); glyphs = root / 'glyphs'; glyphs.mkdir(); work = root / 'work'; work.mkdir()
            source = write_layout('Erste Seite\\newpage Zweite Seite', {'paper': 'a4paper', 'margin_mm': 20, 'header': '{Datum}', 'footer': 'Seite {Seite}'})
            worker = RenderWorker(source, glyphs)
            clean, hand, _, _ = worker._render_document(source, work, shutil.which('lualatex'), glyphs)
            for content in (clean, hand):
                with fitz.open(stream=content, filetype='pdf') as pdf:
                    self.assertEqual(len(pdf), 2)
                    self.assertIn('Seite 1', pdf[0].get_text())
                    self.assertIn('Seite 2', pdf[1].get_text())

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_page_numbers_inside_five_mm_margin(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); glyphs = root / 'glyphs'; glyphs.mkdir(); work = root / 'work'; work.mkdir()
            source = write_layout('Erste Seite\\clearpage Zweite Seite', {'paper': 'a4paper', 'margin_mm': 5, 'footer': '{Seite}'})
            clean, hand, _, _ = RenderWorker(source, glyphs)._render_document(source, work, shutil.which('lualatex'), glyphs)
            for content in (clean, hand):
                with fitz.open(stream=content, filetype='pdf') as pdf:
                    self.assertEqual(len(pdf), 2)
                    for i, page in enumerate(pdf):
                        matches = [w for w in page.get_text('words') if w[4] == str(i+1) and w[1] > page.rect.height - 25]
                        self.assertTrue(matches, f'Seitenzahl auf Seite {i+1} fehlt')
                        self.assertLessEqual(matches[0][3], page.rect.height)

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_landscape_presentation_in_both_views(self):
        source = r'\documentclass{article}\usepackage[paperwidth=160mm,paperheight=90mm,margin=8mm]{geometry}\pagestyle{empty}\begin{document}\section*{Titel}Untertitel\newpage\section*{Thema}Text\end{document}'
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); glyphs = root / 'glyphs'; glyphs.mkdir(); work = root / 'work'; work.mkdir()
            clean, hand, _, _ = RenderWorker(source, glyphs)._render_document(source, work, shutil.which('lualatex'), glyphs)
            for content in (clean, hand):
                with fitz.open(stream=content, filetype='pdf') as pdf:
                    self.assertEqual(len(pdf), 2)
                    self.assertAlmostEqual(pdf[0].rect.width / pdf[0].rect.height, 16/9, delta=.01)


if __name__ == '__main__': unittest.main()
