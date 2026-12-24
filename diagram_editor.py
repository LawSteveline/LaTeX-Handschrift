"""Small local sketch editor; produces editable TikZ source, never executes plugins."""
import math
import copy
from PySide6.QtCore import Qt, QRectF, QPointF, QSize, Signal, QTimer, QMimeData
from PySide6.QtGui import QBrush, QColor, QDrag, QIcon, QPainter, QPainterPath, QPainterPathStroker, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import (QComboBox, QDialog, QGraphicsItem, QGraphicsScene,
                               QGraphicsView, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QVBoxLayout, QDoubleSpinBox, QSpinBox, QGraphicsPathItem, QTreeWidget, QTreeWidgetItem, QAbstractItemView)
from ink import append_point, distance_to_stroke, validate_ink, stroke_in_rect


TYPES = {'Widerstand': 'R', 'Veränderlicher Widerstand': 'vR', 'Kondensator': 'C', 'Polarisierter Kondensator': 'pC', 'Spule': 'L', 'Spannungsquelle': 'V', 'Stromquelle': 'I', 'Batterie': 'battery1', 'Diode': 'D', 'LED': 'leD', 'Zenerdiode': 'zD', 'Sicherung': 'fuse', 'Lampe': 'bulb', 'Schalter': 'closing switch', 'Elektrische Masse': 'ground',
         'Mechanische Masse': 'mass', 'Feder': 'spring', 'Dämpfer': 'damper', 'Feste Wand': 'wall', 'Verzweigung': 'junction', 'Kraftpfeil': 'force', 'Wegpfeil': 'displacement', 'Block': 'block', 'Knoten': 'bubble', 'Rechteck': 'rectangle', 'Abgerundetes Rechteck': 'rounded', 'Kreis': 'circle', 'Ellipse': 'ellipse', 'Raute': 'diamond'}
SHAPES = {'mass', 'rectangle', 'rounded', 'circle', 'ellipse', 'diamond', 'bubble'}
MECHANICAL = {'mass', 'spring', 'damper', 'wall', 'junction', 'force', 'displacement', 'block', 'bubble'} | SHAPES
ELECTRICAL = frozenset(TYPES.values()) - MECHANICAL
CATEGORIES = {
    'Elektrik': {'Passive Bauteile': ('R', 'vR', 'C', 'pC', 'L'), 'Quellen': ('V', 'I', 'battery1'), 'Halbleiter und Schalter': ('D', 'leD', 'zD', 'closing switch'), 'Weitere': ('fuse', 'bulb', 'ground')},
    'Mechanik': {'Grundelemente': ('mass', 'spring', 'damper', 'wall', 'junction'), 'Pfeile': ('force', 'displacement')},
    'Allgemein': {'Formen': ('rectangle', 'rounded', 'circle', 'ellipse', 'diamond'), 'Diagramme': ('block', 'bubble')},
}
DEFAULT_LABELS = {'mass': 'm', 'spring': 'c', 'damper': 'b', 'wall': '', 'junction': '', 'force': 'F', 'displacement': 'x', **{kind: '' for kind in SHAPES if kind != 'mass'}, 'bubble': 'Thema'}
PORT_SIDES = ('left', 'right', 'top', 'bottom')
LINE_STYLES = {'Durchgezogen': ('solid', Qt.SolidLine), 'Gestrichelt': ('dashed', Qt.DashLine), 'Gepunktet': ('dotted', Qt.DotLine), 'Strichpunkt': ('dash dot', Qt.DashDotLine)}
LINE_STYLE_VALUES = {value[0] for value in LINE_STYLES.values()}
COMPONENT_MIME = 'application/x-formelblatt-component'
SPRING_POINTS = [(-40,0),(-28,0),(-22,-9),(-14,9),(-6,-9),(2,9),(10,-9),(18,9),(28,0),(40,0)]


def shape_dimensions(kind):
    return (60, 60) if kind == 'circle' else ((80, 40) if kind == 'bubble' else (80, 60))


def port_position(kind, ports, key):
    """Return local coordinates for stable side/index ports; legacy +/-1 remain supported."""
    if kind == 'wall': return QPointF(0, 0)
    if isinstance(key, int): return QPointF(key * 40, 0)
    side, index_text = key.split(':'); index = int(index_text); count = ports[side]
    half_x, half_y = shape_dimensions(kind)
    horizontal = side in ('top', 'bottom'); extent = half_x if horizontal else half_y
    # Spread symmetrically on the 20 px grid and keep the ports inside the corners.
    offset = round((-extent + (index + 1) * 2 * extent / (count + 1)) / 20) * 20
    if kind in ('circle', 'ellipse', 'bubble'):
        normal = (half_y if horizontal else half_x) * math.sqrt(max(0, 1 - (offset / extent) ** 2))
    elif kind == 'diamond':
        normal = (half_y if horizontal else half_x) * (1 - abs(offset / extent))
    else: normal = half_y if horizontal else half_x
    if side == 'top': return QPointF(offset, -normal)
    if side == 'bottom': return QPointF(offset, normal)
    if side == 'left': return QPointF(-normal, offset)
    return QPointF(normal, offset)


def shape_latex(kind):
    if kind in ('mass', 'rectangle'): return [r'\draw (-2,-1.5) rectangle (2,1.5);']
    if kind == 'rounded': return [r'\draw[rounded corners=5pt] (-2,-1.5) rectangle (2,1.5);']
    if kind == 'circle': return [r'\draw (0,0) circle[radius=1.5cm];']
    if kind == 'ellipse': return [r'\draw (0,0) ellipse[x radius=2cm,y radius=1.5cm];']
    if kind == 'bubble': return [r'\draw (0,0) ellipse[x radius=2cm,y radius=1cm];']
    if kind == 'diamond': return [r'\draw (-2,0) -- (0,1.5) -- (2,0) -- (0,-1.5) -- cycle;']
    return []


def mechanical_latex(kind, label):
    """Use the same 40-pixel-per-centimetre geometry as the canvas."""
    def pt(x, y): return f'({x/40:g},{-y/40:g})'
    def line(points): return r'\draw ' + ' -- '.join(pt(*p) for p in points) + ';'
    if kind == 'spring': return [line(SPRING_POINTS)]
    if kind == 'damper': return [line([(-40,0),(6,0)]), line([(6,-9),(6,9)]), line([(-12,-12),(20,-12),(20,12),(-12,12)]), line([(20,0),(40,0)])]
    if kind in ('mass', 'block'): return [line([(-40,0),(-24,0)]), r'\draw ' + pt(-24,-10) + ' rectangle ' + pt(24,10) + ';', line([(24,0),(40,0)])]
    if kind == 'bubble': return [line([(-40,0),(-20,0)]), r'\draw (0,0) circle[radius=.5cm];', line([(20,0),(40,0)])]
    if kind == 'wall':
        return [line([(-40,0),(40,0)])] + [line([(x,0),(x-8,8)]) for x in range(-30, 41, 15)]
    if kind == 'junction': return [line([(-40,0),(40,0)]), r'\fill (0,0) circle[radius=1.5pt];']
    if kind in ('force', 'displacement'): return [r'\draw[->] ' + pt(-40,0) + ' -- ' + pt(40,0) + ';']
    return []


def sketch_latex(nodes, edges, strokes=()):
    if strokes or any(len(item) > 4 for item in nodes):
        electrical = any(item[0] in ELECTRICAL for item in nodes)
        lines = [r'\begin{circuitikz}' if electrical else r'\begin{tikzpicture}']
        def terminal(index, side):
            kind, _, x, y, angle, scale = nodes[index][:6]; radians = math.radians(angle)
            ports = nodes[index][6] if len(nodes[index]) > 6 else None
            local = port_position(kind, ports, side)
            px = x + scale*(local.x()*math.cos(radians) - local.y()*math.sin(radians))
            py = y + scale*(local.x()*math.sin(radians) + local.y()*math.cos(radians))
            return (px/40, -py/40)
        for i, node in enumerate(nodes):
            kind, label, x, y, angle, scale = node[:6]
            if kind in ELECTRICAL and kind != 'ground':
                a, b = terminal(i, -1), terminal(i, 1)
                safe = (''.join(c for c in label if c.isalnum() or c in ' .-_')[:30] or kind).replace('_', r'\_')
                lines.append(r'{\tikzset{european resistors}\ctikzset{bipoles/length=' + f'{1.4*scale:g}' + r'cm}\draw (' + f'{a[0]:g},{a[1]:g}' + ') to[' + kind + ',l={' + safe + '}] (' + f'{b[0]:g},{b[1]:g}' + ');}')
            elif kind in MECHANICAL:
                lines.append(r'\begin{scope}[shift={(' + f'{x/40:g},{-y/40:g}' + r')},rotate=' + f'{-angle:g},scale={scale:g}' + ']')
                lines.extend(shape_latex(kind) if len(node) > 6 and kind in SHAPES else mechanical_latex(kind, label)); lines.append(r'\end{scope}')
                safe = ''.join(c for c in label if c.isalnum() or c in ' .-_')[:30].replace('_', r'\_')
                if safe:
                    # Keep captions horizontal and outside the component, also at 90°/270°.
                    if kind == 'bubble' and len(node) > 6:
                        lines.append(r'\node[font=\scriptsize,align=center] at (' + f'{x/40:g},{-y/40:g}' + ') {' + safe + '};')
                        continue
                    vertical = abs(math.sin(math.radians(angle))) > .7
                    half_y = shape_dimensions(kind)[1] if len(node) > 6 and kind in SHAPES else 10
                    dx, dy = (((half_y+15)*scale, 0) if vertical else (0, -(half_y+20)*scale))
                    anchor = ',anchor=west,inner sep=0pt' if vertical else ''
                    lines.append(r'\node[font=\scriptsize' + anchor + '] at (' + f'{(x+dx)/40:g},{-(y+dy)/40:g}' + ') {' + safe + '};')
            else:
                code, _ = sketch_latex([(kind, label, 0, 0)], [])
                lines.append(r'\begin{scope}[shift={(' + f'{x/40:g},{-y/40:g}' + r')},rotate=' + f'{-angle:g},scale={scale:g}' + ']')
                lines.extend(code.strip().splitlines()[1:-1]); lines.append(r'\end{scope}')
        for edge in edges:
            first, side_a, last, side_b, label = edge[:5]
            offset = edge[5] if len(edge) > 5 else 0
            offset_y = edge[6] if len(edge) > 6 else 0
            style = edge[7] if len(edge) > 7 else 'solid'
            if style not in LINE_STYLE_VALUES: raise ValueError('Ungültiger Linienstil')
            a, b = terminal(first, side_a), terminal(last, side_b)
            mid = (a[0] + b[0])/2 + offset / 40
            safe = ''.join(c for c in label if c.isalnum() or c in ' .-_')[:30].replace('_', r'\_')
            text = ' node[midway,above] {' + safe + '}' if safe else ''
            mid_y = b[1] - offset_y / 40
            lines.append(r'\draw[' + style + '] (' + f'{a[0]:g},{a[1]:g}' + ') -- (' + f'{mid:g},{a[1]:g}' + ')' + text + ' -- (' + f'{mid:g},{mid_y:g}' + ') -- (' + f'{b[0]:g},{mid_y:g}' + ') -- (' + f'{b[0]:g},{b[1]:g}' + ');')
        for stroke in strokes:
            rgb = tuple(int(stroke['color'][i:i+2], 16) for i in (1, 3, 5))
            color = '{rgb,255:red,%d;green,%d;blue,%d}' % rgb
            points = stroke['points']
            def pt(point): return f'({point[0]/40:g},{-point[1]/40:g})'
            if all(p[:2] == points[0][:2] for p in points):
                radius = stroke['width'] * max(.2, max(p[2] for p in points)) * 72.27 / 2.54 / 40 / 2
                lines.append(r'\fill[fill=' + color + ',fill opacity=' + f'{stroke["opacity"]:g}' + '] ' + pt(points[0]) + f' circle[radius={radius:g}pt];')
                continue
            current, group = None, []
            def flush():
                if len(group) < 2: return
                width = stroke['width'] * current * 72.27 / 2.54 / 40
                lines.append(r'\draw[draw=' + color + ',draw opacity=' + f'{stroke["opacity"]:g},line width={width:g}pt,line cap=round,line join=round] ' + ' -- '.join(pt(p) for p in group) + ';')
            for a, b in zip(points, points[1:]):
                level = max(.2, round(((a[2]+b[2])/2)*4)/4)
                if level != current:
                    flush(); current = level; group = [a]
                group.append(b)
            flush()
        lines.append(r'\end{circuitikz}' if electrical else r'\end{tikzpicture}')
        return '\n'.join(lines) + '\n', electrical
    electrical = any(item[0] in ELECTRICAL for item in nodes)
    lines = [r'\begin{circuitikz}' if electrical else r'\begin{tikzpicture}']
    def coords(i, side):
        _, _, x, y = nodes[i]
        return (round((x + side * 40) / 40, 3), round(-y / 40, 3))
    def coord(point): return f'({point[0]:g},{point[1]:g})'
    for i, (kind, label, _x, _y) in enumerate(nodes):
        label = (''.join(c for c in label if c.isalnum() or c in ' .-_')[:30] or kind).replace('_', r'\_')
        left, right = coord(coords(i, -1)), coord(coords(i, 1))
        if kind == 'ground':
            x, y = coords(i, -1)
            lines.append(r'\draw ' + left + ' -- ' + coord((x+1, y)) + r' node[ground]{} -- ' + right + ';')
        elif kind in ELECTRICAL:
            lines.append(r'\draw ' + left + ' to[' + kind + ',l={' + label + '}] ' + right + ';')
        elif kind == 'spring':
            x, y = coords(i, -1)
            points = [(x, y), (x+.3, y), (x+.45, y+.22), (x+.65, y-.22), (x+.85, y+.22), (x+1.05, y-.22), (x+1.25, y+.22), (x+1.45, y-.22), (x+1.7, y), (x+2, y)]
            lines.append(r'\draw ' + ' -- '.join(coord(p) for p in points) + ';')
            lines.append(r'\node[above] at ' + coord((x+1, y+.22)) + ' {' + label + '};')
        elif kind == 'damper':
            x, y = coords(i, -1)
            lines.append(r'\draw ' + left + ' -- ' + coord((x+.7,y)) + ' -- ' + coord((x+.7,y+.25)) + ' -- ' + coord((x+.7,y-.25)) + ';')
            lines.append(r'\draw ' + coord((x+.9,y+.3)) + ' -- ' + coord((x+1.4,y+.3)) + ' -- ' + coord((x+1.4,y-.3)) + ' -- ' + coord((x+.9,y-.3)) + ';')
            lines.append(r'\draw ' + coord((x+1.4,y)) + ' -- ' + right + ';')
            lines.append(r'\node[above] at ' + coord((x+1,y+.3)) + ' {' + label + '};')
        elif kind == 'bubble':
            lines.append(r'\node[draw,circle,minimum size=2cm] at ($' + left + '!0.5!' + right + '$) {' + label + '};')
        else:
            lines.append(r'\node[draw,minimum width=2cm,minimum height=0.8cm] at ($' + left + '!0.5!' + right + '$) {' + label + '};')
    for first, last in edges:
        lines.append(r'\draw ' + coord(coords(first, 1)) + ' -- ' + coord(coords(last, -1)) + ';')
    lines.append(r'\end{circuitikz}' if electrical else r'\end{tikzpicture}')
    return '\n'.join(lines) + '\n', electrical


class Component(QGraphicsItem):
    def __init__(self, kind, label, changed, ports=None):
        super().__init__(); self.kind = kind; self.label = label; self.changed = changed; self.pending_side = None; self.ports = ports
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges)

    def terminal_keys(self):
        if self.kind == 'wall': return (1,)
        if self.ports is None: return (-1, 1)
        return tuple(f'{side}:{i}' for side in PORT_SIDES for i in range(self.ports[side]))

    def terminal_position(self, key): return port_position(self.kind, self.ports, key)

    # Rotated items still paint their labels horizontally, so the local
    # bounds must cover the label after the inverse rotation as well.
    def boundingRect(self): return QRectF(-210, -210, 420, 420)

    def shape(self):
        path = QPainterPath()
        if self.ports is not None:
            x, y = shape_dimensions(self.kind); path.addRect(QRectF(-x-5, -y-5, 2*x+10, 2*y+10))
        else: path.addRect(QRectF(-45, -32, 90, 64))
        return path

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QPainter.Antialiasing); painter.setPen(QPen(QColor('#0d304b'), 2))
        if self.isSelected(): painter.fillPath(self.shape(), QColor('#c2e6ff'))
        painter.setBrush(Qt.NoBrush)
        if self.ports is not None:
            x, y = shape_dimensions(self.kind); rect = QRectF(-x, -y, 2*x, 2*y)
            if self.kind == 'rounded': painter.drawRoundedRect(rect, 9, 9)
            elif self.kind in ('circle', 'ellipse', 'bubble'): painter.drawEllipse(rect)
            elif self.kind == 'diamond': painter.drawPolygon(QPolygonF([QPointF(-x,0), QPointF(0,-y), QPointF(x,0), QPointF(0,y)]))
            else: painter.drawRect(rect)
        elif self.kind == 'bubble':
            painter.drawEllipse(QRectF(-20, -20, 40, 40)); painter.drawLine(-40, 0, -20, 0); painter.drawLine(20, 0, 40, 0)
        elif self.kind in ('R', 'vR', 'fuse', 'mass', 'block'):
            painter.drawRect(QRectF(-24, -10, 48, 20)); painter.drawLine(-40, 0, -24, 0); painter.drawLine(24, 0, 40, 0)
            if self.kind == 'vR': painter.drawLine(-17, 15, 17, -15)
        elif self.kind in ('C', 'pC'):
            painter.drawLine(-40, 0, -6, 0); painter.drawLine(6, 0, 40, 0); painter.drawLine(-6, -12, -6, 12); painter.drawLine(6, -12, 6, 12)
            if self.kind == 'pC': painter.drawText(QRectF(-25, -20, 15, 15), Qt.AlignCenter, '+')
        elif self.kind == 'L':
            painter.drawLine(-40, 0, -24, 0); painter.drawLine(24, 0, 40, 0)
            for x in (-24, -8, 8): painter.drawArc(QRectF(x, -10, 16, 20), 0, 180 * 16)
        elif self.kind in ('V', 'I', 'bulb'):
            painter.drawLine(-40, 0, -12, 0); painter.drawEllipse(QRectF(-12, -12, 24, 24)); painter.drawLine(12, 0, 40, 0)
            painter.drawText(QRectF(-10, -10, 20, 20), Qt.AlignCenter, {'V': '+', 'I': '→', 'bulb': '×'}[self.kind])
        elif self.kind in ('D', 'leD', 'zD'):
            painter.drawLine(-40, 0, -14, 0); painter.drawLine(14, 0, 40, 0)
            painter.drawLine(QPointF(-14, -11), QPointF(12, 0)); painter.drawLine(QPointF(12, 0), QPointF(-14, 11)); painter.drawLine(-14, -11, -14, 11); painter.drawLine(14, -12, 14, 12)
            if self.kind == 'leD': painter.drawText(QRectF(18, -22, 20, 16), Qt.AlignCenter, '↗')
        elif self.kind == 'battery1':
            painter.drawLine(-40, 0, -5, 0); painter.drawLine(5, 0, 40, 0); painter.drawLine(-5, -12, -5, 12); painter.drawLine(5, -7, 5, 7)
        elif self.kind == 'closing switch':
            painter.drawLine(-40, 0, -18, 0); painter.drawLine(18, 0, 40, 0); painter.drawLine(-18, 0, 12, -12)
        elif self.kind == 'ground':
            painter.drawLine(-40, 0, 40, 0); painter.drawLine(0, 0, 0, 8); painter.drawLine(-10, 8, 10, 8); painter.drawLine(-7, 12, 7, 12); painter.drawLine(-4, 16, 4, 16)
        elif self.kind == 'spring':
            for a, b in zip(SPRING_POINTS, SPRING_POINTS[1:]): painter.drawLine(QPointF(*a), QPointF(*b))
        elif self.kind == 'wall':
            painter.drawLine(-40,0,40,0)
            for x in range(-30, 41, 15): painter.drawLine(x,0,x-8,8)
        elif self.kind == 'junction':
            painter.drawLine(-40,0,40,0); painter.setBrush(QBrush(QColor('#0d304b'))); painter.drawEllipse(QPointF(0,0),3,3); painter.setBrush(Qt.NoBrush)
        elif self.kind in ('force', 'displacement'):
            painter.drawLine(-40,0,40,0); painter.drawLine(40,0,31,-5); painter.drawLine(40,0,31,5)
        else:
            painter.drawLine(-40, 0, 6, 0); painter.drawLine(6, -9, 6, 9)
            painter.drawLine(-12, -12, 20, -12); painter.drawLine(20, -12, 20, 12); painter.drawLine(20, 12, -12, 12)
            painter.drawLine(20, 0, 40, 0)
        painter.save(); painter.rotate(-self.rotation())
        vertical = abs(math.sin(math.radians(self.rotation()))) > .7
        offset = shape_dimensions(self.kind)[1] if self.ports is not None else 10
        if self.kind == 'bubble' and self.ports is not None: painter.drawText(QRectF(-70, -16, 140, 32), Qt.AlignCenter | Qt.TextWordWrap, self.label)
        elif vertical: painter.drawText(QRectF(offset+15, -8, 120, 16), Qt.AlignVCenter | Qt.AlignLeft, self.label)
        else: painter.drawText(QRectF(-75, -offset-28, 150, 16), Qt.AlignCenter, self.label)
        painter.restore()
        if self.kind == 'bubble' and self.ports is not None and self.isSelected():
            painter.setBrush(QBrush(QColor('#ffffff'))); painter.setPen(QPen(QColor('#00865a'), 2))
            painter.drawEllipse(QPointF(90, -40), 9, 9)
            painter.drawLine(85, -40, 95, -40); painter.drawLine(90, -45, 90, -35)
        for side in self.terminal_keys():
            painter.setBrush(QBrush(QColor('#f18b18' if self.pending_side == side else ('#00865a' if self.ports is not None else '#075e99'))))
            painter.drawEllipse(self.terminal_position(side), 6 if self.pending_side == side else 4, 6 if self.pending_side == side else 4)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange and self.scene():
            value = QPointF(round(value.x()/20)*20, round(value.y()/20)*20)
        result = super().itemChange(change, value)
        if change in (QGraphicsItem.ItemPositionHasChanged, QGraphicsItem.ItemRotationHasChanged, QGraphicsItem.ItemScaleHasChanged): self.changed()
        return result


class ComponentLibrary(QTreeWidget):
    def __init__(self):
        super().__init__(); self.setDragEnabled(True); self.setDragDropMode(QAbstractItemView.DragOnly)

    def startDrag(self, supported_actions):
        item = self.currentItem()
        kind = item.data(0, Qt.UserRole) if item else None
        if kind not in TYPES.values(): return
        mime = QMimeData(); mime.setData(COMPONENT_MIME, kind.encode('utf-8'))
        drag = QDrag(self); drag.setMimeData(mime)
        pixmap = item.icon(0).pixmap(96, 48)
        if not pixmap.isNull():
            drag.setPixmap(pixmap); drag.setHotSpot(pixmap.rect().center())
        drag.exec(Qt.CopyAction)


class DiagramScene(QGraphicsScene):
    def __init__(self, owner): super().__init__(owner); self.owner = owner


class DiagramView(QGraphicsView):
    def selected_strokes(self):
        return getattr(self, 'ink_selection', set())

    def style_selected_strokes(self, color=None, width=None):
        owner = self.scene().owner
        for index in self.selected_strokes():
            if index >= len(owner.strokes): continue
            stroke = dict(owner.strokes[index])
            if color is not None: stroke['color'] = color
            if width is not None: stroke['width'] = width
            owner.strokes[index] = stroke
        owner.checkpoint(); self.viewport().update()

    def ink_point(self, position, pressure=1.):
        point = self.mapToScene(position.toPoint())
        return [point.x(), point.y(), max(0., min(1., pressure))]

    def ink_hit(self, point):
        strokes = self.scene().owner.strokes
        tolerance = 9/max(.2, self.transform().m11())
        for i in range(len(strokes)-1, -1, -1):
            if distance_to_stroke(strokes[i], *point[:2]) <= tolerance + strokes[i]['width']/2: return i
        return None

    def ink_start(self, position, pressure=1., eraser=False):
        owner = self.scene().owner; point = self.ink_point(position, pressure); mode = 'eraser' if eraser else owner.ink_mode
        if mode in ('pen', 'marker'):
            self.ink_selection = set(); self.ink_selected = None
            self.ink_active = {'page': 0, 'color': owner.ink_color, 'width': owner.ink_width, 'opacity': .35 if mode == 'marker' else 1., 'points': [point]}
        elif mode == 'eraser':
            self.ink_active = 'eraser'; self.ink_erase(point)
        elif mode == 'select':
            self.ink_selected = self.ink_hit(point)
            if self.ink_selected is None: return False
            if self.ink_selected not in self.selected_strokes(): self.ink_selection = {self.ink_selected}
            self.scene().clearSelection()
            self.ink_origin = point; self.ink_original = {i: copy.deepcopy(owner.strokes[i]['points']) for i in self.ink_selection}
        else: return False
        self.viewport().update(); return True

    def ink_erase(self, point):
        index = self.ink_hit(point)
        if index is not None: self.scene().owner.strokes.pop(index); self.ink_selected = None; self.ink_selection = set(); self.viewport().update()

    def ink_move(self, position, pressure=1.):
        point = self.ink_point(position, pressure); active = getattr(self, 'ink_active', None)
        if isinstance(active, dict): append_point(active['points'], point, minimum=1.)
        elif active == 'eraser': self.ink_erase(point)
        elif getattr(self, 'ink_origin', None) is not None and getattr(self, 'ink_selected', None) is not None:
            dx, dy = point[0]-self.ink_origin[0], point[1]-self.ink_origin[1]
            owner = self.scene().owner
            for index, points in self.ink_original.items():
                updated = dict(owner.strokes[index]); updated['points'] = [[p[0]+dx, p[1]+dy, p[2]] for p in points]; owner.strokes[index] = updated
        self.viewport().update()

    def ink_finish(self, position, pressure=1.):
        active = getattr(self, 'ink_active', None)
        if isinstance(active, dict):
            append_point(active['points'], self.ink_point(position, pressure), minimum=.05)
            self.scene().owner.strokes.append(active)
        self.ink_active = None; self.ink_origin = None; self.scene().owner.checkpoint(); self.viewport().update()

    def viewportEvent(self, event):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QPointingDevice
        if event.type() in (QEvent.TabletPress, QEvent.TabletMove, QEvent.TabletRelease) and self.scene().owner.ink_mode in ('pen', 'marker', 'eraser'):
            if event.type() == QEvent.TabletPress:
                self.ink_start(event.position(), event.pressure(), event.pointingDevice().pointerType() == QPointingDevice.PointerType.Eraser)
            elif event.type() == QEvent.TabletMove: self.ink_move(event.position(), event.pressure())
            else: self.ink_finish(event.position(), event.pressure())
            event.accept(); return True
        return super().viewportEvent(event)

    @staticmethod
    def dragged_component(event):
        mime = event.mimeData()
        if not mime.hasFormat(COMPONENT_MIME): return None
        try: kind = bytes(mime.data(COMPONENT_MIME)).decode('utf-8')
        except UnicodeDecodeError: return None
        return kind if kind in TYPES.values() else None

    def dragEnterEvent(self, event):
        if self.dragged_component(event): event.setDropAction(Qt.CopyAction); event.accept()
        else: event.ignore()

    def dragMoveEvent(self, event):
        if self.dragged_component(event): event.setDropAction(Qt.CopyAction); event.accept()
        else: event.ignore()

    def dropEvent(self, event):
        kind = self.dragged_component(event)
        if kind:
            self.scene().owner.add_component_at(kind, self.mapToScene(event.position().toPoint()))
            event.setDropAction(Qt.CopyAction); event.accept()
        else: event.ignore()

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._pan_at = event.position().toPoint(); self.setCursor(Qt.ClosedHandCursor); event.accept(); return
        if event.button() == Qt.LeftButton:
            if self.scene().owner.ink_mode in ('pen', 'marker', 'eraser', 'select') and self.ink_start(event.position()):
                self.setFocus(); event.accept(); return
            point = event.position().toPoint(); candidates = []
            for item in self.scene().owner.components:
                if item.kind == 'bubble' and item.ports is not None and item.isSelected():
                    plus = self.mapFromScene(item.mapToScene(QPointF(90, -40)))
                    if math.hypot(point.x()-plus.x(), point.y()-plus.y()) <= 11:
                        self.scene().owner.add_mindmap_node(); event.accept(); return
            for item in self.scene().owner.components:
                for side in item.terminal_keys():
                    terminal = self.mapFromScene(item.mapToScene(item.terminal_position(side)))
                    distance = math.hypot(point.x()-terminal.x(), point.y()-terminal.y())
                    if distance <= 13: candidates.append((distance, item, side))
            if candidates:
                _, item, side = min(candidates, key=lambda value: value[0])
                self.scene().owner.select_terminal(item, side); event.accept(); return
            if self.scene().owner.ink_mode == 'select' and self.itemAt(point) is None:
                self.ink_selected = None; self.ink_selection = set(); self.scene().clearSelection()
                self._selection_start = self.mapToScene(point); self._selection_end = self._selection_start
                self.setFocus(); self.viewport().update(); event.accept(); return
            if self.scene().owner.ink_mode == 'view' and self.itemAt(point) is None:
                self._pan_at = point; self._pan_button = Qt.LeftButton; self.setCursor(Qt.ClosedHandCursor); event.accept(); return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if getattr(self, '_pan_at', None) is not None:
            point = event.position().toPoint(); delta = point - self._pan_at; self._pan_at = point
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            self.expand_scene(); event.accept(); return
        if getattr(self, '_selection_start', None) is not None:
            self._selection_end = self.mapToScene(event.position().toPoint()); self.viewport().update(); event.accept(); return
        if event.buttons() & Qt.LeftButton and (getattr(self, 'ink_active', None) is not None or getattr(self, 'ink_origin', None) is not None):
            self.ink_move(event.position()); event.accept(); return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() in (Qt.MiddleButton, Qt.LeftButton) and getattr(self, '_pan_at', None) is not None:
            self._pan_at = None; self.setCursor(Qt.OpenHandCursor if self.scene().owner.ink_mode == 'view' else Qt.CrossCursor); event.accept(); return
        if event.button() == Qt.LeftButton and getattr(self, '_selection_start', None) is not None:
            start = self._selection_start; end = self.mapToScene(event.position().toPoint()); self._selection_start = None
            rect = QRectF(start, end).normalized(); contained = end.x() >= start.x()
            if rect.width() > 2 and rect.height() > 2:
                self.ink_selection = {i for i, stroke in enumerate(self.scene().owner.strokes) if stroke_in_rect(stroke, rect, contained)}
                from PySide6.QtGui import QPainterPath
                window = QPainterPath(); window.addRect(rect)
                for item in self.scene().items():
                    if not item.flags() & QGraphicsItem.ItemIsSelectable: continue
                    shape = item.mapToScene(item.shape())
                    if window.contains(shape) if contained else (window.intersects(shape) or window.contains(shape)): item.setSelected(True)
            self.viewport().update(); event.accept(); return
        if event.button() == Qt.LeftButton and (getattr(self, 'ink_active', None) is not None or getattr(self, 'ink_origin', None) is not None):
            self.ink_finish(event.position()); event.accept(); return
        super().mouseReleaseEvent(event)
        if event.button() == Qt.LeftButton: self.scene().owner.checkpoint()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.zoom(1.2 if event.angleDelta().y() > 0 else 1/1.2); event.accept(); return
        super().wheelEvent(event); self.expand_scene()

    def zoom(self, factor):
        current = self.transform().m11(); target = max(.2, min(5., current * factor))
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse); self.scale(target/current, target/current)
        self.scene().owner.zoom_label.setText(f'{round(target*100)} %'); self.expand_scene()

    def reset_zoom(self):
        self.resetTransform(); self.scene().owner.zoom_label.setText('100 %')

    def expand_scene(self):
        if self.scene() is None: return
        visible = self.mapToScene(self.viewport().rect()).boundingRect().adjusted(-2000,-2000,2000,2000)
        scene = self.scene(); old = scene.sceneRect()
        if not old.contains(visible): scene.setSceneRect(old.united(visible))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Delete and event.modifiers() == Qt.NoModifier:
            selected = self.selected_strokes()
            if self.scene().owner.ink_mode == 'select' and selected:
                for index in sorted(selected, reverse=True): self.scene().owner.strokes.pop(index)
                self.ink_selected = None; self.ink_selection = set(); self.scene().owner.remove_selected(); self.scene().owner.checkpoint(); self.viewport().update(); event.accept(); return
            self.scene().owner.remove_selected(); event.accept(); return
        if event.key() == Qt.Key_Z and event.modifiers() == Qt.ControlModifier:
            self.scene().owner.undo_sketch(); event.accept(); return
        if (event.key() == Qt.Key_Y and event.modifiers() == Qt.ControlModifier) or (event.key() == Qt.Key_Z and event.modifiers() == (Qt.ControlModifier | Qt.ShiftModifier)):
            self.scene().owner.redo_sketch(); event.accept(); return
        if event.key() == Qt.Key_Escape and self.scene().owner.pending_terminal:
            self.scene().owner.cancel_terminal(); event.accept(); return
        super().keyPressEvent(event)

    def drawBackground(self, painter, rect):
        super().drawBackground(painter, rect); painter.setPen(QPen(QColor('#cbdde8'), 0))
        for x in range(math.floor(rect.left()/20)*20, math.ceil(rect.right()/20)*20+1, 20): painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
        for y in range(math.floor(rect.top()/20)*20, math.ceil(rect.bottom()/20)*20+1, 20): painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))

    def drawForeground(self, painter, rect):
        super().drawForeground(painter, rect); painter.setRenderHint(QPainter.Antialiasing)
        strokes = list(self.scene().owner.strokes); active = getattr(self, 'ink_active', None)
        if isinstance(active, dict): strokes.append(active)
        for stroke in strokes:
            color = QColor(stroke['color']); color.setAlphaF(stroke['opacity']); points = stroke['points']
            if len(points) == 1:
                p = points[0]; painter.setPen(Qt.NoPen); painter.setBrush(color); radius = stroke['width']*max(.2, p[2])/2
                painter.drawEllipse(QPointF(p[0], p[1]), radius, radius)
            else:
                for a, b in zip(points, points[1:]):
                    painter.setPen(QPen(color, stroke['width']*max(.2, (a[2]+b[2])/2), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    painter.drawLine(QPointF(a[0], a[1]), QPointF(b[0], b[1]))
        for selected in self.selected_strokes():
            if selected >= len(self.scene().owner.strokes): continue
            stroke = self.scene().owner.strokes[selected]; xs = [p[0] for p in stroke['points']]; ys = [p[1] for p in stroke['points']]
            painter.setBrush(Qt.NoBrush); painter.setPen(QPen(QColor('#0088cc'), 1, Qt.DashLine))
            painter.drawRect(QRectF(min(xs)-3, min(ys)-3, max(xs)-min(xs)+6, max(ys)-min(ys)+6))
        if getattr(self, '_selection_start', None) is not None:
            start, end = self._selection_start, self._selection_end
            color = QColor('#0088cc' if end.x() >= start.x() else '#00a060')
            painter.setBrush(QColor(color.red(), color.green(), color.blue(), 35)); painter.setPen(QPen(color, 0, Qt.DashLine)); painter.drawRect(QRectF(start, end).normalized())


class Wire(QGraphicsPathItem):
    def __init__(self, owner, index, path):
        super().__init__(path); self.owner = owner; self.index = index
        style = owner.connections[index][7]
        qt_style = next(value[1] for value in LINE_STYLES.values() if value[0] == style)
        self.setPen(QPen(QColor('#075e99'), 2, qt_style)); self.setZValue(-1); self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setCursor(Qt.SizeAllCursor)

    def shape(self):
        stroke = QPainterPathStroker(); stroke.setWidth(14); return stroke.createStroke(self.path())

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.scene().clearSelection(); self.setSelected(True)
            edge = self.owner.connections[self.index]; a, sa, b, sb = edge[:4]
            self.owner.wire_style.setCurrentIndex(self.owner.wire_style.findData(edge[7]))
            p = a.mapToScene(a.terminal_position(sa)); q = b.mapToScene(b.terminal_position(sb))
            mid = (p.x()+q.x())/2 + edge[5]; mid_y = q.y() + edge[6]
            pos = event.scenePos()
            # Move the nearest internal horizontal or vertical section.
            vertical = abs(pos.x()-mid) + max(min(p.y(), mid_y)-pos.y(), 0, pos.y()-max(p.y(), mid_y))
            horizontal = abs(pos.y()-mid_y) + max(min(mid, q.x())-pos.x(), 0, pos.x()-max(mid, q.x()))
            self.drag_axis = 'y' if horizontal < vertical else 'x'
            event.accept(); return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        edge = self.owner.connections[self.index]; a, sa, b, sb = edge[:4]
        p = a.mapToScene(a.terminal_position(sa)); q = b.mapToScene(b.terminal_position(sb))
        offset, offset_y = edge[5:7]
        if self.drag_axis == 'x': offset = round(event.scenePos().x()/20)*20 - (p.x()+q.x())/2
        else: offset_y = round(event.scenePos().y()/20)*20 - q.y()
        mid, mid_y = (p.x()+q.x())/2 + offset, q.y() + offset_y
        self.owner.connections[self.index] = edge[:5] + (offset, offset_y, edge[7])
        path = QPainterPath(p); path.lineTo(mid, p.y()); path.lineTo(mid, mid_y); path.lineTo(q.x(), mid_y); path.lineTo(q); self.setPath(path)
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept(); QTimer.singleShot(0, self.owner, self.owner.redraw)


class DiagramEditor(QDialog):
    applyRequested = Signal()
    def __init__(self, parent=None):
        super().__init__(parent); self.setWindowTitle('Skizze erstellen'); self.resize(900, 600)
        self.components = []; self.connections = []; self.line_items = []; self.pending_terminal = None; self.embedded = False
        self.strokes = []; self.ink_mode = 'view'; self.ink_color = '#000000'; self.ink_width = 2.25
        self._history = [{'version': 1, 'nodes': [], 'edges': [], 'strokes': []}]; self._history_index = 0
        layout = QVBoxLayout(self); row = QHBoxLayout()
        self.kind = QComboBox(); self.kind.setIconSize(QSize(96, 48)); self.kind.setMinimumWidth(210)
        for name, kind in TYPES.items():
            preview = QPixmap(96, 48); preview.fill(QColor('white'))
            painter = QPainter(preview); painter.translate(48, 24)
            if kind in SHAPES: painter.scale(.32, .32)
            Component(kind, '', lambda: None, {side: 1 for side in PORT_SIDES} if kind in SHAPES else None).paint(painter, None); painter.end()
            self.kind.addItem(QIcon(preview), name, kind)
        row.addWidget(self.kind)
        self.label = QLineEdit(); self.label.setPlaceholderText('Bauteil-Beschriftung'); self.label.setMinimumWidth(140); row.addWidget(self.label)
        add = QPushButton('Bauteil hinzufügen'); add.clicked.connect(self.add_component); row.addWidget(add)
        row.addStretch(); finish = QPushButton('Übernehmen'); finish.clicked.connect(self.accept_sketch); row.addWidget(finish)
        layout.addLayout(row)
        row = QHBoxLayout()
        rotate = QPushButton('↻ 90°'); rotate.clicked.connect(self.rotate_selected); row.addWidget(rotate)
        arrange = QPushButton('Kreis anordnen'); arrange.clicked.connect(self.arrange_circle); row.addWidget(arrange)
        add_bubble = QPushButton('+ Knoten'); add_bubble.setToolTip('Neuen Mindmap-Knoten am ausgewählten Knoten ergänzen'); add_bubble.clicked.connect(self.add_mindmap_node); row.addWidget(add_bubble)
        self.scale_control = QDoubleSpinBox(); self.scale_control.setRange(.5, 3); self.scale_control.setSingleStep(.1); self.scale_control.setValue(1); self.scale_control.setSuffix(' ×'); row.addWidget(self.scale_control)
        properties = QPushButton('Text/Größe übernehmen'); properties.clicked.connect(self.apply_properties); row.addWidget(properties)
        remove = QPushButton('Auswahl löschen'); remove.clicked.connect(self.remove_selected); row.addWidget(remove)
        undo = QPushButton('↶'); undo.setToolTip('Skizze rückgängig (Strg+Z)'); undo.clicked.connect(self.undo_sketch); row.addWidget(undo)
        redo = QPushButton('↷'); redo.setToolTip('Skizze wiederholen (Strg+Y)'); redo.clicked.connect(self.redo_sketch); row.addWidget(redo)
        layout.addLayout(row)
        row = QHBoxLayout(); layout.addLayout(row)
        row.addWidget(QLabel('Anschlüsse:'))
        self.port_controls = {}
        for side, title in (('left','Links'), ('right','Rechts'), ('top','Oben'), ('bottom','Unten')):
            row.addWidget(QLabel(title)); spin = QSpinBox(); spin.setRange(0, 5 if side in ('left','right') else 7); spin.setEnabled(False)
            spin.valueChanged.connect(lambda value, s=side: self.set_port_count(s, value))
            self.port_controls[side] = spin; row.addWidget(spin)
        upgrade = QPushButton('Alte Masse +'); upgrade.setToolTip('Ausgewählte Masse aus einer älteren Skizze auf Seitenanschlüsse umstellen')
        upgrade.clicked.connect(self.upgrade_mass); row.addWidget(upgrade)
        row.addStretch()
        row = QHBoxLayout(); layout.addLayout(row)
        self.wire_label = QLineEdit(); self.wire_label.setPlaceholderText('Beschriftung für nächste Verbindung'); row.addWidget(self.wire_label)
        row.addWidget(QLabel('Linienstil:')); self.wire_style = QComboBox()
        for title, (value, _pen) in LINE_STYLES.items(): self.wire_style.addItem(title, value)
        self.wire_style.activated.connect(self.change_wire_style); row.addWidget(self.wire_style)
        for title, factor in (('−', 1/1.2), ('+', 1.2)):
            button = QPushButton(title); button.setFixedWidth(35); button.clicked.connect(lambda checked=False, f=factor: self.view.zoom(f)); row.addWidget(button)
        self.zoom_label = QPushButton('100 %'); self.zoom_label.setToolTip('Zoom zurücksetzen'); self.zoom_label.clicked.connect(lambda: self.view.reset_zoom()); row.addWidget(self.zoom_label)
        self.connection_help = QLabel('Bauteile aus der Bibliothek auf das Raster ziehen. Anschlüsse anklicken. Strg+Mausrad zoomt.')
        layout.addWidget(self.connection_help)
        self.scene = DiagramScene(self); self.scene.setSceneRect(-10000, -10000, 20000, 20000); self.scene.setBackgroundBrush(QBrush(QColor('#f2f7fa')))
        self.scene.selectionChanged.connect(self.update_port_controls)
        work = QHBoxLayout(); layout.addLayout(work, 1)
        self.library = ComponentLibrary(); self.library.setHeaderLabel('Bauteilbibliothek'); self.library.setMaximumWidth(240)
        for category, groups in CATEGORIES.items():
            root = QTreeWidgetItem(self.library, [category])
            for group, kinds in groups.items():
                branch = QTreeWidgetItem(root, [group])
                for kind in kinds:
                    index = self.kind.findData(kind); entry = QTreeWidgetItem(branch, [self.kind.itemText(index)])
                    entry.setData(0, Qt.UserRole, kind); entry.setIcon(0, self.kind.itemIcon(index))
        self.library.setIconSize(QSize(64, 32)); self.library.itemClicked.connect(self.select_library_item)
        self.library.itemDoubleClicked.connect(lambda item, col: self.add_component() if item.data(0, Qt.UserRole) else None)
        work.addWidget(self.library)
        self.view = DiagramView(self.scene); self.view.setAcceptDrops(True); self.view.setRenderHint(QPainter.Antialiasing); self.view.centerOn(200, 150)
        self.view.horizontalScrollBar().valueChanged.connect(lambda _value: self.view.expand_scene())
        self.view.verticalScrollBar().valueChanged.connect(lambda _value: self.view.expand_scene())
        work.addWidget(self.view, 1)

    def select_library_item(self, item, _column):
        kind = item.data(0, Qt.UserRole)
        if kind: self.kind.setCurrentIndex(self.kind.findData(kind))

    def add_component(self):
        kind = self.kind.currentData()
        center = self.view.mapToScene(self.view.viewport().rect().center())
        position = QPointF(center.x() + ((len(self.components)) % 3 - 1)*200, center.y() + ((len(self.components)) // 3 % 3 - 1)*160)
        self.add_component_at(kind, position)

    def add_component_at(self, kind, position, record_history=True):
        index = self.kind.findData(kind)
        if index < 0: return
        self.kind.setCurrentIndex(index); name = self.kind.itemText(index)
        ports = {side: 1 for side in PORT_SIDES} if kind in SHAPES else None
        node = Component(kind, self.label.text().strip() or DEFAULT_LABELS.get(kind, name), self.redraw, ports)
        self.scene.addItem(node); self.components.append(node)
        node.setPos(position)
        if record_history: self.checkpoint()
        return node

    def add_mindmap_node(self):
        selected = [item for item in self.components if item.isSelected() and item.kind == 'bubble' and item.ports is not None]
        parent = selected[0] if len(selected) == 1 else None
        if parent is None and self.components:
            self.connection_help.setText('Bitte zuerst einen Mindmap-Knoten auswählen.'); return
        if parent is not None and not parent.ports['right']:
            self.connection_help.setText('Der ausgewählte Knoten benötigt rechts einen Anschluss.'); return
        if parent is None:
            point = self.view.mapToScene(self.view.viewport().rect().center())
        else:
            siblings = sum(1 for edge in self.connections if edge[0] is parent)
            point = parent.pos() + QPointF(240, (siblings - 1) * 120)
        node = self.add_component_at('bubble', point, record_history=False)
        if parent:
            node.label = self.label.text().strip() or f'Idee {len([x for x in self.components if x.kind == "bubble"]) - 1}'
            edge = self.new_connection(parent, 'right:0', node, 'left:0')
            self.connections.append(edge[:4] + ('',) + edge[5:])
        self.scene.clearSelection(); node.setSelected(True); self.redraw(); self.checkpoint()

    def update_port_controls(self):
        selected = [item for item in self.components if item.isSelected()]
        node = selected[0] if len(selected) == 1 and selected[0].ports is not None else None
        for side, spin in self.port_controls.items():
            spin.blockSignals(True); spin.setEnabled(node is not None)
            spin.setMaximum(3 if node is not None and node.kind == 'bubble' and side in ('left', 'right') else (5 if side in ('left', 'right') else 7))
            spin.setValue(node.ports[side] if node else 0); spin.blockSignals(False)

    def set_port_count(self, side, count):
        selected = [item for item in self.components if item.isSelected() and item.ports is not None]
        if len(selected) != 1: return
        node = selected[0]
        in_use = [key for edge in self.connections for obj, key in ((edge[0],edge[1]),(edge[2],edge[3])) if obj is node and isinstance(key, str) and key.startswith(side + ':')]
        if any(int(key.split(':')[1]) >= count for key in in_use):
            self.connection_help.setText('Erst die Verbindung zum entfernten Anschluss löschen.'); self.update_port_controls(); return
        if self.pending_terminal and self.pending_terminal[0] is node: self.cancel_terminal()
        node.ports[side] = count; node.update(); self.redraw(); self.checkpoint()

    def upgrade_mass(self):
        selected = [item for item in self.components if item.isSelected() and item.kind == 'mass' and item.ports is None]
        if len(selected) != 1:
            self.connection_help.setText('Bitte genau eine Masse aus einer älteren Skizze auswählen.'); return
        node = selected[0]
        if self.pending_terminal and self.pending_terminal[0] is node: self.cancel_terminal()
        node.ports = {side: 1 for side in PORT_SIDES}
        updated = []
        for a, sa, b, sb, label, x, y, style in self.connections:
            if a is node: sa = 'left:0' if sa == -1 else 'right:0'
            if b is node: sb = 'left:0' if sb == -1 else 'right:0'
            updated.append((a, sa, b, sb, label, x, y, style))
        self.connections = updated; node.update(); self.update_port_controls(); self.redraw(); self.checkpoint()
        self.connection_help.setText('Masse erweitert; vorhandene Verbindungen bleiben erhalten.')

    def change_wire_style(self, _index):
        selected = [item.index for item in self.line_items if isinstance(item, Wire) and item.isSelected()]
        for index in selected:
            edge = self.connections[index]; self.connections[index] = edge[:7] + (self.wire_style.currentData(),)
        if selected:
            self.redraw()
            for item in self.line_items:
                if isinstance(item, Wire) and item.index in selected: item.setSelected(True)
            self.checkpoint()

    def connect_selected(self):
        selected = [item for item in self.components if item.isSelected()]
        if len(selected) != 2:
            QMessageBox.information(self, 'Verbinden', 'Bitte genau zwei Bauteile mit Strg auswählen.'); return
        a, b = selected
        sa = 'right:0' if a.ports is not None and a.ports['right'] else (1 if a.ports is None else None)
        sb = 'left:0' if b.ports is not None and b.ports['left'] else (-1 if b.ports is None else None)
        if sa is None or sb is None: return
        edge = self.new_connection(a, sa, b, sb)
        if edge not in self.connections: self.connections.append(edge)
        self.redraw(); self.checkpoint()

    def redraw(self):
        selected_wires = {line.index for line in self.line_items if isinstance(line, Wire) and line.isSelected()}
        for line in self.line_items: self.scene.removeItem(line)
        self.line_items = []
        for index, (a, side_a, b, side_b, label, offset, offset_y, style) in enumerate(self.connections):
            p = a.mapToScene(a.terminal_position(side_a)); q = b.mapToScene(b.terminal_position(side_b)); mid = (p.x()+q.x())/2 + offset; mid_y = q.y() + offset_y
            path = QPainterPath(p); path.lineTo(mid, p.y()); path.lineTo(mid, mid_y); path.lineTo(q.x(), mid_y); path.lineTo(q)
            line = Wire(self, index, path); self.scene.addItem(line); self.line_items.append(line)
            if index in selected_wires: line.setSelected(True)
            if label:
                text = self.scene.addSimpleText(label); text.setPos(mid, min(p.y(), q.y())-20); self.line_items.append(text)

    def remove_selected(self):
        selected = [item for item in self.components if item.isSelected()]
        selected_wires = {item.index for item in self.line_items if isinstance(item, Wire) and item.isSelected()}
        for item in self.line_items:
            if isinstance(item, Wire) and item.isSelected(): item.setSelected(False)
        if self.pending_terminal and self.pending_terminal[0] in selected: self.cancel_terminal()
        self.connections = [edge for i, edge in enumerate(self.connections) if i not in selected_wires and edge[0] not in selected and edge[2] not in selected]
        for item in selected: self.scene.removeItem(item); self.components.remove(item)
        self.redraw(); self.checkpoint()

    def accept_sketch(self):
        if not self.components and not self.strokes:
            QMessageBox.information(self, 'Skizze', 'Bitte mindestens ein Bauteil oder einen Freihandstrich hinzufügen.'); return
        if self.embedded: self.applyRequested.emit()
        else: self.accept()

    def latex(self):
        nodes = [(item.kind, item.label, item.x(), item.y(), item.rotation(), item.scale()) + ((dict(item.ports),) if item.ports is not None else ()) for item in self.components]
        strokes = copy.deepcopy(self.strokes)
        # A long pan should not turn an otherwise small sketch into enormous
        # TeX coordinates. TikZ determines the picture bounds from its content.
        positions = [(n[2], n[3]) for n in nodes] + [(p[0], p[1]) for s in strokes for p in s['points']]
        if positions and max(max(abs(x), abs(y)) for x, y in positions) > 4000:
            ox, oy = positions[0]
            nodes = [(n[0], n[1], n[2]-ox, n[3]-oy, *n[4:]) for n in nodes]
            for stroke in strokes:
                for point in stroke['points']: point[0] -= ox; point[1] -= oy
        edges = [(self.components.index(a), side_a, self.components.index(b), side_b, label, offset, offset_y, style) for a, side_a, b, side_b, label, offset, offset_y, style in self.connections]
        return sketch_latex(nodes, edges, strokes)

    def select_terminal(self, item, side):
        if self.pending_terminal is None:
            self.pending_terminal = (item, side); item.pending_side = side; item.update()
            self.connection_help.setText('Erster Anschluss markiert. Jetzt den zweiten blauen Punkt anklicken; Esc bricht ab.')
            return
        previous, previous_side = self.pending_terminal; self.cancel_terminal()
        if previous is item and previous_side == side: return
        self.connections.append(self.new_connection(previous, previous_side, item, side))
        self.redraw(); self.checkpoint()

    def new_connection(self, a, sa, b, sb):
        p = a.mapToScene(a.terminal_position(sa)); q = b.mapToScene(b.terminal_position(sb))
        mid = (p.x()+q.x())/2
        return (a, sa, b, sb, self.wire_label.text(), round(mid/20)*20-mid, 0, self.wire_style.currentData())

    def state(self, shared=False):
        return {'version': 1, 'nodes': [[item.kind, item.label, item.x(), item.y(), item.rotation(), item.scale()] + ([dict(item.ports)] if item.ports is not None else []) for item in self.components],
                'edges': [[self.components.index(a), sa, self.components.index(b), sb, label, offset, offset_y, style] for a, sa, b, sb, label, offset, offset_y, style in self.connections],
                'strokes': list(self.strokes) if shared else copy.deepcopy(self.strokes)}

    def checkpoint(self):
        current = self.state(shared=True)
        if current == self._history[self._history_index]: return
        self._history = self._history[:self._history_index+1]
        self._history.append(current)
        if len(self._history) > 101: self._history.pop(0)
        self._history_index = len(self._history)-1

    def undo_sketch(self):
        if self._history_index > 0:
            self._history_index -= 1; self.load_state(self._history[self._history_index], reset_history=False)

    def redo_sketch(self):
        if self._history_index + 1 < len(self._history):
            self._history_index += 1; self.load_state(self._history[self._history_index], reset_history=False)

    def load_state(self, state, reset_history=True):
        nodes, edges = state.get('nodes'), state.get('edges')
        strokes = validate_ink({'version': 1, 'strokes': state.get('strokes', [])})
        if any(s['page'] != 0 for s in strokes): raise ValueError('Ungültige Skizzenseite')
        if not isinstance(nodes, list) or not isinstance(edges, list) or len(nodes) > 500 or len(edges) > 1000: raise ValueError('Ungültige Skizzenstruktur')
        valid_nodes, valid_edges = [], []
        for entry in nodes:
            if not isinstance(entry, list) or len(entry) not in (6, 7) or entry[0] not in TYPES.values() or not isinstance(entry[1], str) or len(entry[1]) > 200: raise ValueError('Ungültiges Bauteil')
            if not all(type(v) in (float, int) and math.isfinite(v) and abs(v) < 10000000 for v in entry[2:6]) or not .1 <= entry[5] <= 10: raise ValueError('Ungültige Bauteilposition')
            if len(entry) == 7:
                ports = entry[6]
                if entry[0] not in SHAPES or not isinstance(ports, dict) or set(ports) != set(PORT_SIDES) or any(type(ports[s]) is not int or not 0 <= ports[s] <= (5 if s in ('left','right') else 7) for s in PORT_SIDES): raise ValueError('Ungültige Anschlüsse')
            valid_nodes.append(entry)
        for entry in edges:
            if not isinstance(entry, list) or len(entry) not in (6, 7, 8) or type(entry[0]) is not int or type(entry[2]) is not int or not (0 <= entry[0] < len(nodes) and 0 <= entry[2] < len(nodes)) or not isinstance(entry[4], str) or len(entry[4]) > 200 or not all(type(v) in (int, float) and math.isfinite(v) and abs(v) <= 10000000 for v in entry[5:min(len(entry),7)]): raise ValueError('Ungültige Verbindung')
            if len(entry) == 6: entry = entry + [0]
            if len(entry) == 7: entry = entry + ['solid']
            if entry[7] not in LINE_STYLE_VALUES: raise ValueError('Ungültiger Linienstil')
            for idx, key in ((entry[0],entry[1]),(entry[2],entry[3])):
                node = nodes[idx]
                if len(node) == 6:
                    if type(key) is not int or key not in (-1, 1): raise ValueError('Ungültiger Anschluss')
                elif not isinstance(key, str) or ':' not in key:
                    raise ValueError('Ungültiger Anschluss')
                else:
                    side, number = key.split(':', 1)
                    if side not in PORT_SIDES or not number.isdigit() or int(number) >= node[6][side]: raise ValueError('Ungültiger Anschluss')
            valid_edges.append(entry)
        self.cancel_terminal(); self.connections.clear(); self.strokes = strokes
        self.view.ink_selected = None; self.view.ink_selection = set(); self.view.ink_active = None; self.view.ink_origin = None
        for item in self.components: self.scene.removeItem(item)
        self.components.clear(); self.redraw()
        for entry in valid_nodes:
            kind, label, x, y, angle, scale = entry[:6]
            item = Component(kind, label, self.redraw, dict(entry[6]) if len(entry) == 7 else None); self.scene.addItem(item); self.components.append(item)
            item.setPos(x, y); item.setRotation(angle); item.setScale(scale)
        for a, sa, b, sb, label, offset, offset_y, style in valid_edges: self.connections.append((self.components[a], sa, self.components[b], sb, label, offset, offset_y, style))
        self.redraw()
        self.view.viewport().update()
        self.update_port_controls()
        if reset_history: self._history = [self.state()]; self._history_index = 0

    def cancel_terminal(self):
        if self.pending_terminal:
            item, _ = self.pending_terminal; item.pending_side = None; item.update()
        self.pending_terminal = None
        self.connection_help.setText('Bauteile aus der Bibliothek auf das Raster ziehen. Anschlüsse anklicken. Strg+Mausrad zoomt.')

    def rotate_selected(self):
        for item in self.components:
            if item.isSelected(): item.setRotation((item.rotation()+90) % 360)
        self.redraw(); self.checkpoint()

    def apply_properties(self):
        for item in self.components:
            if item.isSelected():
                if self.label.text().strip(): item.label = self.label.text().strip()
                item.setScale(self.scale_control.value()); item.update()
        self.redraw(); self.checkpoint()

    def arrange_circle(self):
        if not self.components: return
        for i, item in enumerate(self.components):
            angle = 2 * math.pi * i / len(self.components)
            item.setPos(380 + 180 * math.cos(angle), 200 + 160 * math.sin(angle))
        self.redraw(); self.checkpoint()
