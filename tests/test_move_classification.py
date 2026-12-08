"""Unit tests for post-game move classification, symbols, and colors."""

import unittest

import chess

from otb_chess.core.move_classification import (
    BLUNDER,
    BRILLIANT,
    GREAT,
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

        # Interesting (!? - lightblue)
        interesting_w = classify_move(EngineScore(centipawns=50), EngineScore(centipawns=-40),
                                      mover_is_white=True, ply=10, played_move=other, best_move=best)
        self.assertEqual(interesting_w, INTERESTING)
        self.assertEqual((interesting_w.symbol, interesting_w.label, interesting_w.color),
                         ("!?", "Interesting", "#64b5f6"))

        interesting_b = classify_move(EngineScore(centipawns=-50), EngineScore(centipawns=40),
                                      mover_is_white=False, ply=10, played_move=other, best_move=best)
        self.assertEqual(interesting_b, INTERESTING)

        # Brilliant (!! - aqua)
        brilliant_w = classify_move(EngineScore(centipawns=20), EngineScore(centipawns=250),
                                    mover_is_white=True, ply=14, played_move=best, best_move=best,
                                    material_delta=-320, is_tactical=True)
        self.assertEqual(brilliant_w, BRILLIANT)
        self.assertEqual((brilliant_w.symbol, brilliant_w.label, brilliant_w.color),
                         ("!!", "Brilliant", "#76ff03"))

        brilliant_b = classify_move(EngineScore(centipawns=-20), EngineScore(centipawns=-260),
                                    mover_is_white=False, ply=14, played_move=best, best_move=best,
                                    material_delta=-330, is_tactical=True)
        self.assertEqual(brilliant_b, BRILLIANT)

        # Great move (! - dark blue)
        great_w = classify_move(EngineScore(centipawns=20), EngineScore(centipawns=180),
                                mover_is_white=True, ply=12, played_move=best, best_move=best,
                                material_delta=0, is_tactical=True)
        self.assertEqual(great_w, GREAT)
        self.assertEqual((great_w.symbol, great_w.label, great_w.color),
                         ("!", "Great move", "#1e60d5"))

        great_mate_b = classify_move(EngineScore(centipawns=-200), EngineScore(mate=-1),
                                     mover_is_white=False, ply=20, played_move=best, best_move=best)
        self.assertEqual(great_mate_b, GREAT)

        # Routine / solid moves return None
        routine = classify_move(EngineScore(centipawns=30), EngineScore(centipawns=25),
                                mover_is_white=True, ply=2, played_move=best, best_move=best)
        self.assertIsNone(routine)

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


if __name__ == "__main__":
    unittest.main()
