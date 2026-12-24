"""Local project tree and a small CSV table; no external service is required."""
import ast
import csv
import operator
import re
from pathlib import Path

from PySide6.QtCore import QDir, Signal, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileSystemModel, QHBoxLayout,
                               QInputDialog, QLabel, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QTreeView, QVBoxLayout, QWidget)


def column_name(index):
    result = ''; index += 1
    while index:
        index, remainder = divmod(index - 1, 26); result = chr(65 + remainder) + result
    return result


def calculate_cell(rows, row, column, active=None):
    active = set() if active is None else active
    key = (row, column)
    if key in active: raise ValueError('Zirkelbezug')
    active.add(key)
    try:
        value = rows[row][column].strip() if row < len(rows) and column < len(rows[row]) else ''
        if not value: return 0
        if not value.startswith('='): return float(value.replace(',', '.'))
        expression = ast.parse(value[1:], mode='eval')
        operations = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
        def visit(node):
            if isinstance(node, ast.Expression): return visit(node.body)
            if isinstance(node, ast.Constant) and type(node.value) in (int, float): return node.value
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                result = visit(node.operand); return result if isinstance(node.op, ast.UAdd) else -result
            if isinstance(node, ast.BinOp) and type(node.op) in operations: return operations[type(node.op)](visit(node.left), visit(node.right))
            if isinstance(node, ast.Name) and re.fullmatch(r'[A-Za-z]{1,3}[1-9][0-9]{0,5}', node.id):
                m = re.fullmatch(r'([A-Za-z]+)([0-9]+)', node.id); col = 0
                for char in m.group(1).upper(): col = col * 26 + ord(char) - 64
                return calculate_cell(rows, int(m.group(2))-1, col-1, active)
            raise ValueError('Nicht unterstützte Formel')
        return visit(expression)
    finally: active.remove(key)


class CsvTable(QDialog):
    def __init__(self, path, parent=None):
        super().__init__(parent); self.path = Path(path); self.setWindowTitle('Tabelle – ' + self.path.name); self.resize(900, 600)
        with self.path.open(encoding='utf-8-sig', newline='') as stream:
            sample = stream.read(8192); stream.seek(0)
            try: self.delimiter = csv.Sniffer().sniff(sample, delimiters=';,\t').delimiter
            except csv.Error: self.delimiter = ';'
            rows = list(csv.reader(stream, delimiter=self.delimiter))
        self.table = QTableWidget(max(30, len(rows)), max(10, max((len(row) for row in rows), default=0)))
        self.update_column_headers()
        for r, row in enumerate(rows):
            for c, value in enumerate(row): self.table.setItem(r, c, QTableWidgetItem(value))
        self.dirty = False; self.table.itemChanged.connect(self.cell_changed)
        layout = QVBoxLayout(self); self.info = QLabel('CSV mit Semikolon. Formeln: =A1+B1, + − * / und Klammern.')
        layout.addWidget(self.info); layout.addWidget(self.table)
        self.table.currentCellChanged.connect(self.show_result)
        bar = QHBoxLayout()
        for title, fn in (('Zeile hinzufügen', lambda: self.table.setRowCount(self.table.rowCount()+1)), ('Spalte hinzufügen', self.add_column), ('Speichern', self.save)):
            button = QPushButton(title); button.clicked.connect(fn); bar.addWidget(button)
        bar.addStretch(); layout.addLayout(bar)

    def values(self):
        return [[self.table.item(r, c).text() if self.table.item(r, c) else '' for c in range(self.table.columnCount())] for r in range(self.table.rowCount())]

    def update_column_headers(self):
        self.table.setHorizontalHeaderLabels([column_name(i) for i in range(self.table.columnCount())])

    def add_column(self):
        self.table.setColumnCount(self.table.columnCount()+1); self.update_column_headers()

    def cell_changed(self, item):
        self.dirty = True; self.show_result(item.row(), item.column())

    def show_result(self, row, col, *_):
        if row < 0 or col < 0: return
        try: self.info.setText('Ergebnis: ' + str(calculate_cell(self.values(), row, col)))
        except (ValueError, SyntaxError, ZeroDivisionError, RecursionError, OverflowError): self.info.setText('Text oder ungültige Formel')

    def save(self):
        rows = self.values()
        while rows and not any(rows[-1]): rows.pop()
        for row in rows:
            while row and not row[-1]: row.pop()
        temporary = self.path.with_name(self.path.name + '.tmp')
        try:
            with temporary.open('w', encoding='utf-8-sig', newline='') as stream: csv.writer(stream, delimiter=self.delimiter).writerows(rows)
            temporary.replace(self.path); self.dirty = False; self.info.setText('Tabelle gespeichert.')
        except OSError as exc: QMessageBox.warning(self, 'Speichern fehlgeschlagen', str(exc))

    def closeEvent(self, event):
        if self.dirty:
            choice = QMessageBox.question(self, 'Tabelle', 'Änderungen an der Tabelle speichern?', QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if choice == QMessageBox.Cancel: event.ignore(); return
            if choice == QMessageBox.Save:
                self.save()
                if self.dirty: event.ignore(); return
        event.accept()


class WorkspaceBrowser(QWidget):
    openRequested = Signal(str)
    newProjectRequested = Signal()

    def __init__(self, root, parent=None):
        super().__init__(parent); self.root = Path(root).resolve()
        layout = QVBoxLayout(self); layout.setContentsMargins(2, 2, 2, 2)
        self.model = QFileSystemModel(self); self.model.setFilter(QDir.AllDirs | QDir.Files | QDir.NoDotAndDotDot)
        self.model.setNameFilters(['projekt.json', '*.tex', '*.txt', '*.pdf', '*.docx', '*.csv', '*.xlsx', '*.pptx'])
        self.model.setNameFilterDisables(False); self.model.setRootPath(str(self.root))
        self.tree = QTreeView(); self.tree.setModel(self.model); self.tree.setRootIndex(self.model.index(str(self.root)))
        self.tree.setHeaderHidden(True); self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        for column in range(1, 4): self.tree.hideColumn(column)
        self.tree.doubleClicked.connect(self.open_index); layout.addWidget(self.tree, 1)
        row = QHBoxLayout()
        for title, fn in (('Ordner +', self.create_folder), ('Projekt +', self.newProjectRequested.emit), ('Tabelle +', self.create_table)):
            button = QPushButton(title); button.clicked.connect(fn); row.addWidget(button)
        layout.addLayout(row)

    def selected_directory(self):
        index = self.tree.currentIndex()
        path = Path(self.model.filePath(index)) if index.isValid() else self.root
        path = path if path.is_dir() else path.parent
        try:
            resolved = path.resolve()
            return resolved if resolved.is_relative_to(self.root) else self.root
        except OSError: return self.root

    def create_named(self, title, suffix='', folder=False):
        name, ok = QInputDialog.getText(self, title, 'Name:')
        name = name.strip()
        if not ok: return None
        if not name or name in ('.', '..') or name.endswith(('.', ' ')) or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or re.fullmatch(r'(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', name, re.I):
            QMessageBox.warning(self, title, 'Bitte einen gültigen Windows-Dateinamen eingeben.'); return None
        target = self.selected_directory() / (name if not suffix or name.lower().endswith(suffix) else name + suffix)
        try:
            if folder: target.mkdir()
            else:
                with target.open('x', encoding='utf-8', newline=''): pass
            return target
        except OSError as exc: QMessageBox.warning(self, title, str(exc)); return None

    def create_folder(self): self.create_named('Neuer Ordner', folder=True)
    def create_table(self):
        path = self.create_named('Neue CSV-Tabelle', '.csv')
        if path: self.openRequested.emit(str(path))

    def open_index(self, index):
        path = Path(self.model.filePath(index))
        if path.is_file() and path.resolve().is_relative_to(self.root): self.openRequested.emit(str(path))


def open_external(path):
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).resolve())))
