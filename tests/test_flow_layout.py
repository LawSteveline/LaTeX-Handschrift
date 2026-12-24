import shutil
import tempfile
import unittest
import json
from pathlib import Path

import fitz
from main import RenderWorker, TEMPLATE_CHARS
from flow_layout import prepare_flow_document, measured_flow_heights, measured_flow_positions


class FlowLayoutTests(unittest.TestCase):
    def test_instrument_only_two_column_framed_minipages(self):
        source = r'\documentclass{article}\begin{document}\twocolumn\fbox{\begin{minipage}{5cm}A\end{minipage}}\end{document}'
        result, count = prepare_flow_document(source)
        self.assertEqual(count, 1); self.assertIn(r'\FBFlowBox{0}{0pt}', result)
        self.assertEqual(measured_flow_heights('FBFLOW:0:12.5pt', 1), [12.5])
        commented = source.replace(r'\twocolumn', '\\twocolumn\n% ' + r'\fbox{\begin{minipage}{5cm}Ignorieren\end{minipage}}' + '\n')
        self.assertEqual(prepare_flow_document(commented)[1], 1)
        protected = source.replace(r'\twocolumn', r'\twocolumn\begin{tikzpicture}\node{\fbox{\begin{minipage}{5cm}X\end{minipage}}};\end{tikzpicture}')
        self.assertEqual(prepare_flow_document(protected)[1], 1)
        with self.assertRaises(ValueError): measured_flow_heights('', 1)
        unchanged = source.replace(r'\twocolumn', '')
        self.assertEqual(prepare_flow_document(unchanged), (unchanged, 0))

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_both_pdfs_have_matching_box_placement(self):
        source = r'\twocolumn' + '\n' + '\n'.join(
            r'\noindent\fbox{\begin{minipage}{7cm}' + f'Block {i}: aaaa' + r'\par\rule{0pt}{1cm}\end{minipage}}\par\vspace{3mm}'
            for i in range(10))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); glyphs = root / 'glyphs'; glyphs.mkdir(); work = root / 'work'; work.mkdir()
            char = TEMPLATE_CHARS.index('a')
            with fitz.open() as document:
                page = document.new_page(width=20, height=30); page.draw_line((5, 5), (15, 25))
                document.save(glyphs / f'char_{char:03d}_v1.pdf')
            (glyphs / 'metrics.json').write_text(json.dumps({str(char): {'height': 4.0, 'baseline': 0, 'spacing': 0}}), encoding='utf-8')
            clean, hand, _, _ = RenderWorker(source, glyphs)._render_document(source, work, shutil.which('lualatex'), glyphs)
            positions = [measured_flow_positions((work / folder / 'sheet.log').read_text(encoding='utf-8'), 10) for folder in ('clean', 'hand')]
            self.assertEqual(positions[0], positions[1])
            with fitz.open(stream=clean, filetype='pdf') as a, fitz.open(stream=hand, filetype='pdf') as b:
                self.assertEqual(len(a), len(b))
                def boxes(doc):
                    return [[tuple(round(v, 1) for v in x['rect']) for x in page.get_drawings() if x['rect'].width > 190 and x['rect'].height < 1][::2] for page in doc]
                self.assertEqual(boxes(a), boxes(b)); self.assertEqual(sum(map(len, boxes(a))), 10)


if __name__ == '__main__': unittest.main()
