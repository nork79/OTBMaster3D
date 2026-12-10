"""Unit tests for post-game move classification, symbols, and colors."""

import unittest

from otb_chess.chess_backend import rules as chess

from otb_chess.core.move_classification import (
    BLUNDER,
    BRILLIANT,
    GREAT,
    INACCURACY,
    INTERESTING,
    MISTAKE,
    classify_move,
    is_piece_sacrifice,
    material_balance,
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


if __name__ == "__main__":
    unittest.main()
