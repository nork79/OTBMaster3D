"""Native clock actions, promotion symbols, and check feedback."""
import threading
import time
import unittest
from unittest.mock import Mock, patch

from otb_chess.chess_backend import rules as chess
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QMessageBox
from OpenGL.GL import glGetError, GL_NO_ERROR

from tests import test_desktop_ui as fixture
from otb_chess.graphics import rendering
from otb_chess.ui import chess_symbols


class ClockFeedbackTests(unittest.TestCase):
    setUpClass = classmethod(fixture.DesktopTests.setUpClass.__func__)
    def setUp(self):
        fixture.DesktopTests.setUp(self)
        self.game.sound_enabled = False
    tearDown = fixture.DesktopTests.tearDown

    def test_force_engine_button_stops_search_and_plays_one_reply(self):
        g, w = self.game, self.window
        engine = Mock()
        started, stopped = threading.Event(), threading.Event()

        def search(*args, **kwargs):
            started.set()
            stopped.wait(3)
            return Mock(move=chess.Move.from_uci("e7e5"))

        engine.play.side_effect = search
        engine.stop_search.side_effect = stopped.set
        g.engine_manager.engine = engine
        g.engine_side_var.set("Black")
        g.engine_enabled = True
        g.cfg["engine_min_thinking_seconds"] = 60
        g.time_control_var.set("Untimed")
        g.start_game()
        button = w.force_engine_move_button
        actions = w.game_actions_row.layout()
        self.assertEqual(actions.indexOf(button), actions.indexOf(w.engine_enabled_button) + 1)
        self.assertFalse(button.icon().isNull())
        self.assertFalse(button.isEnabled())
        self.assertTrue(g.try_move(chess.E2, chess.E4))
        self.assertTrue(started.wait(2))
        w.refresh_game_actions()
        self.assertTrue(button.isEnabled())
        button.click()
        engine.stop_search.assert_called_once()
        deadline = time.monotonic() + 2
        while g.engine_manager.thinking and time.monotonic() < deadline:
            time.sleep(.01)
        w.tick()
        self.assertEqual([m.uci() for m in g.board.move_stack], ["e2e4", "e7e5"])
        self.assertFalse(button.isEnabled())
        self.assertEqual(g.cfg["engine_min_thinking_seconds"], 60)

    def test_force_engine_menu_releases_delayed_book_move_only_in_live_casual_play(self):
        g, w = self.game, self.window
        g.engine_manager.engine = Mock()
        g.engine_side_var.set("White")
        g.engine_enabled = True
        g.cfg["engine_min_thinking_seconds"] = 60
        with patch.object(g, "pick_book_move", return_value=chess.Move.from_uci("e2e4")):
            g.start_game()
        g.apply_pending_engine_move()
        action = w.force_engine_move_action
        for key, value in (("clock_paused", True), ("_ranked_game_active", True),
                           ("online_session", Mock(active=True)), ("awaiting_clock_press", True),
                           ("engine_enabled", False), ("game_over", True)):
            with self.subTest(key=key), patch.object(g, key, value):
                w.refresh_game_actions()
                self.assertFalse(action.isEnabled())
                g.force_engine_move()
                self.assertFalse(g.board.move_stack)
        w.refresh_game_actions()
        self.assertTrue(action.isEnabled())
        action.trigger()
        self.assertEqual([m.uci() for m in g.board.move_stack], ["e2e4"])
        self.assertFalse(action.isEnabled())

    def test_engine_labels_use_loaded_engine_profile_and_selected_side(self):
        g = self.game
        g.engine_manager.engine = Mock()
        g.engine_manager.loaded_configuration = {"engine_id": "stockfish", "name": "Stockfish"}
        g.cfg["engine_difficulty"] = "custom"
        g.cfg["engine_elo"] = 1900
        g.engine_side_var.set("White")
        self.window.white_clock.refresh(g)
        self.window.black_clock.refresh(g)
        self.assertEqual(self.window.white_clock.engine_label.toolTip(), "Stockfish · 1900")
        self.assertEqual(self.window.white_clock.engine_label.text(), "STOCKFISH")
        self.assertEqual(self.window.white_clock.detail_label.text(), "CUSTOM · 1900")
        self.assertEqual(self.window.black_clock.engine_label.toolTip(), "")
        self.assertEqual(self.window.black_clock.detail_label.text(), "")

        for profile, engine_id, elo, expected_engine, expected_detail, expected_tip in (
            ("beginner_500", "fairy-stockfish", 500, "FAIRY-STOCKFISH", "BEGINNER · 500", "Fairy-Stockfish · Beginner · 500"),
            ("level_1300", "fairy-stockfish", 1300, "FAIRY-STOCKFISH", "INTERMEDIATE · 1300", "Fairy-Stockfish · Intermediate · 1300"),
            ("cm_practice", "stockfish", 2200, "STOCKFISH", "CM LEVEL · 2200", "Stockfish · CM Level · 2200"),
            ("full", "stockfish", None, "STOCKFISH", "SUPER GM LEVEL", "Stockfish · Super GM Level"),
        ):
            g.engine_manager.loaded_configuration = {"engine_id": engine_id, "profile": profile, "settings": {}}
            g.cfg["engine_difficulty"] = profile
            g.cfg["engine_elo"] = elo
            g.engine_side_var.set("Black")
            self.window.black_clock.refresh(g)
            self.assertEqual(self.window.black_clock.engine_label.toolTip(), expected_tip)
            self.assertEqual(self.window.black_clock.engine_label.text(), expected_engine)
            self.assertEqual(self.window.black_clock.detail_label.text(), expected_detail)

    def test_started_engine_game_reflects_difficulty_and_updates_on_change(self):
        g, w = self.game, self.window
        g.cfg["player_name"] = "Alice"
        g.cfg["engine_difficulty"] = "level_1300"
        g.cfg["engine_elo"] = 1300
        g.engine_enabled = True
        g.engine_side_var.set("Black")
        g.engine_manager.engine = Mock(id={"name": "Fairy-Stockfish 14 2022-05-08"})
        g.engine_manager.loaded_configuration = {
            "engine_id": "fairy-stockfish",
            "name": "Fairy-Stockfish 14 2022-05-08",
            "profile": "level_1300",
            "settings": {},
        }
        g.start_game()
        w.white_clock.refresh(g)
        w.black_clock.refresh(g)
        self.assertEqual(w.white_clock.engine_label.text(), "ALICE")
        self.assertEqual(w.white_clock.detail_label.text(), "")
        self.assertEqual(w.black_clock.engine_label.text(), "FAIRY-STOCKFISH")
        self.assertEqual(w.black_clock.detail_label.text(), "INTERMEDIATE · 1300")
        self.assertEqual(w.black_clock.engine_label.toolTip(), "Fairy-Stockfish · Intermediate · 1300")

        # Switching difficulty/engine mid-game updates immediately without requiring restart
        g.cfg["engine_difficulty"] = "cm_practice"
        g.cfg["engine_elo"] = 2200
        g.engine_manager.loaded_configuration = {"engine_id": "stockfish", "name": "Stockfish 17.1", "profile": "cm_practice", "settings": {}}
        w.black_clock.refresh(g)
        self.assertEqual(w.black_clock.engine_label.text(), "STOCKFISH")
        self.assertEqual(w.black_clock.detail_label.text(), "CM LEVEL · 2200")
        self.assertEqual(w.black_clock.engine_label.toolTip(), "Stockfish · CM Level · 2200")

        # Rodent personality shows Rodent IV + personality and Elo
        g.cfg["engine_difficulty"] = "personality"
        g.cfg["engine_elo"] = 1400
        g.engine_manager.loaded_configuration = {
            "engine_id": "rodent",
            "profile": "personality",
            "settings": {"rodent": {"personality": "petrosian"}},
        }
        w.black_clock.refresh(g)
        self.assertEqual(w.black_clock.engine_label.text(), "RODENT IV")
        self.assertEqual(w.black_clock.detail_label.text(), "PETROSIAN · ~1400")
        self.assertEqual(w.black_clock.engine_label.toolTip(), "Petrosian · ~1400")

        # Custom engine strength shows Custom + Elo
        g.cfg["engine_difficulty"] = "custom"
        g.cfg["engine_elo"] = 1850
        g.engine_manager.loaded_configuration = {"engine_id": "stockfish", "name": "Stockfish", "profile": "custom", "settings": {}}
        w.black_clock.refresh(g)
        self.assertEqual(w.black_clock.engine_label.text(), "STOCKFISH")
        self.assertEqual(w.black_clock.detail_label.text(), "CUSTOM · 1850")
        self.assertEqual(w.black_clock.engine_label.toolTip(), "Stockfish · 1850")

        # Switching sides moves the engine label to White and clears Black
        g.board.push_uci("e2e4")
        g.switch_sides()
        w.white_clock.refresh(g)
        w.black_clock.refresh(g)
        self.assertEqual(w.white_clock.engine_label.text(), "STOCKFISH")
        self.assertEqual(w.white_clock.detail_label.text(), "CUSTOM · 1850")
        self.assertEqual(w.black_clock.engine_label.text(), "ALICE")
        self.assertEqual(w.black_clock.detail_label.text(), "")

        # Disabling engine clears the engine label
        g.set_engine_enabled(False)
        w.white_clock.refresh(g)
        self.assertEqual(w.white_clock.engine_label.text(), "ALICE")
        self.assertEqual(w.white_clock.detail_label.text(), "")

        # Dynamic labels stay PlainText (no HTML / external image parsing)
        from PySide6.QtCore import Qt as _Qt
        for lbl in (
            w.board_status, w.preview_status, w.game_status, w.clock_summary,
            w.opening_name, w.engine_name, w.engine_metrics,
        ):
            self.assertEqual(lbl.textFormat(), _Qt.TextFormat.PlainText)

    def test_shared_actions_are_borderless_and_resign_the_human_side(self):
        g = self.game
        g.start_game()
        g.engine_manager.engine = Mock()
        g.engine_side = chess.BLACK
        g.board.push_uci("e2e4")
        self.window.refresh_game_actions()
        with patch.object(QMessageBox, "question", side_effect=AssertionError("No confirmation")), \
                patch.object(self.window, "edit_clock", side_effect=AssertionError("Action must not click the clock")):
            QTest.mouseClick(self.window.clock_actions["draw"], Qt.MouseButton.LeftButton)
            self.assertEqual(g.result_text, "Draw offered")
            QTest.mouseClick(self.window.clock_actions["takeback"], Qt.MouseButton.LeftButton)
            self.assertFalse(g.board.move_stack)
            g.board.push_uci("e2e4")  # Black's turn, but White's flag resigns White.
            QTest.mouseClick(self.window.clock_actions["resign"], Qt.MouseButton.LeftButton)
            self.assertEqual(g.result_text, "White resigned")
            self.assertTrue(g.game_over)
        self.assertEqual(len(self.window.clock_actions), 4)
        for button in self.window.clock_actions.values():
            self.assertIs(button.parentWidget(), self.window.game_actions_row)
            self.assertEqual(button.objectName(), "humanGameAction")
        layout = self.window.sidebar.layout()
        self.assertEqual(layout.indexOf(self.window.game_actions_row) + 1, layout.indexOf(self.window.clock_summary))


    def test_threefold_ends_after_played_move_without_claim_controls(self):
        g, w = self.game, self.window
        g.start_game()
        self.assertNotIn('claim_draw', w.clock_actions)
        from PySide6.QtGui import QAction
        self.assertNotIn('Claim draw', [a.text() for a in w.findChildren(QAction)])
        moves = ('g1f3', 'g8f6', 'f3g1', 'f6g8') * 2
        for index, uci in enumerate(moves):
            move = chess.Move.from_uci(uci)
            self.assertTrue(g.try_move(move.from_square, move.to_square))
            self.assertEqual(g.game_over, index == len(moves) - 1)
        w.refresh_game_actions()
        self.assertEqual(g.result_text, 'Draw - threefold repetition')
        self.assertEqual(w.game_status.text(), 'Game Drawn - threefold repetition')
        self.assertFalse(g.game_started)
        draw_fen = g.board.fen()
        with patch.object(g, 'play_game_sound'):
            # After game over, both sides can make free analysis moves without altering the finished game
            self.assertTrue(g.try_move(chess.E2, chess.E4))
            self.assertTrue(g.try_move(chess.E7, chess.E5))
        self.assertTrue(g.game_over)
        self.assertEqual(g.result_text, 'Draw - threefold repetition')
        self.assertEqual(len(g.history_board().move_stack), len(moves))
        g.return_to_live()
        self.assertEqual(g.board.fen(), draw_fen)

    def test_clock_heading_shows_result_and_clears_for_new_game(self):
        g, w = self.game, self.window
        for reason, expected in (('Black resigned', 'Black Resigned'),
                                 ('White resigned', 'White Resigned'),
                                 ('Draw - fifty-move rule', 'Game Drawn - fifty-move rule'),
                                 ('Draw - insufficient material', 'Game Drawn - insufficient material'),
                                 ('Checkmate', 'Checkmate'), ('Stalemate', 'Game Drawn - Stalemate'),
                                 ('White wins on time', 'White Wins on Time')):
            g.game_over = True
            g.result_text = reason
            w.refresh_game_actions()
            self.assertEqual(w.game_status.text(), expected)
            self.assertEqual(w.game_status.toolTip(), reason)
        heading = w.sidebar.layout().itemAt(0).layout()
        self.assertEqual(heading.count(), 1)
        self.assertIs(heading.itemAt(0).widget(), w.game_status)
        g.start_game()
        w.refresh_game_actions()
        self.assertEqual(w.game_status.text(), 'Playing')

    def test_timeout_flag_is_white_except_on_white_backgrounds(self):
        from PySide6.QtGui import QColor
        for background, expected in (("#252e3a", "#ffffff"), ("#000000", "#ffffff"),
                                     ("#ffffff", "#000000"), ("#f7fbfd", "#000000")):
            image = chess_symbols.flag_icon(QColor(background)).pixmap(64, 64).toImage()
            self.assertEqual(image.pixelColor(5, 5).alpha(), 0)
            self.assertEqual(image.pixelColor(30, 20).name(), expected)
        self.window.setStyleSheet(self.window.styleSheet() + '\nQPushButton#clock { background: #000000; }')
        self.qt.processEvents()
        self.window.black_clock.refresh(self.game)
        image = self.window.black_clock.fallen_flag.pixmap().toImage()
        color = image.pixelColor(13, 9)
        self.assertEqual(color.name(), '#ffffff')

    def test_switch_sides_pauses_and_discards_old_search(self):
        g = self.game
        g.start_game()
        g.engine_manager.engine = Mock()
        g.engine_side = chess.BLACK
        g.board.push_uci("e2e4")
        fen = g.board.fen()
        generation = g.engine_manager.search_generation
        g.engine_manager.thinking = True
        self.window.refresh_game_actions()
        self.window.clock_actions["switch_sides"].click()
        self.assertEqual(g.engine_side, chess.WHITE)
        self.assertEqual(g.engine_side_var.get(), "White")
        self.assertEqual(g.board_facing, "black")
        self.assertTrue(g.clock_paused)
        g.engine_manager.engine.stop_search.assert_called_once()
        self.assertGreater(g.engine_manager.search_generation, generation)
        g.pending_engine_generation = generation
        g.pending_engine_position = fen
        g.pending_engine_move = chess.Move.from_uci("e7e5")
        g.clock_paused = False
        g.apply_pending_engine_move()
        self.assertEqual(g.board.fen(), fen)
        self.window.switch_sides_action.trigger()
        self.assertEqual(g.engine_side, chess.BLACK)
        self.assertEqual(g.board_facing, "white")
        self.assertTrue(g.clock_paused)
        g.engine_manager.thinking = False

    def test_switch_sides_flips_board_in_2d_and_when_no_engine_player(self):
        g, w = self.game, self.window
        # 2D engine game: switching sides places the human player on the bottom even if pre-flipped
        g.board_mode = "2D"
        g.two_d_flipped = True
        g.start_game()
        g.engine_enabled = True
        g.engine_manager.engine = Mock()
        g.engine_side = chess.BLACK
        w.refresh_game_actions()
        self.assertEqual(w.clock_actions["switch_sides"].toolTip(), "Switch sides and pause")
        w.clock_actions["switch_sides"].click()
        self.assertEqual(g.engine_side, chess.WHITE)
        self.assertEqual(g.board_facing, "black")
        self.assertTrue(g.two_d_flipped)
        w.clock_actions["switch_sides"].click()
        self.assertEqual(g.engine_side, chess.BLACK)
        self.assertEqual(g.board_facing, "white")
        self.assertFalse(g.two_d_flipped)

        # No engine players (engine disabled / None side / no engine): button flips board without pausing
        for setup_fn in (
            lambda: setattr(g, "engine_side", None),
            lambda: (setattr(g, "engine_side", chess.BLACK), setattr(g, "engine_enabled", False)),
            lambda: (setattr(g, "engine_enabled", True), setattr(g.engine_manager, "engine", None)),
        ):
            setup_fn()
            g.clock_paused = False
            before_facing = g.board_facing
            w.refresh_game_actions()
            self.assertTrue(w.clock_actions["switch_sides"].isEnabled())
            self.assertTrue(w.switch_sides_action.isEnabled())
            self.assertEqual(w.clock_actions["switch_sides"].toolTip(), "Flip board")
            w.clock_actions["switch_sides"].click()
            self.assertEqual(g.board_facing, "black" if before_facing == "white" else "white")
            self.assertFalse(g.clock_paused)

    def test_black_human_resigns_black_even_on_whites_turn(self):
        g = self.game
        g.start_game()
        g.engine_manager.engine = Mock()
        g.engine_side = chess.WHITE
        self.window.human_game_action("resign")
        self.assertEqual(g.result_text, "Black resigned")

    def test_takeback_always_removes_one_ply_and_ignores_active_search(self):
        g = self.game
        g.start_game()
        g.engine_side = chess.BLACK
        for move in ("e2e4", "e7e5", "g1f3", "b8c6"):
            g.board.push_uci(move)
        g.engine_manager.thinking = True
        with patch.object(g.engine_manager, "stop_search") as stop:
            self.window.refresh_game_actions()
            self.assertTrue(self.window.clock_actions["takeback"].isEnabled())
            for expected in (3, 2, 1, 0):
                QTest.mouseClick(self.window.clock_actions["takeback"], Qt.MouseButton.LeftButton)
                self.assertEqual(len(g.board.move_stack), expected)
                self.assertTrue(g.clock_paused)
            self.assertTrue(stop.called)
        self.assertFalse(self.window.clock_actions["takeback"].isEnabled())
        g.pending_engine_move = chess.Move.from_uci("e2e4")
        g.pending_engine_position = g.board.fen()
        g.pending_engine_generation = 0
        g.clock_paused = False
        g.apply_pending_engine_move()
        self.assertFalse(g.board.move_stack)
        g.engine_manager.thinking = False

    def test_flag_fall_shows_only_on_expired_clock_and_clears_on_new_game(self):
        g = self.game
        for color, card, other in ((True, self.window.white_clock, self.window.black_clock),
                                    (False, self.window.black_clock, self.window.white_clock)):
            g.start_game()
            g.board.push_uci("e2e4")
            g.active_clock_color = color
            g.white_time = .01 if color else 60
            g.black_time = 60 if color else .01
            g.last_clock_tick = time.perf_counter() - 1
            g.update_clock()
            card.refresh(g)
            other.refresh(g)
            self.assertFalse(card.fallen_flag.isHidden())
            self.assertTrue(other.fallen_flag.isHidden())
            self.assertNotIn("flagged", g.result_text.lower())
            g.start_game()
            card.refresh(g)
            self.assertTrue(card.fallen_flag.isHidden())

    def test_promotion_icons_use_textbook_in_3d_and_selected_2d_set(self):
        g = self.game
        for mode, selected, expected in (("3D", "fantasy", "textbook"), ("2D", "chessnut", "chessnut")):
            g.board_mode, g.flat_piece_set = mode, selected
            captured = []
            def inspect():
                dialog = self.qt.activeModalWidget()
                for label in ("Queen", "Rook", "Bishop", "Knight"):
                    button = dialog.findChild(QPushButton, "promote" + label)
                    captured.append((button.text(), button.icon().isNull(), button.accessibleName()))
                dialog.reject()
            with patch.object(chess_symbols, "flat_piece_image", wraps=chess_symbols.flat_piece_image) as images:
                QTimer.singleShot(0, inspect)
                self.assertIsNone(g.choose_promotion(True, chess.A8))
                self.assertEqual([call.args[0] for call in images.call_args_list], [expected] * 4)
            self.assertEqual(len(captured), 4)
            self.assertTrue(all(text == "" and not empty and accessible for text, empty, accessible in captured))

    def test_red_halo_for_check_and_mate_in_both_modes_not_stalemate(self):
        g = self.game
        for mode in ("2D", "3D"):
            g.board_mode = mode
            for fen, expected in (("4k3/8/8/8/8/8/4R3/4K3 b - - 0 1", True),
                                  ("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1", True),
                                  ("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", False)):
                g.board = chess.Board(fen)
                g.show_move_indicator = False
                with patch.object(rendering, "draw_check_halo", wraps=rendering.draw_check_halo) as halo:
                    self.widget.grabFramebuffer()
                    self.assertEqual(glGetError(), GL_NO_ERROR)
                    self.assertEqual(halo.called, expected)
                    if expected:
                        square = g.board.king(g.board.turn)
                        self.assertEqual(halo.call_args.args, (3.5-chess.square_file(square), chess.square_rank(square)-3.5))

    def test_completed_game_review_updates_clock_times_for_each_move(self):
        w, g = self.window, self.game
        g.time_control_var.set("Blitz 5+0")
        g.start_game()
        # Ply 0: (300, 300)
        with patch.object(g, "play_game_sound"):
            g.white_time = 294
            self.assertTrue(g.try_move(chess.E2, chess.E4))   # Ply 1: (294, 300)
            g.black_time = 285
            self.assertTrue(g.try_move(chess.E7, chess.E5))   # Ply 2: (294, 285)
            g.white_time = 271
            self.assertTrue(g.try_move(chess.G1, chess.F3))   # Ply 3: (271, 285)
            g.resign(chess.BLACK)

        expected = [(300, 300), (294, 300), (294, 285), (271, 285)]

        # Step back to start and forward with navigation controls
        w.navigate_history("<<")
        self.assertEqual((w.white_clock.digits.text(), w.black_clock.digits.text()),
                         (g.fmt_clock(300), g.fmt_clock(300)))
        for ply in (1, 2, 3):
            w.navigate_history(">")
            exp_w, exp_b = expected[ply]
            self.assertEqual((w.white_clock.digits.text(), w.black_clock.digits.text()),
                             (g.fmt_clock(exp_w), g.fmt_clock(exp_b)))
        w.navigate_history("<")
        self.assertEqual((w.white_clock.digits.text(), w.black_clock.digits.text()),
                         (g.fmt_clock(294), g.fmt_clock(285)))
        w.navigate_move(0, 1)  # Ply 1 in move list
        self.assertEqual((w.white_clock.digits.text(), w.black_clock.digits.text()),
                         (g.fmt_clock(294), g.fmt_clock(300)))
        w.navigate_history(">>")
        self.assertEqual((w.white_clock.digits.text(), w.black_clock.digits.text()),
                         (g.fmt_clock(271), g.fmt_clock(285)))

        # Imported PGN with [%clk] comments also updates clock displays across plies
        pgn_with_clocks = (
            '[Event "Lichess Rapid"]\n'
            '[TimeControl "600+0"]\n'
            '[Result "1-0"]\n\n'
            '1. e4 { [%clk 0:09:55] } 1... e5 { [%clk 0:09:42] } '
            '2. Nf3 { [%clk 0:09:30] } 1-0\n'
        )
        with patch.object(w, "confirm", return_value=True):
            self.assertTrue(w.import_notation(pgn_with_clocks, "pgn"))
        self.assertEqual((w.white_clock.digits.text(), w.black_clock.digits.text()),
                         (g.fmt_clock(570), g.fmt_clock(582)))
        w.navigate_history("<<")
        self.assertEqual((w.white_clock.digits.text(), w.black_clock.digits.text()),
                         (g.fmt_clock(600), g.fmt_clock(600)))
        w.navigate_history(">")
        self.assertEqual((w.white_clock.digits.text(), w.black_clock.digits.text()),
                         (g.fmt_clock(595), g.fmt_clock(600)))
        w.navigate_history(">")
        self.assertEqual((w.white_clock.digits.text(), w.black_clock.digits.text()),
                         (g.fmt_clock(595), g.fmt_clock(582)))

    def test_clock_button_says_start_clock_before_first_move_and_resume_after(self):
        g, w = self.game, self.window
        # Not yet started -> "Start game"
        w.tick()
        self.assertEqual(w.play_button.text(), "Start game")

        # Started and paused with 0 moves -> "Start clock"
        g.start_game()
        g.stop_clock()
        w.tick()
        self.assertEqual(w.play_button.text(), "Start clock")

        # Switching sides before move 1 keeps clock paused with 0 moves -> "Start clock"
        g.engine_enabled = True
        g.engine_manager.engine = Mock()
        g.engine_side = chess.BLACK
        g.clock_paused = False
        g.switch_sides()
        w.tick()
        self.assertEqual(w.play_button.text(), "Start clock")

        # Untimed game paused with 0 moves -> "Start game"
        g.clocks_disabled = True
        w.tick()
        self.assertEqual(w.play_button.text(), "Start game")
        g.clocks_disabled = False

        # Once a move has been played and paused -> "Resume clock"
        g.clock_paused = False
        g.board.push_uci("e2e4")
        g.stop_clock()
        w.tick()
        self.assertEqual(w.play_button.text(), "Resume clock")


if __name__ == "__main__":
    unittest.main()
