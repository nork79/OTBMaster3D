"""Popup and display-only variation preview regressions."""
import json
import threading
import time
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from otb_chess.chess_backend import rules as chess
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QStyle, QStyleOptionSpinBox

from tests import test_desktop_ui as fixture
from otb_chess.chess_backend import rules
from otb_chess.engine_state import EngineEvaluation, EngineScore
from otb_chess.bookmarks import capture_position
from otb_chess.services import settings


class EngineAnalysisTests(unittest.TestCase):
    setUpClass = classmethod(fixture.DesktopTests.setUpClass.__func__)
    setUp = fixture.DesktopTests.setUp
    tearDown = fixture.DesktopTests.tearDown

    def line(self, moves=('e2e4', 'e7e5', 'g1f3'), score=34):
        return EngineEvaluation(self.game.board.fen(), EngineScore(centipawns=score), 18,
                                pv=tuple(rules.owned_move(chess.Move.from_uci(m)) for m in moves))

    def present(self, info=None):
        info = info or self.line()
        self.window.show_engine_info(info.source_fen, info)
        self.window.open_engine_analysis()
        return self.window.engine_panel

    def state(self):
        g = self.game
        return (capture_position(g.board), g.export_pgn(), g.white_time, g.black_time,
                g.active_clock_color, g.game_started, g.game_over, g.result_text,
                tuple(g.clock_history), g.awaiting_clock_press, g.awaiting_clock_color)

    def test_best_three_persist_rerank_and_replace_without_changing_live_lines(self):
        panel = self.window.engine_panel
        fen, token = self.game.board.fen(), self.game.analysis_position_token()
        initial = [self.line((move,), score) for move, score in
                   (('e2e4', 40), ('d2d4', 30), ('c2c4', 20))]
        panel.present(fen, initial, token)
        self.assertEqual(len(panel.best_lines), 3)
        newcomer = self.line(('g1f3',), 50)
        panel.present(fen, (newcomer,), token)
        self.assertEqual([chess.square_name(line[1][0].from_square) + chess.square_name(line[1][0].to_square) for line in panel.best_lines], ['g1f3', 'e2e4', 'd2d4'])
        self.assertEqual(len(panel.lines), 1)
        # A deeper but worse score changes only the live pane.
        panel.present(fen, (replace(newcomer, score=EngineScore(centipawns=10), depth=20),), token)
        self.assertIn('+0.50', panel.best_view.toPlainText())
        self.assertIn('+0.10', panel.line_view.toPlainText())
        panel.present(fen, (newcomer,), token)
        self.assertEqual(panel.best_lines[0][1][0], newcomer.pv[0])
        panel.select_move(2, 1, best=True)
        self.assertEqual(self.game.preview_board.peek().uci(), 'd2d4')
        selections = panel.best_view.extraSelections()
        self.assertEqual(selections[0].cursor.selectedText(), 'd4')
        panel.return_to_current()
        self.game.load_document(chess.Board())
        panel.refresh_preview()
        self.assertEqual(panel.best_lines, [])
        self.assertEqual(panel.best_view.toPlainText(), '')
        self.assertEqual(panel.candidates, {})

    def test_retained_score_only_improves_for_side_to_move(self):
        for black in (False, True):
            self.game.load_document(chess.Board())
            if black:
                self.game.board.push_uci('e2e4')
            panel = self.window.engine_panel
            fen, token = self.game.board.fen(), self.game.analysis_position_token()
            sign = -1 if black else 1
            move = 'e7e5' if black else 'e2e4'
            peak = self.line((move,), sign * 60)
            panel.present(fen, (peak,), token)
            worse = replace(peak, score=EngineScore(centipawns=sign * 50), depth=25)
            panel.present(fen, (worse,), token)
            self.assertIn(f'{sign * .6:+.2f}', panel.best_view.toPlainText())
            self.assertIn(f'{sign * .5:+.2f}', panel.line_view.toPlainText())
            better = replace(peak, score=EngineScore(centipawns=sign * 70), depth=12)
            panel.present(fen, (better,), token)
            self.assertIn(f'{sign * .7:+.2f}', panel.best_view.toPlainText())

    def test_best_three_ranks_black_and_mating_lines(self):
        self.game.board.push_uci('e2e4')
        panel = self.window.engine_panel
        lines = [self.line((move,), score) for move, score in
                 (('e7e5', 50), ('c7c5', -30), ('e7e6', 10))]
        panel.present(self.game.board.fen(), lines, self.game.analysis_position_token())
        self.assertEqual([chess.square_name(line[1][0].from_square) + chess.square_name(line[1][0].to_square) for line in panel.best_lines], ['c7c5', 'e7e6', 'e7e5'])
        ranked = [replace(lines[0], score=EngineScore(mate=mate)) for mate in (-2, -5, 5, 2)]
        ordered = sorted(ranked + [lines[1]], key=lambda info: panel.rank_score(info, False), reverse=True)
        self.assertEqual([info.score.mate for info in ordered], [-2, -5, None, 5, 2])

    def test_move_list_prefers_current_analysis_score(self):
        fen = 'r1b4r/ppp1kppp/5n2/b7/2B5/Q1P5/P4PPP/RN4K1 b - - 1 13'
        self.game.load_document(chess.Board(fen))
        self.assertEqual(self.window.move_list_evaluation.text(), '')
        info = self.line(moves=(), score=842)
        self.window.show_engine_info(fen, (info, self.line(moves=(), score=700)))
        self.assertEqual(self.window.move_list_evaluation.text(), '+8.42')
        self.assertEqual(self.window.static_evaluation.text(), '+8.42')
        self.window.refresh_moves()
        self.assertEqual(self.window.move_list_evaluation.text(), '+8.42')
        self.game.load_document(chess.Board())
        self.window.show_engine_info(fen, info)
        self.assertEqual(self.window.move_list_evaluation.text(), '+8.42')
        self.game.load_document(chess.Board(fen))
        self.assertEqual(self.window.move_list_evaluation.text(), '+8.42')

    def test_background_score_updates_with_analysis_disabled_and_rejects_stale_results(self):
        w, g = self.window, self.game
        self.assertFalse(g.analysis_enabled)
        self.assertFalse(w.engine_panel.isVisible())
        token = g.analysis_position_token()
        g.position_evaluator.poll.return_value = (token, self.line(score=842), None)
        w.poll_position_evaluation()
        self.assertEqual(w.move_list_evaluation.text(), '+8.42')
        g.board.push_uci('e2e4')
        w.refresh_moves()
        w.poll_position_evaluation()
        self.assertEqual(w.move_list_evaluation.text(), '+8.42')
        self.assertEqual(g.position_evaluator.request.call_args.args[0].final_fen, g.board.fen())
        g.position_evaluator.poll.return_value = (g.analysis_position_token(), None, 'Stockfish missing')
        w.poll_position_evaluation()
        self.assertEqual(w.move_list_evaluation.text(), '+8.42')
        self.assertEqual(w.move_list_evaluation.toolTip(), 'Stockfish missing')

    def test_move_list_engine_mate_and_missing_scores(self):
        fen = self.game.board.fen()
        for score, expected in ((EngineScore(mate=-3), 'Mate -3'),
                                (EngineScore(centipawns=-82), '-0.82')):
            self.window.show_engine_info(fen, EngineEvaluation(fen, score))
            self.assertEqual(self.window.move_list_evaluation.text(), expected)
            for missing in (None, EngineScore()):
                self.window.show_engine_info(fen, EngineEvaluation(fen, missing))
                self.assertEqual(self.window.move_list_evaluation.text(), expected)

    def test_mismatched_engine_result_cannot_replace_move_list_score(self):
        info = EngineEvaluation(chess.Board().fen(), EngineScore(centipawns=842))
        self.game.board.push_uci('e2e4')
        self.window.refresh_moves()
        expected = self.window.move_list_evaluation.text()
        self.window.show_engine_info(self.game.board.fen(), info)
        self.assertEqual(self.window.move_list_evaluation.text(), expected)

    def test_end_of_game_review_and_move_list_match_evaluation_graph(self):
        w, g = self.window, self.game
        # Play 3 moves then resign (non-terminal checkmate) so final position is evaluated by Stockfish too
        g.start_game()
        with patch.object(g, 'play_game_sound'):
            for move in ('e2e4', 'e7e5', 'g1f3'):
                g.board.push_uci(move)
            g.game_over = True
        w.refresh_moves()

        # Collect histories for plies 0..3
        from otb_chess.chess_backend.position import ChessPosition
        root_fen = g.history_board().root().fen()
        pos = ChessPosition(root_fen)
        histories = [pos.history()]
        for mv in g.history_board().move_stack:
            pos.apply(rules.owned_move(mv))
            histories.append(pos.history())

        stockfish_results = [
            EngineScore(centipawns=32),
            EngineScore(centipawns=45),
            EngineScore(centipawns=18),
            EngineScore(centipawns=67),
        ]
        expected_texts = ['+0.32', '+0.45', '+0.18', '+0.67']

        with patch.object(g.game_review_evaluator, 'request_game') as req_game, \
                patch.object(g.game_review_evaluator, 'poll_all') as poll_all:
            poll_all.return_value = []
            w.poll_position_evaluation()
            req_game.assert_called_once()
            sig, items = req_game.call_args.args
            self.assertEqual(len(items), 4)

            # Simulate GameReviewEvaluator finishing all 4 plies
            poll_all.return_value = [
                (sig, key, EngineEvaluation(hist.final_fen, score, 14), None)
                for (key, hist), score in zip(items, stockfish_results)
            ]
            g.position_evaluator.request.reset_mock()
            w.poll_position_evaluation()

            # Current final ply immediately displays Stockfish graph score
            self.assertEqual(w.move_list_evaluation.text(), '+0.67')
            self.assertEqual(w.static_evaluation.text(), '+0.67')

            # EvaluationGraph plots and labels exact same Stockfish scores
            w.open_evaluation_graph()
            graph = w.evaluation_graph
            self.assertEqual(graph.chart.values, [0.32, 0.45, 0.18, 0.67])
            for ply, expected_text in enumerate(expected_texts):
                self.assertIn(expected_text, graph.labels[ply])

            # Stepping through MOVE LIST via navigate_move, navigate_history, and graph click
            # immediately displays the exact Evaluation Graph Stockfish scores without re-searching
            for ply, expected_text in enumerate(expected_texts):
                if ply == 0:
                    graph.select_ply(0)
                else:
                    w.navigate_move((ply - 1) // 2, 1 if ply % 2 == 1 else 2)
                self.assertEqual(w.move_list_evaluation.text(), expected_text)
                self.assertEqual(w.static_evaluation.text(), expected_text)

            g.position_evaluator.request.assert_not_called()
            graph.close()

    def test_vertical_evaluation_bar_visibility_scores_and_lichess_hide(self):
        from otb_chess.services.lichess import LichessGameSession
        w, g = self.window, self.game
        self.assertIs(w.splitter.widget(0), w.board_pane)
        self.assertEqual(w.eval_bar.width(), 44)
        self.assertTrue(w.eval_bar.isVisible())
        self.assertTrue(w.eval_bar_action.isChecked())

        # Reflects Move List score across centipawn, mate, and terminal states
        fen = g.board.fen()
        w.show_engine_info(fen, EngineEvaluation(fen, EngineScore(centipawns=150), 16))
        self.assertEqual(w.eval_bar.score_text, w.move_list_evaluation.text())
        self.assertEqual(w.eval_bar.badge_text, '+1.50')
        self.assertGreater(w.eval_bar.white_ratio, 0.5)

        w.show_engine_info(fen, EngineEvaluation(fen, EngineScore(mate=-3), 18))
        self.assertEqual(w.eval_bar.score_text, 'Mate -3')
        self.assertEqual(w.eval_bar.badge_text, 'M3')
        self.assertEqual(w.eval_bar.white_ratio, 0.0)
        w.eval_bar.grab()

        # Flipping the board updates eval bar orientation
        g.flip_board()
        w.tick()
        self.assertEqual(w.eval_bar.facing, 'black')
        w.eval_bar.grab()
        g.flip_board()
        w.tick()
        self.assertEqual(w.eval_bar.facing, 'white')

        # Menu visibility toggle persists setting
        w.eval_bar_action.trigger()
        self.assertFalse(w.eval_bar.isVisible())
        self.assertFalse(settings.load_config()['show_evaluation_bar'])
        w.eval_bar_action.trigger()
        self.assertTrue(w.eval_bar.isVisible())
        self.assertTrue(settings.load_config()['show_evaluation_bar'])

        # Hidden during active Lichess games, restored when game ends
        g.online_session = LichessGameSession(game_id='live1', status='started', my_color=True)
        w._enforce_lichess_fair_play_lock()
        self.assertFalse(w.eval_bar.isVisible())
        self.assertFalse(w.eval_bar_action.isEnabled())
        g.online_session.status = 'mate'
        w._release_lichess_fair_play_lock()
        self.assertTrue(w.eval_bar.isVisible())
        self.assertTrue(w.eval_bar_action.isEnabled())

    def test_completed_game_move_list_colors_and_labels_moves(self):
        from PySide6.QtGui import QColor
        from otb_chess.chess_backend.position import ChessPosition
        from otb_chess.services.lichess import LichessGameSession

        w, g = self.window, self.game
        g.start_game()
        # 5-ply game ending with a tactical sacrifice & checkmate (6 moves: f2f3, e7e5, g2g4, d8h4 is mate;
        # use non-mate sequence first + mate at end so all categories appear cleanly)
        ucis = ('e2e4', 'e7e5', 'g1f3', 'b8c6', 'f1b5', 'a7a6', 'b5c6', 'd7c6',
                'f3e5', 'd8d4', 'e5f3', 'd4e4', 'd1e2')
        with patch.object(g, 'play_game_sound'):
            for uci in ucis:
                mv = chess.Move.from_uci(uci)
                self.assertTrue(g.try_move(mv.from_square, mv.to_square))

        # Before game_over: Move List remains unannotated and uncolored
        self.assertEqual(w.moves.item(0, 1).text(), 'e4')
        self.assertEqual(w.moves.item(0, 2).text(), 'e5')

        # Finish the game by resignation
        g.resign(chess.BLACK)
        w.refresh_moves()

        root_fen = g.history_board().root().fen()
        pos = ChessPosition(root_fen)
        keys = [(root_fen, pos.moves)]
        moves_list = []
        for mv in g.history_board().move_stack:
            owned = rules.owned_move(mv)
            moves_list.append(owned)
            pos.apply(owned)
            keys.append((root_fen, pos.moves))

        # Scores chosen to exercise:
        # ply 1..8: book moves (including 2... Nc6 with noisy eval & 4. Bxc6 with mate gap) -> unannotated
        # ply 9 (5. Nxe5): Great move (!) -> non-book, non-recapture only move (+250 vs 2nd best 0cp -> +250)
        # ply 10 (5... Qd4): Inaccuracy (?!) -> ~8.0% drop (+250 -> +360)
        # ply 11 (6. Nf3): Mistake (?) -> ~13.3% drop (+360 -> +190, after_win=70.2% > 68%)
        # ply 12 (6... Qxe4+): Blunder (??) -> ~21.5% drop (+190 -> +550)
        # ply 13 (7. Qe2): Miss (✖) -> missed win (+550 -> +50), best was Kf1
        ply_evals = [
            (EngineScore(centipawns=20), moves_list[0], EngineScore(centipawns=15)),    # before ply 1
            (EngineScore(centipawns=25), moves_list[1], EngineScore(centipawns=20)),    # before ply 2
            (EngineScore(centipawns=20), moves_list[2], EngineScore(centipawns=15)),    # before ply 3
            (EngineScore(centipawns=20), rules.owned_move(chess.Move.from_uci('d7d5')), EngineScore(centipawns=25)),  # before ply 4 (book Nc6)
            (EngineScore(centipawns=100), moves_list[4], EngineScore(centipawns=90)),   # before ply 5
            (EngineScore(centipawns=25), moves_list[5], EngineScore(centipawns=20)),    # before ply 6
            (EngineScore(centipawns=25), moves_list[6], EngineScore(centipawns=0)),     # before ply 7 (4. Bxc6 book)
            (EngineScore(mate=2), moves_list[7], EngineScore(centipawns=0)),            # before ply 8 (4... dxc6 book)
            (EngineScore(centipawns=250), moves_list[8], EngineScore(centipawns=0)),    # before ply 9 (5. Nxe5 -> !)
            (EngineScore(centipawns=250), rules.owned_move(chess.Move.from_uci('f7f6')), EngineScore(centipawns=260)),   # before ply 10 (5... Qd4 -> ?!)
            (EngineScore(centipawns=360), rules.owned_move(chess.Move.from_uci('b1c3')), EngineScore(centipawns=370)),   # before ply 11 (6. Nf3 -> ?)
            (EngineScore(centipawns=190), rules.owned_move(chess.Move.from_uci('f7f5')), EngineScore(centipawns=200)),   # before ply 12 (6... Qxe4+ -> ??)
            (EngineScore(centipawns=550), rules.owned_move(chess.Move.from_uci('e1f1')), EngineScore(centipawns=560)),   # before ply 13 (7. Qe2 -> Miss)
            (EngineScore(centipawns=50), None, None),                                   # after ply 13
        ]

        with patch.object(g.game_review_evaluator, 'request_game'), \
                patch.object(g.game_review_evaluator, 'poll_all') as poll_all:
            w.request_game_evaluation()
            poll_all.return_value = [
                (w._game_review_signature, key,
                 EngineEvaluation(key[0], score, 16, pv=(pv,) if pv else (), second_best_score=second), None)
                for key, (score, pv, second) in zip(keys, ply_evals)
            ]
            w.poll_position_evaluation()

        self.assertEqual(w.moves.item(0, 1).text(), 'e4')
        self.assertEqual(w.moves.item(0, 2).text(), 'e5')
        self.assertEqual(w.moves.item(1, 1).text(), 'Nf3')
        # Book move 2... Nc6 with small eval dip stays unannotated with Book tooltip
        self.assertEqual(w.moves.item(1, 2).text(), 'Nc6')
        self.assertEqual(w.moves.item(1, 2).toolTip(), 'Book move')
        # Book move 4. Bxc6 stays unannotated instead of receiving !
        self.assertEqual(w.moves.item(3, 1).text(), 'Bxc6')

        item_great = w.moves.item(4, 1)  # 5. Nxe5 !
        self.assertEqual(item_great.text(), 'Nxe5 !')
        self.assertEqual(item_great.foreground().color(), QColor('#1e60d5'))
        self.assertIn('Great move (!)', item_great.toolTip())

        item_inaccuracy = w.moves.item(4, 2)  # 5... Qd4 ?!
        self.assertEqual(item_inaccuracy.text(), 'Qd4 ?!')
        self.assertEqual(item_inaccuracy.foreground().color(), QColor('#64b5f6'))
        self.assertIn('Inaccuracy (?!)', item_inaccuracy.toolTip())
        self.assertIn('Best: f6', item_inaccuracy.toolTip())

        item_mistake = w.moves.item(5, 1)  # 6. Nf3 ?
        self.assertEqual(item_mistake.text(), 'Nf3 ?')
        self.assertEqual(item_mistake.foreground().color(), QColor('#fb8c00'))
        self.assertIn('Mistake (?)', item_mistake.toolTip())

        item_blunder = w.moves.item(5, 2)  # 6... Qxe4+ ??
        self.assertEqual(item_blunder.text(), 'Qxe4+ ??')
        self.assertEqual(item_blunder.foreground().color(), QColor('#e53935'))
        self.assertIn('Blunder (??)', item_blunder.toolTip())

        item_miss = w.moves.item(6, 1)  # 7. Qe2 ✖
        self.assertEqual(item_miss.text(), 'Qe2 ✖')
        self.assertEqual(item_miss.foreground().color(), QColor('#fbc02d'))
        self.assertIn('Miss (✖)', item_miss.toolTip())
        self.assertIn('Best: Kf1', item_miss.toolTip())

        # Clicking moves with non-!/!! annotations displays the yellow best-move arrow; !, unannotated, and ply 0 clear it
        w.navigate_move(4, 2)  # 5... Qd4 ?! -> Best: f7f6
        self.assertEqual(g.best_move_arrow, (chess.F7, chess.F6))
        # Render both 3D and 2D frames with yellow best-move arrow active to ensure clean GL execution
        self.widget.makeCurrent()
        g.draw()
        g.board_mode = '2D'
        self.widget.makeCurrent()
        g.draw()
        g.board_mode = '3D'

        w.navigate_move(5, 1)  # 6. Nf3 ? -> Best: b1c3
        self.assertEqual(g.best_move_arrow, (chess.B1, chess.C3))

        w.navigate_move(5, 2)  # 6... Qxe4+ ?? -> Best: f7f5
        self.assertEqual(g.best_move_arrow, (chess.F7, chess.F5))

        w.navigate_move(6, 1)  # 7. Qe2 ✖ -> Best: e1f1
        self.assertEqual(g.best_move_arrow, (chess.E1, chess.F1))

        w.navigate_move(4, 1)  # 5. Nxe5 ! -> no arrow
        self.assertIsNone(g.best_move_arrow)

        w.navigate_move(0, 1)  # 1. e4 (unannotated) -> no arrow
        self.assertIsNone(g.best_move_arrow)

        w.navigate_history('<<')  # ply 0 -> no arrow
        self.assertIsNone(g.best_move_arrow)

        # Verify Brilliant (!!) on a queen/piece sacrifice in Move List: 1. e4 e5 2. Qh5 Nc6 3. Qxf7+!
        g.start_game()
        with patch.object(g, 'play_game_sound'):
            for mv in (chess.Move.from_uci('e2e4'), chess.Move.from_uci('e7e5'),
                       chess.Move.from_uci('d1h5'), chess.Move.from_uci('b8c6'),
                       chess.Move.from_uci('h5f7')):
                self.assertTrue(g.try_move(mv.from_square, mv.to_square))
        g.resign(chess.BLACK)
        w.refresh_moves()
        sac_root = g.history_board().root().fen()
        sac_pos = ChessPosition(sac_root)
        sac_keys = [(sac_root, sac_pos.moves)]
        sac_moves = []
        for mv in g.history_board().move_stack:
            owned = rules.owned_move(mv)
            sac_moves.append(owned)
            sac_pos.apply(owned)
            sac_keys.append((sac_root, sac_pos.moves))
        # White plays Qxf7+ sacrificing Queen for Pawn with MultiPV=2 gap over 2nd best and winning eval
        w._record_stockfish_score(
            sac_keys[4], EngineScore(centipawns=250), 14,
            best_move=sac_moves[4], second_best_score=EngineScore(centipawns=0), has_multipv=True,
        )
        w._record_stockfish_score(sac_keys[5], EngineScore(centipawns=250), 14)
        w.refresh_moves()
        item_brilliant = w.moves.item(2, 1)  # 3. Qxf7+ !!
        self.assertEqual(item_brilliant.text(), 'Qxf7+ !!')
        self.assertEqual(item_brilliant.foreground().color(), QColor('#76ff03'))
        self.assertEqual(item_brilliant.background().style(), Qt.BrushStyle.NoBrush)
        self.assertIn('Brilliant (!!)', item_brilliant.toolTip())
        w.navigate_move(2, 1)  # 3. Qxf7+ !! -> no arrow for !!
        self.assertIsNone(g.best_move_arrow)

        # Static fallback when Stockfish is unavailable does not fabricate ! without engine best_move/MultiPV=2
        g.start_game()
        with patch.object(g, 'play_game_sound'):
            for uci in ('e2e4', 'e7e5', 'd1h5', 'b8c6', 'f1c4', 'g8f6', 'h5f7'):
                mv = chess.Move.from_uci(uci)
                self.assertTrue(g.try_move(mv.from_square, mv.to_square))
        self.assertTrue(g.game_over)
        with patch.object(g.game_review_evaluator, 'request_game'), \
                patch.object(g.game_review_evaluator, 'poll_all') as poll_all:
            w.request_game_evaluation()
            poll_all.return_value = [(w._game_review_signature, None, None, 'Stockfish missing')]
            w.poll_position_evaluation()
        self.assertEqual(w.moves.item(3, 1).text(), 'Qxf7#')

        # Active online Lichess session suppresses move list annotations even if game_over flag toggled
        g.online_session = LichessGameSession(game_id='online1', status='started', my_color=True)
        w.refresh_moves()
        self.assertEqual(w.moves.item(3, 1).text(), 'Qxf7#')

    def test_option_arrows_receive_clicks_and_save_values(self):
        panel = self.present()
        panel.set_settings_open(True)
        self.assertTrue(panel.settings_button.isChecked())
        self.qt.processEvents()
        for theme in ('Dark', 'Warm Paper'):
            self.window.set_interface_theme(theme)
            self.qt.processEvents()
            for key, control in panel.options.items():
                with self.subTest(theme=theme, option=key):
                    original = control.value()
                    for subcontrol, expected in (
                            (QStyle.SubControl.SC_SpinBoxUp, original + control.singleStep()),
                            (QStyle.SubControl.SC_SpinBoxDown, original)):
                        option = QStyleOptionSpinBox()
                        control.initStyleOption(option)
                        rect = control.style().subControlRect(
                            QStyle.ComplexControl.CC_SpinBox, option, subcontrol, control)
                        self.assertFalse(control.lineEdit().geometry().intersects(rect))
                        # Route clicks to the actual child under the pointer, as the OS does.
                        target = control.childAt(rect.center()) or control
                        QTest.mouseClick(target, Qt.MouseButton.LeftButton,
                                         pos=target.mapFrom(control, rect.center()))
                        self.assertAlmostEqual(control.value(), expected)
                        self.assertAlmostEqual(settings.load_config()['analysis_options'][key], expected)
        panel.set_settings_open(False)
        self.assertFalse(panel.settings_button.isChecked())

    def test_nonmodal_single_window_and_sidebar_cleanup(self):
        panel = self.present()
        self.assertFalse(panel.isModal())
        self.assertTrue(self.window.sidebar.isAncestorOf(panel))
        self.assertTrue(self.window.sidebar.isAncestorOf(self.window.engine_line))
        self.assertIs(self.window.sidebar_tabs.currentWidget(), panel)
        self.window.open_engine_analysis()
        self.assertIs(self.window.engine_panel, panel)
        self.assertIs(self.window.sidebar_tabs.currentWidget(), panel)
        self.assertIn('+0.34   Depth 18   1. e4 e5 2. Nf3', self.window.engine_line.toPlainText())
        self.game.analysis_enabled = True
        panel.close()
        self.assertTrue(self.game.analysis_enabled)
        self.assertFalse(panel.isVisible())
        self.assertIs(self.window.sidebar_tabs.currentWidget(), self.window.moves_panel)
        self.assertIsNotNone(settings.load_config()['engine_analysis_geometry'])

    def test_sidebar_tabs_graph_and_lichess_fair_play_lock(self):
        from otb_chess.services.lichess import LichessGameSession
        w = self.window
        self.assertEqual(w.sidebar_tabs.count(), 4)
        self.assertEqual(
            [w.sidebar_tabs.tabText(i) for i in range(4)],
            ['Moves', 'Engine', 'Graph', 'Review'],
        )
        tab_bar = w.sidebar_tabs.tabBar()
        tab_widths = [tab_bar.tabRect(i).width() for i in range(4)]
        self.assertGreaterEqual(sum(tab_widths), w.sidebar_tabs.width() - 8)
        self.assertIs(w.sidebar_tabs.currentWidget(), w.moves_panel)
        w.open_evaluation_graph()
        self.qt.processEvents()
        self.assertIs(w.sidebar_tabs.currentWidget(), w.evaluation_graph)
        self.assertTrue(w.evaluation_graph.isVisible())
        w.open_game_review()
        self.qt.processEvents()
        self.assertIs(w.sidebar_tabs.currentWidget(), w.review_panel)
        self.assertTrue(w.review_panel.isVisible())
        w.open_engine_analysis()
        self.qt.processEvents()
        self.assertIs(w.sidebar_tabs.currentWidget(), w.engine_panel)
        self.assertTrue(w.engine_panel.isVisible())
        self.assertFalse(w.evaluation_graph.isVisible())
        self.assertFalse(w.review_panel.isVisible())

        # Active Lichess game locks out Engine, Graph & Review tabs and switches back to Moves
        self.game.online_session = LichessGameSession(game_id='live1', status='started', my_color=True)
        w._enforce_lichess_fair_play_lock()
        self.qt.processEvents()
        self.assertIs(w.sidebar_tabs.currentWidget(), w.moves_panel)
        self.assertFalse(w.sidebar_tabs.isTabEnabled(1))
        self.assertFalse(w.sidebar_tabs.isTabEnabled(2))
        self.assertFalse(w.sidebar_tabs.isTabEnabled(3))

        # Releasing lock re-enables all tabs
        self.game.online_session.status = 'mate'
        w._release_lichess_fair_play_lock()
        self.assertTrue(w.sidebar_tabs.isTabEnabled(1))
        self.assertTrue(w.sidebar_tabs.isTabEnabled(2))
        self.assertTrue(w.sidebar_tabs.isTabEnabled(3))

    def test_game_review_panel_summary_and_key_moment_navigation(self):
        from otb_chess.ui.interface_themes import THEMES
        w, g = self.window, self.game
        with patch.object(g, 'play_game_sound'):
            for uci in ('e2e4', 'e7e5', 'g1f3', 'g7g5', 'd2d4', 'f7f6', 'f3g5'):
                mv = chess.Move.from_uci(uci)
                self.assertTrue(g.try_move(mv.from_square, mv.to_square))
        g.game_over = True

        hist = g.history_position()
        root_fen = g.history_board().root().fen()
        scores = [
            EngineScore(centipawns=20),   # ply 0
            EngineScore(centipawns=25),   # ply 1 (e4)
            EngineScore(centipawns=22),   # ply 2 (e5)
            EngineScore(centipawns=30),   # ply 3 (Nf3)
            EngineScore(centipawns=450),  # ply 4 (g5?? huge blunder)
            EngineScore(centipawns=440),  # ply 5 (d4)
            EngineScore(centipawns=750),  # ply 6 (f6? mistake)
            EngineScore(centipawns=820),  # ply 7 (Nxg5!)
        ]
        for idx, sc in enumerate(scores):
            pos = hist.at_ply(idx)
            w._stockfish_scores[(root_fen, pos.moves)] = (sc, 18)
        # Best move from ply 3 position (before 2... g5??) is Nc6
        pos3 = hist.at_ply(3)
        w._stockfish_best_moves[(root_fen, pos3.moves)] = chess.Move.from_uci('b8c6')
        pos6 = hist.at_ply(6)
        w._stockfish_best_moves[(root_fen, pos6.moves)] = chess.Move.from_uci('f3g5')
        w._stockfish_second_scores[(root_fen, pos6.moves)] = EngineScore(centipawns=220)
        w._stockfish_scores_version += 1

        w.refresh_moves()
        w.open_game_review()
        self.qt.processEvents()

        rp = w.review_panel
        self.assertEqual(rp.stack.currentIndex(), 1)
        summary = w._game_summary
        self.assertIsNotNone(summary)
        self.assertIn('%', f'{summary.white.accuracy:.1f}%')
        self.assertGreater(summary.white.accuracy, summary.black.accuracy)
        self.assertGreater(summary.black.blunders, 0)
        self.assertEqual(rp.white_rating_label.text(), str(summary.white.estimated_rating))
        self.assertEqual(rp.black_rating_label.text(), str(summary.black.estimated_rating))
        self.assertIn('Avg centipawn loss:', rp.acpl_label.text())
        self.assertTrue(rp.next_moment_button.isEnabled())

        # Clicking Next key moment jumps to the first key moment (ply 4: g5??) and shows best arrow
        rp.next_moment_button.click()
        self.qt.processEvents()
        self.assertEqual(len(g.position.moves), summary.key_moments[0])
        if 4 in summary.key_moments and summary.key_moments[0] == 4:
            self.assertEqual(g.best_move_arrow, (chess.B8, chess.C6))

        # Switching across themes updates Review panel cleanly; all 8 quality rows exist
        for key in ('brilliant', 'great', 'best', 'book', 'inaccuracies', 'mistakes', 'misses', 'blunders'):
            self.assertIn(key, rp.quality_rows)
        for theme_name in THEMES:
            w.set_interface_theme(theme_name)
        self.qt.processEvents()

        # Progress bar displays while MultiPV pass is waiting for missing scores, and MultiPV=1 never contaminates MultiPV=2
        w.open_game_review()
        w._stockfish_scores.clear()
        w._stockfish_best_moves.clear()
        w._stockfish_second_scores.clear()
        w._stockfish_multipv_keys.clear()
        w._stockfish_multipv_depths.clear()
        w._game_review_signature = None
        g.start_game()
        with patch.object(g, 'play_game_sound'):
            for mv in (chess.Move.from_uci('e2e4'), chess.Move.from_uci('e7e5'), chess.Move.from_uci('g1f3')):
                self.assertTrue(g.try_move(mv.from_square, mv.to_square))
        g.resign(chess.BLACK)
        with patch.object(g.game_review_evaluator, 'request_game'):
            w.request_game_evaluation()
        w.refresh_game_review()
        self.assertEqual(rp.stack.currentIndex(), 0)
        self.assertTrue(rp.progress_bar.isVisible())

        expected_keys = sorted(w._game_review_expected_keys, key=lambda item: len(item[1]))
        sample_key = expected_keys[0]
        w._record_stockfish_score(
            sample_key, EngineScore(centipawns=40), 16,
            best_move=chess.Move.from_uci('b8c6'),
            second_best_score=EngineScore(centipawns=10),
            has_multipv=True,
        )
        # MultiPV=1 at higher depth cannot overwrite or mix with an atomic MultiPV=2 entry
        self.assertFalse(w._record_stockfish_score(
            sample_key, EngineScore(centipawns=95), 22,
            best_move=chess.Move.from_uci('g8f6'),
            has_multipv=False,
        ))
        self.assertEqual(w._stockfish_scores[sample_key], (EngineScore(centipawns=40), 16))
        self.assertEqual(w._stockfish_second_scores[sample_key], EngineScore(centipawns=10))

        # Dynamic live updates: once an adjacent pair of positions completes, Page 1 opens with the slim live progress bar
        for k in expected_keys[-2:]:
            w._record_stockfish_score(k, EngineScore(centipawns=30), 16, has_multipv=True)
        w.refresh_moves()
        self.assertEqual(rp.stack.currentIndex(), 1)
        self.assertTrue(rp.live_progress_widget.isVisible())

        # Once all expected keys complete, the inline progress banner hides
        for k in expected_keys:
            if k not in w._stockfish_scores:
                w._record_stockfish_score(k, EngineScore(centipawns=25), 16, has_multipv=True)
        w.refresh_moves()
        self.assertEqual(rp.stack.currentIndex(), 1)
        self.assertFalse(rp.live_progress_widget.isVisible())

    def test_manual_review_and_resign_keep_movelist_brilliant_synced_with_panel(self):
        from otb_chess.chess_backend.position import ChessPosition

        w, g = self.window, self.game
        g.start_game()
        with patch.object(g, 'play_game_sound'):
            for uci in ('e2e4', 'e7e5', 'd1h5', 'b8c6', 'h5f7'):
                mv = chess.Move.from_uci(uci)
                self.assertTrue(g.try_move(mv.from_square, mv.to_square))
        self.assertFalse(g.game_over)

        root_fen = g.history_board().root().fen()
        pos = ChessPosition(root_fen)
        keys = [(root_fen, pos.moves)]
        owned_moves = []
        for mv in g.history_board().move_stack:
            owned = rules.owned_move(mv)
            owned_moves.append(owned)
            pos.apply(owned)
            keys.append((root_fen, pos.moves))

        w._record_stockfish_score(
            keys[4], EngineScore(centipawns=250), 16,
            best_move=owned_moves[4], second_best_score=EngineScore(centipawns=0), has_multipv=True,
        )
        w._record_stockfish_score(keys[5], EngineScore(centipawns=250), 16, has_multipv=True)

        # Manual review on an in-progress game must annotate the move list to match the Review panel count
        with patch.object(g.game_review_evaluator, 'request_game'):
            w.start_manual_game_review()
        _, wl, bl = w.review_panel.quality_rows['brilliant']
        self.assertEqual(wl.text(), '1')
        self.assertEqual(bl.text(), '0')
        self.assertEqual(w.moves.item(2, 1).text(), 'Qxf7+ !!')

        # Resigning with pre-cached scores must also immediately show annotations in the move list
        w._manual_review_signature = None
        w.refresh_moves()
        self.assertEqual(w.moves.item(2, 1).text(), 'Qxf7+')
        with patch.object(g, 'play_game_sound'):
            g.resign(chess.BLACK)
        self.assertEqual(w.moves.item(2, 1).text(), 'Qxf7+ !!')
        self.assertEqual(w.review_panel.quality_rows['brilliant'][1].text(), '1')

    def test_game_review_disabled_row_has_no_etched_font_doubling(self):
        from PySide6.QtWidgets import QStyle
        from otb_chess.core.game_summary import GameSummary, PlayerSummary
        from otb_chess.ui.desktop_widgets import STYLE, install_no_etch_style
        from otb_chess.ui.game_review_panel import GameReviewPanel
        from otb_chess.ui.interface_themes import themed_stylesheet

        app = self.qt
        previous_style = app.style().objectName()
        previous_proxy = getattr(app, '_otb_no_etch_style', None)
        try:
            def render_brilliant_row(style_name, apply_fix=False):
                app.setStyle(style_name)
                if apply_fix:
                    install_no_etch_style(app)
                panel = GameReviewPanel(self.window)
                panel.setStyleSheet(themed_stylesheet(STYLE, 'Dark'))
                panel.resize(290, 560)
                w_sum = PlayerSummary(
                    accuracy=95.0, estimated_rating=2200, acpl=15.0, evaluated_moves=10,
                    brilliant=0, great=0, best=8, book=2, inaccuracies=0, mistakes=0,
                    misses=0, blunders=0, opening_accuracy=100.0, middlegame_accuracy=90.0,
                    endgame_accuracy=None, plies_by_symbol={},
                )
                b_sum = PlayerSummary(
                    accuracy=95.0, estimated_rating=2200, acpl=15.0, evaluated_moves=10,
                    brilliant=0, great=0, best=8, book=2, inaccuracies=0, mistakes=0,
                    misses=0, blunders=0, opening_accuracy=100.0, middlegame_accuracy=90.0,
                    endgame_accuracy=None, plies_by_symbol={},
                )
                panel.set_summary(
                    GameSummary(white=w_sum, black=b_sum, key_moments=(), total_reviewed_plies=20),
                    evaluating=False, has_moves=True, online_active=False,
                )
                panel.show()
                app.processEvents()
                btn = panel.quality_rows['brilliant'][0]
                self.assertFalse(btn.isEnabled())
                img = btn.grab().toImage()
                panel.close()
                panel.deleteLater()
                return img

            fusion_img = render_brilliant_row('Fusion')
            app.setStyle('Windows')
            self.assertEqual(app.style().styleHint(QStyle.StyleHint.SH_EtchDisabledText), 1)
            install_no_etch_style(app)
            self.assertEqual(app.style().styleHint(QStyle.StyleHint.SH_EtchDisabledText), 0)

            fixed_img = render_brilliant_row('Windows', apply_fix=True)
            self.assertEqual(app.style().styleHint(QStyle.StyleHint.SH_EtchDisabledText), 0)
            self.assertEqual(fixed_img.size(), fusion_img.size())
            diff = sum(
                1
                for y in range(fixed_img.height())
                for x in range(fixed_img.width())
                if fixed_img.pixel(x, y) != fusion_img.pixel(x, y)
            )
            self.assertEqual(diff, 0)
        finally:
            if previous_style:
                app.setStyle(previous_style)
            if previous_proxy is not None:
                app._otb_no_etch_style = previous_proxy
            elif hasattr(app, '_otb_no_etch_style'):
                delattr(app, '_otb_no_etch_style')
            app.processEvents()

    def test_preview_never_changes_live_board_pgn_clocks_or_saved_position(self):
        g = self.game
        g.game_started = True
        g.white_time, g.black_time = 272, 231
        g.clock_paused = False
        g.active_clock_color = chess.WHITE
        panel = self.present()
        before, board = self.state(), g.board
        panel.select_line(0)
        self.assertTrue(g.clock_paused)
        self.assertTrue(g.human_can_move())
        for mode in ('2D', '3D'):
            self.window.set_mode(mode)
            panel.step(1)
            self.assertIs(g.board, board)
            self.assertIs(g.display_board, g.preview_board)
            self.assertNotEqual(g.display_board.fen(), board.fen())
            self.widget.grabFramebuffer()
            self.assertEqual(self.state(), before)
        self.assertFalse(g.try_move(chess.E2, chess.E4))
        self.assertFalse(g.try_move(chess.D2, chess.D4, is_engine=True))
        self.assertTrue(g.try_move(chess.D2, chess.D4))
        self.assertEqual(g.display_board.peek().uci(), 'd2d4')
        self.assertIs(g.board, board)
        self.assertEqual(self.state(), before)
        g.last_clock_tick = time.perf_counter() - 1000
        g.update_clock()
        g.hit_clock()
        g.stop_clock()
        self.assertEqual(self.state(), before)
        self.window.session.save(g, force=True)
        saved = json.loads(self.window.session.path.read_text())
        self.assertEqual(saved['pgn'], before[1])
        self.assertEqual(saved['state']['white_time'], 272)
        self.assertEqual(saved['state']['black_time'], 231)
        self.assertIn('Variation Preview', self.window.preview_status.text())
        panel.return_to_current()
        self.assertIs(g.board, board)
        self.assertIs(g.display_board, board)
        self.assertEqual(self.state(), before)
        self.assertFalse(g.clock_paused)
        self.assertLess(time.perf_counter()-g.last_clock_tick, .5)

    def test_paused_and_otb_clocks_and_side_are_restored_exactly(self):
        g = self.game
        g.board.push_uci('e2e4')
        g.clock_mode = 'OTB'
        g.game_started = True
        g.white_time, g.black_time = 120, 99
        g.active_clock_color = chess.WHITE
        g.awaiting_clock_press, g.awaiting_clock_color = True, chess.WHITE
        for paused in (False, True):
            g.clock_paused = paused
            panel = self.present(self.line(('e7e5', 'g1f3')))
            before = self.state()
            panel.select_line(0)
            panel.step(2)
            panel.close()
            self.assertEqual(self.state(), before)
            self.assertEqual(g.clock_paused, paused)
            self.assertEqual(g.board.turn, chess.BLACK)

    def test_pending_engine_move_waits_until_return(self):
        g = self.game
        g.start_game()
        panel = self.present()
        g.pending_engine_move = self.line().pv[0]
        g.pending_engine_position = g.board.fen()
        g.pending_engine_generation = g.engine_manager.search_generation
        panel.select_line(0)
        g.apply_pending_engine_move()
        self.assertEqual(len(g.board.move_stack), 0)
        self.assertIsNotNone(g.pending_engine_move)
        panel.return_to_current()
        g.apply_pending_engine_move()
        self.assertEqual(g.board.peek().uci(), 'e2e4')

    def test_load_same_fen_cancels_preview_and_rejects_old_line(self):
        panel = self.present()
        panel.select_line(0)
        panel.step(2)
        self.game.load_document(chess.Board())
        self.game.white_time = 50
        self.game.black_time = 75
        self.assertIsNone(self.game.variation_preview)
        panel.select_line(0)
        self.assertIsNone(self.game.variation_preview)
        panel.refresh_preview()
        self.assertEqual(panel.lines, [])
        self.assertEqual(panel.line_view.toPlainText(), '')
        panel.return_to_current()
        self.assertEqual((self.game.white_time, self.game.black_time), (50, 75))
        self.assertEqual(self.game.board.fen(), chess.STARTING_FEN)

    def test_external_live_mutation_and_termination_cannot_be_overwritten(self):
        g = self.game
        panel = self.present()
        panel.select_line(0)
        g.board.push_uci('d2d4')
        g.white_time = 30
        panel.step(1)
        self.assertIsNone(g.variation_preview)
        self.assertEqual(g.board.peek().uci(), 'd2d4')
        self.assertEqual(g.white_time, 30)
        panel = self.present(self.line(('d7d5',)))
        panel.select_line(0)
        g.game_over, g.game_started = True, False
        g.result_text = 'White resigned'
        panel.refresh_preview()
        self.assertIsNone(g.variation_preview)
        self.assertTrue(g.game_over)
        self.assertEqual(g.result_text, 'White resigned')

    def test_live_analysis_refresh_does_not_replace_selected_preview(self):
        panel = self.present()
        panel.select_line(0)
        panel.step(1)
        preview = self.game.preview_board.fen()
        self.present(self.line(('d2d4', 'd7d5'), -125))
        self.assertIn('-1.25', panel.line_view.toPlainText())
        self.assertEqual(self.game.preview_board.fen(), preview)
        panel.select_line(0)
        panel.step(1)
        self.assertEqual(self.game.preview_board.peek().uci(), 'd2d4')

    def test_stale_background_result_is_discarded_even_after_identical_fen_load(self):
        g = self.game
        entered, release = threading.Event(), threading.Event()
        result = self.line()
        def analyse(_, **options):
            entered.set()
            release.wait(5)
            return result
        g.analysis_engine = Mock(analyse_variations=analyse)
        g.analysis_enabled = True
        g.request_analysis()
        try:
            self.assertTrue(entered.wait(2))
            g.load_document(chess.Board())
        finally:
            release.set()
        deadline = time.monotonic()+3
        while g.analysis_busy and time.monotonic()<deadline:
            QTest.qWait(10)
        self.assertFalse(g.analysis_busy)
        self.assertIsNone(g.engine_output)

    def test_full_pv_black_numbering_and_candidate_selection(self):
        g = self.game
        g.load_document(chess.Board('rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 17'))
        first, second = self.line(('e7e5', 'g1f3')), self.line(('c7c5', 'g1f3'), -25)
        panel = self.present(first)
        panel.present(g.board.fen(), (first, second), g.analysis_position_token())
        self.assertIn('17... e5 18. Nf3', panel.line_view.toPlainText())
        self.assertEqual(len(panel.lines), 2)
        panel.select_line(1)
        panel.step(1)
        self.assertEqual(g.preview_board.peek().uci(), 'c7c5')
        self.assertIn('Variation 2', g.preview_description)

    def test_keyboard_navigation_and_escape_on_main_board(self):
        panel = self.present()
        panel.select_line(0)
        self.window.activateWindow()
        self.widget.setFocus()
        self.qt.processEvents()
        QTest.keyClick(self.widget, Qt.Key.Key_Right)
        self.assertEqual(self.game.variation_preview['index'], 1)
        QTest.keyClick(self.widget, Qt.Key.Key_Left)
        self.assertEqual(self.game.variation_preview['index'], 0)
        QTest.keyClick(self.widget, Qt.Key.Key_Escape)
        self.assertIsNone(self.game.variation_preview)

    def test_invalid_pv_truncates_and_special_moves_use_legal_copies(self):
        for fen, uci in (('r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1', 'e1g1'),
                         ('4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1', 'e5d6'),
                         ('7k/P7/8/8/8/8/8/7K w - - 0 1', 'a7a8n')):
            self.game.load_document(chess.Board(fen))
            panel = self.present(self.line((uci, 'a1a8')))
            panel.select_line(0)
            panel.step(1)
            expected = chess.Board(fen)
            expected.push_uci(uci)
            self.assertEqual(self.game.preview_board.fen(), expected.fen())
            self.assertEqual(self.game.board.fen(), chess.Board(fen).fen())
            self.assertEqual(len(panel.lines[0][1]), 1)
            panel.return_to_current()

    def test_click_exact_move_and_highlight_navigation(self):
        panel = self.present()
        self.game.analysis_engine = Mock()
        self.window.toggle_analysis(True)
        start, end = panel.line_view.move_spans[0][2]
        cursor = panel.line_view.textCursor()
        cursor.setPosition(start + 1)
        point = panel.line_view.cursorRect(cursor).center()
        QTest.mouseClick(panel.line_view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self.assertFalse(self.game.analysis_enabled)
        self.game.analysis_engine.stop_search.assert_called_once()
        self.assertFalse(self.window.analysis_action.isChecked())
        self.assertEqual(self.window.analysis_button.text(), 'Start analysis')
        self.assertEqual(self.game.variation_preview['index'], 3)
        self.assertEqual(self.game.preview_board.peek().uci(), 'g1f3')
        selections = panel.line_view.extraSelections()
        self.assertEqual(selections[0].cursor.selectedText(), 'Nf3')
        panel.step(-1)
        selections = panel.line_view.extraSelections()
        self.assertEqual(selections[0].cursor.selectedText(), 'e5')
        panel.return_to_current()
        self.assertEqual(panel.line_view.extraSelections(), [])

    def test_analysis_independent_of_play_engine_and_options_persist(self):
        g = self.game
        panel = self.window.engine_panel
        panel.options['multipv'].setValue(2)
        panel.options['depth'].setValue(12)
        self.assertEqual(settings.load_config()['analysis_options']['multipv'], 2)
        g.engine_manager.engine = Mock()
        g.engine_manager.thinking = True
        g.engine_enabled = False
        g.analysis_engine = Mock()
        g.analysis_engine.analyse_variations.return_value = (self.line(), self.line(('d2d4',)))
        g.analysis_enabled = True
        g.request_analysis()
        deadline = time.monotonic() + 3
        while g.analysis_busy and time.monotonic() < deadline:
            QTest.qWait(10)
        g.analysis_engine.analyse_variations.assert_called_once()
        self.assertEqual(g.analysis_engine.analyse_variations.call_args.kwargs['depth'], 12)
        g.engine_manager.engine.analyse.assert_not_called()
        self.window.tick()
        self.assertEqual(len(panel.lines), 2)

    def test_material_panel_follows_variation_and_return(self):
        panel = self.present(self.line(('e2e4', 'd7d5', 'e4d5')))
        panel.select_move(0, 3)
        self.window.tick()
        self.assertIn('\u265f', self.window.captured_white.text())
        self.assertEqual('', self.window.captured_black.text())
        self.assertEqual(self.window.material_balance.text(), '+1')
        panel.return_to_current()
        self.window.tick()
        self.assertEqual(self.window.material_balance.text(), '0')
        self.assertEqual(self.window.captured_white.text(), '')

    def test_double_click_move_opens_variations_popup_and_navigates(self):
        w, g = self.window, self.game
        for uci in ('e2e4', 'e7e5'):
            g.board.push_uci(uci)
        g.game_over = True
        w.refresh_moves()
        self.qt.processEvents()

        after_fen = g.history_position().at_ply(1).legacy_board.fen()
        before_fen = g.history_position().at_ply(0).legacy_board.fen()

        def fake_analyse(history, **_kwargs):
            fen = history.final_fen
            if fen == after_fen:
                return (
                    EngineEvaluation(fen, EngineScore(centipawns=-45), 16,
                                     pv=tuple(rules.owned_move(chess.Move.from_uci(m)) for m in ('e7e5', 'g1f3', 'b8c6'))),
                    EngineEvaluation(fen, EngineScore(centipawns=-25), 15,
                                     pv=tuple(rules.owned_move(chess.Move.from_uci(m)) for m in ('c7c5', 'g1f3'))),
                )
            return (
                EngineEvaluation(fen, EngineScore(centipawns=30), 17,
                                 pv=tuple(rules.owned_move(chess.Move.from_uci(m)) for m in ('d2d4', 'd7d5', 'c2c4'))),
            )

        g.analysis_engine = Mock()
        g.analysis_engine.analyse_variations.side_effect = fake_analyse

        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication

        def dclick_cell(row, col):
            pos = w.moves.visualItemRect(w.moves.item(row, col)).center()
            gpos = w.moves.viewport().mapToGlobal(pos)
            for etype, buttons in (
                (QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
                (QEvent.Type.MouseButtonDblClick, Qt.MouseButton.LeftButton),
                (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
            ):
                QApplication.sendEvent(
                    w.moves.viewport(),
                    QMouseEvent(etype, pos, gpos, Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier),
                )

        # Double-clicking the move number column does not open the variations popup
        dclick_cell(0, 0)
        self.qt.processEvents()
        self.assertIsNone(w.move_variations_dialog)

        # Real mouse double-clicking on 1. e4 opens alternatives before 1. e4 by default
        dclick_cell(0, 1)
        deadline = time.monotonic() + 2
        while g._move_variations_result is None and time.monotonic() < deadline:
            QTest.qWait(10)
        w.tick()

        dlg = w.move_variations_dialog
        self.assertIsNotNone(dlg)
        self.assertTrue(dlg.isVisible())
        board_center_x = w.board_widget.mapToGlobal(w.board_widget.rect().center()).x()
        self.assertGreaterEqual(dlg.x(), board_center_x)
        avail = w.screen().availableGeometry()
        self.assertGreaterEqual(dlg.x(), avail.left())
        self.assertLessEqual(dlg.x() + dlg.width(), avail.right() + 1)
        self.assertIn('Alternatives to 1. e4', dlg.title_label.text())
        self.assertEqual(g.board.fen(), before_fen)
        self.assertEqual(len(dlg.lines), 1)
        self.assertIn('1. d4', dlg.variation_view.toPlainText())

        # Step through the alternative variation with >, >>, <, and return button
        dlg.next_btn.click()
        self.assertIsNotNone(g.variation_preview)
        self.assertEqual(g.variation_preview['index'], 1)
        self.assertEqual(g.preview_board.peek().uci(), 'd2d4')
        dlg.last_btn.click()
        self.assertEqual(g.variation_preview['index'], 3)
        self.assertEqual(g.preview_board.peek().uci(), 'c2c4')
        dlg.prev_btn.click()
        self.assertEqual(g.variation_preview['index'], 2)
        self.assertEqual(g.preview_board.peek().uci(), 'd7d5')
        dlg.return_btn.click()
        self.assertIsNone(g.variation_preview)

        # Switching to After move analyses continuations after 1. e4
        dlg.after_button.click()
        deadline = time.monotonic() + 2
        while g._move_variations_result is None and time.monotonic() < deadline:
            QTest.qWait(10)
        w.tick()
        self.assertIn('Continuations after 1. e4', dlg.title_label.text())
        self.assertEqual(g.board.fen(), after_fen)
        self.assertEqual(len(dlg.lines), 2)
        self.assertIn('\n\n', dlg.variation_view.toPlainText())
        self.assertIn('1... e5', dlg.variation_view.toPlainText())
        self.assertIn('1... c5', dlg.variation_view.toPlainText())

        # Clicking directly on a move number inside a variation navigates to that move
        num_start = dlg.variation_view.click_spans[0][1][0]
        cursor = dlg.variation_view.textCursor()
        cursor.setPosition(num_start + 1)
        point = dlg.variation_view.cursorRect(cursor).center()
        QTest.mouseClick(dlg.variation_view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self.assertIsNotNone(g.variation_preview)
        self.assertEqual(g.variation_preview['index'], 2)
        self.assertEqual(g.preview_board.peek().uci(), 'g1f3')
        dlg.close()

        # Live Lichess games block opening the variations popup
        g.online_session = Mock(active=True)
        w.move_variations_dialog = None
        w.open_move_variations(0, 1)
        self.assertIsNone(w.move_variations_dialog)

    def test_variation_preview_allows_board_experimentation_and_stepping(self):
        w, g = self.window, self.game
        g.board.push_uci('e2e4')
        g.board.push_uci('e7e5')
        g.game_started = True
        g.clock_paused = True
        w.refresh_moves()
        g.white_time, g.black_time = 150, 140
        before_fen = g.history_position().at_ply(0).legacy_board.fen()

        g.analysis_engine = Mock()
        g.analysis_engine.analyse_variations.return_value = (
            EngineEvaluation(before_fen, EngineScore(centipawns=30), 17,
                             pv=tuple(rules.owned_move(chess.Move.from_uci(m)) for m in ('d2d4', 'd7d5', 'c2c4'))),
        )
        w.open_move_variations(0, 1)
        deadline = time.monotonic() + 2
        while g._move_variations_result is None and time.monotonic() < deadline:
            QTest.qWait(10)
        w.tick()

        dlg = w.move_variations_dialog
        dlg.next_btn.click()  # Preview after 1. d4 (Black to move)
        self.assertEqual(g.display_board.peek().uci(), 'd2d4')
        self.assertEqual(len(g.board.move_stack), 0)

        # Click pieces directly on the 3D/2D board to make two-sided experimental moves (1... c5 2. Nf3)
        self.widget.makeCurrent()
        with patch.object(g, 'play_game_sound'):
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=fixture.DesktopTests.screen(self, chess.C7))
            self.assertEqual(g.selected, chess.C7)
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=fixture.DesktopTests.screen(self, chess.C5))
        self.assertEqual(g.display_board.peek().uci(), 'c7c5')

        with patch.object(g, 'play_game_sound'):
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=fixture.DesktopTests.screen(self, chess.G1))
            self.assertEqual(g.selected, chess.G1)
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=fixture.DesktopTests.screen(self, chess.F3))
        self.assertEqual(g.display_board.peek().uci(), 'g1f3')
        w.tick()

        self.assertIn('Exploring (+2 moves)', g.preview_description)
        self.assertEqual(len(g.board.move_stack), 0)
        self.assertTrue(dlg.prev_btn.isEnabled())
        self.assertFalse(dlg.next_btn.isEnabled())

        # Step backwards and forwards through the experimental side-line, then back into the engine line
        dlg.prev_btn.click()
        self.assertEqual(g.display_board.peek().uci(), 'c7c5')
        self.assertTrue(dlg.next_btn.isEnabled())
        dlg.next_btn.click()
        self.assertEqual(g.display_board.peek().uci(), 'g1f3')
        dlg.prev_btn.click()
        dlg.prev_btn.click()
        self.assertEqual(g.display_board.peek().uci(), 'd2d4')
        self.assertIn('Move 1/3', g.preview_description)
        self.assertTrue(dlg.next_btn.isEnabled())
        dlg.next_btn.click()
        self.assertEqual(g.display_board.peek().uci(), 'd7d5')

        # Returning to the move restores live board & clocks untouched
        dlg.return_btn.click()
        self.assertIsNone(g.variation_preview)
        self.assertEqual(g.display_board.fen(), before_fen)
        self.assertEqual((g.white_time, g.black_time), (150, 140))
        dlg.close()

    def test_board_move_with_variations_dialog_open_keeps_variations(self):
        w, g = self.window, self.game
        g.board.push_uci('e2e4')
        g.board.push_uci('e7e5')
        g.game_started = True
        g.clock_paused = True
        w.refresh_moves()
        before_fen = g.history_position().at_ply(0).legacy_board.fen()

        evals = (
            EngineEvaluation(before_fen, EngineScore(centipawns=30), 17,
                             pv=tuple(rules.owned_move(chess.Move.from_uci(m)) for m in ('d2d4', 'd7d5'))),
            EngineEvaluation(before_fen, EngineScore(centipawns=20), 16,
                             pv=tuple(rules.owned_move(chess.Move.from_uci(m)) for m in ('c2c4', 'e7e5'))),
        )
        g.analysis_engine = Mock()
        g.analysis_engine.analyse_variations.return_value = evals

        w.open_move_variations(0, 1)
        deadline = time.monotonic() + 2
        while g._move_variations_result is None and time.monotonic() < deadline:
            QTest.qWait(10)

        # Making a move on the board before variations finish presenting still keeps them once presented
        self.widget.makeCurrent()
        with patch.object(g, 'play_game_sound'):
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=fixture.DesktopTests.screen(self, chess.C2))
            self.assertEqual(g.selected, chess.C2)
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=fixture.DesktopTests.screen(self, chess.C4))
        w.tick()
        dlg = w.move_variations_dialog
        self.assertEqual(g.board.fen(), before_fen)
        self.assertEqual(g.display_board.peek().uci(), 'c2c4')
        self.assertEqual(len(dlg.lines), 2)
        self.assertIn('1. d4', dlg.variation_view.toPlainText())
        self.assertIn('1. c4', dlg.variation_view.toPlainText())

        # Stepping back via << clears standalone experiment cleanly while preserving variations
        dlg.first_btn.click()
        self.assertIsNone(g.variation_preview)
        self.assertEqual(g.display_board.fen(), before_fen)
        self.assertEqual(len(dlg.lines), 2)

        # Play two-sided board moves directly after variations are already shown (without clicking a variation)
        with patch.object(g, 'play_game_sound'):
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=fixture.DesktopTests.screen(self, chess.D2))
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=fixture.DesktopTests.screen(self, chess.D4))
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=fixture.DesktopTests.screen(self, chess.D7))
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=fixture.DesktopTests.screen(self, chess.D5))
        w.tick()
        self.assertEqual(g.board.fen(), before_fen)
        self.assertEqual(g.display_board.peek().uci(), 'd7d5')
        self.assertIn('Variation Preview — Exploring (+2 moves)', g.preview_description)
        self.assertEqual(len(dlg.lines), 2)
        self.assertIn('1. d4', dlg.variation_view.toPlainText())
        self.assertIn('1. c4', dlg.variation_view.toPlainText())

        # Stepping < twice returns to g.variation_preview is None and preserves variations
        dlg.prev_btn.click()
        dlg.prev_btn.click()
        self.assertIsNone(g.variation_preview)
        self.assertEqual(g.display_board.fen(), before_fen)
        self.assertEqual(len(dlg.lines), 2)

        # Play a board move, then click Variation 1 in the popup cleanly
        with patch.object(g, 'play_game_sound'):
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=fixture.DesktopTests.screen(self, chess.G1))
            QTest.mouseClick(self.widget, Qt.MouseButton.LeftButton, pos=fixture.DesktopTests.screen(self, chess.F3))
        w.tick()
        self.assertEqual(len(dlg.lines), 2)
        dlg.select_move(0, 1)
        self.assertIsNotNone(g.variation_preview)
        self.assertEqual(g.variation_preview['number'], 1)
        self.assertEqual(g.display_board.peek().uci(), 'd2d4')
        dlg.close()

    def test_analysis_runs_once_per_position_and_releases_engine_when_disabled(self):
        w, g = self.window, self.game
        mock_engine = Mock()
        mock_engine.analyse_variations.return_value = (self.line(),)
        g.analysis_engine = mock_engine
        w.toggle_analysis(True, open_window=False)
        g.analysis_stamp = time.perf_counter() - 5.0
        w.tick()
        deadline = time.monotonic() + 2
        while g.analysis_busy and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertEqual(mock_engine.analyse_variations.call_count, 1)

        # Idle ticks after cooldown must NOT re-run analysis on the same position.
        for _ in range(5):
            g.analysis_stamp = time.perf_counter() - 5.0
            w.tick()
        QTest.qWait(30)
        self.assertEqual(mock_engine.analyse_variations.call_count, 1)

        # Playing a move triggers one fresh search for the new position.
        g.board.push_uci('e2e4')
        mock_engine.analyse_variations.return_value = (self.line(('e7e5',), score=-10),)
        w.tick()
        g.analysis_stamp = time.perf_counter() - 5.0
        w.tick()
        deadline = time.monotonic() + 2
        while g.analysis_busy and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertEqual(mock_engine.analyse_variations.call_count, 2)

        # Disabling analysis releases and quits the analysis engine when variations dialog is closed.
        w.toggle_analysis(False)
        deadline = time.monotonic() + 2
        while g.analysis_engine is not None and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertIsNone(g.analysis_engine)
        mock_engine.quit.assert_called_once()

    def test_position_evaluator_skipped_when_evaluation_ui_hidden(self):
        w, g = self.window, self.game
        w.engine_panel.close()
        if w.static_evaluation_action.isChecked():
            w.static_evaluation_action.trigger()
        if w.eval_bar_action.isChecked():
            w.eval_bar_action.trigger()
        g.position_evaluator.request.reset_mock()

        g.board.push_uci('e2e4')
        w.refresh_moves()
        w.poll_position_evaluation()
        g.position_evaluator.request.assert_not_called()

        w.eval_bar_action.trigger()
        g.position_evaluator.request.assert_called_once()
        self.assertEqual(g.position_evaluator.request.call_args.args[0].final_fen, g.board.fen())

    def test_idle_tick_skips_redundant_board_repaints_and_adapts_timer(self):
        w = self.window
        w.timer.start(16)
        self.addCleanup(w.timer.stop)
        w.tick()
        self.assertEqual(w.timer.interval(), 120)
        with patch.object(self.widget, 'update') as update_mock:
            for _ in range(5):
                w.tick()
        update_mock.assert_not_called()

    def test_engine_analysis_opens_after_lichess_release_even_if_previously_enabled(self):
        from otb_chess.services.lichess import LichessGameSession
        w, g = self.window, self.game
        w.toggle_analysis(True, open_window=True)
        self.assertTrue(g.analysis_enabled)
        self.assertTrue(w.engine_panel.isVisible())

        g.online_session = LichessGameSession(game_id="abc123", my_color=True, status="started")
        w._enforce_lichess_fair_play_lock()
        self.assertFalse(w.engine_panel.isVisible())
        self.assertFalse(w.analysis_action.isEnabled())

        g.online_session.status = "resign"
        g.game_over = True
        w._release_lichess_fair_play_lock()
        self.assertTrue(w.analysis_action.isEnabled())
        self.assertFalse(w.engine_panel.isVisible())

        # Clicking Engine > Engine Analysis while panel is closed must open it (not toggle analysis off).
        w.analysis_action.trigger()
        self.assertTrue(g.analysis_enabled)
        self.assertTrue(w.engine_panel.isVisible())

    def test_move_navigation_uses_cached_move_list_without_recomputing_sacrifices(self):
        from otb_chess.core.documents import read_pgn
        w, g = self.window, self.game
        pgn = (
            '[Event "Post Lichess"]\n[Result "1-0"]\n\n'
            '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 6. Re1 b5 '
            '7. Bb3 d6 8. c3 O-O 9. h3 Na5 10. Bc2 c5 11. d4 Qc7 1-0\n'
        )
        doc = read_pgn(pgn)[0]
        g.load_document(doc.history, doc)
        g.game_over = True
        w.refresh_moves()

        with patch('otb_chess.ui.analysis_controller.is_piece_sacrifice') as sac_mock:
            for ply in (10, 9, 8, 7, 15, 22):
                g.navigate_to_ply(ply)
                w.tick()
            sac_mock.assert_not_called()

    def test_drawn_endgame_tail_keeps_turning_point_save_and_suppresses_routine_greats(self):
        from otb_chess.chess_backend.position import ChessPosition
        from otb_chess.core.documents import read_pgn
        w, g = self.window, self.game
        pgn = (
            '[Event "Drawn Endgame"]\n'
            '[SetUp "1"]\n'
            '[FEN "5K2/4RP2/8/5k2/5P2/2r5/8/8 w - - 2 90"]\n'
            '[Result "1/2-1/2"]\n\n'
            '90. Ke8 Rc8+ 91. Kd7 Ra8 92. Re8 Ra7+ 93. Kd8 Ra8+ 94. Ke7 Ra7+ '
            '95. Kf8 Kf6 96. Kg8 Rxf7 97. Rf8 Rxf8+ 98. Kxf8 Ke6 99. Kg7 Kf5 '
            '100. Kh6 Kf6 101. Kh5 Kf7 102. Kg5 Kg7 103. f5 Kf7 104. f6 Kf8 '
            '105. Kg6 Kg8 106. Kf5 Kf8 107. Ke6 Ke8 1/2-1/2\n'
        )
        doc = read_pgn(pgn)[0]
        g.load_document(doc.history, doc)
        g.game_over = True

        root_fen = doc.history.root_fen
        pos = ChessPosition(root_fen)
        keys = [(root_fen, pos.moves)]
        moves_list = []
        for mv in doc.history.moves:
            owned = rules.owned_move(mv)
            moves_list.append(owned)
            pos.apply(owned)
            keys.append((root_fen, pos.moves))

        # Ply 1 (90. Ke8): White misses +8.36 win (best Kg8) -> +0.10
        # Ply 2 (90... Rc8+): Black finds ONLY saving move (+0.10 -> 0.00, 2nd +61.18) -> GREAT (!)
        # Plies 3..36 (drawn R+2P vs R -> R+P vs R -> K+P vs K): every Black move has 0.00 vs +70.00 -> NO (!)
        for idx, key in enumerate(keys):
            if idx == 0:
                score = EngineScore(centipawns=836)
                best = rules.owned_move(chess.Move.from_uci("f8g8"))
                second = EngineScore(centipawns=822)
            elif idx == 1:
                score = EngineScore(centipawns=10)
                best = moves_list[1]  # 90... Rc8+
                second = EngineScore(centipawns=6118)
            elif idx < len(moves_list):
                score = EngineScore(centipawns=0)
                best = moves_list[idx]
                second = EngineScore(centipawns=7000) if idx % 2 == 1 else EngineScore(centipawns=0)
            else:
                score = EngineScore(centipawns=0)
                best = None
                second = None
            w._record_stockfish_score(
                key, score, 16, best_move=best, second_best_score=second, has_multipv=True,
            )

        w.refresh_moves()
        summary = w._game_summary
        self.assertIsNotNone(summary)
        # 90. Ke8 is a Miss (✖), 90... Rc8+ is the sole Great move (!); all drawn-endgame follow-ups are clean
        self.assertEqual(w.moves.item(0, 1).text(), "Ke8 ✖")
        self.assertEqual(w.moves.item(0, 2).text(), "Rc8+ !")
        self.assertEqual(summary.white.great, 0)
        self.assertEqual(summary.black.great, 1)
        self.assertEqual(summary.black.plies_by_symbol["!"], (2,))
        # Verify none of 92... Ra7+, 95... Kf6, 96... Rxf7, 97... Rxf8+, 99... Kf5, 105... Kg8, 107... Ke8 got !
        for row_idx in range(1, w.moves.rowCount()):
            b_item = w.moves.item(row_idx, 2)
            if b_item is not None:
                self.assertNotIn("!", b_item.text(), f"Unexpected ! on row {row_idx}: {b_item.text()}")

    def test_copying_engine_variation_on_board_highlights_and_reloads_on_deviation(self):
        from PySide6.QtGui import QColor
        w, g = self.window, self.game
        g.start_game()
        g.clock_paused = True

        source = g.board.fen()
        evals = (
            self.line(('e2e4', 'e7e5', 'g1f3', 'b8c6'), score=35),
            self.line(('e2e4', 'e7e5', 'f1c4', 'g8f6'), score=25),
        )
        mock_engine = Mock()
        def fake_analyse(history, **_kwargs):
            if not history.moves:
                return (
                    EngineEvaluation(
                        history.final_fen, EngineScore(centipawns=35), 18,
                        pv=tuple(rules.owned_move(chess.Move.from_uci(m)) for m in ('e2e4', 'e7e5', 'g1f3', 'b8c6')),
                    ),
                    EngineEvaluation(
                        history.final_fen, EngineScore(centipawns=25), 18,
                        pv=tuple(rules.owned_move(chess.Move.from_uci(m)) for m in ('e2e4', 'e7e5', 'f1c4', 'g8f6')),
                    ),
                )
            return (
                EngineEvaluation(
                    history.final_fen, EngineScore(centipawns=-10), 14,
                    pv=tuple(rules.owned_move(chess.Move.from_uci(m)) for m in ('e5d4', 'f3d4')),
                ),
            )
        mock_engine.analyse_variations.side_effect = fake_analyse
        g.analysis_engine = mock_engine

        # Case 1: analysis_enabled = True, Engine panel visible
        w.toggle_analysis(True, open_window=True)
        g.analysis_stamp = time.perf_counter() - 5.0
        w.tick()
        deadline = time.monotonic() + 2
        while g.analysis_busy and time.monotonic() < deadline:
            QTest.qWait(10)
        w.tick()
        panel = w.engine_panel
        self.assertTrue(panel.isVisible())
        original_metrics = w.engine_metrics.text()
        original_lines_text = panel.line_view.toPlainText()
        original_best_text = panel.best_view.toPlainText()
        self.assertIn('1. e4 e5 2. Nf3 Nc6', original_lines_text)
        self.assertIn('1. e4 e5 2. Bc4 Nf6', original_lines_text)
        baseline_calls = mock_engine.analyse_variations.call_count

        # Play 1. e4 and 1... e5 directly on the board
        with patch.object(g, 'play_game_sound'):
            self.assertTrue(g.try_move(chess.E2, chess.E4))
            self.assertTrue(g.try_move(chess.E7, chess.E5))
        g.analysis_stamp = time.perf_counter() - 5.0
        w.tick()
        QTest.qWait(30)

        self.assertTrue(panel.is_following_variation())
        self.assertEqual(mock_engine.analyse_variations.call_count, baseline_calls)
        self.assertEqual(panel.line_view.toPlainText(), original_lines_text)
        self.assertEqual(panel.best_view.toPlainText(), original_best_text)
        self.assertEqual(w.engine_metrics.text(), original_metrics)

        # Both matching lines have ply 1 (e4, soft amber) and ply 2 (e5, solid #d5944a) highlighted
        sels = panel.line_view.extraSelections()
        self.assertEqual(len(sels), 4)
        self.assertEqual([s.cursor.selectedText() for s in sels], ['e4', 'e5', 'e4', 'e5'])
        self.assertEqual(sels[0].format.background().color(), QColor(213, 148, 74, 90))
        self.assertEqual(sels[1].format.background().color(), QColor('#d5944a'))
        self.assertEqual(sels[1].format.foreground().color(), QColor('#161a20'))

        # Click a move in the Engine panel mid-follow to preview, then Return to follow-along
        panel.select_line(0)
        g.step_variation(3)
        panel.refresh_preview()
        self.assertIsNotNone(g.variation_preview)
        self.assertEqual(g.preview_board.peek().uci(), 'g1f3')
        panel.return_to_current()
        self.assertIsNone(g.variation_preview)
        self.assertEqual(g.board.peek().uci(), 'e7e5')
        self.assertTrue(panel.is_following_variation())
        self.assertEqual(len(panel.line_view.extraSelections()), 4)
        self.assertTrue(g.analysis_enabled)

        # Play 2. Bc4 -> narrows highlighting to only line 2 (3 highlighted moves) without re-analysing
        with patch.object(g, 'play_game_sound'):
            self.assertTrue(g.try_move(chess.F1, chess.C4))
        g.analysis_stamp = time.perf_counter() - 5.0
        w.tick()
        QTest.qWait(30)
        self.assertEqual(mock_engine.analyse_variations.call_count, baseline_calls)
        sels = panel.line_view.extraSelections()
        self.assertEqual([s.cursor.selectedText() for s in sels], ['e4', 'e5', 'Bc4'])
        self.assertEqual(sels[-1].format.background().color(), QColor('#d5944a'))

        # Step back via < to ply 2 (e5), then to anchor (ply 0) -> lines preserved, highlights cleared at anchor
        w.navigate_history('<')
        w.tick()
        self.assertEqual([s.cursor.selectedText() for s in panel.line_view.extraSelections()], ['e4', 'e5', 'e4', 'e5'])
        w.navigate_history('<')
        w.navigate_history('<')
        w.tick()
        self.assertFalse(panel.is_following_variation())
        self.assertTrue(panel.is_preserving_variations())
        self.assertEqual(panel.line_view.extraSelections(), [])
        self.assertEqual(panel.line_view.toPlainText(), original_lines_text)

        # Copy 1. e4 e5 again, then deviate with 2. d4 -> clears old lines & triggers fresh analysis
        with patch.object(g, 'play_game_sound'):
            self.assertTrue(g.try_move(chess.E2, chess.E4))
            self.assertTrue(g.try_move(chess.E7, chess.E5))
            self.assertTrue(g.try_move(chess.D2, chess.D4))
        w.tick()
        deadline = time.monotonic() + 2
        while g.analysis_busy and time.monotonic() < deadline:
            QTest.qWait(10)
        w.tick()
        self.assertFalse(panel.is_following_variation())
        self.assertFalse(panel.is_preserving_variations())
        self.assertGreater(mock_engine.analyse_variations.call_count, baseline_calls)
        self.assertIn('2... exd4', panel.line_view.toPlainText())
        self.assertNotIn('2. Bc4', panel.line_view.toPlainText())

        # Case 2: analysis_enabled = False ("Analysis paused") with visible variations
        w.toggle_analysis(False)
        g.analysis_engine = mock_engine
        g.reset_board()
        g.start_game()
        g.clock_paused = True
        w.open_engine_analysis()
        source2 = g.board.fen()
        evals2 = (
            self.line(('e2e4', 'e7e5', 'g1f3', 'b8c6'), score=35),
            self.line(('e2e4', 'e7e5', 'f1c4', 'g8f6'), score=25),
        )
        w.show_engine_info(source2, evals2)
        w.tick()
        paused_calls = mock_engine.analyse_variations.call_count

        with patch.object(g, 'play_game_sound'):
            self.assertTrue(g.try_move(chess.E2, chess.E4))
            self.assertTrue(g.try_move(chess.E7, chess.E5))
        w.tick()
        QTest.qWait(30)
        self.assertFalse(g.analysis_enabled)
        self.assertTrue(panel.is_following_variation())
        self.assertEqual(mock_engine.analyse_variations.call_count, paused_calls)
        self.assertEqual([s.cursor.selectedText() for s in panel.line_view.extraSelections()], ['e4', 'e5', 'e4', 'e5'])

        # Deviating with 2. d4 while paused runs a one-shot reload and keeps analysis_enabled = False
        with patch.object(g, 'play_game_sound'):
            self.assertTrue(g.try_move(chess.D2, chess.D4))
        w.tick()
        deadline = time.monotonic() + 2
        while g.analysis_busy and time.monotonic() < deadline:
            QTest.qWait(10)
        w.tick()
        self.assertFalse(g.analysis_enabled)
        self.assertEqual(mock_engine.analyse_variations.call_count, paused_calls + 1)
        self.assertIn('2... exd4', panel.line_view.toPlainText())
        self.assertNotIn('2. Bc4', panel.line_view.toPlainText())
