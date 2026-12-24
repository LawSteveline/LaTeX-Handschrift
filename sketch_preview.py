"""Render editor-generated sketches as sharp standalone LaTeX previews."""
import base64
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import fitz

from sketch_document import MARKER

ALLOWED_COMMANDS = {'begin', 'end', 'draw', 'fill', 'filldraw', 'path', 'node', 'coordinate', 'clip',
                    'tikzset', 'ctikzset', 'scriptsize', 'small', 'text', 'textbf', 'textit',
                    'frac', 'sqrt', 'alpha', 'beta', 'gamma', 'delta', 'lambda', 'pi', 'infty', '_'}
ALLOWED_ENVIRONMENTS = {'tikzpicture', 'circuitikz', 'scope'}
PDF_LOCK = threading.Lock()


def extract_code(fragment):
    match = MARKER.fullmatch(fragment)
    if match: return match.group(4)
    if re.match(r'^\\begin\{(?:tikzpicture|circuitikz)\}', fragment): return fragment
    return None


def sketch_body(fragment):
    body = extract_code(fragment)
    if body is None: return None
    if any(command not in ALLOWED_COMMANDS for command in re.findall(r'\\([A-Za-z]+|.)', body)): return None
    if any(environment not in ALLOWED_ENVIRONMENTS for environment in re.findall(r'\\(?:begin|end)\{([^{}]+)\}', body)): return None
    return body


def render_sketch(fragment):
    """Return a data URL or None; never execute commands from arbitrary TeX."""
    body = sketch_body(fragment); executable = shutil.which('lualatex')
    if body is None or not executable: return None
    packages = r'\usepackage{circuitikz}' if r'\begin{circuitikz}' in body else ''
    document = '\n'.join((r'\documentclass[tikz,border=2pt]{standalone}', r'\usepackage{amsmath,amssymb}', packages,
                          r'\usetikzlibrary{calc,positioning,arrows.meta}', r'\begin{document}', body, r'\end{document}'))
    try:
        with tempfile.TemporaryDirectory(prefix='formelblatt-skizze-') as directory:
            path = Path(directory); (path / 'preview.tex').write_text(document, encoding='utf-8')
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            result = subprocess.run([executable, '-no-shell-escape', '-interaction=nonstopmode', '-halt-on-error', 'preview.tex'],
                                    cwd=path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=30, creationflags=flags, env=os.environ.copy())
            if result.returncode or not (path / 'preview.pdf').exists(): return None
            converter = shutil.which('pdftocairo')
            if converter:
                result = subprocess.run([converter, '-svg', 'preview.pdf', 'preview.svg'], cwd=path,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, creationflags=flags)
                if result.returncode or not (path / 'preview.svg').exists(): return None
                svg = (path / 'preview.svg').read_text(encoding='utf-8')
            else:
                # MuPDF's Python bindings do not support concurrent use in threads.
                with PDF_LOCK:
                    with fitz.open(path / 'preview.pdf') as pdf:
                        if len(pdf) != 1: return None
                        svg = pdf[0].get_svg_image(text_as_path=True)
            return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode('utf-8')).decode('ascii')
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return None
