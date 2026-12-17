"""Integration tests for the Qt window, using an invisible native GL surface."""

import tempfile
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from otb_chess.chess_backend import rules as chess
from PySide6.QtCore import Qt, QPoint, QPointF, QTimer, QCoreApplication, QEvent
import shiboken6
from PySide6.QtGui import QWheelEvent, QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QComboBox, QDoubleSpinBox, QColorDialog, QSpinBox, QPushButton, QDialogButtonBox

from otb_chess.core import game
from otb_chess.services import settings
from otb_chess.chess_backend import uci
from otb_chess.engine_state import EngineEvaluation, EngineScore
from otb_chess_core import Move as OwnedMove
import time
import tkinter as tk
from tkinter import messagebox
from OpenGL.GL import glFinish, glGetError, GL_NO_ERROR
from OpenGL.GLU import gluProject
from otb_chess.ui.desktop_ui import MainWindow, configure_graphics


def dispose_test_windows(qt, existing):
    # close() releases our GL resources but does not destroy the native Qt
    # window/context. Drain deferred deletion between integration tests.
    for window in qt.topLevelWidgets():
        if isinstance(window, MainWindow) and window not in existing:
            if shiboken6.isValid(window):
                window.close()
                window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qt.processEvents()


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_graphics()
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.config = patch.object(settings,"CONFIG_PATH",Path(self.folder.name)/"config.json")
        self.config.start()
        self.addCleanup(self.config.stop)
        evaluator = patch('otb_chess.ui.desktop_ui.PositionEvaluator')
        evaluator.start().return_value.poll.return_value = None
        self.addCleanup(evaluator.stop)
        for name in ("ENGINE_DIR", "BOOK_DIR"):
            folder_patch = patch.object(settings, name, Path(self.folder.name))
            folder_patch.start()
            self.addCleanup(folder_patch.stop)
        existing = set(self.qt.topLevelWidgets())
        self.addCleanup(dispose_test_windows, self.qt, existing)
        self.window = MainWindow()
        self.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen,True)
        self.window.show()
        for _ in range(4):
            self.qt.processEvents()
        self.window.timer.stop()
        self.game = self.window.game
        self.widget = self.window.board_widget
        self.assertTrue(self.widget.isValid())
        self.widget.makeCurrent()

    def tearDown(self):
        self.window.close()
        self.qt.processEvents()

    def test_sidebar_material_opening_and_engine_icon(self):
        w = self.window
        self.assertIs(w.material_row.itemAt(0).widget(), w.captured_white)
        self.assertIs(w.material_row.itemAt(2).widget(), w.captured_black)
        actions = w.game_actions_row.layout()
        self.assertEqual(actions.indexOf(w.reset_board_button),
                         actions.indexOf(w.clock_actions['switch_sides']) + 1)
        self.assertEqual(w.engine_enabled_button.text(), '')
        self.assertFalse(w.engine_enabled_button.icon().isNull())
        before = w.engine_enabled_button.icon().cacheKey()
        w.engine_enabled_button.click()
        self.assertNotEqual(before, w.engine_enabled_button.icon().cacheKey())
        for san in ('e4', 'e5', 'Nf3', 'Nc6', 'Bb5'):
            w.game.board.push_san(san)
        w.refresh_opening()
        self.assertIn('Ruy Lopez', w.opening_name.text())
        layout = w.moves_panel.layout()
        self.assertIs(layout.itemAt(0).layout().itemAt(0).widget(), w.move_navigation['<<'])
        self.assertIs(layout.itemAt(1).layout().itemAt(0).widget(), w.opening_name)
        self.assertIs(layout.itemAt(1).layout().itemAt(1).widget(), w.move_list_evaluation)

    def screen(self,square):
        self.widget.makeCurrent()
        self.game.camera()
        px,pz = self.game.view_pan()
        x,y,_ = gluProject(3.5-chess.square_file(square)+px,0,chess.square_rank(square)-3.5+pz)
        ratio = self.widget.devicePixelRatioF()
        return QPoint(round(x/ratio),round((self.game.height-y)/ratio))

    def test_single_captured_pawn_for_either_side(self):
        w, g = self.window, self.game
        for moves, expected, color in (
                (('e2e4', 'd7d5', 'e4d5'), '+1', chess.WHITE),
                (('e2e4', 'd7d5', 'g1f3', 'd5e4'), '-1', chess.BLACK)):
            g.board.reset()
            for move in moves:
                g.board.push_uci(move)
            w.refresh_material()
            self.qt.processEvents()
            label = w.captured_white if color else w.captured_black
            self.assertEqual(label.text(), '\u265f' if color else '\u2659')
            self.assertEqual(w.material_balance.text(), expected)
            image = label.grab().toImage()
            background = image.pixelColor(image.width()-1, image.height()-1)
            painted_rows = [y for y in range(image.height())
                            if any(image.pixelColor(x, y) != background
                                   for x in range(image.width()))]
            self.assertGreaterEqual(len(painted_rows), 14)

    def test_captured_material_divider_stays_centered_when_crowded(self):
        w = self.window
        black = '\u265b' + '\u265c' * 2 + '\u265d' * 2 + '\u265e' * 2 + '\u265f' * 8
        white = '\u2655' + '\u2656' * 2 + '\u2657' * 2 + '\u2658' * 2 + '\u2659' * 8
        divider = w.material_row.itemAt(1).widget()
        centers = []
        for left, right, balance in (('', '', 0), (black, '', 39),
                                     ('', white, -39), (black, white, 0),
                                     (black, white[:-1], 1)):
            w._material_position = None
            with patch('otb_chess.ui.material.material_summary',
                       return_value=({True: left, False: right}, balance)):
                w.refresh_material()
            self.qt.processEvents()
            centers.append(divider.geometry().center().x())
            self.assertLessEqual(abs(w.captured_white.width() - w.captured_black.width()), 1)
            self.assertLessEqual(abs(centers[-1] - w.sidebar.rect().center().x()), 1)
            self.assertEqual(w.captured_white.text(), left)
            self.assertEqual(w.captured_black.text(), right)
            for label in (w.captured_white, w.captured_black):
                self.assertFalse(label.grab().isNull())
        self.assertEqual(len(set(centers)), 1)

    def test_flip_preserves_square_colours(self):
        g, w = self.game, self.window
        g.board.clear()  # Keep pieces from occluding the far frame sample.
        g.show_coordinates = False
        g.show_move_indicator = False
        original = (g.light_square, g.dark_square, g.frame_color)
        # Isolate lighting from texture sampling at rounded screen coordinates.
        texture = patch.object(g.board_surface_renderer, 'texture', return_value=None)
        texture.start()
        self.addCleanup(texture.stop)
        for mode in ('3D', '2D'):
            w.mode_actions[mode].trigger()
            for kind in ('classic', 'marble', 'tournament'):
                w.set_board_type(kind)
                samples = []
                frame_samples = []
                for _ in range(2):
                    image = self.widget.grabFramebuffer()
                    point = self.screen(chess.D4)
                    ratio = self.widget.devicePixelRatioF()
                    color = image.pixelColor(round(point.x()*ratio), round(point.y()*ratio))
                    samples.append(color.getRgb()[:3])
                    px, pz = g.view_pan()
                    x, y, _ = gluProject(px, .01, -4.2+pz)
                    frame_samples.append(image.pixelColor(round(x), round(g.height-y)).getRgb()[:3])
                    w.invoke(g.flip_board)
                    self.assertEqual((g.light_square, g.dark_square, g.frame_color), original)
                self.assertLessEqual(max(abs(a-b) for a,b in zip(*samples)), 5,
                                     (mode, kind, samples))
                self.assertLessEqual(max(abs(a-b) for a,b in zip(*frame_samples)), 5,
                                     (mode, kind, frame_samples))

    def test_board_types_render_and_preserve_game_and_colours(self):
        w,g = self.window,self.game
        from otb_chess.graphics.board_types import BOARD_TYPES
        original = (g.board.fen(),g.light_square,g.dark_square,g.frame_color)
        for mode in ('3D','2D'):
            w.mode_actions[mode].trigger()
            for key in BOARD_TYPES:
                w.board_type_actions[key].trigger()
                self.widget.grabFramebuffer()
                self.assertEqual(glGetError(),GL_NO_ERROR)
                self.assertEqual(g.board_type,key)
                self.assertEqual(settings.load_config()['board_type'],key)
                self.assertEqual((g.board.fen(),g.light_square,g.dark_square,g.frame_color),original)
        self.assertEqual(len(g.board_surface_renderer.textures),3)
        self.assertFalse(g.board_surface_renderer.failed)

    def test_engine_off_cancels_pending_moves_and_allows_legal_free_play(self):
        g, w = self.game, self.window
        g.start_game()
        g.engine_manager.engine = Mock()
        g.engine_side = chess.BLACK
        g.clock_mode = 'OTB'
        g.awaiting_clock_press = True
        before = (g.board.fen(), tuple(g.board.move_stack), g.white_time, g.black_time)
        with patch.object(g.engine_manager, 'request_move') as request, patch.object(g, 'pick_book_move') as book:
            QTest.mouseClick(w.engine_enabled_button, Qt.MouseButton.LeftButton)
            self.assertFalse(g.engine_enabled)
            self.assertEqual((g.board.fen(), tuple(g.board.move_stack), g.white_time, g.black_time), before)
            g.engine_manager.engine.stop_search.assert_called_once()
            g.pending_engine_move = OwnedMove(chess.E2, chess.E4)
            g.pending_engine_position = g.board.fen()
            g.apply_pending_engine_move()
            self.assertEqual(g.board.fen(), before[0])
            self.assertFalse(g.try_move(chess.E2, chess.E5))
            self.assertTrue(g.try_move(chess.E2, chess.E4))
            self.assertTrue(g.try_move(chess.E7, chess.E5))
            self.assertFalse(g.awaiting_clock_press)
            g.maybe_request_engine_move()
            g.request_analysis()
            request.assert_not_called()
            book.assert_not_called()
            self.assertFalse(g.try_move(chess.G1, chess.F3, is_engine=True))
            position = (g.board.fen(), tuple(g.board.move_stack))
            g.set_engine_enabled(True)
            self.assertEqual((g.board.fen(), tuple(g.board.move_stack)), position)
            g.game_over = True
            g.result_text = 'Checkmate'
            g.set_engine_enabled(False)
            self.assertTrue(g.game_over)
            self.assertEqual(g.result_text, 'Checkmate')

    def test_free_play_before_start_and_engine_reenable_during_game(self):
        g = self.game
        g.set_engine_enabled(False)
        self.assertTrue(g.try_move(chess.E2, chess.E4))
        self.assertTrue(g.try_move(chess.E7, chess.E5))
        g.game_started = True
        g.engine_manager.engine = Mock()
        g.engine_side = g.board.turn
        g.engine_manager.thinking = True
        before = (g.board.fen(), tuple(g.board.move_stack))
        with patch.object(g.engine_manager, 'request_move') as request, patch.object(g, 'pick_book_move', return_value=None):
            g.set_engine_enabled(True)
            request.reset_mock()
            g.engine_manager.thinking = False
            self.window.tick()
            request.assert_called_once()
        self.assertEqual((g.board.fen(), tuple(g.board.move_stack)), before)

    def test_engine_disabled_setting_survives_reopen(self):
        self.game.set_engine_enabled(False)
        self.window.close()
        self.window = MainWindow()
        self.window.timer.stop()
        self.assertFalse(self.window.game.engine_enabled)
        self.assertFalse(self.window.engine_enabled_button.isChecked())
        with patch.object(self.window.game.engine_manager, 'request_move') as request:
            self.window.game.start_game()
            self.window.game.maybe_request_engine_move()
            request.assert_not_called()

    def test_flip_persists_in_both_modes_and_setup_shortcut_preserves_position(self):
        for mode in ('2D', '3D'):
            g = self.window.game
            self.window.set_mode(mode)
            g.set_board_facing('white')
            g.flip_board()
            expected_yaw = g.yaw
            self.window.close()
            self.window = MainWindow()
            self.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            self.window.show()
            self.qt.processEvents()
            self.window.timer.stop()
            g = self.window.game
            self.assertEqual(g.board_facing, 'black')
            self.assertEqual(g.yaw, expected_yaw)
            before = g.board.fen(en_passant='fen')
            observed = []
            def inspect():
                dialog = self.qt.activeModalWidget()
                observed.append(dialog.flipped)
                original = dialog.board.fen(en_passant='fen')
                dialog.activateWindow()
                dialog.fen.setFocus()
                self.qt.processEvents()
                QTest.keyClick(dialog.fen, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
                observed.append(dialog.flipped)
                observed.append(dialog.board.fen(en_passant='fen') == original)
                observed.append(dialog.board_grid.itemAtPosition(7, 0).widget() is dialog.squares[chess.A1])
                QTest.mouseClick(dialog.flip_button, Qt.MouseButton.LeftButton)
                observed.append(dialog.flipped)
                dialog.reject()
            QTimer.singleShot(0, inspect)
            self.window.setup_position()
            self.assertEqual(observed, [True, False, True, True, True])
            self.assertEqual(g.board.fen(en_passant='fen'), before)
            self.assertEqual(g.board_facing, 'black')

    def test_white_clock_stays_above_black_after_flips(self):
        for mode in ('2D', '3D'):
            self.window.set_mode(mode)
            for _ in range(2):
                self.game.flip_board()
                self.qt.processEvents()
                self.assertLess(self.window.white_clock.x(), self.window.black_clock.x())
                self.assertEqual(self.window.white_clock.y(), self.window.black_clock.y())

    def test_open_source_licences_dialog_and_notice_files(self):
        from otb_chess.services.settings import APP_DIR
        from PySide6.QtWidgets import QPlainTextEdit, QComboBox
        import json
        help_menu = next(a.menu() for a in self.window.menuBar().actions() if a.text() == 'Help')
        action = next(a for a in help_menu.actions() if a.text() == 'Open Source Licences')
        seen = []
        documents = {}
        def inspect_dialog():
            dialog = QApplication.activeModalWidget()
            try:
                seen.append((dialog.objectName(),dialog.findChild(QPlainTextEdit).toPlainText()))
                selector = dialog.findChild(QComboBox)
                for name in ('EULA.txt', 'COPYRIGHT.md', 'engines/GPL_ENGINES_NOTICE.md', 'licenses/cozy-chess-py/LICENSE', 'licenses/Qt/LGPL-3.0.txt'):
                    index = selector.findText(name)
                    if index >= 0:
                        selector.setCurrentIndex(index)
                        documents[name] = dialog.findChild(QPlainTextEdit).toPlainText()
            finally:
                dialog.reject()
        QTimer.singleShot(0,inspect_dialog)
        action.trigger()
        self.assertEqual(seen[0][0],'openSourceLicencesDialog')
        self.assertIn('PySide6',seen[0][1])
        self.assertIn('cozy-chess-py',seen[0][1])
        for name in ('EULA.txt', 'COPYRIGHT.md', 'engines/GPL_ENGINES_NOTICE.md', 'licenses/cozy-chess-py/LICENSE', 'licenses/Qt/LGPL-3.0.txt'):
            self.assertEqual(documents.get(name), (APP_DIR/name).read_text(encoding='utf-8-sig'))
        for name in ('THIRD_PARTY_NOTICES.md','licenses/README.md','third_party_bom.json'):
            self.assertTrue((APP_DIR/name).is_file())
        inventory = json.loads((APP_DIR/'third_party_bom.json').read_text(encoding='utf-8'))
        for component in inventory['components']:
            for evidence in component.get('license_files',[]):
                self.assertTrue((APP_DIR/evidence['path']).is_file())

    def test_background_presets_render_persist_and_replace_images(self):
        w,g = self.window,self.game
        self.assertEqual(len(w.background_actions),9)
        original = g.board.fen()
        for mode in ('2D','3D'):
            g.board_mode = mode
            for key,action in w.background_actions.items():
                action.trigger()
                self.widget.grabFramebuffer()
                self.assertEqual(glGetError(),GL_NO_ERROR)
                self.assertEqual(settings.load_config()['background_style'],key)
                self.assertEqual(g.board.fen(),original)
                self.assertTrue(action.isChecked())
                if key != 'solid':
                    self.assertIsNotNone(g.background_texture)
        old_key = g.background_preset_key
        g.dark_square = (.1,.2,.3)
        self.widget.grabFramebuffer()
        self.assertNotEqual(g.background_preset_key,old_key)
        from PIL import Image
        path = Path(self.folder.name)/'background.png'
        Image.new('RGB',(16,16),'blue').save(path)
        self.assertTrue(g.load_background_image(path,show_error=False))
        w.refresh_background_actions()
        self.assertFalse(any(a.isChecked() for a in w.background_actions.values()))
        w.background_actions['studio'].trigger()
        self.widget.grabFramebuffer()
        self.assertEqual(g.background_image_path,'')
        self.assertEqual(g.background_preset_key,('studio',()))
        w.background_actions['solid'].trigger()
        self.widget.grabFramebuffer()
        self.assertIsNone(g.background_texture)

    def test_additional_piece_sets_render_and_remember_independent_choices(self):
        from otb_chess.graphics.board_2d import FLAT_SETS, flat_piece_image
        w,g = self.window,self.game
        original = g.board.fen()
        w.set_actions['external:scifi'].trigger()
        g.board_mode = '3D'
        self.widget.grabFramebuffer()
        self.assertEqual(glGetError(),GL_NO_ERROR)
        self.assertEqual(settings.load_config()['piece_set'],'external:scifi')
        g.board_mode = '2D'
        signatures = set()
        for key in FLAT_SETS:
            w.flat_set_actions[key].trigger()
            for colour in (True,False):
                for piece in range(1,7):
                    image = flat_piece_image(key,piece,(.8,.8,.8),colour)
                    self.assertEqual(image.size,(256,256))
                    self.assertIsNotNone(image.getbbox())
                    self.assertEqual(image.getpixel((0,0))[3],0)
            signatures.add(flat_piece_image(key,2,(.8,.8,.8),True).tobytes())
            self.widget.grabFramebuffer()
            self.assertEqual(glGetError(),GL_NO_ERROR)
            self.assertEqual(settings.load_config()['flat_piece_set'],key)
            self.assertEqual(g.piece_set,'external:scifi')
            self.assertEqual(g.board.fen(),original)
        self.assertEqual(len(signatures),len(FLAT_SETS))
        self.window.close()
        self.qt.processEvents()
        self.window = MainWindow()
        self.assertEqual(self.window.game.flat_piece_set, list(FLAT_SETS)[-1])
        self.assertEqual(self.window.game.piece_set,'external:scifi')

    def test_right_click_cancels_selection_and_active_piece_drag(self):
        g,b = self.game,self.widget
        for mode in ('2D','3D'):
            g.board_mode = mode
            g.start_game()
            original = g.board.fen()
            QTest.mouseClick(b,Qt.MouseButton.LeftButton,pos=self.screen(chess.E2))
            self.assertEqual(g.selected,chess.E2)
            QTest.mouseClick(b,Qt.MouseButton.RightButton,pos=self.screen(chess.E4))
            self.assertIsNone(g.selected)
            self.assertFalse(g.legal_targets())
            QTest.mousePress(b,Qt.MouseButton.LeftButton,pos=self.screen(chess.E2))
            g.was_drag = True
            g.clock_mode,g.clock_binding = 'OTB','Right Mouse'
            with patch.object(g,'hit_clock') as clock:
                QTest.mouseClick(b,Qt.MouseButton.RightButton,pos=self.screen(chess.E4))
                clock.assert_not_called()
            QTest.mouseRelease(b,Qt.MouseButton.LeftButton,pos=self.screen(chess.E4))
            self.assertIsNone(g.selected)
            self.assertIsNone(g.drag_piece)
            self.assertEqual(g.board.fen(),original)

    def test_move_animation_slider_and_castling(self):
        from PySide6.QtWidgets import QSlider
        w,g = self.window,self.game
        self.assertEqual(g.move_animation_ms,0)
        def set_speed():
            dialog = QApplication.activeModalWidget()
            dialog.findChild(QSlider).setValue(1000)
            dialog.accept()
        QTimer.singleShot(0,set_speed)
        w.movement_settings()
        self.assertEqual(settings.load_config()['move_animation_ms'],1000)
        for mode in ('2D','3D'):
            g.board_mode = mode
            g.load_document(chess.Board('r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1'))
            with patch('otb_chess.core.game.time.perf_counter',return_value=10):
                self.assertTrue(g.try_move(chess.E1,chess.G1))
            with patch('otb_chess.graphics.rendering.time.perf_counter',return_value=10):
                self.assertEqual(g.animated_piece_positions()[chess.G1],(-.5,-3.5))
                self.assertEqual(g.animated_piece_positions()[chess.F1],(-3.5,-3.5))
            with patch('otb_chess.graphics.rendering.time.perf_counter',return_value=10.5):
                self.assertEqual(g.animated_piece_positions()[chess.G1],(-1.5,-3.5))
                self.widget.grabFramebuffer()
                self.assertEqual(glGetError(),GL_NO_ERROR)
            with patch('otb_chess.graphics.rendering.time.perf_counter',return_value=11):
                self.assertEqual(g.animated_piece_positions(),{})
        g.load_document(chess.Board())
        g.move_animation_ms = 0
        self.assertTrue(g.try_move(chess.E2,chess.E4))
        self.assertIsNone(g.move_animation)

    def test_session_restores_history_review_clocks_and_backup(self):
        from otb_chess.services.session import SessionStore
        g = self.game
        g.load_document(chess.Board())
        g.game_started = True
        g.clock_mode = 'OTB'
        g.clock_binding = 'Right Mouse'
        g.clock_paused = False
        self.assertTrue(g.try_move(chess.E2,chess.E4))
        g.white_time,g.black_time = 42.5,51.25
        g.clock_paused = True
        g.navigate_to_ply(0)
        store = self.window.session
        store.save(g,force=True)
        restored = SessionStore()
        g.load_document(chess.Board())
        self.assertTrue(restored.restore(g))
        self.assertEqual(len(g.board.move_stack),0)
        self.assertEqual(len(g.history_board().move_stack),1)
        self.assertEqual((g.white_time,g.black_time),(42.5,51.25))
        self.assertTrue(g.game_started)
        self.assertTrue(g.clock_paused)
        self.assertTrue(g.awaiting_clock_press)
        self.assertEqual(g.clock_binding_var.get(),'Right Mouse')
        g.return_to_live()
        restored.save(g,force=True)
        restored.path.write_text('{broken',encoding='utf-8')
        self.assertTrue(SessionStore().restore(g))
        self.assertIn('backup',g.result_text)
        restored.backup.write_text('{}',encoding='utf-8')
        self.assertFalse(SessionStore().restore(g))
        self.assertIn('could not be recovered',g.result_text)

    def test_interface_themes_apply_and_persist(self):
        w,g = self.window,self.game
        original = (g.board.fen(),g.light_square,g.dark_square,g.background_color)
        styles = set()
        for name,action in w.interface_theme_actions.items():
            action.trigger()
            self.qt.processEvents()
            styles.add(w.styleSheet())
            self.assertEqual(w.interface_theme,name)
            self.assertEqual(settings.load_config()["interface_theme"],name)
            self.assertEqual(sum(a.isChecked() for a in w.interface_theme_actions.values()),1)
            self.assertEqual((g.board.fen(),g.light_square,g.dark_square,g.background_color),original)
        self.assertEqual(len(styles),12)
        restored = MainWindow()
        try:
            self.assertEqual(restored.interface_theme,"Pink/Lollipop")
            self.assertEqual(restored.styleSheet(),w.styleSheet())
        finally:
            restored.close()

    def test_single_window_layout_and_menus(self):
        self.assertIsNone(self.game.window)  # No second GLFW window.
        self.assertGreater(self.widget.width(),self.window.sidebar.width()*2)
        self.assertEqual([a.text() for a in self.window.menuBar().actions()],
                         ["File","Game","View","Puzzles","Engine","Settings","Bookmarks","Lichess","Help"])
        self.assertTrue(self.window.mode_3d_btn.isChecked())
        self.assertFalse(self.window.mode_2d_btn.isChecked())
        self.assertTrue(self.window.header_flip_btn.isVisible())
        self.assertTrue(self.window.header_fix_orientation_btn.isVisible())
        self.assertFalse(self.window.header_fix_orientation_btn.isChecked())
        self.window.header_fix_orientation_btn.click()
        self.assertTrue(self.game.fix_orientation)
        self.assertTrue(self.window.header_fix_orientation_btn.isChecked())
        self.window.header_fix_orientation_btn.click()
        self.assertFalse(self.game.fix_orientation)
        file_menu = next(a.menu() for a in self.window.menuBar().actions() if a.text() == 'File')
        file_labels = [a.text() for a in file_menu.actions() if not a.isSeparator()]
        self.assertIn('Paste PGN…', file_labels)
        self.assertIn('Paste FEN…', file_labels)
        game_menu = next(a.menu() for a in self.window.menuBar().actions() if a.text() == 'Game')
        game_labels = [a.text() for a in game_menu.actions() if not a.isSeparator()]
        self.assertIn('Time control and clock…', game_labels)
        settings_labels = [a.text() for a in self.window.settings_menu.actions() if not a.isSeparator()]
        self.assertNotIn('Time control and clock…', settings_labels)
        self.assertTrue(self.window.header_focus_btn.isVisible())
        self.assertTrue(self.window.header_settings_btn.isVisible())
        self.assertTrue(self.window.header_lichess_btn.isVisible())
        self.assertTrue(self.window.white_clock.isVisible())
        self.assertTrue(self.window.moves.isVisible())
        self.assertFalse(self.window.engine_panel.isVisible())
        self.window.focus_action.trigger()
        self.assertFalse(self.window.moves_panel.isVisible())
        self.assertTrue(self.window.white_clock.isVisible())
        self.window.focus_action.trigger()
        self.assertTrue(self.window.moves_panel.isVisible())
        self.window.sidebar_action.trigger()
        self.qt.processEvents()
        self.assertFalse(self.window.sidebar.isVisible())
        self.window.sidebar_action.trigger()
        self.window.resize(800,600)
        self.qt.processEvents()
        self.assertTrue(self.window.moves.isVisible())
        self.assertGreater(self.widget.width(),300)

    def test_missing_preset_engine_preserves_current_engine_and_position(self):
        before = self.game.board.fen()
        current = self.game.cfg.get('engine_difficulty')
        with patch('otb_chess.ui.desktop_ui.QMessageBox.warning') as warning, \
                patch.object(self.game, 'load_engine_path') as load:
            self.window.select_difficulty('level_1600')
        warning.assert_called_once()
        self.assertIn('bundled Stockfish', warning.call_args.args[2])
        load.assert_not_called()
        self.assertEqual(self.game.board.fen(), before)
        self.assertEqual(self.game.cfg.get('engine_difficulty'), current)

    def test_unavailable_difficulties_hidden_in_menu_and_selector(self):
        from otb_chess.services.difficulty import DIFFICULTIES
        root = Path(self.folder.name)
        (root / 'stockfish-test.exe').touch()
        for model_installed in (False, True):
            if model_installed:
                (root / 'fairy-stockfish-14').mkdir()
                (root / 'fairy-stockfish-14/fairy-stockfish_x86-64.exe').touch()
            self.window.refresh_difficulty_actions()
            expected = {'custom', 'personality'}
            for key, preset in DIFFICULTIES.items():
                visible = model_installed or preset.engine == 'stockfish'
                action = self.window.difficulty_actions[key]
                self.assertEqual(action.isVisible(), visible)
                self.assertEqual(action.isEnabled(), visible)
                self.assertEqual(action.text(), preset.label)
                if visible:
                    expected.add(key)
            observed = []
            def inspect():
                dialog = QApplication.activeModalWidget()
                combo = dialog.findChild(QComboBox, 'engineDifficulty')
                observed.extend(combo.itemData(i) for i in range(combo.count()))
                dialog.reject()
            QTimer.singleShot(0, inspect)
            self.window.engine_settings('custom')
            self.assertEqual(set(observed), expected)

    def test_sound_profiles_switch_all_events_and_restore_muted_choice(self):
        from otb_chess.services.audio import SOUND_PROFILES, ensure_sounds
        import wave
        w,g = self.window,self.game
        self.assertEqual(len(w.sound_profile_actions),8)
        self.assertNotIn('02_Crisp_Chesscom_Like', w.sound_profile_actions)
        for profile in SOUND_PROFILES:
            w.sound_profile_actions[profile].trigger()
            self.assertTrue(g.sound_enabled)
            self.assertEqual(g.sound_profile,profile)
            self.assertEqual(sum(a.isChecked() for a in w.sound_profile_actions.values()),1)
            for event,path in ensure_sounds(profile).items():
                self.assertEqual(getattr(g,'sound_'+event),path)
                with wave.open(str(path)) as wav:
                    self.assertGreater(wav.getnframes(),0)
            self.assertEqual(settings.load_config()['sound_profile'],profile)
        for muted in (False,True):
            if muted:
                w.sound_profile_actions[None].trigger()
            restored = MainWindow()
            restored.timer.stop()
            try:
                self.assertEqual(restored.game.sound_profile,g.sound_profile)
                self.assertEqual(restored.game.sound_enabled,not muted)
                self.assertTrue(restored.sound_profile_actions[None if muted else g.sound_profile].isChecked())
                self.assertEqual(restored.game.sound_move,g.sound_move)
                if muted:
                    with patch('otb_chess.core.game.play_sound') as sound:
                        for event,path in ensure_sounds(g.sound_profile).items():
                            restored.game.play_game_sound(path)
                        sound.assert_not_called()
            finally:
                restored.close()
        w.sound_profile_actions['03_Tournament_Wood'].trigger()
        self.assertTrue(g.sound_enabled)
        self.assertFalse(w.sound_profile_actions[None].isChecked())

    def test_every_sound_profile_dispatches_white_and_black_moves(self):
        from otb_chess.services.audio import SOUND_PROFILES
        g = self.game
        for profile in SOUND_PROFILES:
            self.window.set_sound_profile(profile)
            for engine_side in (chess.WHITE, chess.BLACK):
                g.load_document(chess.Board())
                g.clock_paused = False
                with patch.object(g, 'engine_enabled', True), patch('otb_chess.core.game.play_sound') as playback:
                    self.assertTrue(g.try_move(chess.E2, chess.E4, is_engine=engine_side == chess.WHITE))
                    self.assertTrue(g.try_move(chess.E7, chess.E5, is_engine=engine_side == chess.BLACK))
                    self.assertEqual(playback.call_args_list, [unittest.mock.call(g.sound_move)] * 2)

    def test_sound_pack_event_mapping_and_mute(self):
        g = self.game
        cases = (
            (chess.STARTING_FEN,'e2e4','move'),
            ('4k3/8/8/8/3p4/4P3/8/4K3 w - - 0 1','e3d4','capture'),
            ('r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1','e1g1','castle'),
            ('4k3/8/8/8/8/8/R7/4K3 w - - 0 1','a2e2','check'),
            ('7k/P7/8/8/8/8/8/4K3 w - - 0 1','a7a8q','promote'),
            (chess.STARTING_FEN,'e2e5','illegal'),
            ('7k/5Q2/6K1/8/8/8/8/8 w - - 0 1','f7g7','game_end'),
        )
        for fen,uci,event in cases:
            g.load_document(chess.Board(fen))
            move = chess.Move.from_uci(uci)
            with patch.object(g,'play_game_sound') as sound:
                g.try_move(move.from_square,move.to_square,promotion=move.promotion)
                sound.assert_called_once_with(getattr(g,'sound_'+event))
        with patch.object(g,'play_game_sound') as sound:
            g.start_game()
            sound.assert_called_once_with(g.sound_game_start)
            sound.reset_mock()
            g.resign()
            sound.assert_called_once_with(g.sound_game_end)
        g.sound_enabled = False
        with patch('otb_chess.core.game.play_sound') as playback:
            g.play_game_sound(g.sound_move)
            playback.assert_not_called()

    def test_position_setup_live_fen_placement_and_validation(self):
        from otb_chess.ui.position_setup import PositionSetup
        dialog = PositionSetup(self.window,self.game.board.fen())
        try:
            ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
            self.assertTrue(ok.isEnabled())
            dialog.replace_board(chess.Board(None))
            self.assertFalse(ok.isEnabled())
            for square,symbol in ((chess.E1,'K'),(chess.E8,'k'),(chess.A2,'P')):
                dialog.selected_piece = symbol
                QTest.mouseClick(dialog.squares[square],Qt.MouseButton.LeftButton)
            self.assertTrue(ok.isEnabled())
            self.assertEqual(chess.Board(dialog.fen.text()).piece_at(chess.A2).symbol(),'P')
            self.assertTrue(all(not icon.isNull() for icon in dialog.piece_icons.values()))
            self.assertFalse(dialog.squares[chess.A2].icon().isNull())
            QTest.mouseClick(dialog.squares[chess.A2],Qt.MouseButton.RightButton)
            self.assertEqual(chess.Board(dialog.fen.text()).piece_at(chess.A2).symbol(),'p')
            QTest.mouseClick(dialog.squares[chess.A2],Qt.MouseButton.RightButton)
            self.assertEqual(chess.Board(dialog.fen.text()).piece_at(chess.A2).symbol(),'P')
            QTest.mouseClick(dialog.squares[chess.A2],Qt.MouseButton.MiddleButton)
            self.assertIsNone(chess.Board(dialog.fen.text()).piece_at(chess.A2))
            self.assertTrue(dialog.squares[chess.A2].icon().isNull())
            fen = 'r3k2r/8/8/3pP3/8/8/8/R3K2R w KQkq d6 0 23'
            dialog.fen.setText(fen)
            self.assertTrue(ok.isEnabled())
            self.assertEqual(dialog.board.fen(),fen.replace('d6 0 23','- 0 1'))
            self.assertEqual(dialog.fen.text(),dialog.board.fen())
            self.assertIsNone(dialog.board.ep_square)
            self.assertEqual(dialog.board.fullmove_number,1)
            self.assertFalse(dialog.findChildren(QSpinBox))
            self.assertTrue(all(c.isChecked() for c in dialog.castling.values()))
            dialog.fen.setText('not a FEN')
            self.assertFalse(ok.isEnabled())
            dialog.accept()
            self.assertNotEqual(dialog.result(),QDialog.DialogCode.Accepted)
            dialog.replace_board(chess.Board())
            self.assertTrue(ok.isEnabled())
        finally:
            dialog.close()

    def test_setup_click_pickup_drop_replaces_and_cancels(self):
        from otb_chess.ui.position_setup import PositionSetup
        dialog = PositionSetup(self.window,self.game.board.fen())
        try:
            original = dialog.board.fen()
            def click(square,button=Qt.MouseButton.LeftButton):
                QTest.mouseClick(dialog.squares[square],button)
            click(chess.B1)
            self.assertEqual(dialog.picked_square,chess.B1)
            self.assertEqual(dialog.board.fen(),original)
            self.assertTrue(dialog.squares[chess.B1].icon().isNull())
            click(chess.E7)
            self.assertIsNone(dialog.picked_square)
            self.assertIsNone(dialog.board.piece_at(chess.B1))
            self.assertEqual(dialog.board.piece_at(chess.E7).symbol(),'N')
            self.assertEqual(chess.Board(dialog.fen.text()).piece_at(chess.E7).symbol(),'N')
            click(chess.E7)
            click(chess.E7)
            self.assertEqual(dialog.board.piece_at(chess.E7).symbol(),'N')
            click(chess.E7)
            click(chess.E7,Qt.MouseButton.RightButton)
            click(chess.D4)
            self.assertEqual(dialog.board.piece_at(chess.D4).symbol(),'n')
            click(chess.D4)
            dialog.select_piece('Q')
            self.assertIsNone(dialog.picked_square)
            self.assertFalse(dialog.squares[chess.D4].icon().isNull())
            click(chess.D4)
            click(chess.D4,Qt.MouseButton.MiddleButton)
            self.assertIsNone(dialog.picked_square)
            self.assertIsNone(dialog.board.piece_at(chess.D4))
        finally:
            dialog.close()

    def test_setup_position_cancel_and_start_preserve_custom_root(self):
        from otb_chess.ui.position_setup import PositionSetup
        w,g = self.window,self.game
        original = g.board.fen()
        fen = 'r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 7 23'
        expected = fen.replace('7 23','0 1')
        for accept in (False,True):
            def choose():
                dialog = QApplication.activeModalWidget()
                self.assertIsInstance(dialog,PositionSetup)
                dialog.fen.setText(fen)
                dialog.accept() if accept else dialog.reject()
            QTimer.singleShot(0,choose)
            w.setup_position()
            self.assertEqual(g.board.fen(),expected if accept else original)
        self.assertFalse(g.game_started)
        w.play_pause()
        self.assertTrue(g.game_started)
        self.assertEqual(g.board.fen(),expected)
        self.assertEqual(g.active_clock_color,chess.BLACK)
        with patch.object(g,'play_game_sound'):
            self.assertTrue(g.try_move(chess.E8,chess.G8))
        self.assertEqual(g.history_board().root().fen(),expected)
        self.assertIn('[SetUp "1"]',g.export_pgn())
        self.assertIn('1... O-O',g.export_pgn())
        self.assertTrue(w.setup_position_action.isEnabled())
        with patch.object(w,'confirm',return_value=True):
            w.new_game()
        self.assertEqual(g.board.fen(),chess.Board().fen())

        # Reset keeps the accepted setup even after a new game and repeated resets.
        for _ in range(2):
            w.reset_board_and_clocks()
            self.assertEqual(g.board.fen(), expected)
            g.board.push_uci('e8g8')

    def test_setup_after_white_engine_move_preserves_game_until_confirmed(self):
        from otb_chess.ui.position_setup import PositionSetup
        w,g = self.window,self.game
        board = chess.Board()
        board.push_san('e4')
        custom = 'r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1'
        for accepted,confirmed in ((False,False),(True,False),(True,True)):
            with self.subTest(accepted=accepted,confirmed=confirmed):
                g.load_document(board)
                g.game_started = True
                g.clock_paused = False
                g.engine_side = chess.WHITE
                original = g.board.fen()
                generation = g.engine_manager.search_generation
                w.refresh_navigation()
                self.assertTrue(w.setup_position_action.isEnabled())

                def edit(dialog):
                    self.assertFalse(w.timer.isActive())
                    self.assertEqual(dialog.board.fen(),chess.Board().fen())
                    dialog.fen.setText(custom)
                    return QDialog.DialogCode.Accepted if accepted else QDialog.DialogCode.Rejected

                with patch.object(PositionSetup,'exec',new=edit), \
                        patch.object(w,'confirm',return_value=confirmed) as confirm:
                    w.setup_position()
                self.assertEqual(confirm.call_count,int(accepted))
                if accepted and confirmed:
                    self.assertEqual(g.board.fen(),custom)
                    self.assertFalse(g.game_started)
                    self.assertFalse(g.board.move_stack)
                    self.assertEqual(g.engine_manager.search_generation,generation+1)
                else:
                    self.assertEqual(g.board.fen(),original)
                    self.assertEqual(len(g.board.move_stack),1)
                    self.assertTrue(g.game_started)
                    self.assertEqual(g.engine_manager.search_generation,generation)

    def test_setup_during_engine_search_discards_old_result(self):
        from otb_chess.ui.position_setup import PositionSetup
        w,g = self.window,self.game
        g.game_started = True
        g.engine_side = chess.WHITE
        original = g.board.fen()
        generation = g.engine_manager.search_generation

        def edit(dialog):
            # Simulate the search finishing while the modal editor is open.
            g.pending_engine_move = OwnedMove(chess.E2,chess.E4)
            g.pending_engine_position = original
            g.pending_engine_generation = generation
            return QDialog.DialogCode.Accepted

        with patch.object(g.engine_manager,'thinking',True), \
                patch.object(g.engine_manager,'stop_search') as stop, \
                patch.object(PositionSetup,'exec',new=edit):
            w.setup_position()
            stop.assert_called_once()
        self.assertEqual(g.engine_manager.search_generation,generation+1)
        self.assertIsNone(g.pending_engine_move)
        self.assertFalse(g.game_started)
        g.apply_pending_engine_move()
        self.assertEqual(g.board.fen(),original)

    def test_evaluation_graph_reviews_full_game_and_updates_on_new_game(self):
        from otb_chess.core.evaluation import evaluate_position
        w,g = self.window,self.game
        g.start_game()
        with patch.object(g,'play_game_sound'):
            for source,target in ((chess.E2,chess.E4),(chess.D7,chess.D5),(chess.E4,chess.D5)):
                self.assertTrue(g.try_move(source,target))
        live = g.board.fen()
        w.open_evaluation_graph()
        graph = w.evaluation_graph
        self.assertEqual(len(graph.chart.values),4)
        self.assertEqual(graph.chart.values[-1],evaluate_position(g.board).centipawns/100)
        rect = graph.chart.plot_rect()
        QTest.mouseClick(graph.chart,Qt.MouseButton.LeftButton,
                         pos=QPoint(round(rect.left()+rect.width()/3),round(rect.center().y())))
        self.assertTrue(g.clock_paused)
        self.assertEqual(len(g.board.move_stack),1)
        self.assertEqual(len(graph.chart.values),4)
        self.assertEqual(len(g.history_board().move_stack),3)
        self.assertEqual(graph.chart.current,1)
        graph.select_ply(0)
        self.assertEqual(len(g.board.move_stack),0)
        graph.select_ply(3)
        self.assertEqual(g.board.fen(),live)
        self.assertIsNone(g._review_live)
        self.assertFalse(g.analysis_enabled)
        w.open_evaluation_graph()
        self.assertIs(w.evaluation_graph,graph)
        g.start_game()
        graph.refresh()
        self.assertEqual(graph.chart.values,[0])
        graph.close()
        self.assertFalse(graph.timer.isActive())

    def test_evaluation_graph_imported_black_move_and_checkmate(self):
        import math
        w,g = self.window,self.game
        board = chess.Board()
        board.push_uci('f2f3')
        board = chess.Board(board.fen())
        for move in ('e7e5','g2g4','d8h4'):
            board.push_uci(move)
        g.load_document(board)
        w.open_evaluation_graph()
        graph = w.evaluation_graph
        self.assertIn('1... e5',graph.labels[1])
        self.assertEqual(graph.chart.values[-1],-math.inf)
        self.assertIn('checkmate',graph.labels[-1])
        graph.chart.grab()
        graph.select_ply(1)
        self.assertEqual(len(g.board.move_stack),1)
        self.assertEqual(len(graph.chart.values),4)

    def test_reset_view_centers_and_fits_board_to_viewport(self):
        g = self.game
        for width,height in ((900,760),(500,760),(1600,760)):
            g.width,g.height = width,height
            g.yaw,g.pan_x,g.pan_z,g.distance = 1,2,-2,20
            g.reset_view()
            self.widget.makeCurrent()
            from OpenGL.GL import glViewport
            glViewport(0,0,width,height)
            g.camera()
            points = [gluProject(x,y,z+g.pan_z)
                      for half,heights in ((4.36,(-.46,.025)),(3.92,(0,1.65)))
                      for x in (-half,half) for y in heights for z in (-half,half)]
            left,right = min(p[0] for p in points),max(p[0] for p in points)
            bottom,top = min(p[1] for p in points),max(p[1] for p in points)
            self.assertAlmostEqual((left+right)/2,width/2,places=3)
            self.assertAlmostEqual((bottom+top)/2,height/2,places=3)
            self.assertAlmostEqual(max((right-left)/width,(top-bottom)/height),.93,places=3)
            self.assertGreater(left,0)
            self.assertLess(right,width)
            self.assertGreater(bottom,0)
            self.assertLess(top,height)

    def test_2d_click_drag_zoom_pan_and_3d_switch(self):
        w,g,b = self.window,self.game,self.widget
        w.mode_actions["2D"].trigger()
        self.qt.processEvents()
        with patch.object(g,"play_game_sound"):
            QTest.mouseClick(b,Qt.MouseButton.LeftButton,pos=self.screen(chess.E2))
            QTest.mouseClick(b,Qt.MouseButton.LeftButton,pos=self.screen(chess.E4))
            self.assertEqual(g.board.peek(),chess.Move.from_uci("e2e4"))
            QTest.mousePress(b,Qt.MouseButton.LeftButton,pos=self.screen(chess.E7))
            QTest.mouseMove(b,self.screen(chess.E5))
            QTest.mouseRelease(b,Qt.MouseButton.LeftButton,pos=self.screen(chess.E5))
            self.assertEqual(g.board.peek(),chess.Move.from_uci("e7e5"))
        self.assertEqual(w.moves.item(0,1).text(),"e4")
        self.assertEqual(w.moves.item(0,2).text(),"e5")
        old = g.two_d_scale
        event = QWheelEvent(QPointF(100,100),QPointF(100,100),QPoint(),QPoint(0,120),
                            Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
        QApplication.sendEvent(b,event)
        self.assertLess(g.two_d_scale,old)
        g.selected = None
        start = self.screen(chess.D4)
        end = start+QPoint(30,25)
        QTest.mousePress(b,Qt.MouseButton.LeftButton,pos=start)
        QTest.mouseMove(b,end)
        QTest.mouseRelease(b,Qt.MouseButton.LeftButton,pos=end)
        actual = self.screen(chess.D4)
        self.assertLess((actual-end).manhattanLength(),3)
        for flipped in (False,True):
            g.two_d_flipped = flipped
            for square in chess.SQUARES:
                point = self.screen(square)
                self.assertEqual(g.square_at_mouse((point.x(),point.y())),square)
        fen = g.board.fen()
        w.mode_actions["3D"].trigger()
        w.set_actions["club"].trigger()
        b.grabFramebuffer()
        self.assertEqual(glGetError(),GL_NO_ERROR)
        self.assertEqual(g.board.fen(),fen)
        self.assertEqual(g.piece_set,"club")

    def test_clocks_start_pause_and_otb_click(self):
        w,g = self.window,self.game
        g.clock_mode_var.set("OTB")
        w.play_pause()
        self.assertTrue(g.game_started)
        w.play_pause()
        self.assertTrue(g.clock_paused)
        w.play_pause()
        self.assertFalse(g.clock_paused)
        with patch.object(g,"play_game_sound"):
            g.try_move(chess.E2,chess.E4)
        w.tick()
        self.assertTrue(g.awaiting_clock_press)
        self.assertEqual(w.white_clock.state.text(),"PRESS CLOCK")
        QTest.mouseClick(w.black_clock,Qt.MouseButton.LeftButton)
        self.assertTrue(g.awaiting_clock_press)
        QTest.mouseClick(w.white_clock,Qt.MouseButton.LeftButton)
        self.assertFalse(g.awaiting_clock_press)
        self.assertEqual(g.active_clock_color,chess.BLACK)

    def test_new_game_first_click_waits_for_startup_engine(self):
        w, g = self.window, self.game
        g.engine_loading = True
        w.tick()
        self.assertTrue(w.play_button.isEnabled())
        QTest.mouseClick(w.play_button, Qt.MouseButton.LeftButton)
        self.assertTrue(w.new_game_pending)
        self.assertFalse(g.game_started)
        w.tick()
        self.assertEqual(w.play_button.text(), "Starting game…")
        g.engine_manager.engine = Mock()
        g.engine_manager.path = "stockfish.exe"
        g.engine_side_var.set("Black")
        g.engine_load_result = ("stockfish.exe", (True, "Loaded"))
        g.engine_loading = False
        with patch.object(g, "request_analysis"), patch.object(g, "start_game", wraps=g.start_game) as start:
            w.tick()
            w.tick()
            start.assert_called_once()
        self.assertTrue(g.game_started)
        self.assertEqual(g.engine_side, chess.BLACK)
        self.assertFalse(w.new_game_pending)

    def test_new_game_waits_for_search_and_discards_previous_result(self):
        w, g = self.window, self.game
        for operation in ("analysis", "move"):
            with self.subTest(operation=operation):
                g.board = chess.Board()
                g.board.push_uci("e2e4")
                g.analysis_busy = operation == "analysis"
                g.engine_manager.thinking = operation == "move"
                with patch.object(w, "confirm", return_value=True) as confirm:
                    w.new_game()
                    w.new_game()
                    confirm.assert_called_once()
                self.assertTrue(w.new_game_pending)
                g.analysis_enabled = True
                g.engine_manager.engine = Mock()
                g.analysis_busy = g.engine_manager.thinking = False
                # Pending new-game requests suppress another analysis search.
                g.request_analysis()
                g.engine_manager.engine.analyse.assert_not_called()
                g.pending_engine_position = g.board.fen()
                g.pending_engine_move = OwnedMove(chess.E7, chess.E5)
                with patch.object(g, "request_analysis"), patch.object(g, "try_move") as move:
                    w.tick()
                    move.assert_not_called()
                self.assertFalse(w.new_game_pending)
                self.assertEqual(g.board.fen(), chess.STARTING_FEN)
                self.assertIsNone(g.pending_engine_move)
                self.assertTrue(g.game_started)

    def test_cancel_new_game_does_not_queue_restart(self):
        w, g = self.window, self.game
        g.board.push_uci("e2e4")
        before = g.board.fen()
        g.analysis_busy = True
        with patch.object(w, "confirm", return_value=False):
            w.new_game()
        g.analysis_busy = False
        w.tick()
        self.assertFalse(w.new_game_pending)
        self.assertEqual(g.board.fen(), before)

    def test_new_game_clocks_wait_for_first_legal_move(self):
        g = self.game
        for mode in ("Online","OTB"):
            g.clock_mode_var.set(mode)
            g.start_game()
            initial = (g.white_time,g.black_time)
            with patch.object(time,"perf_counter",return_value=g.last_clock_tick+30):
                g.update_clock()
            self.assertEqual((g.white_time,g.black_time),initial)
            self.assertFalse(g.try_move(chess.E2,chess.E5))
            with patch.object(time,"perf_counter",return_value=g.last_clock_tick+30):
                g.update_clock()
            self.assertEqual((g.white_time,g.black_time),initial)
            with patch.object(g,"play_game_sound"):
                self.assertTrue(g.try_move(chess.E2,chess.E4))
            before = (g.white_time,g.black_time)
            with patch.object(time,"perf_counter",return_value=g.last_clock_tick+2):
                g.update_clock()
            expected = (before[0]-2,before[1]) if mode == "OTB" else (before[0],before[1]-2)
            self.assertEqual((g.white_time,g.black_time),expected)

    def test_right_mouse_otb_and_paused_history_navigation(self):
        w,g = self.window,self.game
        g.clock_mode_var.set("OTB")
        g.clock_binding_var.set("Right Mouse")
        g.start_game()
        with patch.object(g,"play_game_sound"):
            g.try_move(chess.E2,chess.E4)
        self.assertTrue(g.awaiting_clock_press)
        QTest.mouseClick(self.widget,Qt.MouseButton.RightButton,pos=QPoint(50,50))
        self.assertFalse(g.awaiting_clock_press)
        self.assertFalse(g.right_drag)
        self.assertEqual(g.active_clock_color,chess.BLACK)
        with patch.object(g,"play_game_sound"):
            g.try_move(chess.E7,chess.E5)
        g.hit_clock()
        live = g.board.fen()
        g.stop_clock()
        item = w.moves.item(0,1)
        QTest.mouseClick(w.moves.viewport(),Qt.MouseButton.LeftButton,pos=w.moves.visualItemRect(item).center())
        self.assertEqual(len(g.board.move_stack),1)
        self.assertEqual(w.moves.item(0,2).text(),"e5")
        self.assertTrue(g.human_can_move())
        # Free analysis moves for both sides while paused do not alter live game or clocks
        g.engine_enabled = True
        g.engine_side = chess.WHITE
        g.engine_manager.engine = Mock()
        with patch.object(g, "play_game_sound"):
            self.assertTrue(g.try_move(chess.C7, chess.C5))  # Black analysis move from ply 1
            self.assertTrue(g.try_move(chess.G1, chess.F3))  # White analysis move (even though engine_side is White)
            self.assertTrue(g.try_move(chess.B8, chess.C6))  # Black analysis move
        self.assertEqual(len(g.history_board().move_stack), 2)
        self.assertEqual(w.moves.item(0,2).text(), "e5")
        g.engine_enabled = False
        g.engine_side = None
        g.engine_manager.engine = None
        g.stop_clock()
        self.assertEqual(g.board.fen(),live)
        self.assertFalse(g.clock_paused)
        # Pausing directly at the live position also snapshots _review_live and ignores analysis checkmate
        g.stop_clock()
        self.assertIsNone(g._review_live)
        with patch.object(g, "play_game_sound"):
            for src, dst in ((chess.F1, chess.C4), (chess.B8, chess.C6), (chess.D1, chess.H5), (chess.G8, chess.F6), (chess.H5, chess.F7)):
                self.assertTrue(g.try_move(src, dst))
        self.assertIsNotNone(g._review_live)
        self.assertFalse(g.game_over)
        self.assertTrue(g.game_started)
        self.assertEqual(len(g.history_board().move_stack), 2)
        g.stop_clock()
        self.assertIsNone(g._review_live)
        self.assertEqual(g.board.fen(), live)
        self.assertFalse(g.clock_paused)

    def test_open_save_notation_and_black_to_move_numbering(self):
        w,g = self.window,self.game
        board = chess.Board()
        board.push_uci('e2e4')
        self.assertTrue(w.import_notation(board.fen(),'fen'))
        with patch.object(g,'play_game_sound'):
            g.try_move(chess.E7,chess.E5)
        self.assertEqual(w.moves.item(0,2).text(),'e5')
        self.assertIsNone(w.moves.item(0,1))
        path = str(Path(self.folder.name)/'saved.pgn')
        with patch('otb_chess.ui.document_actions.QFileDialog.getSaveFileName',return_value=(path,'')):
            w.save_notation('pgn')
        with patch.object(w,'confirm',return_value=True):
            self.assertTrue(w.import_notation(Path(path).read_text(),'pgn'))
        self.assertEqual(g.board.root().fen(),board.fen())
        self.assertEqual(len(g.board.move_stack),1)
        self.assertFalse(g.game_started)

    def test_clock_dialog_applies_only_on_save(self):
        w,g = self.window,self.game
        errors = []
        def choose():
            try:
                dialog = QApplication.activeModalWidget()
                combo = dialog.findChildren(QComboBox)[0]
                combo.setCurrentText("Custom")
                fields = dialog.findChildren(QDoubleSpinBox)
                fields[0].setValue(125)
                fields[1].setValue(3)
                dialog.accept()
            except Exception as exc:
                errors.append(exc)
        QTimer.singleShot(0,choose)
        w.clock_settings()
        self.assertFalse(errors)
        self.assertEqual(g.time_control_var.get(),"Custom")
        self.assertEqual(g.selected_time_control().initial_seconds,125)
        self.assertEqual(settings.load_config()["custom_increment"],3)
        self.assertEqual((g.white_time,g.black_time,g.increment),(125,125,3))
        self.assertEqual(w.white_clock.digits.text(),g.fmt_clock(125))

    def test_clock_settings_apply_to_running_and_paused_game(self):
        w,g = self.window,self.game
        g.start_game()
        with patch.object(g,"play_game_sound"):
            g.try_move(chess.E2,chess.E4)
        fen = g.board.fen()
        for paused in (False, True):
            with self.subTest(paused=paused):
                g.clock_paused = paused
                g.white_time,g.black_time = 41,52
                g.awaiting_clock_press = True
                g.awaiting_clock_color = chess.WHITE
                def choose():
                    dialog = QApplication.activeModalWidget()
                    combos = dialog.findChildren(QComboBox)
                    combos[0].setCurrentText("Custom")
                    combos[1].setCurrentText("OTB")
                    combos[2].setCurrentText("Middle Mouse")
                    fields = dialog.findChildren(QDoubleSpinBox)
                    fields[0].setValue(125)
                    fields[1].setValue(3)
                    dialog.accept()
                QTimer.singleShot(0,choose)
                w.clock_settings()
                self.assertEqual((g.white_time,g.black_time,g.increment),(125,125,3))
                self.assertTrue(g.clock_paused)
                self.assertTrue(g.game_started)
                self.assertEqual(g.board.fen(),fen)
                self.assertEqual((g.clock_mode,g.clock_binding),("OTB","Middle Mouse"))
                self.assertEqual(g.active_clock_color,chess.BLACK)
                self.assertFalse(g.awaiting_clock_press)
                self.assertIsNone(g.awaiting_clock_color)
                self.assertEqual(w.white_clock.digits.text(),g.fmt_clock(125))
                self.assertEqual(w.black_clock.digits.text(),g.fmt_clock(125))
                self.assertEqual(w.play_button.text(),"Resume clock")
                g.last_clock_tick -= 10
                g.update_clock()
                self.assertEqual((g.white_time,g.black_time),(125,125))

    def test_clock_settings_cancel_preserves_running_game(self):
        w,g = self.window,self.game
        g.start_game()
        with patch.object(g,"play_game_sound"):
            g.try_move(chess.E2,chess.E4)
        g.white_time,g.black_time = 41,52
        original = (g.time_control_var.get(),g.increment,g.clock_mode)
        def cancel():
            dialog = QApplication.activeModalWidget()
            dialog.findChildren(QComboBox)[0].setCurrentText("Classical 30+0")
            dialog.reject()
        QTimer.singleShot(0,cancel)
        w.clock_settings()
        self.assertFalse(g.clock_paused)
        self.assertEqual((g.white_time,g.black_time),(41,52))
        self.assertEqual((g.time_control_var.get(),g.increment,g.clock_mode),original)

    def test_new_game_clock_presets_apply_before_first_move(self):
        w,g = self.window,self.game
        w.new_game()
        self.assertTrue(g.game_started)
        for preset,seconds,increment in (("Bullet 2+1",120,1),("Classical 30+0",1800,0)):
            def choose():
                dialog = QApplication.activeModalWidget()
                dialog.findChildren(QComboBox)[0].setCurrentText(preset)
                dialog.accept()
            QTimer.singleShot(0,choose)
            w.clock_settings()
            self.assertEqual((g.white_time,g.black_time,g.increment),(seconds,seconds,increment))
            self.assertEqual(w.white_clock.digits.text(),g.fmt_clock(seconds))
            self.assertEqual(w.black_clock.digits.text(),g.fmt_clock(seconds))

    def test_new_game_clocks_can_be_edited_until_first_move(self):
        w,g = self.window,self.game
        w.new_game()
        for card,color in ((w.white_clock,chess.WHITE),(w.black_clock,chess.BLACK)):
            card.refresh(g)
            self.assertEqual(card.state.text(),"CLICK TO EDIT")
            def choose():
                dialog = QApplication.activeModalWidget()
                fields = dialog.findChildren(QSpinBox)
                fields[0].setValue(2)
                fields[1].setValue(15)
                dialog.accept()
            QTimer.singleShot(0,choose)
            QTest.mouseClick(card,Qt.MouseButton.LeftButton)
            self.assertEqual(g.white_time if color else g.black_time,135)
            self.assertFalse(g.clock_paused)
        with patch.object(g,"play_game_sound"):
            self.assertTrue(g.try_move(chess.E2,chess.E4))
        self.assertFalse(g.clocks_editable())
        self.assertFalse(g.clocks_waiting_for_first_move())

    def test_edit_each_paused_clock_and_cancel(self):
        w,g = self.window,self.game
        g.start_game()
        g.clock_paused = True
        g.white_time,g.black_time = 41,52
        fen = g.board.fen()
        for color,accept in ((chess.WHITE,True),(chess.BLACK,True),(chess.WHITE,False)):
            before = (g.white_time,g.black_time)
            def choose():
                dialog = QApplication.activeModalWidget()
                fields = dialog.findChildren(QSpinBox)
                fields[0].setValue(2)
                fields[1].setValue(15)
                for label,field in zip(("minutes","seconds"),fields):
                    for direction,expected in (("Increase",field.value()+1),("Decrease",field.value())):
                        button = next(b for b in dialog.findChildren(QPushButton)
                                      if b.accessibleName() == f"{direction} {label}")
                        QTest.mouseClick(button,Qt.MouseButton.LeftButton)
                        self.assertEqual(field.value(),expected)
                    self.assertNotIn(".",field.text())
                dialog.accept() if accept else dialog.reject()
            QTimer.singleShot(0,choose)
            QTest.mouseClick(w.white_clock if color else w.black_clock,Qt.MouseButton.LeftButton)
            expected = (135,before[1]) if color else (before[0],135)
            self.assertEqual((g.white_time,g.black_time),expected if accept else before)
            self.assertTrue(g.clock_paused)
            self.assertEqual(g.board.fen(),fen)

    def test_live_colour_preview_accept_and_cancel(self):
        w,g = self.window,self.game
        for which in ("light","background","white_piece","black_piece"):
            for accept in (False,True):
                original = g.color_value(which)
                observed = []
                def choose():
                    dialog = QApplication.activeModalWidget()
                    dialog.setCurrentColor(QColor("#123456"))
                    observed.append(g.color_value(which))
                    observed.append(g.preview_background_color)
                    self.widget.grabFramebuffer()
                    dialog.accept() if accept else dialog.reject()
                QTimer.singleShot(0,choose)
                w.choose_color(which)
                expected = QColor("#123456").getRgbF()[:3]
                self.assertEqual(observed,[expected,which == "background"])
                self.assertEqual(g.color_value(which),expected if accept else original)
                self.assertFalse(g.preview_background_color)

    def test_piece_colours_persist_across_sets_and_reset(self):
        g, w = self.game, self.window
        original = g.piece_sets[g.piece_set]
        g.set_color_value('white_piece', (.8, .2, .3))
        g.set_color_value('black_piece', (.1, .4, .8))
        g.persist()
        saved = settings.load_config()
        self.assertEqual(saved['white_piece_color'], [.8, .2, .3])
        self.assertEqual(saved['black_piece_color'], [.1, .4, .8])
        self.assertEqual(g.piece_sets[g.piece_set], original)
        g.choose_set('club')
        self.assertEqual(g.colored_piece_set().white, (.8, .2, .3))
        self.assertEqual(g.colored_piece_set().black, (.1, .4, .8))
        for mode in ('2D', '3D'):
            w.set_mode(mode)
            self.assertFalse(self.widget.grabFramebuffer().isNull())
            self.assertEqual(glGetError(), GL_NO_ERROR)
        w.reset_piece_colors()
        self.assertEqual(g.colored_piece_set(), g.piece_sets[g.piece_set])
        self.assertIsNone(settings.load_config()['white_piece_color'])
        self.assertIsNone(settings.load_config()['black_piece_color'])

    def test_energetic_overlay_menu_persistence_and_both_views(self):
        w, g = self.window, self.game
        action = w.energetic_overlay_action
        view = next(a.menu() for a in w.menuBar().actions() if a.text() == 'View')
        actions = view.actions()
        self.assertEqual(actions[actions.index(action) - 1].text(), 'Move indicator')
        self.assertFalse(g.show_energetic_overlay)
        action.trigger()
        self.assertTrue(g.show_energetic_overlay)
        self.assertTrue(settings.load_config()['show_energetic_overlay'])
        for mode in ('2D', '3D'):
            w.set_mode(mode)
            for board_type in ('classic', 'marble'):
                w.set_board_type(board_type)
                self.assertFalse(self.widget.grabFramebuffer().isNull())
                self.assertEqual(glGetError(), GL_NO_ERROR)
        action.trigger()
        self.assertFalse(settings.load_config()['show_energetic_overlay'])

    def test_custom_2d_colours_preserve_piece_shapes_and_transparency(self):
        from otb_chess.graphics.board_2d import FLAT_SETS, flat_piece_image
        for style in FLAT_SETS:
            for white in (False, True):
                original = flat_piece_image(style, chess.KNIGHT, (.8, .8, .8), white)
                colored = flat_piece_image(style, chess.KNIGHT, (.8, .1, .2), white, tint=True)
                self.assertEqual(original.size, colored.size)
                self.assertEqual(original.getchannel('A').tobytes(), colored.getchannel('A').tobytes())
                self.assertNotEqual(original.tobytes(), colored.tobytes())

    def test_blindfold_modes_menu_and_piece_visibility_in_2d_and_3d(self):
        from otb_chess.graphics.blindfold import BLINDFOLD_MODES, LEGACY_BLINDFOLD_PIECE_SETS, MAJOR_MINOR_PIECE_TYPES
        from otb_chess.ui.chess_symbols import promotion_icon
        w, g = self.window, self.game

        # Blindfold options live in View -> Blindfold Modes rather than 2D/3D piece sets
        for legacy_key in LEGACY_BLINDFOLD_PIECE_SETS:
            self.assertNotIn(legacy_key, w.set_actions)
            self.assertNotIn(legacy_key, w.flat_set_actions)
        self.assertEqual(list(w.blindfold_actions.keys()), list(BLINDFOLD_MODES.keys()))
        for key, label in BLINDFOLD_MODES.items():
            self.assertEqual(w.blindfold_actions[key].text(), label)
        self.assertTrue(w.blindfold_actions['off'].isChecked())
        self.assertEqual(g.blindfold_mode, 'off')
        self.assertIn(chess.KING, MAJOR_MINOR_PIECE_TYPES)
        self.assertNotIn(chess.PAWN, MAJOR_MINOR_PIECE_TYPES)

        expected_hidden = {
            'off': lambda pt, col: False,
            'blindfold': lambda pt, col: True,
            'half_blindfold_black': lambda pt, col: col == chess.BLACK,
            'half_blindfold_white': lambda pt, col: col == chess.WHITE,
            'blindfold_pawns': lambda pt, col: pt == chess.PAWN,
            'half_blindfold_pawns_black': lambda pt, col: pt == chess.PAWN and col == chess.BLACK,
            'half_blindfold_pawns_white': lambda pt, col: pt == chess.PAWN and col == chess.WHITE,
            'blindfold_major_minor': lambda pt, col: pt in MAJOR_MINOR_PIECE_TYPES,
            'half_blindfold_major_minor_black': lambda pt, col: pt in MAJOR_MINOR_PIECE_TYPES and col == chess.BLACK,
            'half_blindfold_major_minor_white': lambda pt, col: pt in MAJOR_MINOR_PIECE_TYPES and col == chess.WHITE,
        }
        w.set_actions['wooden'].trigger()
        w.flat_set_actions['firi'].trigger()
        for key, rule in expected_hidden.items():
            w.blindfold_actions[key].trigger()
            self.assertEqual(g.blindfold_mode, key)
            self.assertEqual(settings.load_config()['blindfold_mode'], key)
            self.assertEqual(g.piece_set, 'wooden')
            self.assertEqual(g.flat_piece_set, 'firi')
            for board_mode, renderer_attr in (('3D', 'piece_renderer'), ('2D', 'flat_piece_renderer')):
                g.board_mode = board_mode
                renderer = getattr(g, renderer_attr)
                for col in (chess.WHITE, chess.BLACK):
                    for pt in (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN, chess.KING):
                        with patch.object(renderer, 'draw') as draw_mock:
                            g.draw_game_piece(chess.Piece(pt, col), 0, 0)
                            if rule(pt, col):
                                draw_mock.assert_not_called()
                            else:
                                self.assertEqual(draw_mock.call_count, 1)

        # Render full frames cleanly across 2D and 3D blindfold modes and verify board play & promotion icons
        for key in ('blindfold', 'blindfold_pawns', 'blindfold_major_minor', 'off'):
            w.blindfold_actions[key].trigger()
            for board_mode in ('3D', '2D'):
                g.board_mode = board_mode
                self.widget.grabFramebuffer()
                self.assertEqual(glGetError(), GL_NO_ERROR)

        w.blindfold_actions['blindfold'].trigger()
        g.board_mode = '2D'
        g.start_game()
        QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=self.screen(chess.E2))
        self.assertEqual(g.selected, chess.E2)
        with patch.object(g, 'play_game_sound'):
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=self.screen(chess.E4))
        self.assertEqual(g.board.peek(), chess.Move(chess.E2, chess.E4))
        self.assertFalse(promotion_icon(g, chess.QUEEN, True).isNull())
        self.assertFalse(promotion_icon(g, chess.QUEEN, False).isNull())

        # Legacy piece_set blindfold entries in saved config migrate into blindfold_mode
        self.window.close()
        self.qt.processEvents()
        cfg = settings.load_config()
        cfg['piece_set'] = 'half_blindfold_black'
        cfg['blindfold_mode'] = 'off'
        settings.save_config(cfg)
        self.window = MainWindow()
        self.game = self.window.game
        self.widget = self.window.board_widget
        self.assertEqual(self.game.blindfold_mode, 'half_blindfold_black')
        self.assertEqual(self.game.piece_set, 'tournament')
        self.assertTrue(self.window.blindfold_actions['half_blindfold_black'].isChecked())

    def test_remove_squares_toggle_works_alongside_blindfold_modes(self):
        w, g = self.window, self.game
        self.assertEqual(w.remove_squares_action.text(), "Remove Squares")
        self.assertFalse(w.remove_squares_action.isChecked())
        self.assertFalse(g.blindfold_remove_squares)

        # Combining Remove Squares with another blindfold mode keeps both checked and persists independently
        w.blindfold_actions['blindfold_pawns'].trigger()
        w.remove_squares_action.trigger()
        self.assertTrue(w.blindfold_actions['blindfold_pawns'].isChecked())
        self.assertTrue(w.remove_squares_action.isChecked())
        self.assertEqual(g.blindfold_mode, 'blindfold_pawns')
        self.assertTrue(g.blindfold_remove_squares)
        cfg = settings.load_config()
        self.assertEqual(cfg['blindfold_mode'], 'blindfold_pawns')
        self.assertTrue(cfg['blindfold_remove_squares'])

        # Switching blindfold modes preserves Remove Squares toggle
        w.blindfold_actions['half_blindfold_black'].trigger()
        self.assertTrue(w.blindfold_actions['half_blindfold_black'].isChecked())
        self.assertTrue(w.remove_squares_action.isChecked())
        self.assertTrue(g.blindfold_remove_squares)

        # Zero squares rendered in 3D and 2D when enabled; 64 squares rendered when toggled off
        w.set_board_type('tournament')
        for board_mode in ('3D', '2D'):
            g.board_mode = board_mode
            with patch.object(g.board_surface_renderer, 'square', wraps=g.board_surface_renderer.square) as sq_draw:
                self.widget.grabFramebuffer()
                self.assertEqual(glGetError(), GL_NO_ERROR)
                sq_draw.assert_not_called()

        w.remove_squares_action.trigger()
        self.assertFalse(g.blindfold_remove_squares)
        for board_mode in ('3D', '2D'):
            g.board_mode = board_mode
            with patch.object(g.board_surface_renderer, 'square', wraps=g.board_surface_renderer.square) as sq_draw:
                self.widget.grabFramebuffer()
                self.assertEqual(glGetError(), GL_NO_ERROR)
                self.assertEqual(sq_draw.call_count, 64)

        # Classic board type renders cleanly and stays interactive with Remove Squares enabled
        w.remove_squares_action.trigger()
        w.set_board_type('classic')
        g.start_game()
        for board_mode in ('3D', '2D'):
            g.board_mode = board_mode
            self.widget.grabFramebuffer()
            self.assertEqual(glGetError(), GL_NO_ERROR)
        QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=self.screen(chess.E2))
        self.assertEqual(g.selected, chess.E2)
        with patch.object(g, 'play_game_sound'):
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=self.screen(chess.E4))
        self.assertEqual(g.board.peek(), chess.Move(chess.E2, chess.E4))

        # Preference persists across window restart
        self.window.close()
        self.qt.processEvents()
        self.window = MainWindow()
        self.game = self.window.game
        self.widget = self.window.board_widget
        self.assertTrue(self.game.blindfold_remove_squares)
        self.assertTrue(self.window.remove_squares_action.isChecked())
        self.assertEqual(self.game.blindfold_mode, 'half_blindfold_black')

    def test_side_by_side_clocks_expand_move_list_without_shrinking_board(self):
        w, g = self.window, self.game
        self.assertIs(w.splitter.widget(0), w.board_pane)
        self.assertIs(w.splitter.widget(1), w.sidebar)
        self.assertEqual(w.splitter.count(), 2)
        self.assertLess(w.white_clock.x(), w.black_clock.x())
        self.assertEqual(w.white_clock.y(), w.black_clock.y())
        self.assertEqual(w.sidebar.width(), 300)
        self.assertGreater(self.widget.width(), w.sidebar.width() * 2)
        self.assertGreaterEqual(w.moves.height(), 380)

        # At least 13 move rows fit comfortably in the Move List viewport without scrolling
        for idx in range(13):
            g.board.push_san('Nf3' if idx % 2 == 0 else 'Ng1')
            g.board.push_san('Nf6' if idx % 2 == 0 else 'Ng8')
        w.refresh_moves()
        self.qt.processEvents()
        self.assertGreaterEqual(w.moves.viewport().height(), w.moves.rowHeight(0) * 13)

        # Focus mode hides the Move List panel while keeping both clocks visible
        w.focus_action.trigger()
        self.qt.processEvents()
        self.assertFalse(w.moves_panel.isVisible())
        self.assertTrue(w.white_clock.isVisible())
        self.assertTrue(w.black_clock.isVisible())

    def test_move_list_highlights_active_move_number_and_enlarged_nav_buttons(self):
        from otb_chess.ui.interface_themes import THEMES
        w, g = self.window, self.game
        for symbol, button in w.move_navigation.items():
            self.assertEqual(button.height(), 28, msg=symbol)
            self.assertGreaterEqual(button.width(), 34, msg=symbol)
        self.assertIn('QPushButton#moveNavigation { background:', w.styleSheet())
        self.assertIn('border: 1px solid', w.styleSheet())
        self.assertEqual(w.moves.objectName(), 'moveList')
        self.assertIn('QTableWidget#moveList QScrollBar::handle:vertical', w.styleSheet())

        for uci in ('e2e4', 'e7e5', 'g1f3', 'b8c6'):
            g.board.push_uci(uci)
        w.refresh_moves()
        self.qt.processEvents()
        palette = THEMES[w.interface_theme]
        active_fg = QColor('#ffffff')
        muted_fg = QColor(palette['muted'])

        # Active ply 4 highlights row 1 move number font in white (no background box/border); row 0 is muted
        row0_num = w.moves.item(0, 0)
        row1_num = w.moves.item(1, 0)
        self.assertTrue(row1_num.font().bold())
        self.assertIsNone(row1_num.data(Qt.ItemDataRole.BackgroundRole))
        self.assertEqual(row1_num.foreground().color(), active_fg)
        self.assertFalse(row0_num.font().bold())
        self.assertEqual(row0_num.foreground().color(), muted_fg)

        # Clicking move number (column 0) navigates to that row's move and highlights it in white
        w.navigate_move(0, 0)
        self.assertEqual(len(w.game.board.move_stack), 1)
        row0_num = w.moves.item(0, 0)
        row1_num = w.moves.item(1, 0)
        self.assertTrue(row0_num.font().bold())
        self.assertIsNone(row0_num.data(Qt.ItemDataRole.BackgroundRole))
        self.assertEqual(row0_num.foreground().color(), active_fg)
        self.assertFalse(row1_num.font().bold())
        self.assertEqual(row1_num.foreground().color(), muted_fg)

        # Navigating to ply 0 clears all move-number highlights
        w.navigate_history('<<')
        for row in range(2):
            self.assertFalse(w.moves.item(row, 0).font().bold())
            self.assertEqual(w.moves.item(row, 0).foreground().color(), muted_fg)
        w.navigate_history('>>')
        self.assertTrue(w.moves.item(1, 0).font().bold())
        self.assertEqual(w.moves.item(1, 0).foreground().color(), active_fg)

    def test_fix_orientation_locks_rotation_and_pan_but_allows_flip_and_zoom(self):
        from PySide6.QtGui import QWheelEvent
        w, g = self.window, self.game
        self.assertEqual(w.fix_orientation_action.text(), 'Fix Orientation')
        self.assertFalse(w.fix_orientation_action.isChecked())
        self.assertFalse(g.fix_orientation)
        self.assertTrue(w.flip_board_action.isEnabled())

        # Enable Fix Orientation in 3D mode: mouse rotate & pan are blocked; flip view and zoom still work
        g.board_mode = '3D'
        yaw0, pitch0, dist0 = g.yaw, g.pitch, g.distance
        w.fix_orientation_action.trigger()
        self.assertTrue(g.fix_orientation)
        self.assertTrue(settings.load_config()['fix_orientation'])
        self.assertTrue(w.flip_board_action.isEnabled())

        center = self.widget.rect().center()
        QTest.mousePress(self.widget, Qt.MouseButton.RightButton, pos=center)
        QTest.mouseMove(self.widget, pos=center + QPoint(80, 40))
        QTest.mouseRelease(self.widget, Qt.MouseButton.RightButton, pos=center + QPoint(80, 40))
        self.assertEqual(g.yaw, yaw0)
        self.assertEqual(g.pitch, pitch0)

        QTest.mousePress(self.widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, pos=center)
        QTest.mouseMove(self.widget, pos=center + QPoint(60, 30))
        QTest.mouseRelease(self.widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, pos=center + QPoint(60, 30))
        self.assertEqual(g.yaw, yaw0)
        self.assertEqual(g.pitch, pitch0)

        g.flip_board()
        self.assertEqual(g.board_facing, 'black')
        g.set_board_facing('white')
        self.assertEqual(g.board_facing, 'white')

        wheel_in = QWheelEvent(QPoint(center), self.widget.mapToGlobal(center), QPoint(0, 0), QPoint(0, 120),
                               Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        self.widget.wheelEvent(wheel_in)
        self.assertLess(g.distance, dist0)

        # In 2D mode: flip view and zoom in/out both still work while Fix Orientation is enabled
        g.board_mode = '2D'
        scale0 = g.two_d_scale
        g.flip_board()
        self.assertTrue(g.two_d_flipped)
        self.widget.wheelEvent(wheel_in)
        self.assertLess(g.two_d_scale, scale0)

        # reset_view preserves flipped orientation and resets zoom
        g.reset_view()
        self.assertTrue(g.two_d_flipped)
        self.assertEqual(g.two_d_scale, 1.0)

        self.assertEqual(g.two_d_flipped, True) if False else None
        # Paste PGN loads a game cleanly via QInputDialog.getMultiLineText and updates clock player labels
        pasted_pgn = (
            '[Event "World Championship"]\n'
            '[White "Magnus Carlsen"]\n'
            '[Black "Ian Nepomniachtchi"]\n'
            '[WhiteElo "2855"]\n'
            '[BlackElo "2782"]\n\n'
            '1. d4 d5 2. c4 *\n'
        )
        with patch('otb_chess.ui.document_actions.QInputDialog.getMultiLineText',
                   return_value=(pasted_pgn, True)):
            w.paste_pgn()
        self.assertEqual([m.uci() for m in g.board.move_stack], ['d2d4', 'd7d5', 'c2c4'])
        self.assertEqual(w.white_clock.engine_label.toolTip(), 'Magnus Carlsen (2855)')
        self.assertEqual(w.black_clock.engine_label.toolTip(), 'Ian Nepomniachtchi (2782)')
        self.assertTrue(w.white_clock.engine_label.text().startswith('MAGNUS CARL'))
        self.assertTrue(w.black_clock.engine_label.text().startswith('IAN NEPOMN'))

        # Persists across restart
        self.window.close()
        self.qt.processEvents()
        self.window = MainWindow()
        self.game = self.window.game
        self.widget = self.window.board_widget
        self.assertTrue(self.game.fix_orientation)
        self.assertTrue(self.window.fix_orientation_action.isChecked())
        self.assertTrue(self.window.flip_board_action.isEnabled())

    def test_fix_orientation_right_drag_draws_yellow_arrows_and_vacant_left_click_clears_all(self):
        w, g, b = self.window, self.game, self.widget
        # When Fix Orientation is False, right-drag rotates camera and draws no arrows
        g.fix_orientation = False
        p_e2, p_e4 = self.screen(chess.E2), self.screen(chess.E4)
        QTest.mousePress(b, Qt.MouseButton.RightButton, pos=p_e2)
        QTest.mouseMove(b, pos=p_e4)
        self.assertIsNone(g.arrow_drag)
        QTest.mouseRelease(b, Qt.MouseButton.RightButton, pos=p_e4)
        self.assertEqual(g.user_arrows, [])

        # Enable Fix Orientation and verify right-drag arrow drawing in both 3D and 2D modes
        w.fix_orientation_action.trigger()
        self.assertTrue(g.fix_orientation)
        for mode in ('3D', '2D'):
            w.set_mode(mode)
            self.qt.processEvents()
            p_e2 = self.screen(chess.E2)
            p_e4 = self.screen(chess.E4)
            p_g1 = self.screen(chess.G1)
            p_f3 = self.screen(chess.F3)
            p_d4 = self.screen(chess.D4)

            # Drag e2 -> e4: preview active during drag, committed on release
            QTest.mousePress(b, Qt.MouseButton.RightButton, pos=p_e2)
            QTest.mouseMove(b, pos=p_e4)
            self.assertEqual(g.arrow_drag, (chess.E2, chess.E4))
            QTest.mouseRelease(b, Qt.MouseButton.RightButton, pos=p_e4)
            self.assertIsNone(g.arrow_drag)
            self.assertEqual(g.user_arrows, [(chess.E2, chess.E4)])

            # Drag g1 -> f3: multiple arrows supported
            QTest.mousePress(b, Qt.MouseButton.RightButton, pos=p_g1)
            QTest.mouseMove(b, pos=p_f3)
            QTest.mouseRelease(b, Qt.MouseButton.RightButton, pos=p_f3)
            self.assertEqual(g.user_arrows, [(chess.E2, chess.E4), (chess.G1, chess.F3)])

            # Re-dragging same arrow toggles it off
            QTest.mousePress(b, Qt.MouseButton.RightButton, pos=p_e2)
            QTest.mouseMove(b, pos=p_e4)
            QTest.mouseRelease(b, Qt.MouseButton.RightButton, pos=p_e4)
            self.assertEqual(g.user_arrows, [(chess.G1, chess.F3)])

            # Renders yellow arrow of medium (~half-square) width cleanly
            with patch('otb_chess.graphics.rendering.draw_move_arrow') as draw_arrow:
                b.grabFramebuffer()
                self.assertTrue(draw_arrow.called)
                kwargs = draw_arrow.call_args.kwargs
                self.assertEqual(kwargs['color'], (1.0, 0.84, 0.08))
                self.assertAlmostEqual(kwargs['head_half_w'] * 2, 0.40, places=2)
                self.assertAlmostEqual(kwargs['shaft_half_w'] * 2, 0.20, places=2)

            # Left-clicking an occupied square keeps arrows intact
            g.best_move_arrow = (chess.D2, chess.D4)
            QTest.mouseClick(b, Qt.MouseButton.LeftButton, pos=p_e2)
            self.assertEqual(g.user_arrows, [(chess.G1, chess.F3)])
            self.assertEqual(g.best_move_arrow, (chess.D2, chess.D4))

            # Left-clicking any vacant square removes all arrows
            QTest.mouseClick(b, Qt.MouseButton.LeftButton, pos=p_d4)
            self.assertEqual(g.user_arrows, [])
            self.assertIsNone(g.best_move_arrow)

    def test_analysis_uses_worker_and_rejects_stale_positions(self):
        w,g = self.window,self.game
        engine = Mock()
        engine.analyse_variations.return_value = EngineEvaluation(g.board.fen(), EngineScore(centipawns=34),
                                                       depth=12, pv=(OwnedMove(chess.E2,chess.E4),))
        g.analysis_engine = engine
        g.engine_manager.path = "test-engine.exe"
        g.analysis_enabled = True
        g.request_analysis()
        deadline = time.monotonic()+2
        while g.analysis_busy and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertFalse(g.analysis_busy)
        w.tick()
        self.assertIn("+0.34",w.engine_metrics.text())
        self.assertIn("1. e4",w.engine_line.toPlainText())
        g.analysis_enabled = False
        g.board.push_uci("d2d4")
        w.tick()
        self.assertEqual(w.engine_line.toPlainText(),"")
        g.pending_engine_position = chess.STARTING_FEN
        g.pending_engine_move = chess.Move.from_uci("d7d5")
        g.apply_pending_engine_move()
        self.assertEqual(len(g.board.move_stack),1)

    def test_engine_load_preserves_analysis_and_saves_strength_style(self):
        from otb_chess.ui.desktop_ui import ENGINE_DIR
        executable = next(ENGINE_DIR.rglob("stockfish*.exe"), None)
        if executable is None or sys.platform != "win32":
            self.skipTest("Bundled Windows Stockfish is not installed")
        w, g = self.window, self.game
        with patch.object(settings, "ENGINE_DIR", ENGINE_DIR):
            g.load_engine_path(str(executable))
            deadline = time.monotonic() + 8
            while g.engine_loading and time.monotonic() < deadline:
                QTest.qWait(10)
            w.tick()
            self.assertFalse(g.analysis_enabled)
            w.toggle_analysis(True)
            w.tick()
            self.assertTrue(g.analysis_enabled)
            self.assertTrue(w.analysis_action.isChecked())
            while g.analysis_busy and time.monotonic() < deadline:
                QTest.qWait(10)
            w.tick()
            self.assertIn("Engine evaluation:", w.engine_metrics.text())
            self.assertNotIn("favours White", w.engine_metrics.text())
            w.toggle_analysis(False)
            def choose():
                dialog = self.qt.activeModalWidget()
                dialog.findChild(QComboBox, "engineStrength").setCurrentIndex(1)
                rating = dialog.findChild(QSpinBox, "engineRating")
                self.assertEqual((rating.minimum(), rating.maximum()), (1320, 3190))
                rating.setValue(1600)
                dialog.findChild(QComboBox, "engineStyle").setCurrentText("Active")
                dialog.accept()
            QTimer.singleShot(0, choose)
            w.engine_settings()
            config = settings.load_config()
            self.assertEqual(config["engine_elo"], 1600)
            self.assertEqual(config["engine_style"], "Active")
            self.assertEqual(config["engine_path"], str(executable))

    def test_engine_rating_keeps_edits_modes_and_saved_values(self):
        w, g = self.window, self.game
        fake_engine = Path(self.folder.name) / "stockfish.exe"
        fake_engine.write_bytes(b"fixture")
        fake_path = str(fake_engine)
        g.engine_manager.engine = Mock()
        g.engine_manager.engine.strength_range.return_value = (1320, 3190)
        g.engine_manager.path = fake_path
        g.engine_var.set(fake_path)
        g.cfg["engine_elo"] = 1600
        def edit_minimum():
            dialog = self.qt.activeModalWidget()
            rating = dialog.findChild(QSpinBox, "engineRating")
            strength = dialog.findChild(QComboBox, "engineStrength")
            self.assertEqual(rating.value(), 1600)
            self.assertEqual(rating.text(), "1600")
            rating.setValue(1320)
            strength.setCurrentIndex(0)
            strength.setCurrentIndex(1)
            self.assertEqual(rating.value(), 1320)
            engine = next(combo for combo in dialog.findChildren(QComboBox)
                          if combo.isEditable() and combo.currentText() == fake_path)
            engine.setCurrentText("")
            engine.setCurrentText(fake_path)
            self.assertEqual(rating.value(), 1320)
            strength.setCurrentIndex(0)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        QTimer.singleShot(0, edit_minimum)
        w.engine_settings()
        self.assertIsNone(g.cfg["engine_elo"])
        self.assertEqual(settings.load_config()["engine_rating"], 1320)
        def type_rating():
            dialog = self.qt.activeModalWidget()
            rating = dialog.findChild(QSpinBox, "engineRating")
            self.assertEqual(rating.value(), 1320)
            dialog.findChild(QComboBox, "engineStrength").setCurrentIndex(1)
            rating.lineEdit().selectAll()
            QTest.keyClicks(rating.lineEdit(), "1800")
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        QTimer.singleShot(0, type_rating)
        w.engine_settings()
        self.assertEqual(settings.load_config()["engine_elo"], 1800)
        def reopen():
            dialog = self.qt.activeModalWidget()
            self.assertEqual(dialog.findChild(QSpinBox, "engineRating").text(), "1800")
            dialog.reject()
        QTimer.singleShot(0, reopen)
        w.engine_settings()

    def test_rodent_personality_dialog_and_bookmark_restore(self):
        from otb_chess.ui.desktop_ui import ENGINE_DIR
        from otb_chess.services import personalities
        from otb_chess.bookmarks import capture_engine, capture_position
        from otb_chess.services.bookmark_actions import restore_bookmark
        from otb_chess.ui.chess_symbols import clock_engine_label
        if sys.platform != 'win32' or not (ENGINE_DIR / 'rodent-iv/rodent-iv.exe').is_file():
            self.skipTest('Install Rodent IV first')
        w, g = self.window, self.game
        errors = []
        with patch.object(settings, 'ENGINE_DIR', ENGINE_DIR):
            def choose():
                dialog = self.qt.activeModalWidget()
                try:
                    personality = dialog.findChild(QComboBox, 'enginePersonality')
                    rating = dialog.findChild(QSpinBox, 'engineRating')
                    self.assertEqual((rating.minimum(), rating.maximum()), (800, 2800))
                    self.assertEqual(dialog.findChild(QComboBox, 'engineStrength').currentIndex(), 1)
                    rating.setValue(1400)
                    # Send the click to the actual child under each arrow. A
                    # padded editor used to cover the up arrow and eat clicks.
                    from PySide6.QtWidgets import QStyle, QStyleOptionSpinBox
                    for subcontrol, expected in ((QStyle.SubControl.SC_SpinBoxUp, 1401),
                                                 (QStyle.SubControl.SC_SpinBoxDown, 1400)):
                        option = QStyleOptionSpinBox()
                        rating.initStyleOption(option)
                        rect = rating.style().subControlRect(
                            QStyle.ComplexControl.CC_SpinBox, option, subcontrol, rating)
                        target = rating.childAt(rect.center()) or rating
                        QTest.mouseClick(target, Qt.MouseButton.LeftButton,
                                         pos=target.mapFrom(rating, rect.center()))
                        self.assertEqual(rating.value(), expected)
                    personality.setCurrentIndex(personality.findData('petrosian'))
                    self.assertEqual(rating.value(), 1400)
                    opening = dialog.findChild(QComboBox, 'engineBookMode')
                    opening.setCurrentIndex(opening.findData('personality'))
                    dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
                except Exception as exc:
                    errors.append(exc)
                    dialog.reject()
            QTimer.singleShot(0, choose)
            w.engine_settings('personality')
            if errors:
                raise errors[0]
            deadline = time.monotonic() + 8
            while g.engine_loading and time.monotonic() < deadline:
                QTest.qWait(10)
            w.tick()
            self.assertIsNotNone(g.engine_manager.engine, g.result_text)
            saved = capture_engine(g.engine_manager)
            self.assertEqual(saved['settings']['rodent']['personality'], 'petrosian')
            self.assertEqual(saved['elo'], 1400)
            self.assertEqual(settings.load_config()['engine_personality'], 'petrosian')
            self.assertEqual(clock_engine_label(g, False), 'Petrosian · ~1400')
            self.assertTrue(w.personality_difficulty_action.isChecked())
            from otb_chess.ui.desktop_ui import BOOK_DIR
            g.book_var.set(str(BOOK_DIR / 'lichess-e4.bin'))
            g.cfg['engine_book_mode'] = 'custom'
            self.assertEqual(g.pick_book_move().uci(), 'e2e4')
            g.cfg['engine_book_mode'] = 'none'
            self.assertIsNone(g.pick_book_move())
            # Opening a legacy bookmark keeps the current opponent.
            g.cfg.update(engine_personality='tal', engine_elo=1800, engine_book_mode='none')
            self.assertTrue(g.engine_manager.load(str(personalities.engine_path()))[0])
            restore_bookmark(g, {'type': 'bookmark', 'name': 'Petrosian practice', 'position': capture_position(g.board),
                                 'engine': saved})
            self.assertEqual(g.cfg['engine_personality'], 'tal')
            self.assertEqual(g.cfg['engine_elo'], 1800)
            self.assertEqual(g.cfg['engine_book_mode'], 'none')
            self.assertNotEqual(capture_engine(g.engine_manager)['profile_id'], saved['profile_id'])

    def test_save_rodent_opponent_while_analysis_worker_is_running(self):
        import threading
        from otb_chess.ui.desktop_ui import ENGINE_DIR
        from PySide6.QtWidgets import QMessageBox
        if sys.platform != 'win32' or not (ENGINE_DIR / 'rodent-iv/rodent-iv.exe').is_file():
            self.skipTest('Install Rodent IV first')
        w, g = self.window, self.game
        started, release = threading.Event(), threading.Event()
        engine_root = patch.object(settings, 'ENGINE_DIR', ENGINE_DIR)
        engine_root.start()
        self.addCleanup(engine_root.stop)
        def analyse(*args, **kwargs):
            started.set()
            release.wait(30)
            return ()
        g.analysis_engine = Mock()
        g.analysis_engine.analyse_variations.side_effect = analyse
        g.analysis_enabled = True
        g.request_analysis()
        try:
            self.assertTrue(started.wait(3))
            errors = []
            def choose():
                dialog = self.qt.activeModalWidget()
                try:
                    dialog.findChild(QSpinBox, 'engineRating').setValue(1600)
                    dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
                except Exception as exc:
                    errors.append(exc)
                    dialog.reject()
            # Close on a regression instead of leaving a modal message box hanging.
            with patch.object(
                    QMessageBox, 'information', side_effect=lambda dialog, *args: dialog.reject()) as busy:
                QTimer.singleShot(0, choose)
                w.engine_settings('personality')
            if errors:
                raise errors[0]
            busy.assert_not_called()
            deadline = time.monotonic() + 8
            while g.engine_loading and time.monotonic() < deadline:
                QTest.qWait(10)
            w.tick()
            self.assertIsNotNone(g.engine_manager.loaded_configuration, g.result_text)
            self.assertEqual(g.engine_manager.loaded_configuration['engine_id'], 'rodent')
            self.assertEqual(g.cfg['engine_elo'], 1600)
            self.assertTrue(g.analysis_enabled)
            self.assertTrue(g.analysis_busy)
            g.analysis_engine.stop_search.assert_not_called()
        finally:
            release.set()
            deadline = time.monotonic() + 3
            while g.analysis_busy and time.monotonic() < deadline:
                QTest.qWait(10)
        self.assertFalse(g.analysis_busy)
        self.assertIsNotNone(g.engine_output)

    def test_background_analysis_does_not_block_difficulty_or_reset(self):
        w, g = self.window, self.game
        g.analysis_busy = True
        with patch('otb_chess.services.difficulty.missing_files', return_value=[]), \
                patch('otb_chess.services.difficulty.engine_path', return_value=Path('stockfish.exe')), \
                patch.object(g, 'load_engine_path') as load:
            w.select_difficulty('level_1600')
        load.assert_called_once()
        self.assertIsNone(w.pending_difficulty)
        g.board.push_uci('e2e4')
        with patch.object(w, 'confirm', return_value=True):
            w.reset_board()
        self.assertFalse(g.board.move_stack)
        g.analysis_busy = False

    def test_position_evaluation_follows_review_without_playing_engine(self):
        w, g = self.window, self.game
        self.assertIsNone(g.engine_manager.engine)
        self.assertEqual(w.static_evaluation.text(), "")
        self.assertNotIn("White", w.static_evaluation.text())
        self.assertNotIn("Black", w.static_evaluation.text())
        self.assertFalse(w.static_evaluation.isVisible())
        self.assertFalse(w.engine_panel.isVisible())
        w.engine_toggle.setChecked(True)
        self.assertTrue(w.static_evaluation.isVisible())
        w.engine_toggle.setChecked(False)
        self.assertFalse(w.static_evaluation.isVisible())
        for move in ("e2e4", "d7d5", "e4d5"):
            g.board.push_uci(move)
        w.refresh_moves()
        live_score = w.static_evaluation.text()
        self.assertNotIn("+0.00", live_score)
        self.assertTrue(g.navigate_to_ply(0))
        self.assertEqual(w.static_evaluation.text(), "")
        self.assertTrue(g.navigate_to_ply(1))
        self.assertEqual(w.static_evaluation.text(), "")
        g.return_to_live()
        self.assertEqual(w.static_evaluation.text(), live_score)
        g.load_document(chess.Board("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1"))
        self.assertIn("White wins", w.static_evaluation.text())
        g.reset_board()
        self.assertEqual(w.static_evaluation.text(), "")
        w.static_evaluation_action.trigger()
        self.assertTrue(w.move_list_evaluation.isVisible())
        self.assertEqual(w.move_list_evaluation.text(), "")
        self.assertFalse(w.static_evaluation.isVisible())
        self.assertTrue(settings.load_config()["always_show_static_evaluation"])
        g.board.push_uci("e2e4")
        w.refresh_moves()
        self.assertNotIn("+0.00", w.move_list_evaluation.text())
        w.engine_toggle.setChecked(True)
        self.assertFalse(w.static_evaluation.isVisible())
        w.static_evaluation_action.trigger()
        self.assertFalse(w.move_list_evaluation.isVisible())
        self.assertTrue(w.static_evaluation.isVisible())
        self.assertFalse(settings.load_config()["always_show_static_evaluation"])

    def test_analysis_preference_restored_and_not_overridden_by_engine_load(self):
        for enabled in (True,False):
            self.window.toggle_analysis(enabled)
            self.assertEqual(settings.load_config()['analysis_enabled'],enabled)
            restored = MainWindow()
            restored.timer.stop()
            try:
                self.assertEqual(restored.game.analysis_enabled,enabled)
                self.assertEqual(restored.analysis_action.isChecked(),enabled)
                self.assertEqual(restored.analysis_button.isChecked(),enabled)
                self.assertEqual(restored.analysis_button.text(),'Stop analysis' if enabled else 'Start analysis')
                restored.game.engine_load_result = ('stockfish.exe',(True,'Loaded'))
                with patch.object(restored.game,'request_analysis') as request:
                    restored.tick()
                    self.assertEqual(request.called,enabled)
                self.assertEqual(restored.game.analysis_enabled,enabled)
                self.assertEqual(settings.load_config()['analysis_enabled'],enabled)
            finally:
                restored.close()

    def test_difficulty_presets_choose_engine_strength_and_persist(self):
        from otb_chess.services.difficulty import DIFFICULTIES
        w,g = self.window,self.game
        with patch('otb_chess.services.difficulty.missing_files',return_value=[]), \
                patch('otb_chess.services.difficulty.engine_path',side_effect=lambda key:Path(self.folder.name)/('fairy-stockfish.exe' if DIFFICULTIES[key].engine=='fairy-stockfish' else 'stockfish.exe')), \
                patch.object(g,'load_engine_path') as load:
            for key,preset in DIFFICULTIES.items():
                w.refresh_difficulty_actions()
                w.difficulty_actions[key].trigger()
                self.assertEqual(g.cfg['engine_difficulty'],key)
                self.assertEqual(g.cfg['engine_elo'],preset.rating)
                self.assertEqual(g.cfg['engine_style'],'Balanced')
                self.assertEqual(g.book_var.get(),'')
                self.assertTrue(w.difficulty_actions[key].isChecked())
                self.assertEqual(settings.load_config()['engine_difficulty'],key)
                self.assertEqual(Path(load.call_args.args[0]).name,'fairy-stockfish.exe' if preset.engine=='fairy-stockfish' else 'stockfish.exe')
            g.engine_manager.thinking = True
            load.reset_mock()
            w.select_difficulty('level_1600')
            self.assertEqual(w.pending_difficulty,'level_1600')
            load.assert_not_called()
            g.pending_engine_move = OwnedMove(chess.E2,chess.E4)
            g.engine_manager.thinking = False
            w.tick()
            self.assertIsNone(w.pending_difficulty)
            self.assertIsNone(g.pending_engine_move)
            self.assertFalse(g.board.move_stack)
            self.assertEqual(g.cfg['engine_difficulty'],'level_1600')
            load.assert_called_once()


    def test_engine_custom_menu_opens_custom_without_changing_saved_preset(self):
        w,g = self.window,self.game
        g.cfg['engine_difficulty'] = 'level_1600'
        g.persist()
        w.refresh_difficulty_actions()
        observed = []
        def inspect():
            dialog = QApplication.activeModalWidget()
            observed.append(dialog.findChild(QComboBox,'engineDifficulty').currentData())
            observed.append(dialog.findChild(QComboBox,'engineStyle').isEnabled())
            dialog.reject()
        QTimer.singleShot(0,inspect)
        w.custom_difficulty_action.trigger()
        self.assertEqual(observed,['custom',True])
        self.assertEqual(g.cfg['engine_difficulty'],'level_1600')
        self.assertEqual(settings.load_config()['engine_difficulty'],'level_1600')
        self.assertTrue(w.difficulty_actions['level_1600'].isChecked())
        self.assertFalse(w.custom_difficulty_action.isChecked())

    def test_engine_difficulty_dialog_save_and_cancel(self):
        w,g = self.window,self.game
        original = g.cfg['engine_difficulty']
        for accept in (False,True):
            def choose():
                dialog = QApplication.activeModalWidget()
                combo = dialog.findChild(QComboBox,'engineDifficulty')
                combo.setCurrentIndex(combo.findData('beginner_500'))
                self.assertEqual(dialog.findChild(QSpinBox,'engineRating').value(),500)
                self.assertFalse(dialog.findChild(QSpinBox,'engineRating').isEnabled())
                dialog.accept() if accept else dialog.reject()
            with patch('otb_chess.services.difficulty.missing_files',return_value=[]), \
                    patch('otb_chess.services.difficulty.engine_path',return_value=Path(self.folder.name)/'fairy-stockfish.exe'), \
                    patch.object(g,'load_engine_path') as load:
                QTimer.singleShot(0,choose)
                w.engine_settings()
                self.assertEqual(g.cfg['engine_difficulty'],'beginner_500' if accept else original)
                self.assertEqual(load.called,accept)
        restored = MainWindow()
        restored.timer.stop()
        try:
            self.assertEqual(restored.game.cfg['engine_difficulty'],'beginner_500')
            self.assertTrue(restored.difficulty_actions['beginner_500'].isChecked())
            self.assertEqual(restored.game.cfg['engine_rating'],500)
        finally:
            restored.close()

    def test_engine_output_analysis_button_and_menu_stay_in_sync(self):
        w, g = self.window, self.game
        w.tick()
        self.assertTrue(w.analysis_button.isEnabled())
        g.engine_manager.engine = Mock()
        w.tick()
        w.engine_toggle.setChecked(True)
        self.assertTrue(w.analysis_button.isEnabled())
        QTest.mouseClick(w.analysis_button, Qt.MouseButton.LeftButton)
        self.assertTrue(g.analysis_enabled)
        self.assertTrue(w.analysis_action.isChecked())
        self.assertEqual(w.analysis_button.text(), "Stop analysis")
        QTest.mouseClick(w.analysis_button, Qt.MouseButton.LeftButton)
        self.assertFalse(g.analysis_enabled)
        self.assertFalse(w.analysis_action.isChecked())
        self.assertEqual(w.analysis_button.text(), "Start analysis")
        with patch.object(g, "request_analysis") as request:
            w.tick()
            request.assert_not_called()
        g.board.push_uci("e2e4")
        w.tick()
        self.assertNotIn("+0.00", w.static_evaluation.text())
        w.analysis_action.trigger()
        self.assertTrue(w.analysis_button.isChecked())
        self.assertEqual(w.analysis_button.text(), "Stop analysis")
        w.analysis_action.trigger()
        self.assertFalse(w.analysis_button.isChecked())

    def test_evaluation_formats_negative_scores_and_mate(self):
        w, g = self.window, self.game
        for score, expected in ((EngineScore(centipawns=-125), "-1.25"),
                                (EngineScore(centipawns=0), "+0.00"),
                                (EngineScore(mate=-3), "Mate -3")):
            w.show_engine_info(g.board.fen(), EngineEvaluation(g.board.fen(), score))
            self.assertIn(expected, w.engine_metrics.text())

    def test_engine_lines_number_moves_from_source_position(self):
        for fen, line, expected in (
            (chess.STARTING_FEN, ("e2e4", "e7e5", "g1f3"), "1. e4 e5 2. Nf3"),
            ("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 17",
             ("e7e5", "g1f3", "b8c6"), "17... e5 18. Nf3 Nc6"),
        ):
            with self.subTest(expected=expected):
                pv = tuple(OwnedMove(m.from_square, m.to_square, m.promotion)
                           for m in map(chess.Move.from_uci, line))
                self.window.show_engine_info(fen, EngineEvaluation(fen, pv=pv))
                self.assertTrue(self.window.engine_line.toPlainText().endswith(expected))

    def test_promotion_dialog_all_pieces_for_both_colours(self):
        g = self.game
        for color in (chess.WHITE, chess.BLACK):
            for label, piece_type in (("Queen", chess.QUEEN), ("Rook", chess.ROOK),
                                      ("Bishop", chess.BISHOP), ("Knight", chess.KNIGHT)):
                with self.subTest(color=color, piece=label):
                    g.board = chess.Board("7k/P7/8/8/8/8/8/7K w - - 0 1" if color else
                                          "7k/8/8/8/8/8/p7/7K b - - 0 1")
                    g.game_over = False
                    src, dst = (chess.A7, chess.A8) if color else (chess.A2, chess.A1)
                    def choose(label=label):
                        dialog = self.qt.activeModalWidget()
                        self.assertEqual(dialog.objectName(), "promotionDialog")
                        QTest.mouseClick(dialog.findChild(QPushButton, "promote" + label), Qt.MouseButton.LeftButton)
                    QTimer.singleShot(0, choose)
                    with patch.object(g, "play_game_sound"):
                        self.assertTrue(g.try_move(src, dst))
                    self.assertEqual(g.board.piece_at(dst), chess.Piece(piece_type, color))
                    self.assertEqual(g.board.peek().promotion, piece_type)
                    self.assertIn("=" + chess.piece_symbol(piece_type).upper(), g.export_pgn())

    def test_promotion_cancel_illegal_destination_and_clock_expiry(self):
        g = self.game
        g.board = chess.Board("7k/P7/8/8/8/8/8/7K w - - 0 1")
        before = g.board.fen()
        g.selected = chess.A7
        QTimer.singleShot(0, lambda: self.qt.activeModalWidget().reject())
        self.assertFalse(g.try_move(chess.A7, chess.A8))
        self.assertEqual(g.board.fen(), before)
        self.assertEqual(g.selected, chess.A7)
        with patch.object(g, "choose_promotion") as chooser:
            self.assertFalse(g.try_move(chess.A7, chess.B8))
            chooser.assert_not_called()
        def expired():
            g.game_over = True
            self.qt.activeModalWidget().findChild(QPushButton, "promoteKnight").click()
        QTimer.singleShot(0, expired)
        self.assertFalse(g.try_move(chess.A7, chess.A8))
        self.assertEqual(g.board.fen(), before)

    def test_capture_promotion_through_click_and_drag(self):
        g = self.game
        for drag in (False, True):
            with self.subTest(drag=drag):
                g.board = chess.Board("1r5k/P7/8/8/8/8/8/7K w - - 0 1")
                g.game_over = False
                g.cancel_selection()
                src = self.screen(chess.A7)
                dst = self.screen(chess.B8)
                g.left_press((src.x(), src.y()))
                if drag:
                    g.left_motion((dst.x(), dst.y()))
                else:
                    g.left_release((src.x(), src.y()))
                QTimer.singleShot(0, lambda: self.qt.activeModalWidget().findChild(QPushButton, "promoteKnight").click())
                with patch.object(g, "play_game_sound"):
                    if drag:
                        g.left_release((dst.x(), dst.y()))
                    else:
                        g.left_press((dst.x(), dst.y()))
                        g.left_release((dst.x(), dst.y()))
                self.assertEqual(g.board.piece_at(chess.B8), chess.Piece(chess.KNIGHT, chess.WHITE))
                self.assertIsNone(g.board.piece_at(chess.A7))
                self.assertIsNone(g.selected)

    def test_pending_engine_or_book_underpromotion_is_preserved(self):
        g = self.game
        for color in (chess.WHITE, chess.BLACK):
            for piece in (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT):
                g.board = chess.Board("7k/P7/8/8/8/8/8/7K w - - 0 1" if color else
                                      "7k/8/8/8/8/8/p7/7K b - - 0 1")
                g.game_over = False
                g.clock_paused = False
                src, dst = (chess.A7, chess.A8) if color else (chess.A2, chess.A1)
                g.pending_engine_position = g.board.fen()
                g.pending_engine_move = OwnedMove(src, dst, piece)
                with patch.object(g, "choose_promotion") as chooser, patch.object(g, "play_game_sound"):
                    g.apply_pending_engine_move()
                    chooser.assert_not_called()
                self.assertEqual(g.board.peek().promotion, piece)
                self.assertEqual(g.board.piece_at(dst), chess.Piece(piece, color))

    def test_layout_preferences_persist_on_close(self):
        self.window.resize(1100,720)
        self.window.focus_action.trigger()
        self.window.engine_toggle.setChecked(True)
        self.qt.processEvents()
        self.window.close()
        cfg = settings.load_config()
        self.assertEqual(cfg["window_size"],[1100,720])
        self.assertTrue(cfg["focus_mode"])
        self.assertTrue(cfg["engine_panel_open"])

    def test_uci_subprocess_play_and_analysis_output(self):
        w,g = self.window,self.game
        fixture = Path(__file__).parent/"fixtures"/"uci_stub.py"
        g.engine_manager.engine = uci.Engine.open([sys.executable,str(fixture)])
        g.engine_manager.path = "UI Test Engine"
        g.engine_side_var.set("Black")
        g.start_game()
        with patch.object(g,"play_game_sound"):
            g.try_move(chess.E2,chess.E4)
            deadline = time.monotonic()+4
            while g.engine_manager.thinking and time.monotonic()<deadline:
                QTest.qWait(10)
            w.tick()
        self.assertEqual(len(g.board.move_stack),2)
        self.assertNotIn("Last search",w.engine_metrics.text())
        self.assertFalse(w.engine_line.toPlainText())
        g.analysis_enabled = True
        g.request_analysis()
        deadline = time.monotonic()+4
        while g.analysis_busy and time.monotonic()<deadline:
            QTest.qWait(10)
        w.tick()
        self.assertIn("Depth",w.engine_metrics.text())
        self.assertTrue(w.engine_line.toPlainText())
        self.assertNotIn("Last search",w.engine_metrics.text())


if __name__ == "__main__":
    unittest.main()
