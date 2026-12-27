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
    average_centipawn_loss,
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
        forbidden = (
            "elo", "player_elo", "white_elo", "black_elo", "opponent_elo",
            "time_control", "clock", "speed", "tc",
        )
        for fn in (estimate_game_rating, compute_game_summary):
            params = set(inspect.signature(fn).parameters)
            for name in forbidden:
                self.assertNotIn(name, params)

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

        # 2. 2000-level game with 1 major blunder does NOT crater to 950
        one_blunder = _run_benchmark([(30, 15, -60)] * 19 + [(100, -1200, 0)], blun=1)
        self.assertGreaterEqual(one_blunder.estimated_rating, 1350)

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

    def test_high_precision_gm_loss_pattern_and_sharp_shrinkage(self):
        # 1. Gukesh Game 12 pattern: opening theory + 20 near-perfect moves + 2 inaccuracies + 3 late mistakes (0 blunders)
        gm_loss_moves = [
            ReviewedMove(i * 2 - 1, True, EngineScore(centipawns=20), EngineScore(centipawns=20), is_book=True, phase=PHASE_OPENING)
            for i in range(1, 8)
        ] + [
            ReviewedMove(
                i * 2 - 1, True, EngineScore(centipawns=15), EngineScore(centipawns=15),
                confirmed_best=True, second_best_score=EngineScore(centipawns=-35),
            )
            for i in range(8, 28)
        ] + [
            ReviewedMove(55, True, EngineScore(centipawns=-28), EngineScore(centipawns=-86), classification=INACCURACY, second_best_score=EngineScore(centipawns=-45)),
            ReviewedMove(57, True, EngineScore(centipawns=-54), EngineScore(centipawns=-191), classification=MISTAKE, second_best_score=EngineScore(centipawns=-70)),
            ReviewedMove(
                59, True, EngineScore(centipawns=-170), EngineScore(centipawns=-277),
                classification=INACCURACY, second_best_score=EngineScore(centipawns=-263),
            ),
            ReviewedMove(61, True, EngineScore(centipawns=-187), EngineScore(centipawns=-346), classification=MISTAKE, second_best_score=EngineScore(centipawns=-210)),
            ReviewedMove(63, True, EngineScore(centipawns=-325), EngineScore(centipawns=-727), classification=MISTAKE, second_best_score=EngineScore(centipawns=-360)),
        ]
        gm_loss = compute_game_summary(gm_loss_moves).white
        self.assertGreaterEqual(gm_loss.estimated_rating, 2250)

        # 2. Sharp-move sample-size shrinkage: 0 moves -> 0 swing; 1 borderline sharp move << 8 sharp moves
        no_sharp = estimate_game_rating(
            91.2, 22.0, mistakes=3, evaluated_moves=28, effective_decisions=28.0,
            sharp_accuracy=75.0, sharp_moves=0, baseline_accuracy=94.0, equivalent_acpl=21.0,
        )
        baseline = estimate_game_rating(
            91.2, 22.0, mistakes=3, evaluated_moves=28, effective_decisions=28.0,
            sharp_accuracy=None, sharp_moves=0, baseline_accuracy=94.0, equivalent_acpl=21.0,
        )
        one_sharp = estimate_game_rating(
            91.2, 22.0, mistakes=3, evaluated_moves=28, effective_decisions=28.0,
            sharp_accuracy=75.0, sharp_moves=1, baseline_accuracy=94.0, equivalent_acpl=21.0,
        )
        many_sharp = estimate_game_rating(
            91.2, 22.0, mistakes=3, evaluated_moves=28, effective_decisions=28.0,
            sharp_accuracy=75.0, sharp_moves=8, baseline_accuracy=94.0, equivalent_acpl=21.0,
        )
        self.assertEqual(no_sharp, baseline)
        self.assertGreaterEqual(baseline - one_sharp, 0)
        self.assertLessEqual(baseline - one_sharp, 50)
        self.assertGreaterEqual(one_sharp, many_sharp)

        # 3. Already-lost (-325 -> -727) slip hurts less than equal-position (+20 -> -380) 400cp blunder
        lost_slip_moves = [
            ReviewedMove(i * 2 - 1, True, EngineScore(centipawns=10), EngineScore(centipawns=10), confirmed_best=True)
            for i in range(1, 20)
        ] + [ReviewedMove(39, True, EngineScore(centipawns=-325), EngineScore(centipawns=-727), classification=MISTAKE)]
        equal_blunder_moves = [
            ReviewedMove(i * 2 - 1, True, EngineScore(centipawns=10), EngineScore(centipawns=10), confirmed_best=True)
            for i in range(1, 20)
        ] + [ReviewedMove(39, True, EngineScore(centipawns=20), EngineScore(centipawns=-380), classification=BLUNDER)]
        lost_slip_rating = compute_game_summary(lost_slip_moves).white.estimated_rating
        equal_blunder_rating = compute_game_summary(equal_blunder_moves).white.estimated_rating
        self.assertGreaterEqual(lost_slip_rating, equal_blunder_rating + 200)

        # 4. Full skill-tier monotonic separation
        beginner = compute_game_summary([
            ReviewedMove(i * 2 - 1, True, EngineScore(centipawns=0), EngineScore(centipawns=-130), classification=MISTAKE)
            for i in range(1, 16)
        ] + [
            ReviewedMove(i * 2 - 1, True, EngineScore(centipawns=0), EngineScore(centipawns=-320), classification=BLUNDER)
            for i in range(16, 22)
        ]).white.estimated_rating
        club = compute_game_summary([
            ReviewedMove(i * 2 - 1, True, EngineScore(centipawns=20), EngineScore(centipawns=-20))
            for i in range(1, 18)
        ] + [
            ReviewedMove(35, True, EngineScore(centipawns=20), EngineScore(centipawns=-140), classification=MISTAKE),
            ReviewedMove(37, True, EngineScore(centipawns=0), EngineScore(centipawns=-280), classification=BLUNDER),
        ]).white.estimated_rating
        expert = compute_game_summary([
            ReviewedMove(i * 2 - 1, True, EngineScore(centipawns=20), EngineScore(centipawns=20), is_book=True, phase=PHASE_OPENING)
            for i in range(1, 5)
        ] + [
            ReviewedMove(i * 2 - 1, True, EngineScore(centipawns=20), EngineScore(centipawns=20), confirmed_best=True)
            for i in range(5, 15)
        ] + [
            ReviewedMove(i * 2 - 1, True, EngineScore(centipawns=20), EngineScore(centipawns=-5))
            for i in range(15, 23)
        ] + [
            ReviewedMove(i * 2 - 1, True, EngineScore(centipawns=20), EngineScore(centipawns=-45), classification=INACCURACY)
            for i in range(23, 27)
        ] + [
            ReviewedMove(i * 2 - 1, True, EngineScore(centipawns=20), EngineScore(centipawns=-110), classification=MISTAKE)
            for i in range(27, 29)
        ]).white.estimated_rating
        super_gm = compute_game_summary([
            ReviewedMove(i * 2 - 1, True, EngineScore(centipawns=25), EngineScore(centipawns=25), is_book=True, phase=PHASE_OPENING)
            for i in range(1, 7)
        ] + [
            ReviewedMove(
                i * 2 - 1, True, EngineScore(centipawns=40), EngineScore(centipawns=38),
                confirmed_best=True, second_best_score=EngineScore(centipawns=-70),
            )
            for i in range(7, 33)
        ]).white.estimated_rating

        self.assertLess(beginner, 900)
        self.assertGreaterEqual(club, 1200)
        self.assertLessEqual(club, 1700)
        self.assertGreaterEqual(expert, 1800)
        self.assertLessEqual(expert, 2200)
        self.assertGreaterEqual(gm_loss.estimated_rating, 2250)
        self.assertGreaterEqual(super_gm, 2750)
        self.assertLess(beginner, club)
        self.assertLess(club, expert)
        self.assertLess(expert, gm_loss.estimated_rating)
        self.assertLess(gm_loss.estimated_rating, super_gm)

    def test_quiet_low_complexity_draw_caps_below_super_gm(self):
        quiet_draw = compute_game_summary([
            ReviewedMove(
                i * 2 - 1, True, EngineScore(centipawns=5), EngineScore(centipawns=5),
                confirmed_best=True, second_best_score=EngineScore(centipawns=2),
            )
            for i in range(1, 19)
        ]).white
        sharp_masterpiece = compute_game_summary([
            ReviewedMove(
                i * 2 - 1, True, EngineScore(centipawns=40), EngineScore(centipawns=38),
                classification=(BRILLIANT if i == 1 else (GREAT if i <= 3 else None)),
                confirmed_best=True, second_best_score=EngineScore(centipawns=-85),
            )
            for i in range(1, 33)
        ]).white

        self.assertGreaterEqual(quiet_draw.estimated_rating, 2350)
        self.assertLessEqual(quiet_draw.estimated_rating, 2550)
        self.assertGreaterEqual(sharp_masterpiece.estimated_rating, 2750)
        self.assertGreaterEqual(sharp_masterpiece.estimated_rating - quiet_draw.estimated_rating, 200)

        # Forced recaptures with huge second-best gaps must not inflate complexity_score above the quiet cap
        recapture_only = compute_game_summary([
            ReviewedMove(
                i * 2 - 1, True, EngineScore(centipawns=120), EngineScore(centipawns=120),
                confirmed_best=True,
                second_best_score=EngineScore(centipawns=-450 if i % 6 == 0 else 118),
                is_recapture=(i % 6 == 0),
            )
            for i in range(1, 19)
        ]).white
        self.assertLessEqual(recapture_only.estimated_rating, 2550)

    def test_tier2_model_is_pure_python_and_fast(self):
        import time
        from otb_chess.core import _rating_model

        self.assertGreaterEqual(len(_rating_model.STAGE1_TREES), 80)
        self.assertGreaterEqual(len(_rating_model.STAGE2_TREES), 20)
        moves = [
            ReviewedMove(
                i * 2 - 1, True, EngineScore(centipawns=20), EngineScore(centipawns=15),
                confirmed_best=(i % 2 == 0),
                second_best_score=EngineScore(centipawns=-40),
                is_book=(i <= 5),
                phase=(PHASE_OPENING if i <= 8 else (PHASE_MIDDLEGAME if i <= 25 else PHASE_ENDGAME)),
            )
            for i in range(1, 36)
        ]
        t0 = time.perf_counter()
        summary = compute_game_summary(moves)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        self.assertIsNotNone(summary)
        self.assertGreaterEqual(summary.white.estimated_rating, 1800)
        self.assertLess(dt_ms, 50.0)

    def test_forced_move_not_counted_as_best_and_trivial_skips_sharp_weight(self):
        from otb_chess.core.game_summary import compute_move_weights

        forced = ReviewedMove(
            1, True, EngineScore(centipawns=0), EngineScore(centipawns=0),
            confirmed_best=True, legal_move_count=1,
        )
        normal_best = ReviewedMove(
            3, True, EngineScore(centipawns=20), EngineScore(centipawns=20),
            confirmed_best=True, legal_move_count=20,
        )
        summary = compute_game_summary([forced, normal_best])
        self.assertEqual(summary.white.best, 1)

        sharp_mv = ReviewedMove(
            1, True, EngineScore(centipawns=0), EngineScore(centipawns=0),
            confirmed_best=True, second_best_score=EngineScore(centipawns=-900),
            is_trivial_move=False,
        )
        triv_mv = ReviewedMove(
            1, True, EngineScore(centipawns=0), EngineScore(centipawns=0),
            confirmed_best=True, second_best_score=EngineScore(centipawns=-900),
            is_trivial_move=True,
        )
        w_sharp, _, sa_sharp = compute_move_weights([sharp_mv])
        w_triv, _, sa_triv = compute_move_weights([triv_mv])
        self.assertGreater(w_sharp[0], w_triv[0])
        self.assertIsNotNone(sa_sharp)
        self.assertIsNone(sa_triv)

    def test_acpl_is_unweighted_across_all_moves_with_1000cp_clamp(self):
        # Empty list -> 0.0
        self.assertEqual(average_centipawn_loss([]), 0.0)

        # Regression test: decided-position endgame moves, book moves, and forced
        # single-legal moves all participate equally in ACPL, and blunders > 300cp
        # are preserved up to the standard 1000cp ceiling (not capped at 300cp).
        moves = [
            # Book move with 10cp loss
            ReviewedMove(1, True, EngineScore(centipawns=20), EngineScore(centipawns=10), is_book=True, phase=PHASE_OPENING),
            # 500cp blunder (must NOT be capped at 300cp)
            ReviewedMove(3, True, EngineScore(centipawns=100), EngineScore(centipawns=-400), classification=BLUNDER, phase=PHASE_MIDDLEGAME),
            # Confirmed engine best move with 20cp horizon noise -> 0cp loss
            ReviewedMove(5, True, EngineScore(centipawns=-400), EngineScore(centipawns=-420), confirmed_best=True, phase=PHASE_MIDDLEGAME),
            # Forced single legal move in forced-mate endgame -> 0cp loss, still counted in denominator
            ReviewedMove(7, True, EngineScore(mate=-5), EngineScore(mate=-4), legal_move_count=1, phase=PHASE_ENDGAME),
            # 6 clean decided-position endgame moves -> 0cp loss each, NOT downweighted to 0.04
            *[
                ReviewedMove(9 + 2 * i, True, EngineScore(mate=-4), EngineScore(mate=-3), legal_move_count=2, phase=PHASE_ENDGAME)
                for i in range(6)
            ],
        ]
        # Total CPL = 10 + 500 + 0 + 0 + 6*0 = 510 across 10 moves -> 51.0 cp
        self.assertAlmostEqual(average_centipawn_loss(moves), 51.0, places=1)
        summary = compute_game_summary(moves)
        self.assertIsNotNone(summary)
        self.assertAlmostEqual(summary.white.acpl, 51.0, places=1)
        # Rating/accuracy still exclude book/forced and remain finite & well-formed
        self.assertEqual(summary.white.book, 1)
        self.assertEqual(summary.white.evaluated_moves, 8)
        self.assertGreater(summary.white.estimated_rating, 0)


if __name__ == "__main__":
    unittest.main()
