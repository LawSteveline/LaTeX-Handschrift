"""Measure framed minipages in paired two-column LaTeX renders."""
import re

BOX = re.compile(r'\\fbox\s*\{\s*\\begin\s*\{minipage\}')
PROTECTED = re.compile(r'\\begin\s*\{(verbatim|lstlisting|tikzpicture|circuitikz)\}')


def _end_group(text, start):
    depth = 0; pos = start
    while pos < len(text):
        char = text[pos]
        if char == '\\': pos += 2; continue
        if char == '%':
            end = text.find('\n', pos); pos = len(text) if end < 0 else end; continue
        if char == '{': depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0: return pos + 1
        pos += 1
    raise ValueError('Ein umrahmter Block ist nicht vollständig geschlossen.')


def prepare_flow_document(document, heights=None):
    """Instrument only complete fbox/minipage blocks in two-column documents."""
    begin = re.search(r'\\begin\s*\{document\}', document)
    if not begin or not re.search(r'\\twocolumn\b|\\documentclass(?:\[[^]]*\btwocolumn\b[^]]*\])', document): return document, 0
    body = document[begin.end():]; matches = []; cursor = 0
    protected = []
    for env in PROTECTED.finditer(body):
        if re.search(r'(?<!\\)%', body[body.rfind('\n', 0, env.start())+1:env.start()]): continue
        if any(start <= env.start() < end for start, end in protected): continue
        ending = re.search(r'\\end\s*\{' + env.group(1) + r'\}', body[env.end():])
        if ending: protected.append((env.start(), env.end()+ending.end()))
    while True:
        match = BOX.search(body, cursor)
        if not match: break
        enclosing = next((end for start, end in protected if start <= match.start() < end), None)
        if enclosing is not None: cursor = enclosing; continue
        line = body[body.rfind('\n', 0, match.start())+1:match.start()]
        if re.search(r'(?<!\\)%', line):
            cursor = match.end(); continue
        end = _end_group(body, body.find('{', match.start()))
        matches.append((match, end)); cursor = end
    if not matches: return document, 0
    if heights is not None and len(heights) != len(matches): raise ValueError('Die Blockanzahl unterscheidet sich zwischen den Ansichten.')
    parts = []; last = 0
    for index, (match, end) in enumerate(matches):
        parts.append(body[last:match.start()])
        height = '0pt' if heights is None else f'{heights[index]:.5f}pt'
        parts.append(r'\FBFlowBox{' + str(index) + '}{' + height + '}{' + body[match.start():end] + '}')
        last = end
    parts.append(body[last:])
    definition = (r'\newbox\FBFlowMeasure' '\n'
                  r'\long\def\FBFlowBox#1#2#3{\setbox\FBFlowMeasure=\hbox{#3}% ' '\n'
                  r'\typeout{FBFLOW:#1:\the\dimexpr\ht\FBFlowMeasure+\dp\FBFlowMeasure\relax}% ' '\n'
                  r'\leavevmode\savepos\write16{FBFLOWPOS:#1:\thepage:\the\lastxpos:\the\lastypos}% ' '\n'
                  r'\ifdim#2=0pt\box\FBFlowMeasure\else\vbox to #2{\box\FBFlowMeasure\vfil}\fi}' '\n')
    return document[:begin.start()] + definition + document[begin.start():begin.end()] + ''.join(parts), len(matches)


def measured_flow_heights(log, count):
    found = {int(i): float(value) for i, value in re.findall(r'FBFLOW:(\d+):([0-9.]+)pt', log)}
    if set(found) != set(range(count)): raise ValueError('Die Höhen aller umrahmten Blöcke konnten nicht ermittelt werden.')
    return [found[i] for i in range(count)]


def measured_flow_positions(log, count):
    found = {int(i): (page, int(x), int(y)) for i, page, x, y in re.findall(r'FBFLOWPOS:(\d+):([^:\s]+):(-?\d+):(-?\d+)', log)}
    if set(found) != set(range(count)): raise ValueError('Die Positionen aller umrahmten Blöcke konnten nicht ermittelt werden.')
    return [found[i] for i in range(count)]
