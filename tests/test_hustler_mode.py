"""Experimental Hustler Mode rules, king capture, castling, check UI hiding, and engine/analysis tests."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from otb_chess.chess_backend import notation, rules, uci
from otb_chess.chess_backend.position import ChessPosition
from otb_chess.core.evaluation import evaluate_position
from otb_chess.core.game import Chess3D
from otb_chess.engine_state import EngineScore
from otb_chess.graphics.rendering import BoardRendering
from otb_chess.services import settings
from otb_chess.services.lichess import LichessGameSession
from otb_chess.ui.desktop_ui import MainWindow
from otb_chess.ui.desktop_widgets import configure_graphics


def _headless_game(*, hustler_mode: bool = True) -> Chess3D:
    game = Chess3D.__new__(Chess3D)
    game.cfg = settings.default_config()
    game.cfg["hustler_mode"] = hustler_mode
    game.hustler_mode = hustler_mode
    game.owner = None
    game.online_session = None
    game.board = rules.Board(hustler_mode=hustler_mode)
    game._review_live = None
    game._pgn_document = None
    game._declared_result = None
    game._pgn_imported = False
    game._pgn_user_edited = False
    game.sound_enabled = True
    game.sound_move = "move.wav"
    game.sound_capture = "capture.wav"
    game.sound_castle = "castle.wav"
    game.sound_promote = "promote.wav"
    game.sound_check = "check.wav"
    game.sound_illegal = "illegal.wav"
    game.sound_game_start = "start.wav"
    game.sound_game_end = "end.wav"
    game.move_animation_ms = 0
    game.move_animation = None
    game.clocks_disabled = False
    game.white_time = 300.0
    game.black_time = 300.0
    game.increment = 0.0
    game.active_clock_color = rules.WHITE
    game.clock_mode = "Online"
    game.clock_binding = "Spacebar"
    game.awaiting_clock_press = False
    game.awaiting_clock_color = None
    game.clock_history = []
    game.ply_clocks = [(300.0, 300.0)]
    game.clock_paused = False
    game.game_started = True
    game.game_over = False
    game.engine_enabled = False
    game.engine_side = None
    game.engine_manager = SimpleNamespace(engine=None, loaded_configuration=None, search_generation=0, thinking=False)
    game.pending_engine_move = None
    game.pending_engine_position = None
    game.pending_engine_error = None
    game.premove = None
    game.last_local_uci_move = None
    game.selected = None
    game.result_text = "Playing"
    game.analysis_revision = 0
    game._analysis_completed_key = None
    game.engine_output = None
    game.analysis_stamp = 0
    game.variation_preview = None
    game.user_arrows = []
    game.arrow_drag = None
    game.best_move_arrow = None
    game.hint_squares = ()
    game.last_clock_tick = 0.0
    game.play_game_sound = Mock()
    game.refresh_move_list = Mock()
    game.persist = Mock()
    game.pick_book_move = Mock(return_value=None)
    return game


class HustlerRulesTests(unittest.TestCase):
    def test_king_can_step_onto_attacked_square_and_get_captured(self):
        # White king e1 can step to e2 attacked by Black queen on e7; Black can then capture White king.
        fen = "4k3/4q3/8/8/8/8/8/4K3 w - - 0 1"
        std = rules.Board(fen, hustler_mode=False)
        self.assertNotIn(rules.Move(rules.E1, rules.E2), std.legal_moves)

        b = rules.Board(fen, hustler_mode=True)
        suicide = rules.Move(rules.E1, rules.E2)
        self.assertIn(suicide, b.legal_moves)
        b.push(suicide)
        self.assertIsNone(rules.termination_reason(b))

        capture = rules.Move(rules.E7, rules.E2)
        self.assertIn(capture, b.legal_moves)
        self.assertEqual(b.san(capture), "Qxe2")
        b.push(capture)

        self.assertIsNone(b.king(rules.WHITE))
        self.assertEqual(b.legal_moves.count(), 0)
        self.assertEqual(rules.termination_reason(b), "King captured - Black wins")
        self.assertEqual(b.result(), "0-1")

        # Static evaluation & undo work cleanly back through the Hustler move
        self.assertEqual(evaluate_position(b).result, "Black wins — king captured")
        b.pop()
        self.assertIsNotNone(b.king(rules.WHITE))
        b.pop()
        self.assertEqual(b.fen(), fen)

    def test_pinned_piece_and_ignoring_check_allow_king_capture(self):
        # White knight on e2 is pinned to Ke1 by Black rook on e8; Hustler lets White ignore pin
        fen = "4r2k/8/8/8/8/8/4N3/4K3 w - - 0 1"
        b = rules.Board(fen, hustler_mode=True)
        unpin = rules.Move(rules.E2, rules.C3)
        self.assertIn(unpin, b.legal_moves)
        b.push(unpin)
        self.assertEqual(rules.king_capture_moves(b), (rules.Move(rules.E8, rules.E1),))
        b.push(rules.Move(rules.E8, rules.E1))
        self.assertEqual(rules.termination_reason(b), "King captured - Black wins")

        # Export / re-import PGN preserves Hustler variant tag and history
        hist = rules.snapshot_history(b)
        pgn = notation.export_pgn(hist, result="0-1", hustler_mode=True)
        self.assertIn('[Variant "Hustler"]', pgn)
        docs = notation.read_pgn(pgn)
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0].history.moves, hist.moves)
        self.assertEqual(docs[0].headers["Result"], "0-1")

    def test_castling_rules_remain_strict_in_hustler_mode(self):
        # 1. Cannot castle while in check (rook e8 attacks e1)
        b_in_check = rules.Board("4r2k/8/8/8/8/8/8/R3K2R w KQ - 0 1", hustler_mode=True)
        self.assertNotIn(rules.Move(rules.E1, rules.G1), b_in_check.legal_moves)
        self.assertNotIn(rules.Move(rules.E1, rules.C1), b_in_check.legal_moves)

        # 2. Cannot castle through check (rook f8 attacks f1)
        b_through = rules.Board("5r1k/8/8/8/8/8/8/R3K2R w KQ - 0 1", hustler_mode=True)
        self.assertNotIn(rules.Move(rules.E1, rules.G1), b_through.legal_moves)
        self.assertIn(rules.Move(rules.E1, rules.C1), b_through.legal_moves)

        # 3. Cannot castle into check (rook g8 attacks g1), even though Ke1->f1 is allowed
        b_into = rules.Board("6rk/8/8/8/8/8/8/R3K2R w KQ - 0 1", hustler_mode=True)
        self.assertNotIn(rules.Move(rules.E1, rules.G1), b_into.legal_moves)
        self.assertIn(rules.Move(rules.E1, rules.F1), b_into.legal_moves)
        self.assertIn(rules.Move(rules.E1, rules.C1), b_into.legal_moves)

    def test_checkmate_and_stalemate_rules_remain_immediate(self):
        # Scholar's mate delivers immediate checkmate even in Hustler mode
        b_mate = rules.Board("r1bqkb1r/pppp1Qpp/2n2n2/4p3/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 0 4", hustler_mode=True)
        self.assertTrue(b_mate.is_checkmate())
        self.assertEqual(rules.termination_reason(b_mate), "Checkmate")
        self.assertEqual(b_mate.result(), "1-0")
        self.assertEqual(ChessPosition.from_board(b_mate).termination().result, "1-0")

        # Standard stalemate ends immediately even though Ka8->a7/b8 would step into queen attacks
        b_stale = rules.Board("k7/2Q5/1K6/8/8/8/8/8 b - - 0 1", hustler_mode=True)
        self.assertTrue(b_stale.is_stalemate())
        self.assertEqual(rules.termination_reason(b_stale), "Stalemate")
        self.assertEqual(b_stale.result(), "1/2-1/2")


class HustlerEngineAndUciTests(unittest.TestCase):
    def test_uci_play_and_analysis_intercept_hanging_king_before_transport(self):
        b = rules.Board("4k3/4q3/8/8/8/8/8/4K3 w - - 0 1", hustler_mode=True)
        b.push(rules.Move(rules.E1, rules.E2))
        history = rules.snapshot_history(b)

        transport = Mock()
        transport.options = {"UCI_LimitStrength": SimpleNamespace(min=1320, max=3190)}
        eng = uci.Engine(transport)

        play_res = eng.play(history, seconds=0.1)
        self.assertEqual(play_res.move, rules.Move(rules.E7, rules.E2))
        transport.play.assert_not_called()

        vars_res = eng.analyse_variations(history, multipv=2)
        self.assertEqual(len(vars_res), 1)
        self.assertEqual(vars_res[0].score, EngineScore(mate=-1))
        self.assertEqual(vars_res[0].pv, (rules.Move(rules.E7, rules.E2),))
        transport.analyse.assert_not_called()

    def test_uci_history_falls_back_to_fen_after_earlier_hustler_move(self):
        # Play an earlier Hustler-only move (white steps into check, black misses and plays harmlessly, white steps out)
        fen = "4k3/4r3/8/8/8/8/3K4/8 w - - 0 1"
        b = rules.Board(fen, hustler_mode=True)
        b.push(rules.Move(rules.D2, rules.E2))  # Illegal in standard chess
        b.push(rules.Move(rules.E8, rules.D8))  # Black misses king capture
        b.push(rules.Move(rules.E2, rules.D2))  # Back in a standard-valid position
        history = rules.snapshot_history(b)

        _, resolved = uci._resolve_uci_history(history)
        self.assertEqual(resolved.root_fen, history.final_fen)
        self.assertEqual(resolved.moves, ())

    def test_no_check_sound_in_hustler_mode_and_halo_hidden_until_checkmate(self):
        g = _headless_game(hustler_mode=True)
        # Setup 1 move away from check (White Qd1->a4+)
        b = rules.Board("4k3/8/8/8/8/8/8/3QK3 w - - 0 1", hustler_mode=True)
        g.board = b
        self.assertTrue(g.try_move(rules.D1, rules.A4))
        self.assertTrue(g.position.is_check())
        g.play_game_sound.assert_called_once_with("move.wav")
        self.assertNotIn("check.wav", [c.args[0] for c in g.play_game_sound.call_args_list])

        # Verify 3D check halo is suppressed on non-mate check but rendered on Checkmate
        renderer = BoardRendering.__new__(BoardRendering)
        renderer.board = g.board
        renderer.animated_piece_positions = lambda: {}
        renderer.rendered_piece_map = lambda board: {}
        renderer.draw_background = Mock()
        renderer.camera = Mock()
        renderer.view_pan = lambda: (0.0, 0.0)
        renderer.draw_board = Mock()
        renderer.draw_legal_markers = Mock()
        renderer.draw_best_move_arrow = Mock()
        renderer.draw_user_arrows = Mock()
        renderer.drag_piece = None
        renderer.was_drag = False
        renderer.drag_world = None
        renderer.selected = None
        renderer.hint_squares = ()

        with patch("otb_chess.graphics.rendering.glPushMatrix"), \
                patch("otb_chess.graphics.rendering.glPopMatrix"), \
                patch("otb_chess.graphics.rendering.glTranslatef"), \
                patch("otb_chess.graphics.rendering.draw_check_halo") as halo_mock:
            BoardRendering.draw(renderer)
            halo_mock.assert_not_called()

        g.board = rules.Board("r1bqkb1r/pppp1Qpp/2n2n2/4p3/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 0 4", hustler_mode=True)
        renderer.board = g.board
        with patch("otb_chess.graphics.rendering.glPushMatrix"), \
                patch("otb_chess.graphics.rendering.glPopMatrix"), \
                patch("otb_chess.graphics.rendering.glTranslatef"), \
                patch("otb_chess.graphics.rendering.draw_check_halo") as halo_mock:
            BoardRendering.draw(renderer)
            halo_mock.assert_called_once()

    def test_effective_hustler_mode_disabled_during_live_lichess(self):
        g = _headless_game(hustler_mode=True)
        self.assertTrue(g.effective_hustler_mode())
        g.online_session = LichessGameSession(game_id="abc12345", my_color=rules.WHITE, status="started")
        self.assertFalse(g.effective_hustler_mode())


class HustlerUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_graphics()
        cls.app = QApplication.instance() or QApplication([])

    def test_menu_toggle_hides_check_status_label_and_shows_summary_badge(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            with patch.object(settings, "USER_DATA_DIR", tp), \
                    patch.object(settings, "CONFIG_PATH", tp / "config.json"), \
                    patch.object(settings, "LICHESS_AUTH_PATH", tp / "lichess_auth.json"):
                w = MainWindow()
                try:
                    w.hustler_mode_action.trigger()
                    self.assertTrue(w.game.effective_hustler_mode())

                    # Load a position in check while playing Hustler Mode
                    b = rules.Board("4k3/8/8/8/Q7/8/8/4K3 b - - 0 1", hustler_mode=True)
                    w.game.board = b
                    w.game.game_started = True
                    w.game.game_over = False
                    w.refresh_game_actions()
                    self.assertNotEqual(w.game_status.text(), "Check")
                    self.assertEqual(w.game_status.text(), "Playing")

                    w.tick()
                    self.assertIn("Hustler Mode", w.clock_summary.text())
                finally:
                    w.close()


if __name__ == "__main__":
    unittest.main()
