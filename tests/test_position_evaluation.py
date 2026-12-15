"""Background evaluation scheduling, cancellation and engine lifetime."""
import threading
import time
import unittest
from unittest.mock import Mock, patch

from otb_chess.chess_backend.position import ChessPosition
from otb_chess.engine_state import EngineEvaluation, EngineScore
from otb_chess.services.position_evaluation import (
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
