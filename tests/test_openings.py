import unittest
from otb_chess.chess_backend import rules
from otb_chess.chess_backend.openings import detect_opening, is_book_move
from otb_chess.services.settings import APP_DIR


class OpeningTests(unittest.TestCase):
    def test_opening_follows_history_and_takeback(self):
        board = rules.Board()
        folder = APP_DIR / 'books' / 'sources'
        self.assertIsNone(detect_opening(board, folder))
        for san in ('e4', 'e5', 'Nf3', 'Nc6', 'Bb5'):
            board.push_san(san)
        before = rules.snapshot_history(board)
        self.assertIn('Ruy Lopez', detect_opening(board, folder))
        self.assertEqual(before, rules.snapshot_history(board))
        board.pop()
        self.assertNotIn('Ruy Lopez', detect_opening(board, folder))
        self.assertIsNone(detect_opening(rules.Board('7k/8/8/8/8/8/P7/7K w - - 0 1'), folder))

    def test_transposition_safe_polyglot_book_detection(self):
        books_dir = APP_DIR / 'books'
        # Transposed QGD move order (1. Nf3 d5 2. d4 Nf6 3. c4 e6) must still be detected via Polyglot hash
        board = rules.Board()
        for san in ('Nf3', 'd5', 'd4', 'Nf6', 'c4'):
            board.push_san(san)
        mv = board.parse_san('e6')
        self.assertTrue(is_book_move(board, mv, books_dir, ply=6))

        # Beyond max_ply cap stops treating moves as book theory
        self.assertFalse(is_book_move(board, mv, books_dir, ply=35, max_ply=30))
