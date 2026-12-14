import inspect
import unittest

from otb_chess.chess_backend import rules as chess
from otb_chess.core.game_summary import (
    PHASE_ENDGAME,
    PHASE_MIDDLEGAME,
    PHASE_OPENING,
    ReviewedMove,
    aggregate_accuracy,
    assign_game_phases,
    compute_game_summary,
    detect_game_phase,
    estimate_game_rating,
    move_accuracy,
    move_centipawn_loss,
)
from otb_chess.core.move_classification import (
    BLUNDER,
    BRILLIANT,
    GREAT,
    INACCURACY,
    MISS,
    MISTAKE,
)
from otb_chess.engine_state import EngineScore


class GameSummaryTests(unittest.TestCase):
    def test_move_accuracy_and_centipawn_loss(self):
        equal = EngineScore(centipawns=25)
        self.assertAlmostEqual(move_accuracy(equal, equal, True), 100.0, places=3)
        self.assertEqual(move_centipawn_loss(equal, equal, True), 0)

        drop = EngineScore(centipawns=-300)
        self.assertLess(move_accuracy(equal, drop, True), 40.0)
        self.assertEqual(move_centipawn_loss(equal, drop, True), 325)

        mate_for_white = EngineScore(mate=2)
        self.assertEqual(move_centipawn_loss(EngineScore(centipawns=50), mate_for_white, True), 0)
        self.assertGreater(move_centipawn_loss(mate_for_white, EngineScore(centipawns=50), True), 900)

    def test_aggregate_accuracy_blends_mean_and_harmonic(self):
        self.assertEqual(aggregate_accuracy([]), 0.0)
        self.assertEqual(aggregate_accuracy([95.0, 95.0]), 95.0)
        blended = aggregate_accuracy([98.0, 95.0, 20.0])
        self.assertGreater(blended, 35.0)
        self.assertLess(blended, 72.0)

    def test_detect_game_phase_transitions(self):
        start = chess.Board()
        self.assertEqual(detect_game_phase(start, ply=4, is_book=True), PHASE_OPENING)
        self.assertEqual(detect_game_phase(start, ply=12, is_book=False), PHASE_OPENING)
        self.assertEqual(detect_game_phase(start, ply=26, is_book=False), PHASE_MIDDLEGAME)

        endgame = chess.Board("4k3/8/8/8/8/8/4R3/4K3 w - - 0 40")
        self.assertEqual(detect_game_phase(endgame, ply=40, is_book=False), PHASE_ENDGAME)

    def test_estimate_game_rating_uses_no_player_elo_and_scales_cleanly(self):
        params = set(inspect.signature(estimate_game_rating).parameters)
        for forbidden in ("elo", "player_elo", "white_elo", "black_elo", "opponent_elo"):
            self.assertNotIn(forbidden, params)

        self.assertEqual(estimate_game_rating(95.0, 10.0, evaluated_moves=0), 0)

        master = estimate_game_rating(94.5, 11.0, blunders=0, mistakes=0, great=2, evaluated_moves=20)
        club = estimate_game_rating(79.0, 42.0, blunders=1, mistakes=2, evaluated_moves=20)
        beginner = estimate_game_rating(54.0, 160.0, blunders=4, mistakes=3, evaluated_moves=20)

        self.assertGreater(master, club)
        self.assertGreater(club, beginner)
        for rating in (master, club, beginner):
            self.assertEqual(rating % 50, 0)
            self.assertGreaterEqual(rating, 400)
            self.assertLessEqual(rating, 2950)

    def test_compute_game_summary_counts_phases_and_key_moments(self):
        self.assertIsNone(compute_game_summary([]))
        moves = [
            # Book opening moves (excluded from non-book accuracy/phase)
            ReviewedMove(1, True, EngineScore(centipawns=20), EngineScore(centipawns=25), is_book=True, phase=PHASE_OPENING),
            ReviewedMove(2, False, EngineScore(centipawns=25), EngineScore(centipawns=22), is_book=True, phase=PHASE_OPENING),
            # Non-book opening moves
            ReviewedMove(3, True, EngineScore(centipawns=22), EngineScore(centipawns=30), confirmed_best=True, phase=PHASE_OPENING),
            ReviewedMove(4, False, EngineScore(centipawns=30), EngineScore(centipawns=45), classification=INACCURACY, phase=PHASE_OPENING),
            # Middlegame: White great move, Black blunder
            ReviewedMove(15, True, EngineScore(centipawns=45), EngineScore(centipawns=120), classification=GREAT, confirmed_best=True, phase=PHASE_MIDDLEGAME),
            ReviewedMove(16, False, EngineScore(centipawns=120), EngineScore(centipawns=420), classification=BLUNDER, phase=PHASE_MIDDLEGAME),
            # Endgame: White brilliant, Black mistake
            ReviewedMove(41, True, EngineScore(centipawns=420), EngineScore(centipawns=500), classification=BRILLIANT, confirmed_best=True, phase=PHASE_ENDGAME),
            ReviewedMove(42, False, EngineScore(centipawns=500), EngineScore(centipawns=680), classification=MISTAKE, phase=PHASE_ENDGAME),
            # Missed win on ply 43
            ReviewedMove(43, True, EngineScore(centipawns=320), EngineScore(centipawns=20), classification=MISS, phase=PHASE_ENDGAME),
        ]
        summary = compute_game_summary(moves)
        self.assertIsNotNone(summary)
        self.assertEqual(summary.total_reviewed_plies, 9)
        self.assertEqual(summary.white.book, 1)
        self.assertEqual(summary.white.best, 1)
        self.assertEqual(summary.white.great, 1)
        self.assertEqual(summary.white.brilliant, 1)
        self.assertEqual(summary.white.misses, 1)
        self.assertEqual(summary.white.blunders, 0)
        self.assertEqual(summary.black.book, 1)
        self.assertEqual(summary.black.inaccuracies, 1)
        self.assertEqual(summary.black.mistakes, 1)
        self.assertEqual(summary.black.blunders, 1)
        self.assertGreater(summary.white.accuracy, summary.black.accuracy)
        self.assertGreater(summary.white.estimated_rating, summary.black.estimated_rating)
        self.assertEqual(summary.white.opening_accuracy, 100.0)
        self.assertIsNotNone(summary.black.middlegame_accuracy)
        self.assertIsNotNone(summary.black.endgame_accuracy)
        # Major moments: ply 15 (!), 16 (??), 41 (!!), 42 (?), 43 (✖)
        self.assertEqual(summary.key_moments, (15, 16, 41, 42, 43))
        self.assertEqual(summary.black.plies_by_symbol[BLUNDER.symbol], (16,))
        self.assertEqual(summary.white.plies_by_symbol[MISS.symbol], (43,))

    def test_accuracy_and_elo_free_rating_calibration_benchmarks(self):
        def _run_benchmark(moves_spec, *, bril=0, great=0, blun=0, mist=0, miss=0):
            items = []
            for idx, (b, a, s) in enumerate(moves_spec, 1):
                cls = None
                if bril > 0 and idx == 1:
                    cls = BRILLIANT
                elif great > 0 and idx <= great:
                    cls = GREAT
                elif blun > 0 and b - a >= 250:
                    cls = BLUNDER
                elif mist > 0 and 100 <= b - a < 250:
                    cls = MISTAKE
                items.append(
                    ReviewedMove(
                        ply=idx * 2 - 1,
                        mover_is_white=True,
                        before_score=EngineScore(centipawns=b),
                        after_score=EngineScore(centipawns=a),
                        classification=cls,
                        confirmed_best=(b == a),
                        second_best_score=EngineScore(centipawns=s) if s is not None else None,
                    )
                )
            s = compute_game_summary(items)
            return s.white

        # 1. GM sharp masterpiece -> >= 2750
        gm = _run_benchmark([(20, 20, -100)] * 16 + [(120, 115, -50)] * 16, bril=1, great=2)
        self.assertGreaterEqual(gm.accuracy, 98.0)
        self.assertGreaterEqual(gm.estimated_rating, 2750)

        # 2. 2000-level game with 1 time-trouble blunder does NOT crater to 950
        one_blunder = _run_benchmark([(30, 15, -60)] * 19 + [(100, -1200, 0)], blun=1)
        self.assertGreaterEqual(one_blunder.estimated_rating, 1450)

        # 3. Queen hang on move 10 + 25 meaningless garbage-time moves is NOT 87% / 1900
        queen_hang = _run_benchmark(
            [(20, 5, -40)] * 9 + [(10, -950, -30)] + [(-950, -960, -960)] * 25, blun=1
        )
        self.assertLess(queen_hang.accuracy, 78.0)
        self.assertLessEqual(queen_hang.estimated_rating, 1450)

        # 4. 4-move Scholar's Mate does NOT inflate to 2500-2800
        scholars = _run_benchmark([(0, 0, -50), (1200, 1200, 0)], great=1)
        self.assertLessEqual(scholars.estimated_rating, 1950)

        # 5. Monotonic phases prevent endgame -> middlegame reversal on Queen promotion
        start = chess.Board()
        endgame = chess.Board("4k3/8/8/8/8/8/4R3/4K3 w - - 0 40")
        promoted_heavy = chess.Board("3Qk3/8/8/8/3q4/3R4/3Q4/4K3 w - - 0 55")
        self.assertEqual(
            assign_game_phases([(start, 4, True), (endgame, 40, False), (promoted_heavy, 55, False)]),
            [PHASE_OPENING, PHASE_ENDGAME, PHASE_ENDGAME],
        )

        # 6. Sound book moves yield 100% opening accuracy; unsound ECO blunder counts as blunder
        book_plus_blunder = compute_game_summary([
            ReviewedMove(1, True, EngineScore(centipawns=20), EngineScore(centipawns=10), is_book=True, phase=PHASE_OPENING),
            ReviewedMove(3, True, EngineScore(centipawns=10), EngineScore(centipawns=-300), classification=BLUNDER, is_book=True, phase=PHASE_OPENING),
        ])
        self.assertEqual(book_plus_blunder.white.book, 1)
        self.assertEqual(book_plus_blunder.white.blunders, 1)
        self.assertLess(book_plus_blunder.white.opening_accuracy, 80.0)


if __name__ == "__main__":
    unittest.main()
