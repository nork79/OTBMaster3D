"""Unit and Desktop UI integration tests for ephemeral analysis variations."""

from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from otb_chess.chess_backend import rules as chess
from otb_chess.chess_backend.position import ChessPosition
from otb_chess.core.analysis_variations import AnalysisNode, AnalysisVariationTree
from otb_chess.core.documents import read_pgn
from otb_chess.engine_state import EngineEvaluation, EngineScore
from otb_chess.services import settings
from otb_chess.services.game_history import GameHistoryStore
from otb_chess.services.session import SessionStore
from otb_chess.ui.analysis_controller import AnalysisController
from otb_chess.ui.desktop_ui import MainWindow, configure_graphics
from otb_chess_core import Move
from tests.test_desktop_ui import dispose_test_windows


def _make_move(uci: str) -> Move:
    return chess.owned_move(chess.Move.from_uci(uci))


def _san_moves(root_fen: str, ucis: tuple[str, ...]):
    pos = ChessPosition(root_fen)
    items = []
    for uci in ucis:
        mv = _make_move(uci)
        items.append((mv, pos.san(mv), pos.fullmove_number, pos.turn))
        pos.apply(mv)
    return items


class AnalysisVariationTreeTests(unittest.TestCase):
    def _tree_with_mainline(self, ucis=("e2e4", "e7e5", "g1f3", "b8c6")):
        tree = AnalysisVariationTree()
        tree.sync_mainline(chess.STARTING_FEN, tuple(_make_move(u) for u in ucis))
        return tree

    def test_single_variation_stepping_and_branch_return(self):
        tree = self._tree_with_mainline()
        self.assertFalse(tree.has_variations)

        # Branch after 1. e4 (ply 1) with 1... c5 2. Nf3 d6
        tree.select_mainline_ply(1)
        pos = ChessPosition(chess.STARTING_FEN)
        pos.apply(_make_move("e2e4"))
        v1 = tree.record_move(_make_move("c7c5"), "c5", 1, False)
        v2 = tree.record_move(_make_move("g1f3"), "Nf3", 2, True)
        v3 = tree.record_move(_make_move("d7d6"), "d6", 2, False)
        self.assertTrue(tree.has_variations)
        self.assertIs(tree.current, v3)
        self.assertTrue(tree.can_step_back())
        self.assertTrue(tree.can_step_first())
        self.assertFalse(tree.can_step_forward())

        # Step backward through variation to branch point (ply 1)
        self.assertIs(tree.step("<"), v2)
        self.assertTrue(tree.can_step_forward())
        self.assertIs(tree.step("<"), v1)
        anchor = tree.step("<")
        self.assertTrue(anchor.is_mainline)
        self.assertEqual(anchor.ply, 1)

        # Stepping forward from branch anchor re-enters the remembered variation
        self.assertIs(tree.step(">"), v1)
        self.assertIs(tree.step(">>"), v3)
        self.assertFalse(tree.can_step_forward())

        # First << from inside variation lands at branch anchor; second << goes to ply 0
        self.assertIs(tree.step("<<"), anchor)
        self.assertTrue(tree.can_step_forward())
        self.assertIs(tree.step(">>"), v3)
        self.assertIs(tree.step("<<"), anchor)
        root = tree.step("<<")
        self.assertEqual(root.ply, 0)
        # Stepping << past branch point clears _forward so > follows mainline
        nxt = tree.step(">")
        self.assertTrue(nxt.is_mainline)
        self.assertEqual(nxt.ply, 1)
        nxt2 = tree.step(">")
        self.assertTrue(nxt2.is_mainline)
        self.assertEqual(nxt2.ply, 2)
        self.assertEqual(nxt2.san, "e5")

    def test_step_back_past_branch_point_clears_forward_memory(self):
        tree = self._tree_with_mainline()
        tree.select_mainline_ply(2)
        tree.record_move(_make_move("f1c4"), "Bc4", 2, True)
        self.assertEqual(tree.step("<").ply, 2)
        # Stepping earlier along mainline clears preferred variation branch
        self.assertEqual(tree.step("<").ply, 1)
        self.assertEqual(tree.step(">").ply, 2)
        n3 = tree.step(">")
        self.assertTrue(n3.is_mainline)
        self.assertEqual(n3.san, "Nf3")

    def test_multiple_variations_deduplication_and_mainline_replay(self):
        tree = self._tree_with_mainline()
        tree.select_mainline_ply(1)
        ver0 = tree.structure_version

        # Replaying mainline move 1... e5 advances along mainline without duplicating
        same = tree.record_move(_make_move("e7e5"), "e5", 1, False)
        self.assertTrue(same.is_mainline)
        self.assertFalse(tree.has_variations)
        self.assertEqual(tree.structure_version, ver0)

        # Two distinct alternatives at ply 1
        tree.select_mainline_ply(1)
        a1 = tree.record_move(_make_move("c7c5"), "c5", 1, False)
        ver1 = tree.structure_version
        tree.select_mainline_ply(1)
        a2 = tree.record_move(_make_move("e7e6"), "e6", 1, False)
        ver2 = tree.structure_version
        self.assertGreater(ver2, ver1)

        # Replaying existing variation move reuses the existing node
        tree.select_mainline_ply(1)
        a1_again = tree.record_move(_make_move("c7c5"), "c5", 1, False)
        self.assertIs(a1_again, a1)
        self.assertEqual(tree.structure_version, ver2)

        by_anchor = tree.variations_by_anchor_ply()
        self.assertEqual(by_anchor[1], [a1, a2])

    def test_subvariations_and_edge_anchors(self):
        tree = self._tree_with_mainline()
        # Branch at ply 0
        tree.select_mainline_ply(0)
        p0_var = tree.record_move(_make_move("d2d4"), "d4", 1, True)
        # Branch after end of game (ply 4)
        tree.select_mainline_ply(4)
        p4_var = tree.record_move(_make_move("f1b5"), "Bb5", 3, True)

        # Mainline >> at ply 4 does NOT accidentally enter appended variation
        tree.select_mainline_ply(4)
        self.assertFalse(tree.can_step_forward())
        self.assertTrue(tree.step(">").is_mainline)
        self.assertEqual(tree.current.ply, 4)

        # Sub-variation inside a variation
        tree.select_node(p4_var.id)
        sub_main = tree.record_move(_make_move("a7a6"), "a6", 3, False)
        tree.select_node(p4_var.id)
        sub_alt = tree.record_move(_make_move("g8f6"), "Nf6", 3, False)
        self.assertEqual(p4_var.children, [sub_main, sub_alt])
        self.assertIs(tree.step("<"), p4_var)
        self.assertIs(tree.step(">"), sub_alt)
        self.assertIs(tree.step("<"), p4_var)
        self.assertIs(tree.step("<<").ply, 4)

        by_anchor = tree.variations_by_anchor_ply()
        self.assertEqual(by_anchor[0], [p0_var])
        self.assertEqual(by_anchor[4], [p4_var])

    def test_clear_and_mainline_change_reset_variations(self):
        tree = self._tree_with_mainline()
        tree.select_mainline_ply(1)
        tree.record_move(_make_move("c7c5"), "c5", 1, False)
        self.assertTrue(tree.has_variations)

        # Same mainline signature is a no-op
        tree.sync_mainline(chess.STARTING_FEN, tuple(_make_move(u) for u in ("e2e4", "e7e5", "g1f3", "b8c6")))
        self.assertTrue(tree.has_variations)

        # Different mainline resets variations
        tree.sync_mainline(chess.STARTING_FEN, tuple(_make_move(u) for u in ("d2d4", "d7d5")))
        self.assertFalse(tree.has_variations)

        tree.select_mainline_ply(1)
        tree.record_move(_make_move("c7c5"), "c5", 1, False)
        self.assertTrue(tree.has_variations)
        tree.clear()
        self.assertFalse(tree.has_variations)
        self.assertEqual(tree.variations_by_anchor_ply(), {})

    def test_format_variation_html_places_subvariations_after_alternative_move(self):
        palette = {"muted": "#888", "text": "#eee", "accent": "#00f", "accent_text": "#fff"}
        next_id = 1

        def add_node(parent, san, fullmove, mover):
            nonlocal next_id
            node = AnalysisNode(next_id, parent, None, san, 0, fullmove, mover, False)
            next_id += 1
            if parent is not None:
                parent.children.append(node)
            return node

        def strip_html(text):
            return re.sub(r"<[^>]+>", "", text)

        # Sub-variation on a Black move (screenshot pattern)
        root = add_node(None, "g6", 7, False)
        w8 = add_node(root, "g4", 8, True)
        b8_main = add_node(w8, "g5", 8, False)
        b8_alt = add_node(w8, "h5", 8, False)
        w9_alt = add_node(b8_alt, "gxh5", 9, True)
        add_node(w9_alt, "gxh5", 9, False)
        rendered = AnalysisController._format_variation_html(root, None, palette)
        self.assertEqual(strip_html(rendered), "↳ 7... g6 8. g4 g5 (8... h5 9. gxh5 gxh5)")

        # With continuation after 8... g5
        add_node(b8_main, "Bg2", 9, True)
        rendered = AnalysisController._format_variation_html(root, None, palette)
        self.assertEqual(strip_html(rendered), "↳ 7... g6 8. g4 g5 (8... h5 9. gxh5 gxh5) 9. Bg2")

        # Sub-variation on a White move keeps Black move number after parens
        root_w = add_node(None, "g6", 7, False)
        w8_main = add_node(root_w, "g4", 8, True)
        add_node(w8_main, "g5", 8, False)
        w8_alt = add_node(root_w, "h4", 8, True)
        add_node(w8_alt, "h5", 8, False)
        rendered = AnalysisController._format_variation_html(root_w, None, palette)
        self.assertEqual(strip_html(rendered), "↳ 7... g6 8. g4 (8. h4 h5) 8... g5")

        # Multiple sibling sub-variations and nested sub-variation
        root_m = add_node(None, "g6", 7, False)
        w8_m = add_node(root_m, "g4", 8, True)
        add_node(w8_m, "g5", 8, False)
        b8_alt1 = add_node(w8_m, "h5", 8, False)
        w9_alt1 = add_node(b8_alt1, "gxh5", 9, True)
        add_node(w9_alt1, "gxh5", 9, False)
        add_node(w9_alt1, "Rxh5", 9, False)
        add_node(w8_m, "f5", 8, False)
        rendered = AnalysisController._format_variation_html(root_m, None, palette)
        self.assertEqual(
            strip_html(rendered),
            "↳ 7... g6 8. g4 g5 (8... h5 9. gxh5 gxh5 (9... Rxh5)) (8... f5)",
        )


class AnalysisVariationsUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_graphics()
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.config = patch.object(settings, "CONFIG_PATH", Path(self.folder.name) / "config.json")
        self.config.start()
        self.addCleanup(self.config.stop)
        evaluator = patch("otb_chess.ui.desktop_ui.PositionEvaluator")
        evaluator.start().return_value.poll.return_value = None
        self.addCleanup(evaluator.stop)
        for name in ("ENGINE_DIR", "BOOK_DIR"):
            folder_patch = patch.object(settings, name, Path(self.folder.name))
            folder_patch.start()
            self.addCleanup(folder_patch.stop)
        existing = set(self.qt.topLevelWidgets())
        self.addCleanup(dispose_test_windows, self.qt, existing)
        self.window = MainWindow()
        self.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.window.show()
        for _ in range(4):
            self.qt.processEvents()
        self.window.timer.stop()
        self.game = self.window.game
        self.widget = self.window.board_widget
        self.assertTrue(self.widget.isValid())
        self.widget.makeCurrent()

    def tearDown(self):
        if self.window.isVisible():
            self.window.close()
        self.qt.processEvents()

    def _load_finished_game(self, pgn=None):
        if pgn is None:
            pgn = (
                '[Event "Finished Game"]\n'
                '[Result "1-0"]\n\n'
                '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 1-0\n'
            )
        doc = read_pgn(pgn)[0]
        self.game.load_document(doc.history, doc)
        self.game.game_over = True
        self.game.result_text = "Imported result - 1-0"
        self.window.refresh_moves()
        self.qt.processEvents()
        return doc

    def _play_moves(self, pairs):
        with patch.object(self.game, "play_game_sound"):
            for fr, to in pairs:
                self.assertTrue(self.game.try_move(fr, to), f"Failed move {fr}->{to}")
        self.qt.processEvents()

    def test_post_game_variation_recorded_displayed_and_navigated_with_arrows(self):
        w, g = self.window, self.game
        original_doc = self._load_finished_game()
        original_result_text = g.result_text

        # Click 1. e4 (ply 1) and play variation 1... c5 2. Nf3 d6
        w.navigate_move(0, 1)
        self.assertEqual(len(g.position.moves), 1)
        self._play_moves(((chess.C7, chess.C5), (chess.G1, chess.F3), (chess.D7, chess.D6)))

        self.assertTrue(g.has_analysis_variations())
        self.assertEqual(g.result_text, original_result_text)
        self.assertEqual(len(g.history_board().move_stack), 8)
        self.assertEqual(len(g.position.moves), 4)
        self.assertEqual(g.board.peek().uci(), "d7d6")

        # Variation row inserted directly beneath row 0 (1. e4 e5)
        self.assertEqual(w.moves.rowCount(), 5)
        var_label = w.moves.cellWidget(1, 0)
        self.assertIsInstance(var_label, QLabel)
        self.assertEqual(var_label.objectName(), "moveVariationRow")
        text = var_label.text()
        self.assertIn("c5", text)
        self.assertIn("Nf3", text)
        self.assertIn("d6", text)
        # Mainline row 0 column 2 still holds e5
        self.assertEqual(w.moves.item(0, 2).text(), "e5")

        # At end of variation: << and < enabled, > and >> disabled
        self.assertTrue(w.move_navigation["<<"].isEnabled())
        self.assertTrue(w.move_navigation["<"].isEnabled())
        self.assertFalse(w.move_navigation[">"].isEnabled())
        self.assertFalse(w.move_navigation[">>"].isEnabled())

        # Step backward through variation with < arrow button
        w.move_navigation["<"].click()
        self.assertEqual(g.board.peek().uci(), "g1f3")
        self.assertTrue(w.move_navigation[">"].isEnabled())
        self.assertTrue(w.move_navigation[">>"].isEnabled())

        w.move_navigation["<"].click()
        self.assertEqual(g.board.peek().uci(), "c7c5")

        w.move_navigation["<"].click()
        self.assertEqual(len(g.position.moves), 1)
        self.assertEqual(g.board.peek().uci(), "e2e4")

        # Step forward back into the variation with > arrow button
        w.move_navigation[">"].click()
        self.assertEqual(g.board.peek().uci(), "c7c5")
        w.move_navigation[">>"].click()
        self.assertEqual(g.board.peek().uci(), "d7d6")

        # First << jumps to branch anchor (ply 1); second << jumps to ply 0
        w.move_navigation["<<"].click()
        self.assertEqual(len(g.position.moves), 1)
        w.move_navigation["<<"].click()
        self.assertEqual(len(g.position.moves), 0)

        # Clicking a variation move link navigates directly to that position
        tree = g.analysis_variations()
        var_root = tree.variations_by_anchor_ply()[1][0]
        var_nf3 = var_root.children[0]
        w._on_variation_link_clicked(f"var:{var_nf3.id}")
        self.assertEqual(g.board.peek().uci(), "g1f3")
        self.assertEqual(len(g.position.moves), 3)
        self.assertIn("background-color:", w.moves.cellWidget(1, 0).text())

        # PGN export contains only the mainline game (no variation moves)
        exported = g.export_pgn()
        self.assertNotIn("c5", exported)
        self.assertNotIn("d6", exported)
        self.assertEqual(len(read_pgn(exported)[0].history.moves), len(original_doc.history.moves))

    def test_multiple_variations_and_keyboard_arrows(self):
        w, g = self.window, self.game
        self._load_finished_game()

        # Variation 1 at move 1... (ply 1): 1... c5 2. c3
        w.navigate_move(0, 1)
        self._play_moves(((chess.C7, chess.C5), (chess.C2, chess.C3)))
        # Variation 2 at move 1... (ply 1): 1... e6 2. d4
        w.navigate_move(0, 1)
        self._play_moves(((chess.E7, chess.E6), (chess.D2, chess.D4)))
        # Variation 3 at move 2... (ply 3): 2... d6
        row_ply3, col_ply3 = w._move_list_ply_coords[3]
        w.navigate_move(row_ply3, col_ply3)
        self._play_moves(((chess.D7, chess.D6),))

        tree = g.analysis_variations()
        self.assertEqual(len(tree.variations_by_anchor_ply()[1]), 2)
        self.assertEqual(len(tree.variations_by_anchor_ply()[3]), 1)

        # Keyboard Left/Right/Home/End step through variation when variation_preview is None
        w.activateWindow()
        self.widget.setFocus()
        self.qt.processEvents()
        QTest.keyClick(self.widget, Qt.Key.Key_Left)
        self.assertEqual(len(g.position.moves), 3)
        self.assertEqual(g.board.peek().uci(), "g1f3")
        QTest.keyClick(self.widget, Qt.Key.Key_Right)
        self.assertEqual(len(g.position.moves), 4)
        self.assertEqual(g.board.peek().uci(), "d7d6")
        QTest.keyClick(self.widget, Qt.Key.Key_Home)
        self.assertEqual(len(g.position.moves), 3)
        QTest.keyClick(self.widget, Qt.Key.Key_End)
        self.assertEqual(g.board.peek().uci(), "d7d6")

        # When VariationPreview is active, Left/Right still drive VariationPreview
        source = g.board.fen()
        token = g.analysis_position_token()
        ev = EngineEvaluation(
            source, EngineScore(centipawns=25), 16,
            pv=(_make_move("d2d4"), _make_move("e5d4")),
        )
        w.engine_panel.present(source, (ev,), token)
        w.engine_panel.select_line(0)
        QTest.keyClick(self.widget, Qt.Key.Key_Right)
        self.assertEqual(g.variation_preview["index"], 1)
        QTest.keyClick(self.widget, Qt.Key.Key_Left)
        self.assertEqual(g.variation_preview["index"], 0)
        g.end_variation(resume=False)

    def test_variations_never_persisted_and_cleared_on_close_and_reset(self):
        w, g = self.window, self.game
        self._load_finished_game()

        w.navigate_move(0, 1)
        self._play_moves(((chess.C7, chess.C5), (chess.G1, chess.F3)))
        self.assertTrue(g.has_analysis_variations())

        # SessionStore save + restore contains only mainline
        w.session.save(g, force=True)
        raw_session = w.session.path.read_text(encoding="utf-8")
        self.assertNotIn("c5", raw_session)
        _, decoded, history = SessionStore.decode(w.session.path)
        self.assertEqual(len(history.moves), 8)
        self.assertNotIn("c5", decoded.annotated_pgn)

        # GameHistoryStore save contains only mainline
        history_store = GameHistoryStore(Path(self.folder.name) / "history.db")
        rec = history_store.save_current_game(g)
        self.assertIsNotNone(rec)
        self.assertNotIn("c5", rec.pgn)
        self.assertEqual(rec.moves_count, 4)

        # Closing window clears all variations
        w.close()
        self.assertFalse(g.has_analysis_variations())

        # Restoring session into a new window has no variations
        w2 = MainWindow()
        w2.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        w2.show()
        self.qt.processEvents()
        w2.timer.stop()
        try:
            self.assertFalse(w2.game.has_analysis_variations())
            self.assertEqual(len(w2.game.history_board().move_stack), 8)
            self.assertEqual(w2.moves.rowCount(), 4)
        finally:
            w2.close()
            self.qt.processEvents()

    def test_start_game_load_document_and_reset_clear_variations(self):
        w, g = self.window, self.game
        for action in ("load_document", "reset_board", "start_game"):
            with self.subTest(action=action):
                self._load_finished_game()
                w.navigate_move(0, 1)
                self._play_moves(((chess.C7, chess.C5),))
                self.assertTrue(g.has_analysis_variations())
                if action == "load_document":
                    g.load_document(chess.Board())
                elif action == "reset_board":
                    g.reset_board()
                else:
                    g.start_game()
                w.refresh_moves()
                self.assertFalse(g.has_analysis_variations())
                for r in range(w.moves.rowCount()):
                    self.assertIsNone(w.moves.cellWidget(r, 0))

    def test_post_game_navigation_sets_board_annotation_badges_and_clears_on_preview(self):
        from otb_chess.core.move_classification import (
            BEST, BLUNDER, BOOK, INACCURACY, MISTAKE,
        )
        w, g = self.window, self.game
        self._load_finished_game(
            '[Event "Badge Test"]\n[Result "1-0"]\n\n'
            '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0\n'
        )
        hist = g.history_position().history()
        root = hist.root_fen
        moves = hist.moves

        def key_at(ply):
            return (root, moves[:ply])

        # Record scores producing:
        # ply 1 (e4): Book
        # ply 2 (e5): Book
        # ply 3 (Nf3): Best (confirmed_best, non-book forced off via mock below)
        # ply 4 (Nc6): Inaccuracy
        # ply 5 (Bb5): Mistake
        # ply 6 (a6): Blunder
        scores = {
            0: (EngineScore(centipawns=20), moves[0], EngineScore(centipawns=10)),
            1: (EngineScore(centipawns=20), moves[1], EngineScore(centipawns=10)),
            2: (EngineScore(centipawns=30), moves[2], EngineScore(centipawns=20)),
            3: (EngineScore(centipawns=30), moves[0], EngineScore(centipawns=10)),
            4: (EngineScore(centipawns=110), moves[0], EngineScore(centipawns=20)),
            5: (EngineScore(centipawns=-30), moves[0], EngineScore(centipawns=-80)),
            6: (EngineScore(centipawns=420), None, None),
        }
        for ply, (score, best_mv, sec) in scores.items():
            w._record_stockfish_score(
                key_at(ply), score, 16, best_move=best_mv, second_best_score=sec, has_multipv=True,
            )

        with patch("otb_chess.ui.analysis_controller.openings.is_book_move", side_effect=lambda *args, **kwargs: kwargs.get("ply", 99) <= 2):
            w._move_list_static_cache = None
            w._move_list_rendered_key = None
            w.refresh_moves()

        expected = {
            1: (chess.E4, BOOK),
            2: (chess.E5, BOOK),
            3: (chess.F3, BEST),
            4: (chess.C6, INACCURACY),
            5: (chess.B5, MISTAKE),
            6: (chess.A6, BLUNDER),
        }
        for ply, (sq, cls) in expected.items():
            g.navigate_to_ply(ply)
            w.refresh_moves()
            self.assertEqual(g.move_annotation, (sq, cls, g.board.fen()), f"Mismatch at ply {ply}")

        # Ply 0 clears badge
        g.navigate_to_ply(0)
        w.refresh_moves()
        self.assertIsNone(g.move_annotation)

        # VariationPreview PV stepping clears badge
        g.navigate_to_ply(6)
        w.refresh_moves()
        self.assertIsNotNone(g.move_annotation)
        source = g.board.fen()
        token = g.analysis_position_token()
        ev = EngineEvaluation(
            source, EngineScore(centipawns=420), 16,
            pv=(_make_move("b5a4"), _make_move("g8f6")),
        )
        w.engine_panel.present(source, (ev,), token)
        w.engine_panel.select_line(0)
        w.refresh_move_annotation()
        self.assertIsNone(g.move_annotation)
        g.end_variation(resume=False)

    def test_analysis_variation_moves_request_eval_and_update_badges(self):
        from otb_chess.core.move_classification import BLUNDER, BRILLIANT
        w, g = self.window, self.game
        self._load_finished_game()

        with patch.object(g.analysis_move_evaluator, "request") as req_mock, \
                patch.object(g.analysis_move_evaluator, "poll_all") as poll_mock:
            poll_mock.return_value = []
            # Branch after 1. e4 (ply 1) with 1... c5
            w.navigate_move(0, 1)
            self._play_moves(((chess.C7, chess.C5),))
            self.assertIsNone(g.move_annotation)
            self.assertTrue(req_mock.called)

            sig, items = req_mock.call_args.args
            self.assertGreaterEqual(len(items), 1)
            # Supply scores making 1... c5 a blunder for Black
            before_key = (chess.STARTING_FEN, (_make_move("e2e4"),))
            after_key = (chess.STARTING_FEN, (_make_move("e2e4"), _make_move("c7c5")))
            # Pre-seed before_key as non-book best move so c5 triggers BLUNDER
            w._record_stockfish_score(
                before_key, EngineScore(centipawns=20), 16,
                best_move=_make_move("e7e5"), second_best_score=EngineScore(centipawns=50),
                has_multipv=True,
            )
            poll_mock.return_value = [
                (
                    sig,
                    after_key,
                    EngineEvaluation(g.board.fen(), EngineScore(centipawns=400), 16),
                    None,
                ),
            ]
            with patch("otb_chess.ui.analysis_controller.openings.is_book_move", return_value=False):
                w._analysis_move_static_cache = {}
                w.poll_position_evaluation()
            self.assertEqual(g.move_annotation, (chess.C5, BLUNDER, g.board.fen()))

            # Play second variation move 2. Nf3 and step back/forward to verify persistence
            self._play_moves(((chess.G1, chess.F3),))
            nf3_fen = g.board.fen()
            nf3_key = (chess.STARTING_FEN, (_make_move("e2e4"), _make_move("c7c5"), _make_move("g1f3")))
            w._record_stockfish_score(
                after_key, EngineScore(centipawns=400), 16,
                best_move=_make_move("g1f3"), second_best_score=EngineScore(centipawns=100),
                has_multipv=True,
            )
            w._record_stockfish_score(
                nf3_key, EngineScore(centipawns=410), 16, has_multipv=True,
            )
            with patch("otb_chess.ui.analysis_controller.openings.is_book_move", return_value=False):
                w.refresh_move_annotation()
                self.assertIsNotNone(g.move_annotation)
                self.assertEqual(g.move_annotation[0], chess.F3)
                self.assertEqual(g.move_annotation[2], nf3_fen)

                w.move_navigation["<"].click()
                self.assertEqual(g.move_annotation[0], chess.C5)
                self.assertEqual(g.move_annotation[1], BLUNDER)

                w.move_navigation[">"].click()
                self.assertEqual(g.move_annotation[0], chess.F3)
                self.assertEqual(g.move_annotation[2], nf3_fen)

        # Fair-play lock clears badge and does not request evaluator
        with patch.object(w, "is_fair_play_locked", return_value=True), \
                patch.object(g.analysis_move_evaluator, "request") as req_locked:
            w.refresh_move_annotation()
            self.assertIsNone(g.move_annotation)
            req_locked.assert_not_called()

    def test_variation_preview_experiment_updates_annotation_badge(self):
        from otb_chess.core.move_classification import BLUNDER
        w, g = self.window, self.game
        self._load_finished_game(
            '[Event "Preview Exp"]\n[Result "1-0"]\n\n'
            '1. e4 e5 1-0\n'
        )
        source = g.board.fen()
        token = g.analysis_position_token()
        ev = EngineEvaluation(
            source, EngineScore(centipawns=20), 16,
            pv=(_make_move("g1f3"), _make_move("b8c6")),
        )
        w.engine_panel.present(source, (ev,), token)
        w.engine_panel.select_line(0)
        w.refresh_move_annotation()
        self.assertIsNone(g.move_annotation)

        with patch.object(g.analysis_move_evaluator, "request") as req_mock, \
                patch.object(g, "play_game_sound"):
            self.assertTrue(g.try_move(chess.D2, chess.D4))
            exp_board = g.display_board
            exp_fen = exp_board.fen()
            root_fen = ChessPosition.from_board(exp_board).history().root_fen
            before_key = (root_fen, (_make_move("e2e4"), _make_move("e7e5")))
            after_key = (root_fen, (_make_move("e2e4"), _make_move("e7e5"), _make_move("d2d4")))
            w._record_stockfish_score(
                before_key, EngineScore(centipawns=25), 16,
                best_move=_make_move("g1f3"), second_best_score=EngineScore(centipawns=10),
                has_multipv=True,
            )
            w._record_stockfish_score(
                after_key, EngineScore(centipawns=-380), 16,
                has_multipv=True,
            )
            with patch("otb_chess.ui.analysis_controller.openings.is_book_move", return_value=False):
                w._analysis_move_static_cache = {}
                w.refresh_move_annotation()
            self.assertEqual(g.move_annotation, (chess.D4, BLUNDER, exp_fen))
            req_mock.assert_not_called()

        g.end_variation(resume=False)


if __name__ == "__main__":
    unittest.main()
