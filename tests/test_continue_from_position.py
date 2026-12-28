import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from otb_chess.chess_backend import rules as chess
from otb_chess.services import settings
from otb_chess.services.lichess import LichessGameSession
from otb_chess.ui.desktop_ui import MainWindow


class ContinueFromPositionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg_patch = patch.object(settings, "CONFIG_PATH", Path(self.tmp.name) / "config.json")
        self.cfg_patch.start()
        self.evaluator_patch = patch("otb_chess.ui.desktop_ui.PositionEvaluator")
        self.evaluator_patch.start().return_value.poll.return_value = None
        self.dir_patches = []
        for name in ("ENGINE_DIR", "BOOK_DIR"):
            p = patch.object(settings, name, Path(self.tmp.name))
            p.start()
            self.dir_patches.append(p)
        self.window = MainWindow()
        self.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.window.resize(1280, 840)
        self.window.show()
        for _ in range(4):
            self.qt.processEvents()
        self.window.timer.stop()
        self.game = self.window.game
        self.game.move_animation_ms = 0
        self.sound_patch = patch.object(self.game, "play_game_sound")
        self.sound_patch.start()

    def tearDown(self):
        self.sound_patch.stop()
        if hasattr(self.window, "timer"):
            self.window.timer.stop()
        self.window.close()
        self.window.deleteLater()
        self.qt.sendPostedEvents()
        self.qt.processEvents()
        for p in self.dir_patches:
            p.stop()
        self.evaluator_patch.stop()
        self.cfg_patch.stop()
        self.tmp.cleanup()

    def _play_moves(self, ucis):
        for uci in ucis:
            mv = chess.Move.from_uci(uci)
            self.assertTrue(self.game.try_move(mv.from_square, mv.to_square, promotion=mv.promotion))

    def _play_fools_mate(self):
        self._play_moves(("f2f3", "e7e5", "g2g4", "d8h4"))
        self.assertTrue(self.game.game_over)

    def test_button_text_transitions_and_guards(self):
        w, g = self.window, self.game
        g.engine_enabled = False
        g.engine_side = None
        g.engine_side_var.set("None")

        # Paused unrated active game: live position stays "Resume clock",
        # navigating back switches immediately to "Continue From Position".
        g.start_game()
        self._play_moves(("e2e4", "e7e5", "g1f3"))
        g.stop_clock()
        w.tick()
        self.assertEqual(w.play_button.text(), "Resume clock")
        self.assertFalse(g.can_continue_from_position())

        w.navigate_history("<")
        self.assertEqual(w.play_button.text(), "Continue From Position")
        self.assertTrue(w.play_button.isEnabled())
        self.assertTrue(g.can_continue_from_position())

        w.navigate_history("<<")
        self.assertEqual(w.play_button.text(), "Continue From Position")
        self.assertTrue(g.can_continue_from_position())

        w.navigate_history(">>")
        self.assertEqual(w.play_button.text(), "Resume clock")
        self.assertFalse(g.can_continue_from_position())

        w.navigate_move(0, 1)
        self.assertEqual(w.play_button.text(), "Continue From Position")
        self.assertTrue(g.can_continue_from_position())

        w.jump_to_review_ply(1)
        self.assertEqual(w.play_button.text(), "Continue From Position")
        self.assertTrue(g.can_continue_from_position())

        # Free-analysis branch ending in checkmate cannot be continued
        w.jump_to_review_ply(0)
        self.assertTrue(g.try_move(chess.F2, chess.F3))
        self.assertTrue(g.try_move(chess.E7, chess.E5))
        self.assertTrue(g.try_move(chess.G2, chess.G4))
        self.assertTrue(g.try_move(chess.D8, chess.H4))
        self.assertIsNotNone(g.position.termination())
        self.assertFalse(g.can_continue_from_position())
        w.refresh_play_button()
        self.assertEqual(w.play_button.text(), "Resume clock")

        # Play Fool's Mate -> at game end button is "Start game"
        g.start_game()
        self._play_fools_mate()
        w.tick()
        self.assertEqual(w.play_button.text(), "Start game")

        # Navigate via navigate_history("<") -> immediately "Continue From Position"
        w.navigate_history("<")
        self.assertEqual(w.play_button.text(), "Continue From Position")
        self.assertTrue(w.play_button.isEnabled())

        # Navigate forward to game end (>>) -> back to "Start game"
        w.navigate_history(">>")
        self.assertEqual(w.play_button.text(), "Start game")

        # Navigate via navigate_move(row, col)
        w.navigate_move(0, 1)  # after 1. f3
        self.assertEqual(w.play_button.text(), "Continue From Position")
        self.assertEqual(len(g.board.move_stack), 1)

        # Navigate via jump_to_review_ply
        w.jump_to_review_ply(4)
        self.assertEqual(w.play_button.text(), "Start game")
        w.jump_to_review_ply(2)
        self.assertEqual(w.play_button.text(), "Continue From Position")
        self.assertEqual(len(g.board.move_stack), 2)

        # Analysis branch ending in checkmate cannot be continued
        self.assertTrue(g.try_move(chess.G2, chess.G4))
        self.assertTrue(g.try_move(chess.D8, chess.H4))
        self.assertIsNotNone(g.position.termination())
        self.assertFalse(g.can_continue_from_position())
        w.refresh_play_button()
        self.assertEqual(w.play_button.text(), "Start game")

    def test_continue_truncates_moves_and_requests_engine_move(self):
        w, g = self.window, self.game
        g.engine_enabled = True
        mock_engine = Mock()
        mock_engine.id = {"name": "MockEngine"}
        g.engine_manager.engine = mock_engine
        g.engine_side = chess.BLACK
        g.engine_side_var.set("Black")

        g.start_game()
        # Human plays 1. f3, engine plays 1...e5, human plays 2. g4, engine plays 2...Qh4#
        self._play_moves(("f2f3",))
        self.assertTrue(g.try_move(chess.E7, chess.E5, is_engine=True))
        self._play_moves(("g2g4",))
        self.assertTrue(g.try_move(chess.D8, chess.H4, is_engine=True))
        self.assertTrue(g.game_over)

        # Go back to after 2. g4 (ply 3, Black/engine to move)
        w.navigate_history("<")
        self.assertEqual(w.play_button.text(), "Continue From Position")
        with patch.object(g, "maybe_request_engine_move", wraps=g.maybe_request_engine_move) as req_mock:
            QTest.mouseClick(w.play_button, Qt.MouseButton.LeftButton)
            req_mock.assert_called()

        self.assertTrue(g.game_started)
        self.assertFalse(g.game_over)
        self.assertFalse(g.clock_paused)
        self.assertIsNone(g._review_live)
        self.assertEqual([m.uci() for m in g.board.move_stack], ["f2f3", "e7e5", "g2g4"])
        self.assertEqual([m.uci() for m in g.history_board().move_stack], ["f2f3", "e7e5", "g2g4"])
        self.assertEqual(w.play_button.text(), "Pause clock")
        self.assertEqual(w.moves.rowCount(), 2)
        black_item = w.moves.item(1, 2)
        self.assertTrue(black_item is None or black_item.data(Qt.ItemDataRole.UserRole) is None)

        # Untimed variant switches button to "Pause game"
        g.time_control_var.set("Infinite (clocks disabled)")
        g.start_game()
        self._play_moves(("f2f3",))
        self.assertTrue(g.try_move(chess.E7, chess.E5, is_engine=True))
        self._play_moves(("g2g4",))
        self.assertTrue(g.try_move(chess.D8, chess.H4, is_engine=True))
        w.navigate_history("<")
        self.assertEqual(w.play_button.text(), "Continue From Position")
        QTest.mouseClick(w.play_button, Qt.MouseButton.LeftButton)
        self.assertEqual(w.play_button.text(), "Pause game")

    def test_game_history_preserves_original_without_prior_tick(self):
        w, g = self.window, self.game
        g.engine_enabled = False
        g.engine_side = None
        g.engine_side_var.set("None")

        g.start_game()
        self._play_fools_mate()
        # Intentionally do NOT call w.tick() before continuing!
        w.navigate_history("<")
        w.navigate_history("<")  # ply 2: after 1. f3 e5
        self.assertEqual(w.play_button.text(), "Continue From Position")

        QTest.mouseClick(w.play_button, Qt.MouseButton.LeftButton)
        self.assertEqual([m.uci() for m in g.board.move_stack], ["f2f3", "e7e5"])

        # Original full game (4 plies, 0-1) must already be in Game History
        records_mid = w.game_history.list_games()
        self.assertEqual(len(records_mid), 1)
        self.assertEqual(records_mid[0].result, "0-1")
        self.assertEqual(records_mid[0].moves_count, 2)
        self.assertIn("Qh4#", records_mid[0].pgn)

        # Play a different continuation to completion (White resigns after 2. Nc3)
        self._play_moves(("b1c3", "d7d5"))
        g.resign(chess.WHITE)
        w.tick()

        records_after = w.game_history.list_games()
        self.assertEqual(len(records_after), 2)
        pgns = [r.pgn for r in records_after]
        self.assertTrue(any("Qh4#" in p for p in pgns))
        self.assertTrue(any("Nc3" in p and "Qh4#" not in p for p in pgns))

    def test_rated_game_continuation_is_unrated_and_preserves_elo_and_history(self):
        w, g = self.window, self.game
        mock_engine = Mock()
        mock_engine.id = {"name": "Stockfish"}
        mock_engine.analyse_variations = Mock(return_value=[])
        g.engine_manager.engine = mock_engine
        g.engine_enabled = True
        g.engine_side = chess.BLACK
        g.engine_side_var.set("Black")
        g.cfg["engine_elo"] = 1500
        g.ranked_play = True
        g.cfg["ranked_play"] = True

        g.start_game()
        self.assertTrue(g._ranked_game_active)
        starting_elo = g.local_elo_for(self._current_elo_category(g))
        self._play_moves(("f2f3",))
        self.assertTrue(g.try_move(chess.E7, chess.E5, is_engine=True))
        self._play_moves(("g2g4",))
        self.assertTrue(g.try_move(chess.D8, chess.H4, is_engine=True))
        w.tick()

        elo_after_rated = g.local_elo_for(self._current_elo_category(g))
        self.assertNotEqual(elo_after_rated, starting_elo)
        rated_records = w.game_history.list_games()
        self.assertEqual(len(rated_records), 1)
        self.assertTrue(rated_records[0].rated)

        # Navigate back and continue from position -> must be unrated
        w.navigate_history("<")
        w.navigate_history("<")
        self.assertEqual(w.play_button.text(), "Continue From Position")
        QTest.mouseClick(w.play_button, Qt.MouseButton.LeftButton)

        self.assertFalse(g.ranked_play)
        self.assertFalse(g._ranked_game_active)
        self.assertFalse(g.cfg.get("ranked_play", False))
        self.assertFalse(w.is_ranked_lock_active())
        self.assertEqual(g.game_details().get("Event"), "Casual Game")

        # Complete continuation with White winning/resigning -> Local Elo unchanged
        self._play_moves(("b1c3",))
        g.resign(chess.WHITE)
        w.tick()

        self.assertEqual(g.local_elo_for(self._current_elo_category(g)), elo_after_rated)
        all_records = w.game_history.list_games()
        self.assertEqual(len(all_records), 2)
        self.assertEqual(sum(1 for r in all_records if r.rated), 1)
        self.assertEqual(sum(1 for r in all_records if not r.rated), 1)

    @staticmethod
    def _current_elo_category(game):
        from otb_chess.services.local_elo import resolve_game_elo_category
        return resolve_game_elo_category(game)

    def test_finished_lichess_game_continuation_preserves_lichess_record(self):
        w, g = self.window, self.game
        g.engine_enabled = False
        g.engine_side = None
        g.engine_side_var.set("None")

        g.start_game()
        self._play_fools_mate()
        g.online_session = LichessGameSession(
            game_id="abc12345",
            white_name="Alice",
            black_name="Bob",
            my_color=chess.WHITE,
            speed="blitz",
            rated=True,
            status="mate",
            winner="black",
        )
        g._declared_result = "0-1"
        g.set_game_details({
            "Event": "Lichess Rated Blitz",
            "Site": "https://lichess.org/abc12345",
            "Date": "2026.12.28",
            "White": "Alice",
            "Black": "Bob",
            "Round": "?",
        })

        w.navigate_history("<")
        w.navigate_history("<")
        self.assertEqual(w.play_button.text(), "Continue From Position")
        QTest.mouseClick(w.play_button, Qt.MouseButton.LeftButton)

        self.assertIsNone(g.online_session)
        self.assertFalse(g._lichess_loaded_game)

        # Original Lichess game is preserved with its lichess:<id> external_id
        records = w.game_history.list_games()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].source, "lichess")
        self.assertEqual(records[0].external_id, "lichess:abc12345")

        # Finish continuation locally -> creates a separate unrated local record
        self._play_moves(("e2e4", "d7d5"))
        g.resign(chess.WHITE)
        w.tick()

        records = w.game_history.list_games()
        self.assertEqual(len(records), 2)
        sources = {r.source for r in records}
        self.assertIn("lichess", sources)
        self.assertIn("local", sources)
        local_rec = next(r for r in records if r.source == "local")
        self.assertFalse(local_rec.rated)
        lichess_rec = next(r for r in records if r.source == "lichess")
        self.assertEqual(lichess_rec.external_id, "lichess:abc12345")
        self.assertIn("Qh4#", lichess_rec.pgn)

    def test_clock_restoration_and_fallback(self):
        w, g = self.window, self.game
        g.engine_enabled = False
        g.engine_side = None
        g.engine_side_var.set("None")
        g.time_control_var.set("Blitz 3+2")

        g.start_game()
        g.ply_clocks = [(180.0, 180.0), (175.0, 180.0), (175.0, 172.0), (160.0, 172.0), (160.0, 0.0)]
        self._play_moves(("f2f3", "e7e5", "g2g4", "d8h4"))
        # Overwrite ply_clocks to deterministic values after moves
        g.ply_clocks = [(180.0, 180.0), (175.0, 180.0), (175.0, 172.0), (160.0, 172.0), (160.0, 0.0)]
        w.navigate_history("<")
        w.navigate_history("<")  # ply 2
        QTest.mouseClick(w.play_button, Qt.MouseButton.LeftButton)
        self.assertAlmostEqual(g.white_time, 175.0, delta=0.5)
        self.assertAlmostEqual(g.black_time, 172.0, delta=0.5)
        self.assertEqual(len(g.ply_clocks), 3)

        # Fallback when clock at ply is 0 or missing
        g.start_game()
        self._play_fools_mate()
        g.ply_clocks = [(180.0, 180.0), (0.0, 180.0), (0.0, 170.0), (0.0, 170.0), (0.0, 160.0)]
        w.navigate_history("<")
        w.navigate_history("<")
        QTest.mouseClick(w.play_button, Qt.MouseButton.LeftButton)
        self.assertAlmostEqual(g.white_time, 180.0, delta=0.5)
        self.assertAlmostEqual(g.black_time, 180.0, delta=0.5)

    def test_deferred_continuation_waits_for_analysis_busy(self):
        w, g = self.window, self.game
        g.engine_enabled = False
        g.engine_side = None
        g.engine_side_var.set("None")

        g.start_game()
        self._play_fools_mate()
        w.navigate_history("<")
        w.navigate_history("<")
        g.analysis_busy = True

        QTest.mouseClick(w.play_button, Qt.MouseButton.LeftButton)
        self.assertTrue(w.new_game_pending)
        self.assertTrue(w.pending_continue_position)
        w.tick()
        self.assertEqual(w.play_button.text(), "Continuing…")
        self.assertFalse(w.play_button.isEnabled())
        self.assertTrue(g.game_over)

        g.analysis_busy = False
        w.tick()
        self.assertFalse(w.new_game_pending)
        self.assertFalse(w.pending_continue_position)
        self.assertTrue(g.game_started)
        self.assertFalse(g.game_over)
        self.assertEqual([m.uci() for m in g.board.move_stack], ["f2f3", "e7e5"])
        self.assertEqual(w.play_button.text(), "Pause clock")

    def test_paused_unrated_game_continue_from_position_truncates_clocks_and_engine(self):
        w, g = self.window, self.game
        g.engine_enabled = True
        mock_engine = Mock()
        mock_engine.id = {"name": "MockEngine"}
        g.engine_manager.engine = mock_engine
        g.engine_side = chess.BLACK
        g.engine_side_var.set("Black")
        g.time_control_var.set("Blitz 3+2")

        g.start_game()
        self._play_moves(("e2e4",))
        self.assertTrue(g.try_move(chess.E7, chess.E5, is_engine=True))
        self._play_moves(("g1f3",))
        self.assertTrue(g.try_move(chess.B8, chess.C6, is_engine=True))
        g.ply_clocks = [(180.0, 180.0), (176.0, 180.0), (176.0, 173.0), (169.0, 173.0), (169.0, 165.0)]
        g.stop_clock()
        w.tick()
        self.assertEqual(w.play_button.text(), "Resume clock")
        self.assertFalse(g.can_continue_from_position())

        # Navigate back to ply 3 (after 2. Nf3, Black/engine to move)
        w.navigate_history("<")
        self.assertEqual(w.play_button.text(), "Continue From Position")
        self.assertIn("continue from here", g.result_text)
        with patch.object(g, "maybe_request_engine_move", wraps=g.maybe_request_engine_move) as req_mock:
            QTest.mouseClick(w.play_button, Qt.MouseButton.LeftButton)
            req_mock.assert_called()

        self.assertTrue(g.game_started)
        self.assertFalse(g.game_over)
        self.assertFalse(g.clock_paused)
        self.assertIsNone(g._review_live)
        self.assertEqual([m.uci() for m in g.board.move_stack], ["e2e4", "e7e5", "g1f3"])
        self.assertEqual([m.uci() for m in g.history_board().move_stack], ["e2e4", "e7e5", "g1f3"])
        self.assertAlmostEqual(g.white_time, 169.0, delta=0.5)
        self.assertAlmostEqual(g.black_time, 173.0, delta=0.5)
        self.assertEqual(len(g.ply_clocks), 4)
        self.assertEqual(w.moves.rowCount(), 2)
        black_item = w.moves.item(1, 2)
        self.assertTrue(black_item is None or black_item.data(Qt.ItemDataRole.UserRole) is None)
        self.assertEqual(w.play_button.text(), "Pause clock")
        self.assertEqual(len(w.game_history.list_games()), 0)

        # Untimed paused unrated game: "Resume game" <-> "Continue From Position" -> "Pause game"
        g.time_control_var.set("Infinite (clocks disabled)")
        g.start_game()
        self._play_moves(("e2e4",))
        self.assertTrue(g.try_move(chess.E7, chess.E5, is_engine=True))
        self._play_moves(("g1f3",))
        self.assertTrue(g.try_move(chess.B8, chess.C6, is_engine=True))
        g.stop_clock()
        w.tick()
        self.assertEqual(w.play_button.text(), "Resume game")
        w.navigate_history("<")
        self.assertEqual(w.play_button.text(), "Continue From Position")
        w.navigate_history(">>")
        self.assertEqual(w.play_button.text(), "Resume game")
        w.navigate_history("<")
        self.assertEqual(w.play_button.text(), "Continue From Position")
        QTest.mouseClick(w.play_button, Qt.MouseButton.LeftButton)
        self.assertEqual([m.uci() for m in g.board.move_stack], ["e2e4", "e7e5", "g1f3"])
        self.assertEqual(w.play_button.text(), "Pause game")

    def test_paused_unrated_game_navigate_back_and_forward_resumes_original(self):
        w, g = self.window, self.game
        g.engine_enabled = False
        g.engine_side = None
        g.engine_side_var.set("None")

        g.start_game()
        self._play_moves(("e2e4", "e7e5", "g1f3", "b8c6"))
        g.stop_clock()
        w.tick()
        self.assertEqual(w.play_button.text(), "Resume clock")

        w.navigate_history("<")
        w.navigate_history("<")
        self.assertEqual(w.play_button.text(), "Continue From Position")

        w.navigate_history(">>")
        self.assertEqual(w.play_button.text(), "Resume clock")
        QTest.mouseClick(w.play_button, Qt.MouseButton.LeftButton)
        self.assertFalse(g.clock_paused)
        self.assertEqual([m.uci() for m in g.board.move_stack], ["e2e4", "e7e5", "g1f3", "b8c6"])
        self.assertEqual([m.uci() for m in g.history_board().move_stack], ["e2e4", "e7e5", "g1f3", "b8c6"])

    def test_rated_active_game_never_allows_continue_from_position(self):
        w, g = self.window, self.game
        mock_engine = Mock()
        mock_engine.id = {"name": "Stockfish"}
        g.engine_manager.engine = mock_engine
        g.engine_enabled = True
        g.engine_side = chess.BLACK
        g.engine_side_var.set("Black")
        g.cfg["engine_elo"] = 1500
        g.ranked_play = True
        g.cfg["ranked_play"] = True

        g.start_game()
        self.assertTrue(g._ranked_game_active)
        self._play_moves(("e2e4",))
        self.assertTrue(g.try_move(chess.E7, chess.E5, is_engine=True))
        g.clock_paused = True
        g.navigate_to_ply(1)
        w.refresh_play_button()
        self.assertFalse(g.can_continue_from_position())
        self.assertEqual(w.play_button.text(), "Rated game active")
        self.assertFalse(w.play_button.isEnabled())

    def test_loaded_unfinished_game_stays_start_game_when_navigating_back(self):
        from otb_chess.core.documents import read_pgn

        w, g = self.window, self.game
        doc = read_pgn('[Event "Imported"]\n[Result "*"]\n\n1. e4 e5 2. Nf3 Nc6 *\n')[0]
        g.load_document(doc.history, doc)
        self.assertFalse(g.game_started)
        self.assertFalse(g.game_over)
        self.assertTrue(g.clock_paused)

        w.navigate_history("<")
        w.refresh_play_button()
        self.assertFalse(g.can_continue_from_position())
        self.assertEqual(w.play_button.text(), "Start game")


if __name__ == "__main__":
    unittest.main()
