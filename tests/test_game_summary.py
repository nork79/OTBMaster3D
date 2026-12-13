import inspect
import unittest

from otb_chess.chess_backend import rules as chess
from otb_chess.core.game_summary import (
    PHASE_ENDGAME,
    PHASE_MIDDLEGAME,
    PHASE_OPENING,
    ReviewedMove,
    aggregate_accuracy,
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
        ]
        summary = compute_game_summary(moves)
        self.assertIsNotNone(summary)
        self.assertEqual(summary.total_reviewed_plies, 8)
        self.assertEqual(summary.white.book, 1)
        self.assertEqual(summary.white.best, 1)
        self.assertEqual(summary.white.great, 1)
        self.assertEqual(summary.white.brilliant, 1)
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
        # Major moments: ply 15 (!), 16 (??), 41 (!!), 42 (?)
        self.assertEqual(summary.key_moments, (15, 16, 41, 42))
        self.assertEqual(summary.black.plies_by_symbol[BLUNDER.symbol], (16,))


if __name__ == "__main__":
    unittest.main()
