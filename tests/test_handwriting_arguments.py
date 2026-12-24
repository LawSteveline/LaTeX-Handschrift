import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image

from main import handwriting_source, pdf_text_colors, prepare_colored_glyphs, TEMPLATE_CHARS


class HandwritingArgumentTests(unittest.TestCase):
    def test_colored_preparation_never_overwrites_profile(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); profile = root / 'profile'; profile.mkdir(); work = root / 'work'; work.mkdir()
            stem = f'char_{TEMPLATE_CHARS.index("A"):03d}_v1'
            Image.new('RGBA', (2, 2), (0, 0, 0, 255)).save(profile / (stem + '.png'))
            prior = profile / (stem + '_red.png'); Image.new('RGBA', (2, 2), (2, 3, 4, 255)).save(prior)
            original = prior.read_bytes()
            result = prepare_colored_glyphs(r'\SheetColor{red}{A}', profile, work)
            self.assertEqual(prior.read_bytes(), original)
            self.assertNotEqual((result / (stem + '_red.png')).read_bytes(), original)
            fallback = root / 'fallback'; fallback.mkdir()
            with patch('main.os.link', side_effect=OSError('hardlinks unavailable')):
                result = prepare_colored_glyphs(r'\SheetColor{red}{A}', profile, fallback)
            self.assertEqual(prior.read_bytes(), original)
            self.assertNotEqual((result / (stem + '_red.png')).read_bytes(), original)
    def test_named_color_sets_handwriting_ink(self):
        self.assertIn(r'\color{red}\def\HandInk{red}', handwriting_source(r'{\color{red}Hallo}'))

    def test_tikz_foreach_labels_are_handwritten(self):
        source = r'\begin{tikzpicture}\foreach \yy/\lab in {6/{f(t)},4/{F(t)},0/{\lambda(t)}} {\node at (0,\yy) {$\lab$};}\end{tikzpicture}'
        output = handwriting_source(source)
        self.assertIn(r'\HandAuto{f}', output)
        self.assertIn(r'\HandAuto{F}', output)
        self.assertIn(r'\HandMath{lambda}', output)
    def test_html_color_specifications_are_not_handwritten(self):
        for command in ('textcolor', 'colorbox'):
            source = '\\' + command + '[HTML]{AABBCC}{Text}'
            converted = handwriting_source(source)
            self.assertIn('\\' + command + '[HTML]{AABBCC}', converted)
            self.assertIn('\\HandAuto{T}', converted)
        self.assertIn(r'\def\HandInk{pdf_aabbcc}', handwriting_source(r'\textcolor[HTML]{AABBCC}{Text}'))
        self.assertEqual(pdf_text_colors(r'\textcolor[HTML]{AABBCC}{Text}')['pdf_aabbcc'], (170, 187, 204))
    def test_dimensions_are_not_converted_to_glyphs(self):
        for source in (r"\setlength{\parindent}{0pt}", r"\fontsize{10pt}{11.4pt}",
                       r"\vspace{2.3mm}", r"\resizebox{\linewidth}{!}{text}",
                       r"\begin{minipage}[t]{\dimexpr\linewidth-2\fboxsep\relax}text\end{minipage}"):
            output = handwriting_source(source)
            self.assertNotIn(r"\HandAuto{0}\HandAuto{p}\HandAuto{t}", output)
            if "resizebox" in source: self.assertIn(r"\resizebox{\linewidth}{!}", output)
            if "minipage" in source: self.assertIn(r"\begin{minipage}[t]{\dimexpr\linewidth-2\fboxsep\relax}", output)

    def test_escaped_list_period_is_not_a_dot_accent(self):
        output = handwriting_source("7\\. Example")
        self.assertNotIn(r"\.", output)
        self.assertIn(r"\HandAuto{.}", output)


if __name__ == "__main__":
    unittest.main()
