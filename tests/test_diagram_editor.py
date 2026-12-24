import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPointF, QPoint, Qt, QMimeData
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from diagram_editor import DiagramEditor, sketch_latex, TYPES, ELECTRICAL, COMPONENT_MIME
from main import RenderWorker
from sketch_document import find_blocks, make_block


class DiagramTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def test_move_connect_and_remove(self):
        dialog = DiagramEditor(); dialog.add_component(); dialog.add_component()
        a, b = dialog.components; a.setSelected(True); b.setSelected(True)
        dialog.connect_selected(); self.assertEqual(len(dialog.connections), 1)
        a.setPos(80, 40); b.setPos(300, 100)
        a.setRotation(90); a.setScale(1.5)
        code, electrical = dialog.latex()
        self.assertTrue(electrical); self.assertIn('to[R', code); self.assertIn(' -- ', code); self.assertIn(r'\draw (2,0.5) to[R', code)
        a.setSelected(False); dialog.remove_selected(); self.assertEqual(len(dialog.connections), 0)
        dialog.close()

    def test_grid_terminals_label_and_rotation(self):
        dialog = DiagramEditor(); dialog.add_component(); dialog.add_component()
        a, b = dialog.components; a.setPos(73, 91)
        self.assertEqual((a.x(), a.y()), (80, 100))
        dialog.wire_label.setText('U_1'); dialog.select_terminal(a, -1); dialog.select_terminal(b, 1)
        self.assertEqual(dialog.connections[0][1:4:2], (-1, 1))
        self.assertEqual(dialog.connections[0][4], 'U_1')
        a.setSelected(True); dialog.rotate_selected(); dialog.scale_control.setValue(1.5)
        dialog.label.setText('R_1'); dialog.apply_properties()
        self.assertEqual(a.rotation(), 90); self.assertEqual(a.scale(), 1.5); self.assertEqual(a.label, 'R_1')
        self.assertIn(r'U\_1', dialog.latex()[0]); dialog.close()

    def test_categorized_library_and_mechanical_defaults(self):
        dialog = DiagramEditor()
        roots = [dialog.library.topLevelItem(i) for i in range(dialog.library.topLevelItemCount())]
        self.assertIn('Mechanik', [item.text(0) for item in roots])
        mechanics = next(item for item in roots if item.text(0) == 'Mechanik')
        parts = mechanics.child(0)
        wall = next(parts.child(i) for i in range(parts.childCount()) if parts.child(i).data(0, Qt.UserRole) == 'wall')
        dialog.select_library_item(wall, 0); dialog.add_component()
        self.assertEqual(dialog.components[0].kind, 'wall'); self.assertEqual(dialog.components[0].label, '')
        dialog.kind.setCurrentIndex(dialog.kind.findData('mass')); dialog.add_component()
        self.assertEqual(dialog.components[-1].label, 'm')
        state = dialog.state(); clone = DiagramEditor(); clone.load_state(state)
        self.assertEqual(clone.state(), state)
        dialog.close(); clone.close()

    def test_graphical_mindmap_nodes_and_undo(self):
        dialog = DiagramEditor(); dialog.resize(1100, 700); dialog.show()
        dialog.label.setText('Projekt'); dialog.add_mindmap_node(); dialog.label.clear()
        root = dialog.components[0]; self.assertEqual(root.label, 'Projekt'); self.assertEqual(root.kind, 'bubble')
        QApplication.processEvents()
        plus = dialog.view.mapFromScene(root.mapToScene(QPointF(90, -40)))
        QTest.mouseClick(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, plus)
        self.assertEqual(len(dialog.components), 2)
        self.assertEqual(dialog.components[1].label, 'Idee 1'); self.assertEqual(len(dialog.connections), 1)
        self.assertEqual(dialog.connections[0][:4], (root, 'right:0', dialog.components[1], 'left:0'))
        code, _ = dialog.latex(); self.assertIn('ellipse[x radius=2cm,y radius=1cm]', code)
        self.assertIn('{Projekt}', code); self.assertNotIn('concept color', code)
        dialog.undo_sketch(); self.assertEqual(len(dialog.components), 1); self.assertEqual(len(dialog.connections), 0)
        dialog.close()

    def test_ground_and_damper_geometry(self):
        from diagram_editor import mechanical_latex, Component
        ground = Component('wall', '', lambda: None)
        self.assertEqual(ground.terminal_keys(), (1,)); self.assertEqual(ground.terminal_position(1), QPointF(0, 0))
        self.assertTrue(mechanical_latex('wall', '')[0].startswith(r'\draw (-1,0) -- (1,0)'))
        lines = mechanical_latex('damper', '')
        self.assertTrue(any('(0.15,0.225) -- (0.15,-0.225)' in line for line in lines))
        self.assertTrue(any('(-0.3,0.3) -- (0.5,0.3) -- (0.5,-0.3) -- (-0.3,-0.3)' in line for line in lines))

    def test_drag_library_component_to_zoomed_scrolled_canvas(self):
        dialog = DiagramEditor(); dialog.resize(1200, 750); dialog.show()
        root = dialog.library.topLevelItem(0); branch = root.child(0); resistor = branch.child(0)
        dialog.library.setCurrentItem(resistor)
        with patch('diagram_editor.QDrag') as drag_class:
            dialog.library.startDrag(Qt.CopyAction)
            mime = drag_class.return_value.setMimeData.call_args.args[0]
            self.assertEqual(bytes(mime.data(COMPONENT_MIME)), b'R')
            drag_class.return_value.exec.assert_called_once_with(Qt.CopyAction)
        dialog.library.setCurrentItem(root)
        with patch('diagram_editor.QDrag') as drag_class:
            dialog.library.startDrag(Qt.CopyAction); drag_class.assert_not_called()
        dialog.view.zoom(1.7); dialog.view.centerOn(400, 300); QApplication.processEvents()
        point = QPoint(300, 240); expected = dialog.view.mapToScene(point)
        mime = QMimeData(); mime.setData(COMPONENT_MIME, b'R')
        enter = QDragEnterEvent(point, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(dialog.view.viewport(), enter); self.assertTrue(enter.isAccepted())
        move = QDragMoveEvent(point, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(dialog.view.viewport(), move); self.assertTrue(move.isAccepted())
        drop = QDropEvent(QPointF(point), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(dialog.view.viewport(), drop); self.assertTrue(drop.isAccepted())
        self.assertEqual(len(dialog.components), 1); self.assertEqual(dialog.components[0].kind, 'R')
        self.assertEqual((dialog.components[0].x(), dialog.components[0].y()), (round(expected.x()/20)*20, round(expected.y()/20)*20))
        self.assertEqual(dialog.kind.currentData(), 'R')
        invalid = QMimeData(); invalid.setData(COMPONENT_MIME, b'invalid')
        rejected = QDragEnterEvent(point, Qt.CopyAction, invalid, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(dialog.view.viewport(), rejected); self.assertFalse(rejected.isAccepted())
        dialog.close()

    def test_multiple_ports_wire_styles_and_legacy_roundtrip(self):
        dialog = DiagramEditor(); dialog.resize(1200, 750); dialog.show()
        dialog.kind.setCurrentIndex(dialog.kind.findData('mass')); dialog.add_component(); mass = dialog.components[0]
        mass.setPos(100, 100); mass.setSelected(True)
        dialog.port_controls['bottom'].setValue(2)
        points = [mass.terminal_position(f'bottom:{i}') for i in range(2)]
        self.assertEqual([(p.x(), p.y()) for p in points], [(-20, 60), (20, 60)])
        dialog.kind.setCurrentIndex(dialog.kind.findData('spring')); dialog.add_component(); spring = dialog.components[1]; spring.setPos(300, 240)
        dialog.view.centerOn(200, 150); QApplication.processEvents()
        first = dialog.view.mapFromScene(mass.mapToScene(points[0])); second = dialog.view.mapFromScene(spring.mapToScene(QPointF(-40, 0)))
        QTest.mouseClick(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, first)
        self.assertEqual(dialog.pending_terminal, (mass, 'bottom:0'))
        QTest.mouseClick(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, second)
        self.assertEqual(dialog.connections[0][:4], (mass, 'bottom:0', spring, -1))
        dialog.port_controls['bottom'].setValue(3)
        self.assertEqual([mass.terminal_position(f'bottom:{i}').x() for i in range(3)], [-40, 0, 40])
        edge = dialog.connections[0]
        p = mass.mapToScene(mass.terminal_position(edge[1])); q = spring.mapToScene(spring.terminal_position(edge[3]))
        pos = dialog.view.mapFromScene(QPointF((p.x()+q.x())/2 + edge[5], (p.y()+q.y())/2))
        QTest.mouseClick(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, pos); QApplication.processEvents()
        wire = next(item for item in dialog.line_items if hasattr(item, 'index'))
        self.assertTrue(wire.isSelected())
        dialog.wire_style.setCurrentIndex(dialog.wire_style.findData('dashed')); dialog.change_wire_style(1)
        self.assertEqual(dialog.connections[0][7], 'dashed')
        clone = DiagramEditor(); clone.load_state(dialog.state()); self.assertEqual(clone.state(), dialog.state())
        self.assertIn(r'\draw[dashed]', clone.latex()[0]); self.assertIn('(1.5,-4)', clone.latex()[0])
        clone.components[0].setSelected(True); clone.port_controls['bottom'].setValue(0)
        self.assertEqual(clone.components[0].ports['bottom'], 3)
        clone.scene.clearSelection(); next(item for item in clone.line_items if hasattr(item, 'index')).setSelected(True)
        clone.remove_selected(); clone.components[0].setSelected(True); clone.port_controls['bottom'].setValue(0)
        self.assertEqual(clone.components[0].ports['bottom'], 0)
        legacy = {'version': 1, 'nodes': [['mass', 'm', 100, 100, 0, 1], ['spring', 'c', 300, 100, 0, 1]], 'edges': [[0, 1, 1, -1, '', 0, 0]]}
        clone.load_state(legacy); self.assertIsNone(clone.components[0].ports)
        self.assertEqual(clone.connections[0][7], 'solid')
        clone.components[0].setSelected(True); clone.upgrade_mass()
        self.assertEqual(clone.connections[0][1], 'right:0')
        self.assertEqual(clone.components[0].ports['bottom'], 1)
        clone.port_controls['bottom'].setValue(2); self.assertEqual(clone.components[0].ports['bottom'], 2)
        clone.close(); dialog.close()

    def test_zoom_and_expanding_workspace(self):
        dialog = DiagramEditor(); dialog.resize(1100, 700); dialog.show(); QApplication.processEvents()
        dialog.view.zoom(2); self.assertAlmostEqual(dialog.view.transform().m11(), 2)
        self.assertEqual(dialog.zoom_label.text(), '200 %')
        dialog.view.reset_zoom(); self.assertAlmostEqual(dialog.view.transform().m11(), 1)
        center = dialog.view.viewport().rect().center(); before_pan = dialog.view.mapToScene(center)
        QTest.mousePress(dialog.view.viewport(), Qt.MiddleButton, Qt.NoModifier, center)
        QTest.mouseMove(dialog.view.viewport(), center + QPoint(80, 50), 30)
        QTest.mouseRelease(dialog.view.viewport(), Qt.MiddleButton, Qt.NoModifier, center + QPoint(80, 50))
        self.assertNotEqual(dialog.view.mapToScene(center), before_pan)
        before = dialog.scene.sceneRect(); dialog.view.centerOn(before.right()-100, before.bottom()-100); dialog.view.expand_scene()
        self.assertGreater(dialog.scene.sceneRect().right(), before.right())
        self.assertGreater(dialog.scene.sceneRect().bottom(), before.bottom())
        dialog.kind.setCurrentIndex(dialog.kind.findData('rectangle')); dialog.add_component()
        self.assertGreater(abs(dialog.components[0].x()), 4000)
        self.assertNotIn(str(int(dialog.components[0].x()/40)), dialog.latex()[0])
        dialog.close()

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_shapes_and_line_styles_compile(self):
        ports = {side: 1 for side in ('left', 'right', 'top', 'bottom')}
        nodes = [(kind, '', 100 + i*200, 100, 0, 1, ports.copy()) for i, kind in enumerate(('rectangle','rounded','circle','ellipse','diamond'))]
        edges = [(0,'right:0',1,'left:0','',0,0,'dashed'), (1,'bottom:0',2,'top:0','',0,0,'dotted'), (2,'right:0',3,'left:0','',0,0,'dash dot')]
        code, electric = sketch_latex(nodes, edges)
        self.assertFalse(electric); self.assertIn('rounded corners', code); self.assertIn(r'\draw[dotted]', code)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory); glyphs = path / 'glyphs'; glyphs.mkdir(); work = path / 'work'; work.mkdir()
            clean, hand, _, _ = RenderWorker(code, glyphs)._render_document(code, work, shutil.which('lualatex'), glyphs)
            self.assertTrue(clean.startswith(b'%PDF')); self.assertTrue(hand.startswith(b'%PDF'))

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_mechanical_diagram_has_matching_geometry_and_horizontal_labels(self):
        nodes = [('wall', '', 40, 100, 0, 1), ('spring', 'c', 140, 100, 0, 1),
                 ('mass', 'm', 240, 100, 0, 1), ('damper', 'b', 140, 180, 0, 1),
                 ('spring', 'c2', 340, 100, 270, 1), ('junction', '', 400, 100, 0, 1),
                 ('force', 'F', 480, 100, 0, 1), ('displacement', 'x', 560, 100, 0, 1)]
        code, electric = sketch_latex(nodes, [(0, 1, 1, -1, '', 0, 0), (1, 1, 2, -1, '', 0, 0), (3, 1, 2, -1, '', 0, 0)])
        self.assertFalse(electric); self.assertIn(r'\draw (-0.6,0.25) rectangle (0.6,-0.25);', code)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory); glyphs = path / 'glyphs'; glyphs.mkdir(); work = path / 'work'; work.mkdir()
            clean, hand, _, _ = RenderWorker(code, glyphs)._render_document(code, work, shutil.which('lualatex'), glyphs)
            self.assertTrue(hand.startswith(b'%PDF'))
            import fitz
            document = fitz.open(stream=clean, filetype='pdf')
            lines = [line for block in document[0].get_text('dict')['blocks'] if 'lines' in block for line in block['lines']]
            for label in ('m', 'c2', 'b'):
                textline = next(line for line in lines if any(label in span['text'] for span in line['spans']))
                self.assertAlmostEqual(textline['dir'][0], 1, places=2)

    def test_real_clicks_choose_terminals_including_rotated(self):
        dialog = DiagramEditor(); dialog.resize(1000, 650); dialog.show()
        self.assertGreaterEqual(dialog.kind.count(), 18)
        self.assertFalse(dialog.kind.itemIcon(0).isNull())
        dialog.add_component(); dialog.add_component(); a, b = dialog.components
        b.setRotation(90); b.setScale(1.5); QApplication.processEvents()
        first = dialog.view.mapFromScene(a.mapToScene(QPointF(-40, 0))) + QPoint(-4, 0)
        second = dialog.view.mapFromScene(b.mapToScene(QPointF(40, 0)))
        QTest.mouseClick(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, first)
        self.assertEqual(dialog.pending_terminal, (a, -1)); self.assertEqual(a.pending_side, -1)
        QTest.mouseClick(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, second)
        self.assertEqual(dialog.connections[0][:4], (a, -1, b, 1))
        self.assertIsNone(dialog.pending_terminal)
        QTest.mouseClick(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, second)
        QTest.keyClick(dialog.view, Qt.Key_Escape)
        self.assertIsNone(dialog.pending_terminal); dialog.close()

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_all_electrical_parts_compile(self):
        nodes = [(kind, name, 80, 60 + i * 55, 90 if i % 2 else 0, 1) for i, (name, kind) in enumerate(TYPES.items()) if kind in ELECTRICAL]
        code, electrical = sketch_latex(nodes, [])
        self.assertTrue(electrical)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory); glyphs = path / 'glyphs'; glyphs.mkdir(); work = path / 'work'; work.mkdir()
            source = code + '\n% FORMELBLATT-PAKET: circuitikz\n'
            clean, hand, _, _ = RenderWorker(source, glyphs)._render_document(source, work, shutil.which('lualatex'), glyphs)
            self.assertTrue(clean.startswith(b'%PDF')); self.assertTrue(hand.startswith(b'%PDF'))

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_both_pdfs_for_mixed_sketch(self):
        code, electrical = sketch_latex([('R', 'R_1', 80, 80), ('mass', 'm1', 240, 80), ('spring', 'k', 400, 80), ('damper', 'd', 560, 80)], [(0, 1), (1, 2), (2, 3)])
        self.assertTrue(electrical)
        source = code + '\n% FORMELBLATT-PAKET: circuitikz\n'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory); glyphs = path / 'glyphs'; glyphs.mkdir(); work = path / 'work'; work.mkdir()
            worker = RenderWorker(source, glyphs)
            clean, hand, _, _ = worker._render_document(source, work, shutil.which('lualatex'), glyphs)
            self.assertTrue(clean.startswith(b'%PDF')); self.assertTrue(hand.startswith(b'%PDF'))

    @unittest.skipUnless(shutil.which('lualatex'), 'LuaLaTeX fehlt')
    def test_rotated_scaled_terminals_compile(self):
        code, _ = sketch_latex([('R', 'R1', 80, 80, 90, 1.5), ('C', 'Kondensator', 240, 80, 270, 1)], [(0, -1, 1, 1, 'U_1')])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory); glyphs = path / 'glyphs'; glyphs.mkdir(); work = path / 'work'; work.mkdir()
            worker = RenderWorker(code + '\n% FORMELBLATT-PAKET: circuitikz\n', glyphs)
            clean, hand, _, _ = worker._render_document(worker.source, work, shutil.which('lualatex'), glyphs)
            self.assertTrue(clean.startswith(b'%PDF')); self.assertTrue(hand.startswith(b'%PDF'))
            import fitz
            document = fitz.open(stream=clean, filetype='pdf')
            lines = [line for block in document[0].get_text('dict')['blocks'] if 'lines' in block for line in block['lines']]
            label = next(line for line in lines if any('Kondensator' in span['text'] for span in line['spans']))
            self.assertAlmostEqual(label['dir'][0], 1, places=2)

    def test_drag_wire_keeps_endpoints_and_persists_route(self):
        dialog = DiagramEditor(); dialog.resize(1000, 650); dialog.show()
        dialog.add_component(); dialog.add_component(); a, b = dialog.components
        a.setPos(100, 100); b.setPos(340, 240); dialog.select_terminal(a, 1); dialog.select_terminal(b, -1)
        QApplication.processEvents()
        start = dialog.view.mapFromScene(QPointF(220, 170))
        end = dialog.view.mapFromScene(QPointF(260, 170))
        QTest.mousePress(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(dialog.view.viewport(), end, 50)
        QTest.mouseRelease(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, end)
        self.assertEqual(dialog.connections[0][5], 40)
        QApplication.processEvents()
        start = dialog.view.mapFromScene(QPointF(280, 240))
        end = dialog.view.mapFromScene(QPointF(280, 300))
        QTest.mousePress(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(dialog.view.viewport(), end, 50)
        QTest.mouseRelease(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, end)
        self.assertEqual(dialog.connections[0][6], 60)
        state = dialog.state(); clone = DiagramEditor(); clone.load_state(state)
        self.assertEqual(clone.state(), state)
        code, _ = clone.latex(); self.assertIn('(6.5,-2.5)', code); self.assertIn('(7.5,-7.5)', code)
        dialog.close(); clone.close()

    def test_delete_undo_redo_and_move_with_keyboard(self):
        dialog = DiagramEditor(); dialog.resize(1200, 750); dialog.show()
        dialog.add_component_at('R', QPointF(100, 100)); dialog.add_component_at('C', QPointF(300, 100))
        a, b = dialog.components; dialog.select_terminal(a, 1); dialog.select_terminal(b, -1)
        connected = dialog.state(); dialog.view.centerOn(200, 100); QApplication.processEvents()
        start = dialog.view.mapFromScene(QPointF(100, 100)); end = dialog.view.mapFromScene(QPointF(140, 160))
        QTest.mousePress(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(dialog.view.viewport(), end, 30)
        QTest.mouseRelease(dialog.view.viewport(), Qt.LeftButton, Qt.NoModifier, end)
        self.assertNotEqual(dialog.state(), connected)
        QTest.keyClick(dialog.view, Qt.Key_Z, Qt.ControlModifier); self.assertEqual(dialog.state(), connected)
        dialog.components[0].setSelected(True); QTest.keyClick(dialog.view, Qt.Key_Delete)
        self.assertEqual(len(dialog.components), 1); self.assertEqual(len(dialog.connections), 0)
        QTest.keyClick(dialog.view, Qt.Key_Z, Qt.ControlModifier); self.assertEqual(dialog.state(), connected)
        QTest.keyClick(dialog.view, Qt.Key_Y, Qt.ControlModifier); self.assertEqual(len(dialog.components), 1)
        dialog.close()

    def test_undo_connection_ports_and_reset_history_on_open(self):
        dialog = DiagramEditor(); dialog.add_component_at('mass', QPointF(0, 0)); dialog.add_component_at('spring', QPointF(240, 0))
        dialog.components[0].setSelected(True); dialog.port_controls['bottom'].setValue(3)
        state = dialog.state(); dialog.select_terminal(dialog.components[0], 'right:0'); dialog.select_terminal(dialog.components[1], -1)
        self.assertEqual(len(dialog.connections), 1); dialog.undo_sketch(); self.assertEqual(dialog.state(), state)
        dialog.undo_sketch(); self.assertEqual(dialog.components[0].ports['bottom'], 1)
        dialog.redo_sketch(); self.assertEqual(dialog.state(), state)
        dialog.load_state(state); dialog.undo_sketch(); self.assertEqual(dialog.state(), state)
        dialog.close()

    def test_sketch_comment_roundtrip_and_external_edit_detection(self):
        state = {'version': 1, 'nodes': [['C', 'Kondensator', 80, 120, 270, 1]], 'edges': []}
        code, _ = sketch_latex(state['nodes'], state['edges'])
        identifier, block = make_block(state, code)
        found = find_blocks('Vorher\n' + block + 'Nachher')
        self.assertEqual(found[0][0], identifier); self.assertEqual(found[0][3], state); self.assertTrue(found[0][4])
        changed = block.replace('Kondensator', 'Manuell', 1)
        self.assertFalse(find_blocks(changed)[0][4])

    def test_sketch_dock_insert_reopen_and_conflict(self):
        import main
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(main, 'ROOT', root), patch.object(main, 'STATE_FILE', root / 'state'), patch.object(main, 'WORKSPACE_FILE', root / 'workspace'):
                window = main.MainWindow(); window.editor.setPlainText('Text\n')
                window.open_sketch_editor(); window.sketch_editor.add_component()
                with patch.object(main.QMessageBox, 'question', return_value=main.QMessageBox.Cancel):
                    self.assertFalse(window.confirm_discard())
                self.assertTrue(window.apply_sketch()); original = window.editor.toPlainText()
                self.assertEqual(len(find_blocks(original)), 1)
                with patch.object(main.QInputDialog, 'getItem', side_effect=lambda *args: (args[3][0], True)):
                    window.open_sketch_editor(edit=True)
                self.assertEqual(len(window.sketch_editor.components), 1)
                window.sketch_editor.kind.setCurrentIndex(window.sketch_editor.kind.findData('mass'))
                window.sketch_editor.add_component(); window.sketch_editor.components[-1].setSelected(True)
                window.sketch_editor.port_controls['bottom'].setValue(3); self.assertTrue(window.apply_sketch())
                self.assertEqual(len(find_blocks(window.editor.toPlainText())), 1)
                project = root / 'saved' / 'projekt.json'; project.parent.mkdir()
                window.project_file = project; self.assertTrue(window.save_project())
                restored = main.MainWindow(); restored.load_project_file(project)
                with patch.object(main.QInputDialog, 'getItem', side_effect=lambda *args: (args[3][0], True)):
                    restored.open_sketch_editor(edit=True)
                self.assertEqual(len(restored.sketch_editor.components), 2)
                self.assertEqual(restored.sketch_editor.components[1].ports['bottom'], 3)
                restored._sketch_source_hash = None; restored.editor.document().setModified(False); restored.close()
                window.project_file = window._sketch_project
                window.editor.insertPlainText('manuell')
                with patch.object(main.QMessageBox, 'warning'):
                    self.assertFalse(window.apply_sketch())
                window._sketch_source_hash = None; window.editor.document().setModified(False); window.close()


if __name__ == '__main__': unittest.main()
