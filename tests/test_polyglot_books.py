"""Tests for the standalone Polyglot opening book reader and Zobrist hasher."""

import ast
from pathlib import Path
import random
import struct
import tempfile
import unittest

from otb_chess.chess_backend import books, rules, values
from otb_chess.chess_backend.position import ChessPosition
from otb_chess.services import settings
from otb_chess_core import Board as OwnedBoard, Move as OwnedMove


_SPEC_VECTORS = (
    ((), 0x463B96181691FC9C),
    (("e2e4",), 0x823C9B50FD114196),
    (("e2e4", "d7d5"), 0x0756B94461C50FB0),
    (("e2e4", "d7d5", "e4e5"), 0x662FAFB965DB29D4),
    (("e2e4", "d7d5", "e4e5", "f7f5"), 0x22A48B5A8E47FF78),
    (("e2e4", "d7d5", "e4e5", "f7f5", "e1e2"), 0x652A607CA3F242C1),
    (("e2e4", "d7d5", "e4e5", "f7f5", "e1e2", "e8f7"), 0x00FDD303C946BDD9),
    (("a2a4", "b7b5", "h2h4", "b5b4", "c2c4"), 0x3C8123EA7B067637),
    (("a2a4", "b7b5", "h2h4", "b5b4", "c2c4", "b4c3", "a1a3"), 0x5C3F9B829B279560),
)


def _uci_to_owned_move(uci: str) -> OwnedMove:
    from_sq = values.square(ord(uci[0]) - ord("a"), int(uci[1]) - 1)
    to_sq = values.square(ord(uci[2]) - ord("a"), int(uci[3]) - 1)
    promo_map = {"n": values.KNIGHT, "b": values.BISHOP, "r": values.ROOK, "q": values.QUEEN}
    promo = promo_map[uci[4]] if len(uci) == 5 else None
    return OwnedMove(from_sq, to_sq, promo)


class PolyglotBooksTests(unittest.TestCase):
    def test_books_module_has_no_python_chess_imports(self):
        root = Path(__file__).resolve().parents[1] / "otb_chess" / "chess_backend"
        for filename in ("books.py", "_polyglot_keys.py"):
            tree = ast.parse((root / filename).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules = [node.module or ""]
                else:
                    continue
                for mod in modules:
                    self.assertFalse(
                        mod == "chess" or mod.startswith("chess."),
                        f"{filename} imported {mod}",
                    )

    def test_zobrist_hash_matches_polyglot_specification_vectors(self):
        for moves, expected_hash in _SPEC_VECTORS:
            owned = OwnedBoard()
            legacy = rules.Board()
            for uci in moves:
                owned_mv = _uci_to_owned_move(uci)
                owned.push(owned_mv)
                legacy.push(rules.provider_move(owned_mv))
            pos = ChessPosition.from_board(legacy)
            raw_fen = owned.fen(raw_ep=True)

            with self.subTest(moves=moves):
                self.assertEqual(books.zobrist_hash(owned), expected_hash)
                self.assertEqual(books.zobrist_hash(legacy), expected_hash)
                self.assertEqual(books.zobrist_hash(pos), expected_hash)
                self.assertEqual(books.zobrist_hash(raw_fen), expected_hash)

    def test_zobrist_hash_pinned_en_passant(self):
        # Pinned EP pawn: c6 EP is illegal because of r@a5 vs K@e5,
        # yet Polyglot hashes the c-file EP key (pseudo-legal adjacent pawn check).
        fen_before = "4k3/2p5/8/r2PK3/8/8/8/8 b - - 0 1"
        owned = OwnedBoard(fen_before)
        legacy = rules.Board(fen_before)
        c7c5 = _uci_to_owned_move("c7c5")
        owned.push(c7c5)
        legacy.push(rules.provider_move(c7c5))
        pos = ChessPosition.from_board(legacy)

        expected_with_ep = 0x9AD98BA2468EF1EE
        expected_without_ep = 0x9AE3187AF40E988C
        raw_fen = owned.fen(raw_ep=True)

        self.assertEqual(books.zobrist_hash(owned), expected_with_ep)
        self.assertEqual(books.zobrist_hash(legacy), expected_with_ep)
        self.assertEqual(books.zobrist_hash(pos), expected_with_ep)
        self.assertEqual(books.zobrist_hash(raw_fen), expected_with_ep)
        self.assertEqual(books.zobrist_hash("4k3/8/8/r1pPK3/8/8/8/8 w - - 0 1"), expected_without_ep)
        self.assertNotEqual(expected_with_ep, expected_without_ep)

    def test_decode_and_encode_move_castling_promotions_and_non_king_e1h1(self):
        # Standard move
        e2e4 = OwnedMove(12, 28)
        self.assertEqual(e2e4.uci(), "e2e4")
        raw_e2e4 = books.encode_move(OwnedBoard(), e2e4)
        self.assertEqual(books.decode_move(raw_e2e4), e2e4)

        # Promotions
        promo_board = OwnedBoard("7k/P7/8/8/8/8/8/7K w - - 0 1")
        for promo_type, suffix in (
            (values.KNIGHT, "n"),
            (values.BISHOP, "b"),
            (values.ROOK, "r"),
            (values.QUEEN, "q"),
        ):
            mv = OwnedMove(48, 56, promo_type)
            self.assertEqual(mv.uci(), f"a7a8{suffix}")
            raw = books.encode_move(promo_board, mv)
            self.assertEqual(books.decode_move(raw), mv)

        # All 4 orthodox castling remaps (king present on e1/e8)
        castle_white = OwnedBoard("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        castle_black = OwnedBoard("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1")
        for board, uci_move, raw_expected_target in (
            (castle_white, "e1g1", 7),
            (castle_white, "e1c1", 0),
            (castle_black, "e8g8", 63),
            (castle_black, "e8c8", 56),
        ):
            mv = _uci_to_owned_move(uci_move)
            raw = books.encode_move(board, mv)
            self.assertEqual(raw & 0x3F, raw_expected_target)
            pieces, turn, _, _ = books._parse_board_state(board)
            decoded = books.decode_move(raw, pieces=pieces, turn=turn)
            self.assertEqual(decoded, mv)

        # Rook moving e1->h1 must NOT be remapped to e1->g1
        rook_board = OwnedBoard("k7/8/8/8/8/8/8/4R2K w - - 0 1")
        rook_mv = _uci_to_owned_move("e1h1")
        raw_rook = books.encode_move(rook_board, rook_mv)
        pieces, turn, _, _ = books._parse_board_state(rook_board)
        self.assertEqual(books.decode_move(raw_rook, pieces=pieces, turn=turn), rook_mv)

        # Invalid promotion code (> 4) must raise ValueError
        bad_raw = (5 << 12) | (12 << 6) | 28
        with self.assertRaises(ValueError):
            books.decode_move(bad_raw)

    def test_reader_empty_file_truncated_bytes_filters_and_selectors(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            # 0-byte book
            empty_path = root / "empty.bin"
            empty_path.write_bytes(b"")
            with books.open_reader(empty_path) as rd:
                self.assertEqual(len(rd), 0)
                self.assertEqual(list(rd), [])
                self.assertEqual(list(rd.find_all(OwnedBoard())), [])
                self.assertIsNone(rd.get(OwnedBoard()))
                with self.assertRaises(IndexError):
                    _ = rd[0]
                with self.assertRaises(IndexError):
                    rd.find(OwnedBoard())
                with self.assertRaises(IndexError):
                    rd.choice(OwnedBoard())
                with self.assertRaises(IndexError):
                    rd.weighted_choice(OwnedBoard())
                rd.close()  # idempotent

            # <16 bytes truncated book
            trunc_path = root / "trunc.bin"
            trunc_path.write_bytes(b"\x01\x02\x03\x04\x05")
            with books.open_reader(trunc_path) as rd:
                self.assertEqual(len(rd), 0)
                self.assertEqual(list(rd.find_all(OwnedBoard())), [])

            # Multi-entry book with startpos moves + corrupted promo entry + castling entry
            start_board = OwnedBoard()
            start_key = books.zobrist_hash(start_board)
            e4 = _uci_to_owned_move("e2e4")
            d4 = _uci_to_owned_move("d2d4")
            c4 = _uci_to_owned_move("c2c4")

            castle_board = OwnedBoard("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
            castle_key = books.zobrist_hash(castle_board)
            oo = _uci_to_owned_move("e1g1")

            records = [
                (start_key, books.encode_move(start_board, e4), 100, 1),
                (start_key, books.encode_move(start_board, d4), 50, 2),
                (start_key, books.encode_move(start_board, c4), 0, 0),
                (start_key, (6 << 12) | (12 << 6) | 28, 80, 0),  # corrupted promo_code=6
                (castle_key, books.encode_move(castle_board, oo), 25, 0),
            ]
            records.sort(key=lambda rec: rec[0])

            multi_path = root / "multi.bin"
            with multi_path.open("wb") as handle:
                for key, raw, weight, learn in records:
                    handle.write(struct.pack(">QHHI", key, raw, weight, learn))

            with books.open_reader(multi_path) as rd:
                self.assertEqual(len(rd), 5)
                self.assertEqual(rd[-1].key, records[-1][0])
                with self.assertRaises(IndexError):
                    _ = rd[5]
                with self.assertRaises(IndexError):
                    _ = rd[-6]

                found = list(rd.find_all(start_board))
                self.assertEqual([e.move for e in found], [e4, d4])

                found_zero = list(rd.find_all(start_board, minimum_weight=0))
                self.assertEqual([e.move for e in found_zero], [e4, d4, c4])

                filtered = list(rd.find_all(start_board, exclude_moves=[e4]))
                self.assertEqual([e.move for e in filtered], [d4])

                self.assertEqual(rd.find(start_board).move, e4)
                self.assertEqual(rd.get(start_board, exclude_moves=[e4]).move, d4)
                self.assertIsNone(rd.get(start_board, exclude_moves=[e4, d4]))

                rng = random.Random(42)
                self.assertIn(rd.choice(start_board, rng=rng).move, {e4, d4})
                self.assertIn(rd.weighted_choice(start_board, rng=rng).move, {e4, d4})

                castle_entries = list(rd.find_all(castle_board))
                self.assertEqual(len(castle_entries), 1)
                self.assertEqual(castle_entries[0].move, oo)
                self.assertEqual(castle_entries[0].move.uci(), "e1g1")

    def test_bundled_lichess_books_with_owned_board_and_castling_lines(self):
        for name, expected_first in (("all", None), ("e4", "e2e4"), ("d4", "d2d4")):
            path = settings.BOOK_DIR / f"lichess-{name}.bin"
            with self.subTest(book=name), books.open_reader(path) as book:
                board = OwnedBoard()
                first = list(book.find_all(board))
                self.assertTrue(first)
                self.assertTrue(all(board.is_legal(e.move) for e in first))
                if expected_first:
                    self.assertEqual({e.move.uci() for e in first}, {expected_first})

                # Walk Ruy Lopez up to White 5. O-O and verify castling entry in book.
                if name in ("all", "e4"):
                    ruy = OwnedBoard()
                    for uci in ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4", "g8f6"):
                        ruy.push(_uci_to_owned_move(uci))
                    ruy_entries = list(book.find_all(ruy))
                    self.assertTrue(ruy_entries)
                    self.assertTrue(all(ruy.is_legal(e.move) for e in ruy_entries))
                    self.assertIn("e1g1", {e.move.uci() for e in ruy_entries})

    def test_lichess_unorthodox_and_gambits_books(self):
        unorthodox_path = settings.BOOK_DIR / "lichess-unorthodox.bin"
        self.assertTrue(unorthodox_path.is_file())
        standard_white = {"e2e4", "d2d4", "c2c4", "g1f3"}
        with books.open_reader(unorthodox_path) as book:
            start = OwnedBoard()
            first = list(book.find_all(start))
            self.assertTrue(first)
            self.assertTrue(all(start.is_legal(e.move) for e in first))
            self.assertTrue(
                all(e.move.uci() not in standard_white for e in first),
                f"Unexpected standard first moves in unorthodox book: {[e.move.uci() for e in first]}",
            )
            for first_uci in ("e2e4", "d2d4"):
                after = OwnedBoard()
                after.push(_uci_to_owned_move(first_uci))
                replies = list(book.find_all(after))
                self.assertTrue(replies, f"Expected unorthodox Black replies after {first_uci}")
                self.assertTrue(all(after.is_legal(e.move) for e in replies))

        gambits_path = settings.BOOK_DIR / "lichess-gambits.bin"
        self.assertTrue(gambits_path.is_file())
        with books.open_reader(gambits_path) as book:
            start = OwnedBoard()
            first = list(book.find_all(start))
            self.assertTrue(first)
            self.assertTrue(all(start.is_legal(e.move) for e in first))

    def test_all_books_in_book_dir_open_with_legal_start_moves(self):
        bin_files = sorted(settings.BOOK_DIR.glob("*.bin"))
        self.assertTrue(bin_files)
        start = OwnedBoard()
        for path in bin_files:
            with self.subTest(book=path.name):
                size = path.stat().st_size
                self.assertGreater(size, 0)
                self.assertEqual(size % 16, 0)
                with books.open_reader(path) as book:
                    entries = list(book.find_all(start))
                    self.assertTrue(entries, f"{path.name} has no starting-position moves")
                    self.assertTrue(all(start.is_legal(e.move) for e in entries))

    def test_parity_with_python_chess_when_installed(self):
        try:
            import chess
            import chess.polyglot
        except ImportError:
            self.skipTest("python-chess not installed")

        path = settings.BOOK_DIR / "lichess-all.bin"
        lines = [
            (),
            ("e2e4",),
            ("e2e4", "e7e5"),
            ("e2e4", "c7c5"),
            ("e2e4", "e7e6"),
            ("d2d4",),
            ("d2d4", "d7d5"),
            ("d2d4", "g8f6", "c2c4", "e7e6"),
            ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4", "g8f6"),
            ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4", "g8f6", "e1g1"),
            ("d2d4", "g8f6", "c2c4", "g7g6", "b1c3", "f8g7", "e2e4", "d7d6", "g1f3", "e8g8"),
        ]
        with books.open_reader(path) as owned_rd, chess.polyglot.open_reader(path) as ref_rd:
            for line in lines:
                owned_board = OwnedBoard()
                ref_board = chess.Board()
                for uci in line:
                    owned_board.push(_uci_to_owned_move(uci))
                    ref_board.push_uci(uci)
                owned_entries = [
                    (e.key, e.raw_move, e.weight, e.learn, e.move.uci())
                    for e in owned_rd.find_all(owned_board)
                ]
                ref_entries = [
                    (e.key, e.raw_move, e.weight, e.learn, e.move.uci())
                    for e in ref_rd.find_all(ref_board)
                ]
                self.assertEqual(owned_entries, ref_entries, f"Mismatch on line {line}")


if __name__ == "__main__":
    unittest.main()
