import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import fitz
from PySide6.QtCore import QPoint, QPointF, Qt, QEvent
from PySide6.QtGui import QInputDevice, QPointingDevice, QTabletEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QScrollArea

from ink import InkDocument, overlay_pdf, validate_ink
from ink_page import InkPage


def blank_pdf(rotation=0):
    with fitz.open() as document:
        page = document.new_page(width=200, height=300); page.set_rotation(rotation)
        return document.tobytes()


class InkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def test_pdf_overlay_is_vector_and_handles_rotated_pages(self):
        stroke = {'page': 0, 'color': '#CC0000', 'width': 3., 'opacity': .35, 'points': [[40., 50., .5], [100., 50., 1.]]}
        for rotation in (0, 90, 180, 270):
            with self.subTest(rotation=rotation):
                result = overlay_pdf(blank_pdf(rotation), [stroke])
                with fitz.open(stream=result, filetype='pdf') as pdf:
                    page = pdf[0]; drawings = page.get_drawings()
                    self.assertTrue(drawings); self.assertFalse(page.get_images())
                    rect = drawings[0]['rect'] * page.rotation_matrix
                    self.assertAlmostEqual(rect.x0, 40, delta=1); self.assertAlmostEqual(rect.y0, 50, delta=1)
                    self.assertAlmostEqual(drawings[0]['stroke_opacity'], .35, delta=.02)
        with self.assertRaises(ValueError): overlay_pdf(blank_pdf(), [{**stroke, 'page': 2}])
        with self.assertRaises(ValueError): overlay_pdf(blank_pdf(), [{**stroke, 'points': [[999., 10., 1.]]}])
        dot = {**stroke, 'points': [[40., 50., .2], [40., 50., .8]]}
        with fitz.open(stream=overlay_pdf(blank_pdf(), [dot]), filetype='pdf') as pdf: self.assertTrue(pdf[0].get_drawings())
        self.assertEqual(validate_ink({'version': 1, 'strokes': [stroke]})[0]['points'][0][2], .5)

    def test_simulated_tablet_pressure_on_page_and_sketch(self):
        from diagram_editor import DiagramEditor
        device = QPointingDevice('Teststift', 1, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Pen,
                                 QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 1)
        def send(widget, kind, x, pressure):
            buttons = Qt.NoButton if kind == QEvent.TabletRelease else Qt.LeftButton
            event = QTabletEvent(kind, device, QPointF(x, 100), QPointF(x, 100), pressure, 0., 0., 0., 0., 0., Qt.NoModifier, Qt.LeftButton, buttons)
            QApplication.sendEvent(widget, event); self.assertTrue(event.isAccepted())
        ink = InkDocument(); ink.mode = 'pen'; page = InkPage(ink, 0, (200, 300)); page.setStyleSheet('background: white'); page.resize(400, 600); page.show()
        send(page, QEvent.TabletPress, 100, .25); send(page, QEvent.TabletMove, 140, .75); send(page, QEvent.TabletRelease, 160, .6)
        self.assertAlmostEqual(ink.strokes[0]['points'][0][2], .25); self.assertAlmostEqual(ink.strokes[0]['points'][1][2], .75)
        diagram = DiagramEditor(); diagram.resize(1000, 700); diagram.show(); diagram.ink_mode = 'pen'
        send(diagram.view.viewport(), QEvent.TabletPress, 200, .3); send(diagram.view.viewport(), QEvent.TabletMove, 240, .8); send(diagram.view.viewport(), QEvent.TabletRelease, 260, .7)
        self.assertAlmostEqual(diagram.strokes[0]['points'][0][2], .3); self.assertAlmostEqual(diagram.strokes[0]['points'][1][2], .8)
        page.close(); diagram.close()

    def test_page_draw_move_erase_and_undo(self):
        ink = InkDocument(); ink.mode = 'pen'; page = InkPage(ink, 0, (200, 300)); page.resize(400, 600); page.show()
        QTest.mousePress(page, Qt.LeftButton, Qt.NoModifier, QPoint(80, 100))
        QTest.mouseMove(page, QPoint(200, 100), 30)
        QTest.mouseRelease(page, Qt.LeftButton, Qt.NoModifier, QPoint(200, 100))
        self.assertEqual(len(ink.strokes), 1); self.assertEqual(ink.strokes[0]['points'][0][:2], [40., 50.])
        self.assertLess(page.grab().toImage().pixelColor(130, 100).lightness(), 100)
        page.resize(200, 300); self.assertLess(page.grab().toImage().pixelColor(65, 50).lightness(), 100); page.resize(400, 600)
        QTest.keyClick(page, Qt.Key_Z, Qt.ControlModifier); self.assertFalse(ink.strokes)
        QTest.keyClick(page, Qt.Key_Y, Qt.ControlModifier); self.assertEqual(len(ink.strokes), 1)
        ink.mode = 'select'; page.start(QPointF(120, 100)); page.move(QPointF(140, 120)); page.finish(QPointF(140, 120))
        self.assertEqual(ink.strokes[0]['points'][0][:2], [50., 60.]); ink.undo()
        self.assertEqual(ink.strokes[0]['points'][0][:2], [40., 50.])
        ink.mode = 'eraser'; page.start(QPointF(120, 100)); page.finish(QPointF(120, 100))
        self.assertFalse(ink.strokes); ink.undo(); self.assertEqual(len(ink.strokes), 1)
        page.close()

    def test_eraser_gesture_restores_multiple_strokes_in_order(self):
        ink = InkDocument(); ink.mode = 'eraser'; page = InkPage(ink, 0, (200, 300)); page.resize(400, 600)
        for x in (20., 60.):
            ink.add_stroke({'page': 0, 'color': '#000000', 'width': 2., 'opacity': 1., 'points': [[x, 50., 1.]]})
        before = ink.state(); page.start(QPointF(40, 100)); page.move(QPointF(120, 100)); page.finish(QPointF(120, 100))
        self.assertFalse(ink.strokes); ink.undo(); self.assertEqual(ink.state(), before)

    def test_directional_selection_and_group_style_undo(self):
        ink = InkDocument(); ink.mode = 'select'; page = InkPage(ink, 0, (200, 300)); page.resize(200, 300)
        for points in ([[50., 50., 1.], [70., 50., 1.]], [[10., 70., 1.], [110., 70., 1.]], [[140., 100., 1.]]):
            ink.add_stroke({'page': 0, 'color': '#000000', 'width': 2., 'opacity': 1., 'points': points})
        page.start(QPointF(30, 30)); page.move(QPointF(90, 90)); page.finish(QPointF(90, 90))
        self.assertEqual(ink.selection, {0})
        page.start(QPointF(90, 90)); page.move(QPointF(30, 30)); page.finish(QPointF(30, 30))
        self.assertEqual(ink.selection, {0, 1})
        ink.style_selection(color='#CC0000', width=4.)
        self.assertEqual([(s['color'], s['width']) for s in ink.strokes], [('#CC0000', 4.), ('#CC0000', 4.), ('#000000', 2.)])
        ink.undo(); self.assertEqual([(s['color'], s['width']) for s in ink.strokes[:2]], [('#000000', 2.), ('#000000', 2.)])
        ink.redo(); self.assertEqual(ink.strokes[1]['width'], 4.)
        ink.set_selection({0, 1}); QTest.keyClick(page, Qt.Key_Delete)
        self.assertEqual(len(ink.strokes), 1); ink.undo(); self.assertEqual(len(ink.strokes), 3)
        page.close()

    def test_navigation_drag_scrolls_pdf_page(self):
        ink = InkDocument(); page = InkPage(ink, 0, (500, 500)); page.resize(500, 500)
        area = QScrollArea(); area.resize(200, 200); area.setWidget(page); area.show(); QApplication.processEvents()
        area.horizontalScrollBar().setValue(100); area.verticalScrollBar().setValue(100)
        QTest.mousePress(page, Qt.LeftButton, Qt.NoModifier, QPoint(150, 150))
        QTest.mouseMove(page, QPoint(180, 180), 20)
        QTest.mouseRelease(page, Qt.LeftButton, Qt.NoModifier, QPoint(180, 180))
        self.assertLess(area.horizontalScrollBar().value(), 100); self.assertLess(area.verticalScrollBar().value(), 100)
        self.assertEqual(page.cursor().shape(), Qt.OpenHandCursor); area.close()

    def test_toolbar_changes_existing_selection(self):
        import main
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(main, 'ROOT', root), patch.object(main, 'STATE_FILE', root / 'state'), patch.object(main, 'WORKSPACE_FILE', root / 'workspace'):
                window = main.MainWindow(); window.set_ink_mode('select')
                window.ink.add_stroke({'page': 0, 'color': '#000000', 'width': 2., 'opacity': 1., 'points': [[10., 20., 1.]]})
                window.ink.set_selection({0}); window._active_dock = window.clean_dock
                window.ink_color.setCurrentIndex(window.ink_color.findData('#D00000')); window.ink_width.setValue(4.)
                self.assertEqual((window.ink.strokes[0]['color'], window.ink.strokes[0]['width']), ('#D00000', 4.))
                window._saved_ink = window.ink.state(); window.editor.document().setModified(False); window.close()

    def test_sketch_directional_selection_and_style(self):
        from diagram_editor import DiagramEditor
        diagram = DiagramEditor(); diagram.resize(1000, 700); diagram.show(); diagram.ink_mode = 'select'
        view = diagram.view; center = view.mapToScene(QPoint(250, 200))
        x, y = center.x(), center.y()
        diagram.strokes = [
            {'page': 0, 'color': '#000000', 'width': 2., 'opacity': 1., 'points': [[x-10, y, 1.], [x+10, y, 1.]]},
            {'page': 0, 'color': '#000000', 'width': 2., 'opacity': 1., 'points': [[x-80, y+20, 1.], [x+80, y+20, 1.]]}]
        diagram.checkpoint()
        def drag(a, b):
            QTest.mousePress(view.viewport(), Qt.LeftButton, Qt.NoModifier, a)
            QTest.mouseMove(view.viewport(), b, 20)
            QTest.mouseRelease(view.viewport(), Qt.LeftButton, Qt.NoModifier, b)
        drag(QPoint(210, 170), QPoint(290, 240)); self.assertEqual(view.selected_strokes(), {0})
        drag(QPoint(290, 240), QPoint(210, 170)); self.assertEqual(view.selected_strokes(), {0, 1})
        view.style_selected_strokes(color='#0055CC', width=5.)
        self.assertEqual([s['width'] for s in diagram.strokes], [5., 5.]); diagram.undo_sketch()
        self.assertEqual([s['width'] for s in diagram.strokes], [2., 2.]); diagram.close()

    def test_project_persistence_and_export(self):
        import main
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(main, 'ROOT', root), patch.object(main, 'STATE_FILE', root / 'state'), patch.object(main, 'WORKSPACE_FILE', root / 'workspace'):
                window = main.MainWindow(); window.editor.setPlainText('Test')
                window.set_ink_mode('marker'); self.assertEqual(window.ink.width, 9.0)
                window.set_ink_mode('pen'); self.assertEqual(window.ink.width, 1.5)
                self.assertAlmostEqual(window.sketch_editor.ink_width * 72 / (40 * 2.54), 1.5)
                path = root / 'project' / 'projekt.json'; path.parent.mkdir(exist_ok=True); window.project_file = path
                window.clean_view.set_image(blank_pdf()); window.ink.add_stroke({'page': 0, 'color': '#0000FF', 'width': 2., 'opacity': 1., 'points': [[10., 20., .6], [60., 80., 1.]]})
                self.assertTrue(window.editor.document().isModified())
                window.editor.document().setModified(False)
                with patch.object(main.QMessageBox, 'exec', return_value=main.QMessageBox.Cancel): self.assertFalse(window.confirm_discard())
                self.assertTrue(window.save_project())
                restored = main.MainWindow(); restored.load_project_file(path)
                self.assertEqual(restored.ink.state(), window.ink.state())
                restored.clean_view.set_image(blank_pdf()); restored.hand_view.set_image(blank_pdf())
                self.assertIs(restored.clean_view.pages[0].ink, restored.ink)
                self.assertIs(restored.hand_view.pages[0].ink, restored.ink)
                target = root / 'out.pdf'
                with patch.object(restored, 'clean_is_current', return_value=True), patch.object(main.QFileDialog, 'getSaveFileName', return_value=(str(target), 'PDF')):
                    restored.export_clean_pdf()
                with fitz.open(target) as pdf: self.assertTrue(pdf[0].get_drawings())
                target_hand = root / 'hand.pdf'
                with patch.object(restored, 'preview_is_current', return_value=True), patch.object(main.QFileDialog, 'getSaveFileName', return_value=(str(target_hand), 'PDF')):
                    restored.export_pdf()
                with fitz.open(target_hand) as pdf: self.assertTrue(pdf[0].get_drawings())
                restored.editor.document().setModified(False); restored.close(); window.editor.document().setModified(False); window.close()

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_sketch_ink_save_undo_and_compile(self):
        from diagram_editor import DiagramEditor
        from main import RenderWorker
        dialog = DiagramEditor(); dialog.resize(1000, 700); dialog.show(); dialog.ink_mode = 'pen'
        QTest.mousePress(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(200, 200))
        QTest.mouseMove(dialog.view.viewport(), QPoint(260, 240), 30)
        QTest.mouseRelease(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(260, 240))
        self.assertEqual(len(dialog.strokes), 1); saved = dialog.state(); code, _ = dialog.latex()
        self.assertIn('line cap=round', code)
        dialog.undo_sketch(); self.assertFalse(dialog.strokes); dialog.redo_sketch(); self.assertEqual(dialog.state(), saved)
        dialog.ink_mode = 'select'
        QTest.mousePress(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(230, 220))
        QTest.mouseMove(dialog.view.viewport(), QPoint(260, 250), 30)
        QTest.mouseRelease(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(260, 250))
        self.assertNotEqual(dialog.state(), saved); dialog.undo_sketch(); self.assertEqual(dialog.state(), saved)
        clone = DiagramEditor(); clone.load_state(saved); self.assertEqual(clone.state(), saved)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory); glyphs = path / 'glyphs'; glyphs.mkdir(); work = path / 'work'; work.mkdir()
            clean, hand, _, _ = RenderWorker(code, glyphs)._render_document(code, work, shutil.which('lualatex'), glyphs)
            with fitz.open(stream=clean, filetype='pdf') as pdf: self.assertTrue(pdf[0].get_drawings())
            self.assertTrue(hand.startswith(b'%PDF'))
        clone.close(); dialog.close()


if __name__ == '__main__': unittest.main()
