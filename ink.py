"""Editable, page-anchored vector ink and lossless PDF overlay."""
import copy
import math
import re

import fitz
from PySide6.QtCore import QObject, Signal, QRectF, QPointF, Qt
from PySide6.QtGui import QPainterPath, QPainterPathStroker


def stroke_in_rect(stroke, rect, contained):
    """CAD window selection, including stroke width and crossing segments."""
    rect = QRectF(rect).normalized()
    window = QPainterPath(); window.addRect(rect)
    points = stroke['points']; path = QPainterPath(QPointF(*points[0][:2]))
    for point in points[1:]: path.lineTo(QPointF(*point[:2]))
    radius = max(.1, stroke['width'] * max(.2, max(p[2] for p in points)) / 2)
    if len(points) == 1 or all(p[:2] == points[0][:2] for p in points):
        shape = QPainterPath(); shape.addEllipse(QPointF(*points[0][:2]), radius, radius)
    else:
        stroker = QPainterPathStroker(); stroker.setWidth(2 * radius); stroker.setCapStyle(Qt.RoundCap); stroker.setJoinStyle(Qt.RoundJoin)
        shape = stroker.createStroke(path)
    return window.contains(shape) if contained else window.intersects(shape) or window.contains(shape)


def validate_ink(data):
    if data is None: return []
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('strokes'), list):
        raise ValueError('Ungültige Freihanddaten im Projekt.')
    if len(data['strokes']) > 100000: raise ValueError('Zu viele Freihandstriche.')
    result = []
    for stroke in data['strokes']:
        if not isinstance(stroke, dict): raise ValueError('Ungültiger Freihandstrich.')
        page, color, width, opacity, points = (stroke.get(k) for k in ('page', 'color', 'width', 'opacity', 'points'))
        if type(page) is not int or not 0 <= page < 100000 or not isinstance(color, str) or not re.fullmatch(r'#[0-9A-Fa-f]{6}', color): raise ValueError('Ungültige Strichfarbe oder Seite.')
        if type(width) not in (int, float) or not math.isfinite(width) or not .1 <= width <= 100: raise ValueError('Ungültige Strichstärke.')
        if type(opacity) not in (int, float) or not math.isfinite(opacity) or not 0 < opacity <= 1: raise ValueError('Ungültige Deckkraft.')
        if not isinstance(points, list) or not 1 <= len(points) <= 100000: raise ValueError('Ungültige Stiftpunkte.')
        clean = []
        for point in points:
            if not isinstance(point, list) or len(point) != 3 or not all(type(v) in (float, int) and math.isfinite(v) for v in point): raise ValueError('Ungültiger Stiftpunkt.')
            if abs(point[0]) > 1e7 or abs(point[1]) > 1e7 or not 0 <= point[2] <= 1: raise ValueError('Stiftpunkt außerhalb des gültigen Bereichs.')
            clean.append([float(point[0]), float(point[1]), float(point[2])])
        result.append({'page': page, 'color': color.upper(), 'width': float(width), 'opacity': float(opacity), 'points': clean})
    return result


def append_point(points, point, minimum=.6):
    """Avoid excessive points but preserve meaningful pressure changes."""
    x, y, pressure = point
    if not points or math.hypot(x-points[-1][0], y-points[-1][1]) >= minimum or abs(pressure-points[-1][2]) >= .08:
        points.append([float(x), float(y), max(0., min(1., float(pressure)))])


def distance_to_stroke(stroke, x, y):
    points = stroke['points']; best = math.inf
    for a, b in zip(points, points[1:]):
        dx, dy = b[0]-a[0], b[1]-a[1]; length = dx*dx+dy*dy
        t = max(0., min(1., ((x-a[0])*dx+(y-a[1])*dy)/length)) if length else 0.
        best = min(best, math.hypot(x-(a[0]+t*dx), y-(a[1]+t*dy)))
    if len(points) == 1: best = math.hypot(x-points[0][0], y-points[0][1])
    return best


class InkDocument(QObject):
    changed = Signal()
    selectionChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent); self.strokes = []; self.mode = 'view'; self.color = '#000000'; self.width = 1.5
        self._history = []; self._index = 0; self._pending = None; self.selection = set()

    def set_selection(self, indices):
        selection = {i for i in indices if 0 <= i < len(self.strokes)}
        if selection != self.selection:
            self.selection = selection; self.selectionChanged.emit()

    def load(self, data):
        self.strokes = validate_ink(data); self._history = []; self._index = 0; self._pending = None
        self.set_selection(set()); self.changed.emit()

    def state(self): return {'version': 1, 'strokes': copy.deepcopy(self.strokes)}

    def begin_action(self):
        if self._pending is None: self._pending = []

    def end_action(self):
        pending, self._pending = self._pending, None
        if not pending: return
        self._history = self._history[:self._index]; self._history.append(pending)
        if len(self._history) > 100: self._history.pop(0)
        self._index = len(self._history); self.changed.emit()

    def add_stroke(self, stroke):
        own = self._pending is None
        if own: self.begin_action()
        self.strokes.append(stroke); self._pending.append(('add', len(self.strokes)-1, copy.deepcopy(stroke)))
        if own: self.end_action()

    def remove_stroke(self, index):
        own = self._pending is None
        if own: self.begin_action()
        stroke = self.strokes.pop(index); self._pending.append(('remove', index, copy.deepcopy(stroke)))
        self.set_selection({i if i < index else i-1 for i in self.selection if i != index})
        if own: self.end_action()
        else: self.changed.emit()

    def record_move(self, index, before):
        after = self.strokes[index]['points']
        if before != after: self._pending.append(('move', index, copy.deepcopy(before), copy.deepcopy(after)))

    def style_selection(self, color=None, width=None):
        self.begin_action()
        for index in sorted(self.selection):
            stroke = self.strokes[index]; before = (stroke['color'], stroke['width'])
            after = (color if color is not None else before[0], width if width is not None else before[1])
            if before != after:
                stroke['color'], stroke['width'] = after
                self._pending.append(('style', index, before, after))
        self.end_action()

    def apply_action(self, action, forward):
        for operation in (action if forward else reversed(action)):
            kind, index = operation[:2]
            if (kind == 'add' and forward) or (kind == 'remove' and not forward): self.strokes.insert(index, copy.deepcopy(operation[2]))
            elif kind in ('add', 'remove'): self.strokes.pop(index)
            elif kind == 'style': self.strokes[index]['color'], self.strokes[index]['width'] = operation[3] if forward else operation[2]
            else: self.strokes[index]['points'] = copy.deepcopy(operation[3] if forward else operation[2])

    def undo(self):
        if self._index:
            self._index -= 1; self.apply_action(self._history[self._index], False); self.set_selection(set()); self.changed.emit()

    def redo(self):
        if self._index < len(self._history):
            self.apply_action(self._history[self._index], True); self._index += 1; self.set_selection(set()); self.changed.emit()


def overlay_pdf(data, strokes):
    if not strokes: return data
    with fitz.open(stream=data, filetype='pdf') as document:
        if any(s['page'] >= len(document) for s in strokes):
            raise ValueError('Freihandnotizen liegen auf Seiten, die in dieser Vorschau nicht mehr vorhanden sind. Bitte Seiten und Notizen prüfen.')
        for index in sorted({s['page'] for s in strokes}):
            page = document[index]; shape = page.new_shape()
            for stroke in (s for s in strokes if s['page'] == index):
                if any(not (0 <= p[0] <= page.rect.width and 0 <= p[1] <= page.rect.height) for p in stroke['points']):
                    raise ValueError(f'Freihandnotizen liegen außerhalb von Seite {index+1}. Bitte Seitenformat und Notizen prüfen.')
                color = tuple(int(stroke['color'][i:i+2], 16)/255 for i in (1, 3, 5))
                points = [fitz.Point(p[0], p[1]) * page.derotation_matrix for p in stroke['points']]
                if all(point == points[0] for point in points):
                    pressure = max(p[2] for p in stroke['points'])
                    shape.draw_circle(points[0], max(.1, stroke['width'] * max(.2, pressure)/2))
                    shape.finish(color=color, fill=color, width=0, fill_opacity=stroke['opacity'])
                else:
                    level = None; group = []
                    def flush():
                        if len(group) < 2: return
                        shape.draw_polyline(group)
                        shape.finish(color=color, width=stroke['width']*level, lineCap=1, lineJoin=1, stroke_opacity=stroke['opacity'])
                    for i, (a, b) in enumerate(zip(points, points[1:])):
                        if a == b: continue
                        pressure = max(.2, round((stroke['points'][i][2] + stroke['points'][i+1][2])*8)/16)
                        if pressure != level:
                            flush(); level = pressure; group = [a]
                        group.append(b)
                    flush()
            shape.commit(overlay=True)
        return document.tobytes(garbage=3, deflate=True)
