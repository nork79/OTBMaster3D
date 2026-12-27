"""Unit tests for post-game move classification, symbols, and colors."""

import unittest

from otb_chess.chess_backend import rules as chess

from otb_chess.core.move_classification import (
    BEST,
    BLUNDER,
    BOOK,
    BRILLIANT,
    GREAT,
    INACCURACY,
    INTERESTING,
    MISS,
    MISTAKE,
    classify_move,
    explain_move_classification,
    hanging_ally_squares,
    is_drawn_endgame_holding_move,
    is_drawn_score,
    is_elementary_endgame,
    is_piece_sacrifice,
    is_simplified_drawn_endgame_material,
    is_trivial_great_move,
    material_balance,
    score_to_mover_cp,
    score_to_win_chance,
)
from otb_chess.engine_state import EngineScore
from otb_chess_core import Move


class MoveClassificationTests(unittest.TestCase):
    def test_classify_all_categories_for_white_and_black(self):
        best = Move(chess.E2, chess.E4)
        other = Move(chess.D2, chess.D4)

        # Blunder (?? - red)
        blunder_w = classify_move(EngineScore(centipawns=50), EngineScore(centipawns=-350),
                                  mover_is_white=True, ply=10, played_move=other, best_move=best)
        self.assertEqual(blunder_w, BLUNDER)
        self.assertEqual((blunder_w.symbol, blunder_w.label, blunder_w.color), ("??", "Blunder", "#e53935"))

        blunder_b = classify_move(EngineScore(centipawns=-40), EngineScore(centipawns=400),
                                  mover_is_white=False, ply=10, played_move=other, best_move=best)
        self.assertEqual(blunder_b, BLUNDER)

        # Mistake (? - orange)
        mistake_w = classify_move(EngineScore(centipawns=50), EngineScore(centipawns=-130),
                                  mover_is_white=True, ply=10, played_move=other, best_move=best)
        self.assertEqual(mistake_w, MISTAKE)
        self.assertEqual((mistake_w.symbol, mistake_w.label, mistake_w.color), ("?", "Mistake", "#fb8c00"))

        mistake_b = classify_move(EngineScore(centipawns=-60), EngineScore(centipawns=120),
                                  mover_is_white=False, ply=10, played_move=other, best_move=best)
        self.assertEqual(mistake_b, MISTAKE)

        # Inaccuracy (?! - lightblue)
        inaccuracy_w = classify_move(EngineScore(centipawns=50), EngineScore(centipawns=-40),
                                     mover_is_white=True, ply=10, played_move=other, best_move=best)
        self.assertEqual(inaccuracy_w, INACCURACY)
        self.assertIs(INTERESTING, INACCURACY)
        self.assertEqual((inaccuracy_w.symbol, inaccuracy_w.label, inaccuracy_w.color),
                         ("?!", "Inaccuracy", "#64b5f6"))

        inaccuracy_b = classify_move(EngineScore(centipawns=-50), EngineScore(centipawns=40),
                                     mover_is_white=False, ply=10, played_move=other, best_move=best)
        self.assertEqual(inaccuracy_b, INACCURACY)

        # Brilliant (!! - neon green): piece sacrifice that is best/needed and not already crushing
        brilliant_w = classify_move(
            EngineScore(centipawns=220), EngineScore(centipawns=250),
            mover_is_white=True, ply=14, played_move=best, best_move=best,
            second_best_score=EngineScore(centipawns=20), legal_move_count=20,
            material_delta=-320, is_tactical=True,
        )
        self.assertEqual(brilliant_w, BRILLIANT)
        self.assertEqual((brilliant_w.symbol, brilliant_w.label, brilliant_w.color),
                         ("!!", "Brilliant", "#76ff03"))

        brilliant_b = classify_move(
            EngineScore(centipawns=-220), EngineScore(centipawns=-260),
            mover_is_white=False, ply=14, played_move=best, best_move=best,
            second_best_score=EngineScore(centipawns=10), legal_move_count=20,
            material_delta=-330, is_tactical=True,
        )
        self.assertEqual(brilliant_b, BRILLIANT)

        # Great move (! - dark blue): genuine "only good move" with large gap over 2nd-best move
        great_w = classify_move(
            EngineScore(centipawns=220), EngineScore(centipawns=215),
            mover_is_white=True, ply=12, played_move=best, best_move=best,
            second_best_score=EngineScore(centipawns=0), legal_move_count=25,
            is_tactical=True,
        )
        self.assertEqual(great_w, GREAT)
        self.assertEqual((great_w.symbol, great_w.label, great_w.color),
                         ("!", "Great move", "#1e60d5"))

        great_save_b = classify_move(
            EngineScore(centipawns=10), EngineScore(centipawns=10),
            mover_is_white=False, ply=24, played_move=best, best_move=best,
            second_best_score=EngineScore(centipawns=240), legal_move_count=15,
        )
        self.assertEqual(great_save_b, GREAT)

        # Routine / solid moves return None
        routine = classify_move(EngineScore(centipawns=30), EngineScore(centipawns=25),
                                mover_is_white=True, ply=2, played_move=best, best_move=best,
                                second_best_score=EngineScore(centipawns=20), legal_move_count=20)
        self.assertIsNone(routine)

    def test_great_move_strict_chesscom_exclusions(self):
        best = Move(chess.E2, chess.E4)

        # Up +1.50 with close 2nd-best (+1.35): routine best move, NOT !
        self.assertIsNone(classify_move(
            EngineScore(centipawns=150), EngineScore(centipawns=150),
            mover_is_white=True, ply=18, played_move=best, best_move=best,
            second_best_score=EngineScore(centipawns=135), legal_move_count=24, is_tactical=True,
        ))

        # Only-move recapture is NOT !
        self.assertIsNone(classify_move(
            EngineScore(centipawns=220), EngineScore(centipawns=220),
            mover_is_white=True, ply=18, played_move=best, best_move=best,
            second_best_score=EngineScore(centipawns=0), legal_move_count=20,
            is_recapture=True, is_tactical=True,
        ))

        # Forced single legal move (legal_move_count == 1) is NOT !
        self.assertIsNone(classify_move(
            EngineScore(centipawns=220), EngineScore(centipawns=220),
            mover_is_white=True, ply=18, played_move=best, best_move=best,
            second_best_score=EngineScore(centipawns=0), legal_move_count=1,
        ))

        # Opening book move is NOT ! or !!
        self.assertIsNone(classify_move(
            EngineScore(centipawns=220), EngineScore(centipawns=220),
            mover_is_white=True, ply=8, played_move=best, best_move=best,
            second_best_score=EngineScore(centipawns=0), legal_move_count=20,
            is_book=True, is_sacrifice=True,
        ))

        # Ladder mate when 2nd-best move is already crushing (+10.0) is NOT !
        self.assertIsNone(classify_move(
            EngineScore(mate=1), EngineScore(mate=1),
            mover_is_white=True, ply=40, played_move=best, best_move=best,
            second_best_score=EngineScore(centipawns=1000), legal_move_count=18,
        ))

        # Missing best_move or second_best_score never hands out ! or !!
        self.assertIsNone(classify_move(
            EngineScore(centipawns=20), EngineScore(centipawns=250),
            mover_is_white=True, ply=18, played_move=best, best_move=None,
            second_best_score=EngineScore(centipawns=0), legal_move_count=20, is_sacrifice=True,
        ))
        self.assertIsNone(classify_move(
            EngineScore(centipawns=220), EngineScore(centipawns=220),
            mover_is_white=True, ply=18, played_move=best, best_move=best,
            second_best_score=None, legal_move_count=20, is_sacrifice=True,
        ))

        # Confirmed best move never penalized by depth-to-depth search noise
        self.assertIsNone(classify_move(
            EngineScore(centipawns=200), EngineScore(centipawns=50),
            mover_is_white=True, ply=18, played_move=best, best_move=best,
            second_best_score=EngineScore(centipawns=0), legal_move_count=20,
        ))

        # Small drop while already crushing (+8.0 -> +6.5) is NOT a Mistake (?)
        other = Move(chess.D2, chess.D4)
        self.assertIsNone(classify_move(
            EngineScore(centipawns=800), EngineScore(centipawns=650),
            mover_is_white=True, ply=30, played_move=other, best_move=best,
        ))

    def test_material_balance(self):
        board = chess.Board()
        self.assertEqual(material_balance(board, chess.WHITE), 0)
        self.assertEqual(material_balance(board, chess.BLACK), 0)
        board.remove_piece_at(chess.D8)
        self.assertEqual(material_balance(board, chess.WHITE), 900)
        self.assertEqual(material_balance(board, chess.BLACK), -900)

    def test_is_piece_sacrifice(self):
        # 1. e4 e5 2. Qh5 Nc6 3. Qxf7+ (undefended queen captures pawn -> sacrifice)
        before_sac = chess.Board()
        for uci in ("e2e4", "e7e5", "d1h5", "b8c6"):
            before_sac.push_uci(uci)
        after_sac = before_sac.copy()
        mv_sac = chess.Move.from_uci("h5f7")
        after_sac.push(mv_sac)
        self.assertTrue(is_piece_sacrifice(before_sac, after_sac, mv_sac, chess.WHITE))

        # 1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Bxc6 (equal bishop-for-knight trade -> not a sacrifice)
        before_trade = chess.Board()
        for uci in ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6"):
            before_trade.push_uci(uci)
        after_trade = before_trade.copy()
        mv_trade = chess.Move.from_uci("b5c6")
        after_trade.push(mv_trade)
        self.assertFalse(is_piece_sacrifice(before_trade, after_trade, mv_trade, chess.WHITE))

        # Leaving another piece en prise while making a quiet/attacking move counts as a sacrifice
        before_hang = chess.Board("2r1k3/8/8/8/8/2B5/8/4K2N w - - 0 1")
        after_hang = before_hang.copy()
        mv_hang = chess.Move.from_uci("e1f1")
        after_hang.push(mv_hang)
        self.assertTrue(is_piece_sacrifice(before_hang, after_hang, mv_hang, chess.WHITE))

    def test_is_piece_sacrifice_see_and_promotion_edge_cases(self):
        cases = [
            # Promotion capture winning a rook (dxe8=Q+ met by Kxe8) gains +400cp -> not a sacrifice
            ("4rk2/3P4/8/8/8/8/8/4K3 w - - 0 1", "d7e8q", False),
            # Quiet promotion deflection (e8=Q+ met by Rxe8) risks only a pawn -> not a sacrifice
            ("3r2k1/4P3/8/8/8/8/8/4K3 w - - 0 1", "e7e8q", False),
            # Counter-capture equal trade (Bxc6 leaving f3 knight hanging to Bxf3) -> not a sacrifice
            ("r5k1/8/2n5/1B6/6b1/5N2/8/4K3 w - - 0 1", "b5c6", False),
            # Counter-capture exchange sacrifice (Bxc6 leaving g3 rook hanging to Bxg3, 180cp loss) -> True
            ("r4k2/8/2n5/1B6/7b/6R1/8/4K3 w - - 0 1", "b5c6", True),
            # Pinned defender (d4 rook defended only by pinned e2 knight) -> True
            ("3rr1k1/8/8/8/3R4/8/P3N3/4K3 w - - 0 1", "a2a3", True),
            # King defending against protected attacker (e2 rook defended only by e1 king vs e8R+b5B) -> True
            ("4r1k1/8/8/1b6/8/8/P3R3/4K3 w - - 0 1", "a2a3", True),
            # Overloaded 1x-defended bishop (d4 attacked by c6N + g7B, defended only by f3N) -> True
            ("6k1/6b1/2n5/8/3B4/5N2/P7/4K3 w - - 0 1", "a2a3", True),
        ]
        for fen, uci, expected in cases:
            with self.subTest(fen=fen, uci=uci):
                before = chess.Board(fen)
                mv = chess.Move.from_uci(uci)
                after = before.copy()
                after.push(mv)
                self.assertEqual(is_piece_sacrifice(before, after, mv, chess.WHITE), expected)


    def test_brilliant_forced_mate_draw_save_miss_book_and_anti_false_positive_rules(self):
        best = Move(chess.E2, chess.E4)
        other = Move(chess.D2, chess.D4)

        # Forced-mate Queen sacrifice (Mate +4 vs 0.00 2nd best) MUST receive Brilliant (!!)
        mate_sac = classify_move(
            EngineScore(mate=4),
            EngineScore(mate=3),
            mover_is_white=True,
            ply=28,
            played_move=best,
            best_move=best,
            second_best_score=EngineScore(centipawns=0),
            legal_move_count=22,
            is_sacrifice=True,
        )
        self.assertEqual(mate_sac, BRILLIANT)

        # Heroic draw-saving perpetual sacrifice (-0.10 vs -3.00 2nd best) receives Brilliant (!!)
        draw_save = classify_move(
            EngineScore(centipawns=-10),
            EngineScore(centipawns=-10),
            mover_is_white=True,
            ply=34,
            played_move=best,
            best_move=best,
            second_best_score=EngineScore(centipawns=-300),
            legal_move_count=18,
            is_sacrifice=True,
        )
        self.assertEqual(draw_save, BRILLIANT)

        # Already crushing without the sacrifice (2nd best +4.50) is NOT Brilliant
        win_more = classify_move(
            EngineScore(mate=2),
            EngineScore(mate=1),
            mover_is_white=True,
            ply=30,
            played_move=best,
            best_move=best,
            second_best_score=EngineScore(centipawns=450),
            legal_move_count=20,
            is_sacrifice=True,
        )
        self.assertIsNone(win_more)

        # Small 3% depth-to-depth horizon wobble on confirmed best move still awards !! / !
        noisy_brilliant = classify_move(
            EngineScore(centipawns=200),
            EngineScore(centipawns=170),  # ~3.0% win drop
            mover_is_white=True,
            ply=20,
            played_move=best,
            best_move=best,
            second_best_score=EngineScore(centipawns=0),
            legal_move_count=20,
            is_sacrifice=True,
        )
        self.assertEqual(noisy_brilliant, BRILLIANT)

        # Miss (✖): failing to punish an opponent blunder (+3.20 -> +0.20, not losing but missed win)
        missed_win = classify_move(
            EngineScore(centipawns=320),
            EngineScore(centipawns=20),
            mover_is_white=True,
            ply=22,
            played_move=other,
            best_move=best,
            legal_move_count=25,
        )
        self.assertEqual(missed_win, MISS)
        self.assertEqual((missed_win.symbol, missed_win.label, missed_win.color), ("✖", "Miss", "#fbc02d"))

        # Sound book gambit with 7% eval dip stays unannotated (Book), while Fool's Mate g4?? still flags Blunder
        sound_book = classify_move(
            EngineScore(centipawns=25),
            EngineScore(centipawns=-45),
            mover_is_white=True,
            ply=5,
            played_move=other,
            best_move=best,
            is_book=True,
        )
        self.assertIsNone(sound_book)
        fools_mate_g4 = classify_move(
            EngineScore(centipawns=-120),
            EngineScore(mate=-1),
            mover_is_white=True,
            ply=3,
            played_move=other,
            best_move=best,
            is_book=True,
        )
        self.assertEqual(fools_mate_g4, BLUNDER)

        # Cascading hanging-piece guard prevents repeated is_piece_sacrifice on untouched Rook
        board_hang = chess.Board("2r1k3/8/8/8/8/2B5/8/4K2N w - - 0 1")
        prev_hang = hanging_ally_squares(board_hang, chess.WHITE)
        after_quiet = board_hang.copy()
        mv_wait = chess.Move.from_uci("e1f1")
        after_quiet.push(mv_wait)
        self.assertTrue(is_piece_sacrifice(board_hang, after_quiet, mv_wait, chess.WHITE))
        self.assertFalse(
            is_piece_sacrifice(
                board_hang, after_quiet, mv_wait, chess.WHITE,
                previously_hanging_squares=prev_hang | {chess.C3},
            )
        )

        # Mutual tension guard: both sides have hanging knights (Ba5->b6N, Bg4->f3N) -> NOT a sacrifice
        mutual_clean = chess.Board("4k3/8/1n6/B7/6b1/5N2/8/4K3 w - - 0 1")
        after_mc = mutual_clean.copy()
        mv_mc = chess.Move.from_uci("e1f1")
        after_mc.push(mv_mc)
        self.assertFalse(is_piece_sacrifice(mutual_clean, after_mc, mv_mc, chess.WHITE))

        # Trapped piece desperado guard: cornered Ra8 captures a7 pawn with c8/b8 covered -> NOT a sacrifice
        trapped_clean = chess.Board("R1brk3/p7/1nn5/8/8/8/8/4K3 w - - 0 1")
        after_desp = trapped_clean.copy()
        mv_desp = chess.Move.from_uci("a8a7")
        after_desp.push(mv_desp)
        self.assertFalse(is_piece_sacrifice(trapped_clean, after_desp, mv_desp, chess.WHITE))

        # Trivial Queen promotion & pawn-attacked Queen retreat suppressed from Great (!)
        promo_pos = chess.Board("6k1/3P4/8/8/8/8/8/4K3 w - - 0 1")
        promo_mv = chess.Move.from_uci("d7d8q")
        after_promo = promo_pos.copy()
        after_promo.push(promo_mv)
        self.assertTrue(is_trivial_great_move(promo_pos, after_promo, promo_mv, chess.WHITE, before_win=95.0))
        self.assertIsNone(classify_move(
            EngineScore(centipawns=800), EngineScore(centipawns=800),
            mover_is_white=True, ply=50, played_move=promo_mv, best_move=promo_mv,
            second_best_score=EngineScore(centipawns=200), legal_move_count=10,
            is_trivial_move=True,
        ))

        retreat_pos = chess.Board("4k3/8/8/4p3/3Q4/8/8/4K3 w - - 0 1")
        retreat_mv = chess.Move.from_uci("d4d2")
        after_retreat = retreat_pos.copy()
        after_retreat.push(retreat_mv)
        self.assertTrue(is_trivial_great_move(retreat_pos, after_retreat, retreat_mv, chess.WHITE, before_win=55.0))

        # Free undefended piece capture is trivial (no !); defended capture or capture with check is NOT trivial
        free_cap_pos = chess.Board("1k6/3b4/8/8/2B5/6r1/8/2KR4 w - - 0 25")
        free_cap_mv = chess.Move.from_uci("d1d7")
        after_free = free_cap_pos.copy()
        after_free.push(free_cap_mv)
        self.assertTrue(is_trivial_great_move(free_cap_pos, after_free, free_cap_mv, chess.WHITE, before_win=95.0))

        def_cap_pos = chess.Board("1k1r4/3b4/8/8/2B5/6r1/8/2KR4 w - - 0 25")
        after_def = def_cap_pos.copy()
        after_def.push(free_cap_mv)
        self.assertFalse(is_trivial_great_move(def_cap_pos, after_def, free_cap_mv, chess.WHITE, before_win=65.0))

        # Obvious king evasion out of check with <= 2 legal moves or winning >= 80% is trivial
        evasion_pos = chess.Board("1k6/5R2/8/8/2B5/8/8/2K3r1 w - - 0 27")
        evasion_mv = chess.Move.from_uci("c1d2")
        after_evasion = evasion_pos.copy()
        after_evasion.push(evasion_mv)
        self.assertTrue(is_trivial_great_move(evasion_pos, after_evasion, evasion_mv, chess.WHITE, before_win=95.0))

        # Explanations & taxonomy constants
        self.assertEqual(BEST.symbol, "★")
        self.assertEqual(BOOK.symbol, "Bk")
        tip = explain_move_classification(
            BRILLIANT,
            before_score=EngineScore(mate=3),
            after_score=EngineScore(mate=2),
            second_best_score=EngineScore(centipawns=10),
            mover_is_white=True,
            is_sacrifice=True,
        )
        self.assertIn("Brilliant (!!)", tip)
        self.assertIn("forced mate", tip)
        self.assertEqual(explain_move_classification(None, is_book=True), "Book move")
        self.assertEqual(explain_move_classification(None, is_best=True), "Best move (★)")

    def test_repetition_stalemate_miss_inversion_nonbest_gap_and_mate_zero(self):
        best = Move(chess.E2, chess.E4)
        other = Move(chess.D2, chess.D4)

        # Repetition / perpetual-check continuation suppresses ! and !!
        self.assertIsNone(classify_move(
            EngineScore(centipawns=0), EngineScore(centipawns=0),
            mover_is_white=True, ply=40, played_move=best, best_move=best,
            second_best_score=EngineScore(centipawns=-950), legal_move_count=20,
            is_repetition_move=True,
        ))
        self.assertIsNone(classify_move(
            EngineScore(centipawns=0), EngineScore(centipawns=0),
            mover_is_white=True, ply=40, played_move=best, best_move=best,
            second_best_score=EngineScore(centipawns=-500), legal_move_count=20,
            is_sacrifice=True, is_repetition_move=True,
        ))

        # Non-best move compares against before_win (best_move), not second_win
        self.assertIsNone(classify_move(
            EngineScore(centipawns=100), EngineScore(centipawns=105),
            mover_is_white=True, ply=24, played_move=other, best_move=best,
            second_best_score=EngineScore(centipawns=-100), legal_move_count=20,
        ))
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=0), EngineScore(centipawns=250),
                mover_is_white=True, ply=24, played_move=other, best_move=best,
                second_best_score=EngineScore(centipawns=-100), legal_move_count=20,
                is_sacrifice=True,
            ),
            BRILLIANT,
        )

        # Winning stalemate is BLUNDER (??), never MISS
        self.assertEqual(
            classify_move(
                EngineScore(mate=1), EngineScore(centipawns=0),
                mover_is_white=True, ply=60, played_move=other, best_move=best,
                is_stalemate=True,
            ),
            BLUNDER,
        )
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=800), EngineScore(centipawns=0),
                mover_is_white=True, ply=60, played_move=other, best_move=best,
                is_stalemate=True,
            ),
            BLUNDER,
        )

        # +7.00 -> +2.00 is MISS (✖), not a harsher BLUNDER than +7.00 -> 0.00
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=700), EngineScore(centipawns=200),
                mover_is_white=True, ply=40, played_move=other, best_move=best,
            ),
            MISS,
        )
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=700), EngineScore(centipawns=0),
                mover_is_white=True, ply=40, played_move=other, best_move=best,
            ),
            MISS,
        )

        # mate == 0 is symmetric
        self.assertEqual(score_to_win_chance(EngineScore(mate=0), True), 50.0)
        self.assertEqual(score_to_win_chance(EngineScore(mate=0), False), 50.0)
        self.assertEqual(score_to_mover_cp(EngineScore(mate=0), True), 0)
        self.assertEqual(score_to_mover_cp(EngineScore(mate=0), False), 0)

    def test_expanded_trivial_and_desperado_and_counter_capture_guards(self):
        # 1. Rook fleeing pawn attack to safe square is trivial
        rook_retreat = chess.Board("4k3/8/8/4p3/3R4/8/8/4K3 w - - 0 1")
        mv_rr = chess.Move.from_uci("d4d3")
        after_rr = rook_retreat.copy()
        after_rr.push(mv_rr)
        self.assertTrue(is_trivial_great_move(rook_retreat, after_rr, mv_rr, chess.WHITE, before_win=50.0))

        # 2. Knight fleeing pawn attack to safe square is trivial
        knight_retreat = chess.Board("4k3/8/8/4p3/3N4/8/8/4K3 w - - 0 1")
        mv_nr = chess.Move.from_uci("d4f3")
        after_nr = knight_retreat.copy()
        after_nr.push(mv_nr)
        self.assertTrue(is_trivial_great_move(knight_retreat, after_nr, mv_nr, chess.WHITE, before_win=50.0))

        # 3. Queen fleeing knight attack to safe square is trivial
        q_retreat = chess.Board("4k3/8/2n5/8/3Q4/8/8/4K3 w - - 0 1")
        mv_qr = chess.Move.from_uci("d4d3")
        after_qr = q_retreat.copy()
        after_qr.push(mv_qr)
        self.assertTrue(is_trivial_great_move(q_retreat, after_qr, mv_qr, chess.WHITE, before_win=50.0))

        # 4. Free undefended piece capture WITH check (Qxd7+) is trivial
        cap_check = chess.Board("8/3b1k2/8/8/8/8/8/3QK3 w - - 0 1")
        mv_cc = chess.Move.from_uci("d1d7")
        after_cc = cap_check.copy()
        after_cc.push(mv_cc)
        self.assertTrue(is_trivial_great_move(cap_check, after_cc, mv_cc, chess.WHITE, before_win=50.0))

        # 5. Pawn capturing defended queen (dxe5 winning Q for p) is trivial
        pxq = chess.Board("3rk3/8/8/4q3/3P4/8/8/4K3 w - - 0 1")
        mv_pxq = chess.Move.from_uci("d4e5")
        after_pxq = pxq.copy()
        after_pxq.push(mv_pxq)
        self.assertTrue(is_trivial_great_move(pxq, after_pxq, mv_pxq, chess.WHITE, before_win=50.0))

        # 6. Capturing queen promotion when winning is trivial
        cap_promo = chess.Board("3r2k1/2P5/8/8/8/8/8/4K3 w - - 0 1")
        mv_cp = chess.Move.from_uci("c7d8q")
        after_cp = cap_promo.copy()
        after_cp.push(mv_cp)
        self.assertTrue(is_trivial_great_move(cap_promo, after_cp, mv_cp, chess.WHITE, before_win=80.0))

        # 7. King check evasion with <= 2 sane evasions + suicidal rook block (Kd1, Kf1, Re5) is trivial
        evade3 = chess.Board("4r2k/8/8/R7/8/8/3P1P2/4K3 w - - 0 1")
        mv_ev3 = chess.Move.from_uci("e1f1")
        after_ev3 = evade3.copy()
        after_ev3.push(mv_ev3)
        self.assertEqual(evade3.legal_moves.count(), 3)
        self.assertTrue(is_trivial_great_move(evade3, after_ev3, mv_ev3, chess.WHITE, before_win=50.0))

        # 8. Trapped rook grabbing a defended bishop (all squares lost) is desperado, not sacrifice
        trapped_r = chess.Board("R1brk3/b7/1nn5/8/8/8/8/4K3 w - - 0 1")
        mv_tr = chess.Move.from_uci("a8a7")
        after_tr = trapped_r.copy()
        after_tr.push(mv_tr)
        self.assertFalse(is_piece_sacrifice(trapped_r, after_tr, mv_tr, chess.WHITE))

        # 9. Counter-capture equal trade on to_sq is NOT a sacrifice
        # White Knight moves e2->d4 attacked by e5 pawn, while White pawn on e4 attacks Black Knight on d5 (equal trade)
        counter_sq = chess.Board("4k3/8/8/3np3/4P3/8/4N3/4K3 w - - 0 1")
        mv_cs = chess.Move.from_uci("e2d4")
        after_cs = counter_sq.copy()
        after_cs.push(mv_cs)
        self.assertFalse(is_piece_sacrifice(counter_sq, after_cs, mv_cs, chess.WHITE))

    def test_exchange_win_trivial_and_miss_and_mistake_blunder_calibration(self):
        best = Move(chess.E2, chess.E4)
        other = Move(chess.D2, chess.D4)

        # Exchange win capture (Bxe1 taking rook defended by f3 knight, net SEE +170 cp) is trivial
        exch_pos = chess.Board("4k3/8/8/8/1b6/5N2/8/4R1K1 b - - 0 17")
        mv_exch = chess.Move.from_uci("b4e1")
        after_exch = exch_pos.copy()
        after_exch.push(mv_exch)
        self.assertTrue(is_trivial_great_move(exch_pos, after_exch, mv_exch, chess.BLACK, before_win=70.0))

        # Pawn capturing defended minor piece (dxe5 winning N for P, net SEE +220 cp) is trivial
        pxn_pos = chess.Board("3rk3/8/8/4n3/3P4/8/8/4K3 w - - 0 1")
        mv_pxn = chess.Move.from_uci("d4e5")
        after_pxn = pxn_pos.copy()
        after_pxn.push(mv_pxn)
        self.assertTrue(is_trivial_great_move(pxn_pos, after_pxn, mv_pxn, chess.WHITE, before_win=60.0))

        # Defended equal trade (Bxc6 defended by pawn, net SEE -10 cp) is NOT trivial
        trade_pos = chess.Board("4k3/1p6/2n5/1B6/8/8/8/4K3 w - - 0 1")
        mv_trade = chess.Move.from_uci("b5c6")
        after_trade = trade_pos.copy()
        after_trade.push(mv_trade)
        self.assertFalse(is_trivial_great_move(trade_pos, after_trade, mv_trade, chess.WHITE, before_win=50.0))

        # Moderate missed tactical edge (+150 -> -60 for White, -150 -> +60 for Black) -> MISS
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=150), EngineScore(centipawns=-60),
                mover_is_white=True, ply=30, played_move=other, best_move=best,
            ),
            MISS,
        )
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=-150), EngineScore(centipawns=60),
                mover_is_white=False, ply=30, played_move=other, best_move=best,
            ),
            MISS,
        )

        # Missed deep win (+830 -> +350) -> MISS
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=830), EngineScore(centipawns=350),
                mover_is_white=True, ply=24, played_move=other, best_move=best,
            ),
            MISS,
        )

        # Failed punishment right after opponent's blunder (opponent_errored=True, +780 -> +420) -> MISS
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=780), EngineScore(centipawns=420),
                mover_is_white=True, ply=26, played_move=other, best_move=best,
                opponent_errored=True,
            ),
            MISS,
        )

        # MISTAKE vs BLUNDER calibration with Expected Points k=0.00368208
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=30), EngineScore(centipawns=-165),
                mover_is_white=True, ply=15, played_move=other, best_move=best,
            ),
            MISTAKE,
        )
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=50), EngineScore(centipawns=-200),
                mover_is_white=True, ply=31, played_move=other, best_move=best,
            ),
            BLUNDER,
        )

    def test_attacking_sacrifice_at_equal_or_deficit_material_and_tooltip(self):
        best = Move(chess.E2, chess.E4)
        other = Move(chess.D2, chess.D4)

        # Attacking piece sacrifice when down a pawn (-100 cp) that stays winning (11... Rxe2+ pattern) -> BRILLIANT
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=-890),
                EngineScore(centipawns=-786),
                mover_is_white=False,
                ply=22,
                played_move=other,
                best_move=best,
                second_best_score=EngineScore(centipawns=-786),
                legal_move_count=30,
                is_sacrifice=True,
                mover_material_before=-100,
            ),
            BRILLIANT,
        )

        # True "win-more" sacrifice when already ahead by a rook (+500 cp) -> NOT Brilliant
        self.assertIsNone(
            classify_move(
                EngineScore(centipawns=-890),
                EngineScore(centipawns=-786),
                mover_is_white=False,
                ply=22,
                played_move=other,
                best_move=best,
                second_best_score=EngineScore(centipawns=-786),
                legal_move_count=30,
                is_sacrifice=True,
                mover_material_before=500,
            )
        )

        # Speculative non-winning sacrifice (0 -> -25) when equal in material -> NOT Brilliant
        self.assertIsNone(
            classify_move(
                EngineScore(centipawns=0),
                EngineScore(centipawns=-25),
                mover_is_white=True,
                ply=18,
                played_move=other,
                best_move=best,
                second_best_score=EngineScore(centipawns=-25),
                legal_move_count=30,
                is_sacrifice=True,
                mover_material_before=0,
            )
        )

        # Tooltip omits confusing "2nd best" comparison when sacrifice is slightly below alt
        tip = explain_move_classification(
            BRILLIANT,
            after_score=EngineScore(centipawns=-804),
            second_best_score=EngineScore(centipawns=-957),
            mover_is_white=False,
            is_sacrifice=True,
        )
        self.assertEqual(tip, "Brilliant (!!) · Strong piece sacrifice (+8.04)")
        self.assertNotIn("2nd best", tip)

    def test_drawn_endgame_and_elementary_great_move_guards(self):
        # 1. Elementary K+P vs K (3 pieces) and bare-king defenses are always trivial for GREAT (!)
        for fen, uci, mover in (
            ("5k2/8/5PK1/8/8/8/8/8 b - - 0 105", "f8g8", chess.BLACK),       # 105... Kg8 opposition
            ("5k2/8/4KP2/8/8/8/8/8 b - - 0 107", "f8e8", chess.BLACK),       # 107... Ke8 opposition
            ("8/6K1/4k3/8/5P2/8/8/8 b - - 0 99", "e6f5", chess.BLACK),       # 99... Kf5 K+P vs K
            ("4k3/8/8/4K3/4P3/8/8/8 w - - 0 60", "e5e6", chess.WHITE),       # Attacking K+P vs K
            ("7k/8/5B2/7P/8/8/8/6K1 b - - 0 80", "h8g8", chess.BLACK),       # Bare king vs K+B+P wrong corner
            ("8/5k2/5P2/5P2/6K1/8/8/8 b - - 0 80", "f7f8", chess.BLACK),     # Bare king vs K+2P doubled
        ):
            with self.subTest(fen=fen, uci=uci):
                before = chess.Board(fen)
                mv = chess.Move.from_uci(uci)
                after = before.copy()
                after.push(mv)
                self.assertTrue(is_elementary_endgame(before, mover))
                self.assertTrue(is_trivial_great_move(before, after, mv, mover, before_win=50.0))

        # 2. Free capture of a promoting (penultimate-rank) pawn (96... Rxf7) is trivial;
        #    normal mid-board/starting-rank pawn captures are NOT flagged as promoting-pawn captures
        promo_cap = chess.Board("4R1K1/r4P2/5k2/8/5P2/8/8/8 b - - 0 96")
        mv_rxf7 = chess.Move.from_uci("a7f7")
        after_rxf7 = promo_cap.copy()
        after_rxf7.push(mv_rxf7)
        self.assertTrue(is_trivial_great_move(promo_cap, after_rxf7, mv_rxf7, chess.BLACK, before_win=50.0))

        # Black pawn on rank 2 captured safely by White rook -> trivial
        promo_cap_b = chess.Board("6k1/8/8/8/8/4K3/R4p2/7r w - - 0 90")
        mv_rxf2 = chess.Move.from_uci("a2f2")
        after_rxf2 = promo_cap_b.copy()
        after_rxf2.push(mv_rxf2)
        self.assertTrue(is_trivial_great_move(promo_cap_b, after_rxf2, mv_rxf2, chess.WHITE, before_win=50.0))

        # Non-promoting pawn capture (White takes Black pawn on f7, which is Black's starting rank) -> NOT trivial
        non_promo_cap = chess.Board("3rk3/5p2/8/8/8/8/5R2/4K3 w - - 0 30")
        mv_rxf7_w = chess.Move.from_uci("f2f7")
        after_rxf7_w = non_promo_cap.copy()
        after_rxf7_w.push(mv_rxf7_w)
        self.assertFalse(is_trivial_great_move(non_promo_cap, after_rxf7_w, mv_rxf7_w, chess.WHITE, before_win=50.0))

        # 3. Forced trade of a pinned/attacked rook (97... Rxf8+) where every other move hangs >= 300cp -> trivial
        pinned_trade = chess.Board("5RK1/5r2/5k2/8/5P2/8/8/8 b - - 0 97")
        mv_rxf8 = chess.Move.from_uci("f7f8")
        after_rxf8 = pinned_trade.copy()
        after_rxf8.push(mv_rxf8)
        self.assertTrue(is_trivial_great_move(pinned_trade, after_rxf8, mv_rxf8, chess.BLACK, before_win=50.0))

        # 4. Simplified drawn endgame holding detection
        self.assertTrue(is_drawn_score(EngineScore(centipawns=0)))
        self.assertTrue(is_drawn_score(EngineScore(centipawns=25)))
        self.assertTrue(is_drawn_score(EngineScore(mate=0)))
        self.assertFalse(is_drawn_score(EngineScore(centipawns=120)))
        self.assertFalse(is_drawn_score(EngineScore(mate=8)))
        self.assertFalse(is_drawn_score(None))

        philidor = chess.Board("4k3/R7/4PK2/8/8/8/8/1r6 b - - 0 55")
        rook_6man = chess.Board("r3R3/3K1P2/8/5k2/5P2/8/8/8 b - - 0 92")
        ocb_7man = chess.Board("8/4k3/3b4/4PP2/4K3/5p2/4B3/8 b - - 0 60")  # d6 light, e2 dark
        scb_7man = chess.Board("8/4k3/3b4/4PP2/4K3/5p2/3B4/8 b - - 0 60")  # d6 light, d2 light
        rook_7man = chess.Board("8/6R1/1r3p2/5P2/5P1k/5K2/8/8 b - - 0 76")

        self.assertTrue(is_simplified_drawn_endgame_material(philidor))
        self.assertTrue(is_simplified_drawn_endgame_material(rook_6man))
        self.assertTrue(is_simplified_drawn_endgame_material(ocb_7man))
        self.assertFalse(is_simplified_drawn_endgame_material(scb_7man))
        self.assertFalse(is_simplified_drawn_endgame_material(rook_7man))

        # Already-drawn 6-man rook endgame (0 -> 0 -> 0) -> drawn holding move (suppresses !)
        self.assertTrue(is_drawn_endgame_holding_move(
            rook_6man,
            prev_before_score=EngineScore(centipawns=0),
            before_score=EngineScore(centipawns=1),
            after_score=EngineScore(centipawns=0),
        ))
        # Immediate turning-point save after opponent's miss (+836 -> +10 -> 0, 90... Rc8+!) -> NOT suppressed
        self.assertFalse(is_drawn_endgame_holding_move(
            rook_6man,
            prev_before_score=EngineScore(centipawns=836),
            before_score=EngineScore(centipawns=10),
            after_score=EngineScore(centipawns=0),
        ))
        # Winning move in 6-man endgame (+460 -> +426, 82. Kf7!) -> NOT suppressed
        self.assertFalse(is_drawn_endgame_holding_move(
            rook_6man,
            prev_before_score=EngineScore(centipawns=0),
            before_score=EngineScore(centipawns=460),
            after_score=EngineScore(centipawns=426),
        ))
        # 7-man rook endgame (76... Rb3+! avoiding M2) -> NOT suppressed
        self.assertFalse(is_drawn_endgame_holding_move(
            rook_7man,
            prev_before_score=EngineScore(centipawns=0),
            before_score=EngineScore(centipawns=0),
            after_score=EngineScore(centipawns=0),
        ))

        # Blundering a drawn K+P vs K STILL flags BLUNDER (??), and a genuine sacrifice STILL flags BRILLIANT (!!)
        best = Move(chess.F8, chess.G8)
        blunder_mv = Move(chess.F8, chess.E8)
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=0),
                EngineScore(centipawns=900),
                mover_is_white=False,
                ply=210,
                played_move=blunder_mv,
                best_move=best,
                second_best_score=EngineScore(centipawns=900),
                legal_move_count=2,
                is_trivial_move=True,
            ),
            BLUNDER,
        )
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=0),
                EngineScore(centipawns=0),
                mover_is_white=False,
                ply=180,
                played_move=best,
                best_move=best,
                second_best_score=EngineScore(centipawns=500),
                legal_move_count=12,
                is_sacrifice=True,
                is_trivial_move=True,
            ),
            BRILLIANT,
        )

    def test_walking_into_short_forced_mate_is_blunder(self):
        best = Move(chess.G6, chess.E5)
        blunder_mv = Move(chess.G6, chess.F4)

        # 24... Nf4?? from -4.23 into forced M2 (before_win=17.4% < 20%, still fightable) -> BLUNDER
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=423),
                EngineScore(mate=2),
                mover_is_white=False,
                ply=48,
                played_move=blunder_mv,
                best_move=best,
            ),
            BLUNDER,
        )

        # Symmetric White blunder: -4.50 into Black's forced M2 -> BLUNDER
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=-450),
                EngineScore(mate=-2),
                mover_is_white=True,
                ply=47,
                played_move=blunder_mv,
                best_move=best,
            ),
            BLUNDER,
        )

        # Short forced mate up to M5 from a fightable position (-5.50, before_win=11.7%) -> BLUNDER
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=550),
                EngineScore(mate=5),
                mover_is_white=False,
                ply=48,
                played_move=blunder_mv,
                best_move=best,
            ),
            BLUNDER,
        )

        # Deeper forced mate (M6) from -5.50 stays MISTAKE (win_drop=11.7%), not short-mate BLUNDER
        self.assertEqual(
            classify_move(
                EngineScore(centipawns=550),
                EngineScore(mate=6),
                mover_is_white=False,
                ply=48,
                played_move=blunder_mv,
                best_move=best,
            ),
            MISTAKE,
        )

        # Already being mated before (M5 -> M2 against Black) is NOT flagged as BLUNDER
        self.assertIsNone(
            classify_move(
                EngineScore(mate=5),
                EngineScore(mate=2),
                mover_is_white=False,
                ply=48,
                played_move=blunder_mv,
                best_move=best,
            )
        )

        # Already hopeless position (-10.00, before_win=2.5% < 5.0%) walking into M2 does not spam BLUNDER
        self.assertIsNone(
            classify_move(
                EngineScore(centipawns=1000),
                EngineScore(mate=2),
                mover_is_white=False,
                ply=48,
                played_move=blunder_mv,
                best_move=best,
            )
        )

        # Confirmed best move is never flagged as BLUNDER
        self.assertIsNone(
            classify_move(
                EngineScore(centipawns=423),
                EngineScore(mate=2),
                mover_is_white=False,
                ply=48,
                played_move=best,
                best_move=best,
            )
        )


if __name__ == "__main__":
    unittest.main()
