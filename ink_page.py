"""Draw vector ink over a PDF page without changing the rendered PDF."""
import copy
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QAbstractScrollArea

from ink import append_point, distance_to_stroke, stroke_in_rect


class InkPage(QLabel):
    def __init__(self, document, page_index, page_size):
        super().__init__(); self.ink = document; self.page_index = page_index; self.page_size = page_size
        self.active = None; self.drag_origin = None; self.original_points = None; self.selection_rect = None; self.pan_origin = None
        self.ink_cache = None
        self.setFocusPolicy(Qt.StrongFocus); self.setAttribute(Qt.WA_TabletTracking, True)
        self.ink.changed.connect(self.ink_changed)
        self.ink.selectionChanged.connect(self.update)
        self.setCursor(Qt.OpenHandCursor)

    def ink_changed(self):
        self.ink_cache = None
        self.update()

    def clear_ink_cache(self): self.ink_cache = None

    def point(self, position, pressure=1.):
        w, h = self.page_size
        return [max(0., min(w, position.x()*w/max(1, self.width()))),
                max(0., min(h, position.y()*h/max(1, self.height()))), max(0., min(1., pressure))]

    def hit(self, point):
        tolerance = 9*self.page_size[0]/max(1, self.width())
        for index in range(len(self.ink.strokes)-1, -1, -1):
            stroke = self.ink.strokes[index]
            if stroke['page'] == self.page_index and distance_to_stroke(stroke, *point[:2]) <= tolerance + stroke['width']/2: return index
        return None

    def start(self, position, pressure=1., eraser=False):
        point = self.point(position, pressure); mode = 'eraser' if eraser else self.ink.mode
        if mode in ('pen', 'marker'):
            self.ink.begin_action()
            self.active = {'page': self.page_index, 'color': self.ink.color, 'width': self.ink.width, 'opacity': .35 if mode == 'marker' else 1., 'points': [point]}
            self.ink.set_selection(set()); self.update()
        elif mode == 'eraser':
            self.ink.begin_action(); self.active = 'eraser'; self.erase(point)
        elif mode == 'select':
            selected = self.hit(point); self.drag_origin = point
            if selected is None:
                self.ink.set_selection(set()); self.selection_rect = (point, point); self.original_points = None
            else:
                if selected not in self.ink.selection: self.ink.set_selection({selected})
                self.original_points = {i: copy.deepcopy(self.ink.strokes[i]['points']) for i in self.ink.selection if self.ink.strokes[i]['page'] == self.page_index}
                self.ink.begin_action()
            self.update()

    def erase(self, point):
        index = self.hit(point)
        if index is not None:
            self.ink.remove_stroke(index)

    def move(self, position, pressure=1.):
        point = self.point(position, pressure)
        if isinstance(self.active, dict): append_point(self.active['points'], point); self.update()
        elif self.active == 'eraser': self.erase(point)
        elif self.selection_rect is not None:
            self.selection_rect = (self.drag_origin, point); self.update()
        elif self.drag_origin is not None and self.original_points:
            dx, dy = point[0]-self.drag_origin[0], point[1]-self.drag_origin[1]
            xs = [p[0] for points in self.original_points.values() for p in points]; ys = [p[1] for points in self.original_points.values() for p in points]
            dx = max(-min(xs), min(dx, self.page_size[0]-max(xs)))
            dy = max(-min(ys), min(dy, self.page_size[1]-max(ys)))
            for index, points in self.original_points.items(): self.ink.strokes[index]['points'] = [[p[0]+dx, p[1]+dy, p[2]] for p in points]
            self.ink.changed.emit()

    def finish(self, position, pressure=1.):
        if isinstance(self.active, dict):
            append_point(self.active['points'], self.point(position, pressure), minimum=.05)
            self.ink.add_stroke(self.active)
        elif self.selection_rect is not None:
            start = self.drag_origin; end = self.point(position, pressure)
            if abs(end[0]-start[0]) + abs(end[1]-start[1]) > 1:
                rect = QRectF(QPointF(*start[:2]), QPointF(*end[:2])).normalized()
                self.ink.set_selection({i for i, stroke in enumerate(self.ink.strokes) if stroke['page'] == self.page_index and stroke_in_rect(stroke, rect, end[0] >= start[0])})
        elif self.drag_origin is not None and self.original_points:
            for index, points in self.original_points.items(): self.ink.record_move(index, points)
        self.active = None; self.drag_origin = None; self.original_points = None; self.selection_rect = None
        self.ink.end_action(); self.update()

    def commit_pending(self):
        if isinstance(self.active, dict): self.ink.add_stroke(self.active)
        elif self.drag_origin is not None and self.original_points:
            for index, points in self.original_points.items(): self.ink.record_move(index, points)
        if self.active is not None or self.drag_origin is not None:
            self.active = None; self.drag_origin = None; self.original_points = None; self.selection_rect = None
            self.ink.end_action()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.ink.mode == 'view':
            area = self.parentWidget()
            while area is not None and not isinstance(area, QAbstractScrollArea): area = area.parentWidget()
            if area is not None:
                self.pan_origin = (area, event.globalPosition().toPoint(), area.horizontalScrollBar().value(), area.verticalScrollBar().value())
                self.setCursor(Qt.ClosedHandCursor); event.accept(); return
        if event.button() == Qt.LeftButton and self.ink.mode != 'view':
            self.setFocus(); self.start(event.position()); event.accept(); return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.pan_origin is not None:
            area, start, x, y = self.pan_origin; delta = event.globalPosition().toPoint() - start
            area.horizontalScrollBar().setValue(x-delta.x()); area.verticalScrollBar().setValue(y-delta.y()); event.accept(); return
        if event.buttons() & Qt.LeftButton and self.ink.mode != 'view': self.move(event.position()); event.accept(); return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.pan_origin is not None:
            self.pan_origin = None; self.setCursor(Qt.OpenHandCursor); event.accept(); return
        if event.button() == Qt.LeftButton and self.ink.mode != 'view': self.finish(event.position()); event.accept(); return
        super().mouseReleaseEvent(event)

    def tabletEvent(self, event):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QPointingDevice
        if self.ink.mode == 'view': event.ignore(); return
        eraser = event.pointingDevice().pointerType() == QPointingDevice.PointerType.Eraser
        if event.type() == QEvent.TabletPress: self.setFocus(); self.start(event.position(), event.pressure(), eraser)
        elif event.type() == QEvent.TabletMove: self.move(event.position(), event.pressure())
        elif event.type() == QEvent.TabletRelease: self.finish(event.position(), event.pressure())
        event.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Z and event.modifiers() == Qt.ControlModifier: self.ink.undo(); event.accept(); return
        if event.key() == Qt.Key_Y and event.modifiers() == Qt.ControlModifier: self.ink.redo(); event.accept(); return
        if self.ink.mode == 'select' and event.key() == Qt.Key_Delete and self.ink.selection:
            self.ink.begin_action()
            for index in sorted(self.ink.selection, reverse=True): self.ink.remove_stroke(index)
            self.ink.end_action(); event.accept(); return
        super().keyPressEvent(event)

    @staticmethod
    def paint_strokes(painter, strokes):
        for stroke in strokes:
            color = QColor(stroke['color']); color.setAlphaF(stroke['opacity'])
            points = stroke['points']
            if len(points) == 1:
                painter.setPen(Qt.NoPen); painter.setBrush(color); p = points[0]; radius = stroke['width']*max(.2, p[2])/2
                painter.drawEllipse(QPointF(p[0], p[1]), radius, radius)
            else:
                for a, b in zip(points, points[1:]):
                    painter.setPen(QPen(color, stroke['width']*max(.2, (a[2]+b[2])/2), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    painter.drawLine(QPointF(a[0], a[1]), QPointF(b[0], b[1]))

    def paintEvent(self, event):
        super().paintEvent(event)
        strokes = [s for s in self.ink.strokes if s['page'] == self.page_index]
        if strokes and (self.ink_cache is None or self.ink_cache.size() != self.size()):
            self.ink_cache = QPixmap(self.size()); self.ink_cache.fill(Qt.transparent)
            cache_painter = QPainter(self.ink_cache); cache_painter.setRenderHint(QPainter.Antialiasing)
            cache_painter.scale(self.width()/self.page_size[0], self.height()/self.page_size[1])
            self.paint_strokes(cache_painter, strokes); cache_painter.end()
        painter = QPainter(self); painter.setRenderHint(QPainter.Antialiasing)
        if strokes and self.ink_cache is not None: painter.drawPixmap(0, 0, self.ink_cache)
        painter.scale(self.width()/self.page_size[0], self.height()/self.page_size[1])
        if isinstance(self.active, dict): self.paint_strokes(painter, [self.active])
        for selected in self.ink.selection:
            if selected >= len(self.ink.strokes): continue
            stroke = self.ink.strokes[selected]
            if stroke['page'] == self.page_index:
                from PySide6.QtCore import QRectF
                xs = [p[0] for p in stroke['points']]; ys = [p[1] for p in stroke['points']]
                painter.setBrush(Qt.NoBrush); painter.setPen(QPen(QColor('#0088cc'), 1, Qt.DashLine))
                painter.drawRect(QRectF(min(xs)-3, min(ys)-3, max(xs)-min(xs)+6, max(ys)-min(ys)+6))
        if self.selection_rect is not None:
            start, end = self.selection_rect; rect = QRectF(QPointF(*start[:2]), QPointF(*end[:2])).normalized()
            color = QColor('#0088cc' if end[0] >= start[0] else '#00a060')
            painter.setBrush(QColor(color.red(), color.green(), color.blue(), 35)); painter.setPen(QPen(color, 1, Qt.DashLine)); painter.drawRect(rect)
