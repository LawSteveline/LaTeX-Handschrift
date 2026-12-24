"""Small, scalable coloured icons for the quick-access toolbar."""
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


_ICONS = {
    'undo': '''<path d="M12 8 5 14l7 6v-4h5c5 0 7 3 8 7 1-8-2-12-9-12h-4z" fill="#56b8ff" stroke="#bce5ff" stroke-width="1.3" stroke-linejoin="round"/>''',
    'redo': '''<path d="m20 8 7 6-7 6v-4h-5c-5 0-7 3-8 7-1-8 2-12 9-12h4z" fill="#73ce9d" stroke="#c6f4d8" stroke-width="1.3" stroke-linejoin="round"/>''',
    'copy': '''<rect x="5" y="4" width="15" height="20" rx="2" fill="#b7d9f5" stroke="#eaf6ff" stroke-width="1.2"/><rect x="12" y="9" width="15" height="20" rx="2" fill="#4b9fe6" stroke="#d8f0ff" stroke-width="1.2"/><path d="M15 15h8M15 19h8M15 23h6" fill="none" stroke="#fff" stroke-width="1.3" stroke-linecap="round"/>''',
    'paste': '''<rect x="6" y="5" width="20" height="24" rx="3" fill="#d5a35b" stroke="#ffe2a1" stroke-width="1.3"/><rect x="9" y="9" width="14" height="16" rx="1" fill="#fff8e9"/><rect x="11" y="3" width="10" height="5" rx="2" fill="#8ac0ef" stroke="#e1f3ff" stroke-width="1"/><path d="M12 14h8M12 18h8M12 22h5" fill="none" stroke="#5892c5" stroke-width="1.2" stroke-linecap="round"/>''',
    'render': '''<path d="M8 3h12l5 5v17H8z" fill="#edf5ff" stroke="#a8d1fa" stroke-width="1.2"/><path d="M20 3v6h5" fill="none" stroke="#91bce5" stroke-width="1.2"/><path d="M11 14h10M11 17h7" stroke="#5987b1" stroke-width="1.2"/><path d="M11 25a7 7 0 0 0 12 1M23 26l-1 3m1-3 3 1M23 22a7 7 0 0 0-12-1m0 0 1-3m-1 3-3-1" fill="none" stroke="#20a87c" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"/>''',
    'search': '''<circle cx="13" cy="13" r="8" fill="#a6daf7" fill-opacity=".35" stroke="#81d5ff" stroke-width="2.5"/><path d="m19 19 8 8" stroke="#ffcf70" stroke-width="4" stroke-linecap="round"/><path d="M9 10a5 5 0 0 1 5-2" fill="none" stroke="#e9faff" stroke-width="1.4" stroke-linecap="round"/>''',
}


def quick_icon(name):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">' + _ICONS[name] + '</svg>').encode('utf-8')
    renderer = QSvgRenderer(QByteArray(svg))
    pixmap = QPixmap(64, 64); pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap); renderer.render(painter); painter.end()
    return QIcon(pixmap)
