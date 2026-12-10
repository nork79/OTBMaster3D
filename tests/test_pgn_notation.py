"""Tests for the standalone PGN/SAN notation module (zero python-chess)."""

import ast
import io
from pathlib import Path
import unittest

from otb_chess.chess_backend import notation, values
from otb_chess.document_state import Document, History
from otb_chess_core import Board, Move


def _mv(from_alg: str, to_alg: str, promo: int | None = None) -> Move:
    f_sq = (int(from_alg[1]) - 1) * 8 + (ord(from_alg[0]) - ord("a"))
    t_sq = (int(to_alg[1]) - 1) * 8 + (ord(to_alg[0]) - ord("a"))
    return Move(f_sq, t_sq, promo)


class PgnNotationTests(unittest.TestCase):
    def test_notation_module_has_no_python_chess_imports(self):
        path = Path(__file__).resolve().parents[1] / "otb_chess" / "chess_backend" / "notation.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [node.module or ""]
            else:
                continue
            for mod in modules:
                self.assertFalse(mod == "chess" or mod.startswith("chess."), f"Imported {mod}")

    def test_san_formatting_and_parsing_disambiguation_and_specials(self):
        # File disambiguation: White knights on b1 and f3 can both reach d2.
        b_file = Board("4k3/8/8/8/8/5N2/8/1N2K3 w - - 0 1")
        self.assertEqual(notation.format_san(b_file, _mv("b1", "d2")), "Nbd2")
        self.assertEqual(notation.parse_san(b_file, "Nbd2"), _mv("b1", "d2"))

        # Rank disambiguation: White rooks on e1 and e5 can both reach e3.
        b_rank = Board("k7/8/8/4R3/8/8/8/4R1K1 w - - 0 1")
        self.assertEqual(notation.format_san(b_rank, _mv("e1", "e3")), "R1e3")
        self.assertEqual(notation.parse_san(b_rank, "R1e3"), _mv("e1", "e3"))

        # File+rank disambiguation: 3 White queens on a1, a5, e5 can all reach e1.
        b_both = Board("8/7k/8/Q3Q3/8/8/8/Q5K1 w - - 0 1")
        self.assertEqual(notation.format_san(b_both, _mv("a5", "e1")), "Qa5e1")
        self.assertEqual(notation.parse_san(b_both, "Qa5e1"), _mv("a5", "e1"))

        # Castling & zero-castling
        b_castle = Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        self.assertEqual(notation.format_san(b_castle, _mv("e1", "g1")), "O-O")
        self.assertEqual(notation.format_san(b_castle, _mv("e1", "c1")), "O-O-O")
        self.assertEqual(notation.parse_san(b_castle, "0-0"), _mv("e1", "g1"))
        self.assertEqual(notation.parse_san(b_castle, "0-0-0"), _mv("e1", "c1"))

        # En passant
        b_ep = Board("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
        self.assertEqual(notation.format_san(b_ep, _mv("e5", "d6")), "exd6")
        self.assertEqual(notation.parse_san(b_ep, "exd6"), _mv("e5", "d6"))

        # Promotions including checkmate & non-'=' notation
        b_promo = Board("7k/P7/8/8/8/8/8/6K1 w - - 0 1")
        for promo_type, letter in (
            (values.KNIGHT, "N"),
            (values.BISHOP, "B"),
            (values.ROOK, "R"),
            (values.QUEEN, "Q"),
        ):
            mv = _mv("a7", "a8", promo_type)
            formatted = notation.format_san(b_promo, mv)
            self.assertTrue(formatted.startswith(f"a8={letter}"))
            self.assertEqual(notation.parse_san(b_promo, formatted), mv)
            self.assertEqual(notation.parse_san(b_promo, f"a8{letter}"), mv)

        b_mate_promo = Board("6k1/P7/6K1/8/8/8/8/8 w - - 0 1")
        self.assertEqual(notation.format_san(b_mate_promo, _mv("a7", "a8", values.QUEEN)), "a8=Q#")

        # Ambiguous and illegal SAN rejection
        with self.assertRaises(ValueError):
            notation.parse_san(b_file, "Nd2")
        with self.assertRaises(ValueError):
            notation.parse_san(b_file, "Qh5")

    def test_pgn_parsing_comments_nags_glyphs_variations_escapes_and_bom(self):
        pgn = (
            '\ufeff'
            '% Exported with escapes and BOM\n'
            '[Event "Club \\"Match\\""]\n'
            '[White "Alice"]\n'
            '[Black "Bob"]\n\n'
            '{ Game intro } '
            '1.e4! { first move } '
            '( { start var } 1.d4 { queen pawn } 1... d5?! ( 1... Nf6 $2 ) ) '
            '1... e5 ; end-of-line comment\n'
            '2.Nf3 Nc6 3.Bb5!! a6 4.Ba4 Nf6 5.0-0 *\n\n'
            '1. c4 1/2-1/2\n'
        )
        docs = notation.read_pgn(pgn)
        self.assertEqual(len(docs), 2)
        d1, d2 = docs
        self.assertEqual(d1.headers["Event"], 'Club "Match"')
        self.assertEqual(len(d1.history.moves), 9)
        self.assertEqual(d1.history.moves[-1], _mv("e1", "g1"))
        for expected in ("Game intro", "first move", "start var", "queen pawn", "end-of-line comment", "$1", "$3", "$6", "$2", "O-O"):
            self.assertIn(expected, d1.annotated_pgn)
        self.assertEqual(d2.headers["Result"], "1/2-1/2")
        self.assertEqual(d2.history.moves, (_mv("c2", "c4"),))

        # Multiple sibling variations + idempotent roundtrip
        siblings = '[Event "Siblings"]\n\n1. e4 ( 1. d4 d5 ) ( 1. c4 e5 ) 1... e5 *\n'
        sdoc = notation.read_pgn(siblings)[0]
        re_exported = notation.export_pgn(sdoc.history, sdoc)
        self.assertEqual(re_exported, sdoc.annotated_pgn)
        self.assertIn("( 1. d4", re_exported)
        self.assertIn("( 1. c4", re_exported)
        self.assertEqual(notation.read_pgn(re_exported)[0], sdoc)

    def test_pgn_strict_error_rejection(self):
        bad_inputs = [
            "",
            "   \n\t  ",
            '[Event "Unclosed] 1. e4 *',
            "1. e4 { unclosed comment *",
            "1. e4 (1. d4 *",
            "1. e4 ) *",
            '[FEN "8/8/8/8/8/8/8/8 w - - 0 1"]\n\n*',
            "1. e5 *",
            "1. e4 (1. e5) e5 *",
            "1. e4 $ *",
        ]
        for text in bad_inputs:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    notation.read_pgn(text)

        # Excessive variation nesting depth
        deep = "1. e4 " + "(1. d4 " * (notation.MAX_VARIATION_DEPTH + 1) + ")" * (notation.MAX_VARIATION_DEPTH + 1) + " *"
        with self.assertRaises(ValueError):
            notation.read_pgn(deep)

    def test_extract_ply_clocks_formats_and_fallbacks(self):
        # Explicit TimeControl + [%clk H:MM:SS.d]
        pgn_tc = (
            '[Event "Clock"]\n'
            '[TimeControl "40/600+5:300"]\n\n'
            '1. e4 { [%clk 0:09:55.5] } 1... e5 { [%clk 0:09:40] } 2. Nf3 1-0\n'
        )
        doc_tc = notation.read_pgn(pgn_tc)[0]
        clocks_tc = notation.extract_ply_clocks(doc_tc)
        self.assertEqual(
            clocks_tc,
            [(600.0, 600.0), (595.5, 600.0), (595.5, 580.0), (595.5, 580.0)],
        )

        # Missing TimeControl falls back to first seen clock per side
        pgn_no_tc = (
            '[Event "NoTC"]\n\n'
            '1. e4 { [%clk 0:04:50] } 1... e5 { [%clk 0:04:30] } *\n'
        )
        doc_no_tc = notation.read_pgn(pgn_no_tc)[0]
        self.assertEqual(
            notation.extract_ply_clocks(doc_no_tc),
            [(290.0, 270.0), (290.0, 270.0), (290.0, 270.0)],
        )

        # No clock annotations -> empty list
        doc_plain = notation.read_pgn("1. e4 e5 *")[0]
        self.assertEqual(notation.extract_ply_clocks(doc_plain), [])
        self.assertEqual(notation.extract_ply_clocks(None), [])

    def test_parity_with_python_chess_when_installed(self):
        try:
            import chess
            import chess.pgn
        except ImportError:
            self.skipTest("python-chess not installed")

        sample_pgn = (
            '[Event "Parity"]\n'
            '[Site "Test"]\n'
            '[Date "2026.12.10"]\n'
            '[Round "1"]\n'
            '[White "W"]\n'
            '[Black "B"]\n'
            '[TimeControl "300+2"]\n'
            '[Result "*"]\n\n'
            '1. e4 { [%clk 0:05:00] } ( 1. d4 Nf6 ) 1... c5 { [%clk 0:04:58] } '
            '2. Nf3 { [%clk 0:04:55] } d6 3. d4 cxd4 4. Nxd4 Nf6 5. Nc3 a6 *\n'
        )
        ref_game = chess.pgn.read_game(io.StringIO(sample_pgn))
        ref_board = ref_game.end().board()
        ref_moves = tuple(
            Move(m.from_square, m.to_square, m.promotion) for m in ref_board.move_stack
        )
        doc = notation.read_pgn(sample_pgn)[0]
        self.assertEqual(doc.history.root_fen, ref_game.board().fen())
        self.assertEqual(doc.history.moves, ref_moves)
        self.assertEqual(doc.history.final_fen, ref_board.fen())

        # SAN parity across every mainline ply
        b_ref = ref_game.board()
        for m_ref in ref_board.move_stack:
            m_owned = Move(m_ref.from_square, m_ref.to_square, m_ref.promotion)
            self.assertEqual(notation.san(b_ref.fen(), m_owned), b_ref.san(m_ref))
            b_ref.push(m_ref)


if __name__ == "__main__":
    unittest.main()
