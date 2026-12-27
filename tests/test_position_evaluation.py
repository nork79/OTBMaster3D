"""Background evaluation scheduling, cancellation and engine lifetime."""
import threading
import time
import unittest
from unittest.mock import Mock, patch

from otb_chess.chess_backend.position import ChessPosition
from otb_chess.engine_state import EngineEvaluation, EngineScore
from otb_chess.services.position_evaluation import (
    AnalysisMoveEvaluator,
    GameReviewEvaluator,
    PositionEvaluator,
    REVIEW_PASS1_DEPTH,
    REVIEW_PASS1_HASH_MB,
    REVIEW_PASS1_SECONDS,
    REVIEW_PASS2_DEPTH,
    REVIEW_PASS2_MULTIPV,
    REVIEW_PASS2_SECONDS,
    _review_threads,
)


class PositionEvaluatorTests(unittest.TestCase):
    def setUp(self):
        self.evaluator = PositionEvaluator()
        self.engine = Mock()
        self.evaluator._engine = self.engine
        self.addCleanup(self.evaluator.close)
        self.history = ChessPosition().history()

    def result(self):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            result = self.evaluator.poll()
            if result is not None:
                return result
            time.sleep(.01)
        self.fail('Background evaluation did not finish')

    def test_search_is_bounded_full_strength_and_not_repeated_for_same_position(self):
        info = EngineEvaluation(self.history.final_fen, EngineScore(centipawns=842))
        self.engine.analyse_variations.return_value = (info,)
        self.evaluator.request(self.history, 1)
        self.assertEqual(self.result(), (1, info, None))
        self.evaluator.request(self.history, 1)
        self.engine.analyse_variations.assert_called_once_with(
            self.history, seconds=2.0, depth=0, multipv=1, threads=1, hash_mb=32)
        self.evaluator.close()
        self.engine.quit.assert_called_once()
        self.assertFalse(self.evaluator._thread.is_alive())

    def test_latest_request_replaces_pending_positions_and_discards_old_score(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        info = EngineEvaluation(self.history.final_fen, EngineScore(centipawns=34))
        def analyse(*args, **kwargs):
            entered.set()
            release.wait(3)
            return (info,)
        self.engine.analyse_variations.side_effect = analyse
        self.evaluator.request(self.history, 1)
        self.assertTrue(entered.wait(2))
        self.evaluator.request(self.history, 2)
        self.evaluator.request(self.history, 3)
        release.set()
        self.assertEqual(self.result(), (3, info, None))
        self.assertEqual(self.engine.analyse_variations.call_count, 2)
        self.assertTrue(self.engine.stop_search.called)

    def test_failed_engine_reports_error_and_quits(self):
        self.engine.analyse_variations.side_effect = RuntimeError('engine exited')
        self.evaluator.request(self.history, 1)
        self.assertEqual(self.result(), (1, None, 'engine exited'))
        self.engine.quit.assert_called_once()

    def test_close_during_search_stops_engine_and_discards_result(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def analyse(*args, **kwargs):
            entered.set()
            release.wait(3)
            return (EngineEvaluation(self.history.final_fen, EngineScore(mate=3)),)
        self.engine.analyse_variations.side_effect = analyse
        self.evaluator.request(self.history, 1)
        self.assertTrue(entered.wait(2))
        self.engine.stop_search.side_effect = release.set
        self.evaluator.close()
        self.assertIsNone(self.evaluator.poll())
        self.engine.quit.assert_called_once()
        self.assertFalse(self.evaluator._thread.is_alive())

    def test_idle_timeout_quits_engine_and_reopens_on_next_request(self):
        ev = PositionEvaluator(idle_timeout=0.05)
        self.addCleanup(ev.close)
        eng1, eng2 = Mock(), Mock()
        info = EngineEvaluation(self.history.final_fen, EngineScore(centipawns=25))
        eng1.analyse_variations.return_value = (info,)
        eng2.analyse_variations.return_value = (info,)
        with patch('otb_chess.services.position_evaluation._open_stockfish_engine', side_effect=[eng1, eng2]):
            ev.request(self.history, 1)
            deadline = time.monotonic() + 2
            while ev.poll() is None and time.monotonic() < deadline:
                time.sleep(.01)
            deadline = time.monotonic() + 2
            while eng1.quit.call_count == 0 and time.monotonic() < deadline:
                time.sleep(.01)
            eng1.quit.assert_called_once()
            ev.request(self.history, 2)
            deadline = time.monotonic() + 2
            while ev.poll() is None and time.monotonic() < deadline:
                time.sleep(.01)
            eng2.analyse_variations.assert_called_once()


class GameReviewEvaluatorTests(unittest.TestCase):
    def setUp(self):
        self.evaluator = GameReviewEvaluator()
        self.engine = Mock()
        self.evaluator._engine = self.engine
        self.addCleanup(self.evaluator.close)

    def test_evaluates_game_plies_and_cancels_when_superseded(self):
        pos0 = ChessPosition()
        h0 = pos0.history()
        pos1 = pos0.copy()
        pos1.apply(next(m for m in pos1.legal_moves() if pos1.uci(m) == 'e2e4'))
        h1 = pos1.history()
        pos2 = pos1.copy()
        pos2.apply(next(m for m in pos2.legal_moves() if pos2.uci(m) == 'e7e5'))
        h2 = pos2.history()

        evals = {
            h0.final_fen: EngineEvaluation(h0.final_fen, EngineScore(centipawns=30), 14),
            h1.final_fen: EngineEvaluation(h1.final_fen, EngineScore(centipawns=25), 14),
            h2.final_fen: EngineEvaluation(h2.final_fen, EngineScore(mate=2), 14),
        }
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        def analyse(history, **kwargs):
            if history.final_fen == h0.final_fen:
                entered.set()
                release.wait(2)
            return (evals[history.final_fen],)

        self.engine.analyse_variations.side_effect = analyse
        items = [((h.root_fen, h.moves), h) for h in (h0, h1, h2)]
        self.evaluator.request_game(('sig1',), items[:2])
        self.assertTrue(entered.wait(2))
        self.evaluator.request_game(('sig2',), items[1:])
        release.set()

        collected = []
        deadline = time.monotonic() + 3
        while len(collected) < 2 and time.monotonic() < deadline:
            collected.extend(self.evaluator.poll_all())
            time.sleep(.01)

        self.assertEqual([item[0] for item in collected], [('sig2',), ('sig2',)])
        self.assertEqual([item[2] for item in collected], [evals[h1.final_fen], evals[h2.final_fen]])

        self.evaluator.close()
        self.engine.quit.assert_called_once()
        self.assertFalse(self.evaluator._thread.is_alive())

    def test_game_review_uses_multipv2_and_populates_second_best_score(self):
        pos = ChessPosition()
        h = pos.history()
        top = EngineEvaluation(h.final_fen, EngineScore(centipawns=180), 14)
        second = EngineEvaluation(h.final_fen, EngineScore(centipawns=20), 14)
        self.engine.analyse_variations.return_value = (second, top)
        self.evaluator.request_game(('sig_mpv',), [((h.root_fen, h.moves), h)])
        collected = []
        deadline = time.monotonic() + 3
        while not collected and time.monotonic() < deadline:
            collected.extend(self.evaluator.poll_all())
            time.sleep(.01)
        self.assertEqual(len(collected), 1)
        self.engine.analyse_variations.assert_called_with(
            h,
            seconds=REVIEW_PASS1_SECONDS,
            depth=REVIEW_PASS1_DEPTH,
            multipv=2,
            threads=_review_threads(),
            hash_mb=REVIEW_PASS1_HASH_MB,
        )
        info = collected[0][2]
        self.assertEqual(info.score, EngineScore(centipawns=180))
        self.assertEqual(info.second_best_score, EngineScore(centipawns=20))

    def test_reverse_order_and_pass2_deep_refinement(self):
        pos0 = ChessPosition()
        h0 = pos0.history()
        pos1 = pos0.copy()
        pos1.apply(next(m for m in pos1.legal_moves() if pos1.uci(m) == 'e2e4'))
        h1 = pos1.history()
        pos2 = pos1.copy()
        pos2.apply(next(m for m in pos2.legal_moves() if pos2.uci(m) == 'e7e5'))
        h2 = pos2.history()

        calls = []
        def analyse(history, **kwargs):
            calls.append((history.final_fen, kwargs.get('depth'), kwargs.get('multipv')))
            if kwargs.get('depth') == REVIEW_PASS2_DEPTH:
                if history.final_fen == h1.final_fen:
                    return (
                        EngineEvaluation(history.final_fen, EngineScore(centipawns=-260), REVIEW_PASS2_DEPTH),
                        EngineEvaluation(history.final_fen, EngineScore(centipawns=-15), REVIEW_PASS2_DEPTH),
                    )
                return (
                    EngineEvaluation(history.final_fen, EngineScore(centipawns=260), REVIEW_PASS2_DEPTH),
                    EngineEvaluation(history.final_fen, EngineScore(centipawns=15), REVIEW_PASS2_DEPTH),
                )
            if history.final_fen == h1.final_fen:
                return (
                    EngineEvaluation(h1.final_fen, EngineScore(centipawns=220), REVIEW_PASS1_DEPTH),
                    EngineEvaluation(h1.final_fen, EngineScore(centipawns=20), REVIEW_PASS1_DEPTH),
                )
            return (
                EngineEvaluation(history.final_fen, EngineScore(centipawns=20), REVIEW_PASS1_DEPTH),
                EngineEvaluation(history.final_fen, EngineScore(centipawns=10), REVIEW_PASS1_DEPTH),
            )

        self.engine.analyse_variations.side_effect = analyse
        items = [((h.root_fen, h.moves), h) for h in (h0, h1, h2)]
        self.evaluator.request_game(('sig_rev',), items, reverse=True, deep_refine=True)

        collected = []
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            collected.extend(self.evaluator.poll_all())
            if len([c for c in calls if c[1] == REVIEW_PASS2_DEPTH]) >= 1 and len(collected) >= 4:
                break
            time.sleep(.01)

        # Pass 1 runs in reverse order (h2, h1, h0)
        pass1_fens = [c[0] for c in calls[:3]]
        self.assertEqual(pass1_fens, [h2.final_fen, h1.final_fen, h0.final_fen])
        # Pass 2 refines turning-point positions at depth=20, MultiPV=3
        pass2_calls = [c for c in calls if c[1] == REVIEW_PASS2_DEPTH]
        self.assertTrue(any(c[0] == h1.final_fen and c[2] == REVIEW_PASS2_MULTIPV for c in pass2_calls))
        h1_pass2 = [info for _, k, info, _ in collected if k == (h1.root_fen, h1.moves) and info.depth == REVIEW_PASS2_DEPTH]
        self.assertTrue(h1_pass2)
        self.assertEqual(h1_pass2[-1].score, EngineScore(centipawns=-260))
        self.assertEqual(h1_pass2[-1].second_best_score, EngineScore(centipawns=-15))

    def test_game_review_idle_timeout_quits_engine(self):
        ev = GameReviewEvaluator(idle_timeout=0.05)
        self.addCleanup(ev.close)
        eng = Mock()
        pos = ChessPosition()
        h = pos.history()
        eng.analyse_variations.return_value = (EngineEvaluation(h.final_fen, EngineScore(centipawns=15), 14),)
        with patch('otb_chess.services.position_evaluation._open_stockfish_engine', return_value=eng):
            ev.request_game(('sig_idle',), [((h.root_fen, h.moves), h)])
            deadline = time.monotonic() + 2
            while not ev.poll_all() and time.monotonic() < deadline:
                time.sleep(.01)
            deadline = time.monotonic() + 2
            while eng.quit.call_count == 0 and time.monotonic() < deadline:
                time.sleep(.01)
            eng.quit.assert_called_once()

    def test_rank_valid_deduplicates_identical_first_pv_moves(self):
        from otb_chess_core import Move
        pos = ChessPosition()
        h = pos.history()
        mv_e4 = Move(12, 28)
        mv_d4 = Move(11, 27)
        results = (
            EngineEvaluation(h.final_fen, EngineScore(centipawns=120), 16, pv=(mv_e4,)),
            EngineEvaluation(h.final_fen, EngineScore(centipawns=100), 15, pv=(mv_e4,)),
            EngineEvaluation(h.final_fen, EngineScore(centipawns=20), 15, pv=(mv_d4,)),
        )
        ranked = GameReviewEvaluator._rank_valid(results, h.final_fen)
        self.assertEqual(ranked.score, EngineScore(centipawns=120))
        self.assertEqual(ranked.second_best_score, EngineScore(centipawns=20))

    def test_refinement_skips_repeated_positions_non_adjacent_swings_and_uses_cached_pass1(self):
        root_fen = "r4r1k/5p1p/8/6Q1/8/8/q5PP/6K1 w - - 0 35"
        pos = ChessPosition(root_fen)
        seq = ["g5f6", "h8g8", "f6g5", "g8h8", "g5f6", "h8g8", "f6g5"]
        items = []
        for idx in range(len(seq) + 1):
            h = pos.history()
            items.append(((h.root_fen, h.moves), h))
            if idx < len(seq):
                pos.apply(ChessPosition.parse_uci(seq[idx]))

        # Every White position has a huge 49% gap; only the FIRST occurrence should enter Pass 2
        pass1 = {
            k: EngineEvaluation(
                h.final_fen,
                EngineScore(centipawns=0),
                REVIEW_PASS1_DEPTH,
                second_best_score=EngineScore(centipawns=-950 if h.final_fen.split()[1] == 'w' else None),
            )
            for k, h in items
        }
        candidates = GameReviewEvaluator._select_refinement_candidates(items, pass1)
        cand_fen4 = [" ".join(h.final_fen.split()[:4]) for _, h in candidates]
        self.assertEqual(len(cand_fen4), len(set(cand_fen4)))
        # Repeated keys (indices >= 4) must not appear
        self.assertNotIn(items[4][0], [k for k, _ in candidates])
        self.assertNotIn(items[6][0], [k for k, _ in candidates])

        # Non-adjacent items (0 and 3) must NOT produce a swing refinement candidate
        non_adj_items = [items[0], items[3]]
        non_adj_pass1 = {
            items[0][0]: EngineEvaluation(items[0][1].final_fen, EngineScore(centipawns=500), 16),
            items[3][0]: EngineEvaluation(items[3][1].final_fen, EngineScore(centipawns=-500), 16),
        }
        self.assertEqual(GameReviewEvaluator._select_refinement_candidates(non_adj_items, non_adj_pass1), [])

        # Cached Pass 1 with empty `items` still runs Pass 2 when deep_refine=True (even for same signature)
        pass2_calls = []

        def analyse(history, **kwargs):
            pass2_calls.append((history.final_fen, kwargs.get('depth')))
            return (
                EngineEvaluation(history.final_fen, EngineScore(centipawns=0), REVIEW_PASS2_DEPTH),
                EngineEvaluation(history.final_fen, EngineScore(centipawns=-960), REVIEW_PASS2_DEPTH),
            )

        self.engine.analyse_variations.side_effect = analyse
        self.evaluator.request_game(('sig_cached',), [], reverse=True, deep_refine=True, all_items=items[:2], cached_pass1=pass1)
        collected = []
        deadline = time.monotonic() + 3
        while not collected and time.monotonic() < deadline:
            collected.extend(self.evaluator.poll_all())
            time.sleep(.01)
        self.assertTrue(any(d == REVIEW_PASS2_DEPTH for _, d in pass2_calls))
        self.assertTrue(collected)

    def test_refinement_skips_garbage_time_mate_flip_and_rescues_shallow_eval(self):
        pos = ChessPosition()
        items = []
        seq = ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6"]
        for idx in range(len(seq) + 1):
            h = pos.history()
            items.append(((h.root_fen, h.moves), h))
            if idx < len(seq):
                pos.apply(ChessPosition.parse_uci(seq[idx]))

        # items[0]: shallow depth=8 eval=-200 with no second_best_score (MUST be rescued)
        # items[1]->items[2]: middlegame swing +30 -> -200 (White perspective) (MUST be selected)
        # items[3], items[4]: quiet equal/decisive buffer
        # items[5]->items[6]: decisive -950 -> M-3 garbage-time mate flip (must NOT be selected)
        pass1 = {
            items[0][0]: EngineEvaluation(items[0][1].final_fen, EngineScore(centipawns=-200), 8),
            items[1][0]: EngineEvaluation(items[1][1].final_fen, EngineScore(centipawns=30), 16),
            items[2][0]: EngineEvaluation(items[2][1].final_fen, EngineScore(centipawns=-200), 16),
            items[3][0]: EngineEvaluation(items[3][1].final_fen, EngineScore(centipawns=-200), 16),
            items[4][0]: EngineEvaluation(items[4][1].final_fen, EngineScore(centipawns=-950), 16),
            items[5][0]: EngineEvaluation(items[5][1].final_fen, EngineScore(centipawns=-950), 16),
            items[6][0]: EngineEvaluation(items[6][1].final_fen, EngineScore(mate=-3), 16),
        }
        candidates = GameReviewEvaluator._select_refinement_candidates(items, pass1)
        cand_keys = {k for k, _ in candidates}
        self.assertIn(items[0][0], cand_keys)
        self.assertIn(items[1][0], cand_keys)
        self.assertIn(items[2][0], cand_keys)
        self.assertNotIn(items[5][0], cand_keys)
        self.assertNotIn(items[6][0], cand_keys)

    def test_refinement_skips_elementary_kp_vs_k_endgame_gap_positions(self):
        kp_pos = ChessPosition("5k2/8/5PK1/8/8/8/8/8 b - - 0 105")
        kp_hist = kp_pos.history()
        kp_key = (kp_hist.root_fen, kp_hist.moves)

        mid_pos = ChessPosition()
        mid_hist = mid_pos.history()
        mid_key = (mid_hist.root_fen, mid_hist.moves)

        items = [(mid_key, mid_hist), (kp_key, kp_hist)]
        pass1 = {
            mid_key: EngineEvaluation(
                mid_hist.final_fen,
                EngineScore(centipawns=180),
                16,
                second_best_score=EngineScore(centipawns=0),
            ),
            kp_key: EngineEvaluation(
                kp_hist.final_fen,
                EngineScore(centipawns=0),
                16,
                second_best_score=EngineScore(centipawns=9000),
            ),
        }
        candidates = GameReviewEvaluator._select_refinement_candidates(items, pass1)
        cand_keys = {k for k, _ in candidates}
        self.assertIn(mid_key, cand_keys)
        self.assertNotIn(kp_key, cand_keys)


class AnalysisMoveEvaluatorTests(unittest.TestCase):
    def setUp(self):
        self.evaluator = AnalysisMoveEvaluator()
        self.engine = Mock()
        self.evaluator._engine = self.engine
        self.addCleanup(self.evaluator.close)

    def test_evaluates_before_and_after_with_multipv2_and_cancels_superseded(self):
        pos0 = ChessPosition()
        h0 = pos0.history()
        pos1 = pos0.copy()
        pos1.apply(next(m for m in pos1.legal_moves() if pos1.uci(m) == 'e2e4'))
        h1 = pos1.history()
        pos2 = pos1.copy()
        pos2.apply(next(m for m in pos2.legal_moves() if pos2.uci(m) == 'e7e5'))
        h2 = pos2.history()

        top0 = EngineEvaluation(h0.final_fen, EngineScore(centipawns=30), 16)
        sec0 = EngineEvaluation(h0.final_fen, EngineScore(centipawns=10), 16)
        # h1 is Black to move, so -25cp is better for Black than +5cp
        top1 = EngineEvaluation(h1.final_fen, EngineScore(centipawns=-25), 16)
        sec1 = EngineEvaluation(h1.final_fen, EngineScore(centipawns=5), 16)
        top2 = EngineEvaluation(h2.final_fen, EngineScore(centipawns=40), 16)

        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        def analyse(history, **kwargs):
            if history.final_fen == h0.final_fen:
                entered.set()
                release.wait(2)
                return (sec0, top0)
            if history.final_fen == h1.final_fen:
                return (sec1, top1)
            return (top2,)

        self.engine.analyse_variations.side_effect = analyse
        items1 = [((h0.root_fen, h0.moves), h0), ((h1.root_fen, h1.moves), h1)]
        items2 = [((h1.root_fen, h1.moves), h1), ((h2.root_fen, h2.moves), h2)]
        self.evaluator.request(('sig1',), items1)
        self.assertTrue(entered.wait(2))
        self.evaluator.request(('sig2',), items2)
        release.set()

        collected = []
        deadline = time.monotonic() + 3
        while len(collected) < 2 and time.monotonic() < deadline:
            collected.extend(self.evaluator.poll_all())
            time.sleep(.01)

        self.assertEqual([c[0] for c in collected], [('sig2',), ('sig2',)])
        self.assertEqual(collected[0][2].score, EngineScore(centipawns=-25))
        self.assertEqual(collected[0][2].second_best_score, EngineScore(centipawns=5))
        self.assertEqual(collected[1][2].score, EngineScore(centipawns=40))
        self.engine.analyse_variations.assert_called_with(
            h2,
            seconds=REVIEW_PASS1_SECONDS,
            depth=REVIEW_PASS1_DEPTH,
            multipv=2,
            threads=_review_threads(),
            hash_mb=REVIEW_PASS1_HASH_MB,
        )
        self.evaluator.close()
        self.engine.quit.assert_called_once()
        self.assertFalse(self.evaluator._thread.is_alive())
