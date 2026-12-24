import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw
from main import TEMPLATE_CHARS, handwriting_source, make_document, root_hook_fraction


class ScaledHandwritingTests(unittest.TestCase):
    def test_root_hook_excludes_sample_bar(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'root.png'
            image = Image.new('RGBA', (100, 60), (0, 0, 0, 0)); draw = ImageDraw.Draw(image)
            draw.line([(3, 35), (14, 52), (30, 8), (95, 8)], fill='black', width=3); image.save(path)
            fraction = root_hook_fraction(path)
            self.assertGreater(fraction, .28); self.assertLess(fraction, .45)

    def test_nested_delimiters_and_root_are_converted(self):
        result = handwriting_source(r'$\left(\sqrt{\frac{a}{b}}+\left[x\right]\right)$')
        self.assertEqual(result.count(r'\HandDelimited'), 2)
        self.assertIn(r'\HandSqrt', result)
        self.assertIn(r'\HandFrac', result)

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_compiles_with_and_without_samples(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            glyphs = work / 'glyphs'
            glyphs.mkdir()
            source = r'$\left(\sqrt{\frac{a}{b}}+\left[x\right]\right)\quad \frac{-3\pm\sqrt5}{2}\quad \begin{pmatrix}1\\1+\mu_i\end{pmatrix}$'
            for samples in (False, True):
                if samples:
                    for char in ('(', ')', '[', ']', '-', 'sqrt'):
                        image = Image.new('RGB', (30, 60), 'white')
                        ImageDraw.Draw(image).line((5, 50, 20, 5), fill='black', width=3)
                        image.save(glyphs / f'char_{TEMPLATE_CHARS.index(char):03d}_v1.png')
                (work / 'sheet.tex').write_text(make_document(source, True, glyphs), encoding='utf-8')
                result = subprocess.run(['lualatex', '-interaction=nonstopmode', '-halt-on-error', 'sheet.tex'], cwd=work, capture_output=True, text=True, errors='replace')
                self.assertEqual(result.returncode, 0, result.stdout[-3000:])
