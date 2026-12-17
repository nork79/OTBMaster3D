"""Offline opening recognition from the bundled CC0 Lichess repertoire."""

import csv
from functools import lru_cache
from pathlib import Path
import re

from . import books, rules


@lru_cache(maxsize=1)
def opening_lines(folder):
    lines = {}
    for path in sorted(Path(folder).glob('*.tsv')):
        with path.open(encoding='utf-8') as stream:
            for row in csv.DictReader(stream, delimiter='\t'):
                moves = tuple(re.sub(r'\d+\.(?:\.\.)?', '', row['pgn']).split())
                lines[moves] = f"{row['name']} ({row['eco']})"
    return lines


@lru_cache(maxsize=1)
def opening_prefixes(folder):
    """Return every non-empty SAN move prefix present in the opening book."""
    prefixes = set()
    for moves in opening_lines(str(folder)):
        for length in range(1, len(moves) + 1):
            prefixes.add(moves[:length])
    return frozenset(prefixes)


@lru_cache(maxsize=2)
def _polyglot_raw_moves(book_path: str) -> dict[int, frozenset[int]]:
    """Load a Polyglot .bin book once into an in-memory map of zobrist key -> raw moves."""
    grouped: dict[int, set[int]] = {}
    with books.open_reader(book_path) as reader:
        for index in range(len(reader)):
            entry_key, raw_move, weight, _learn = reader._read_raw(index)
            if weight > 0:
                grouped.setdefault(entry_key, set()).add(raw_move)
    return {k: frozenset(v) for k, v in grouped.items()}


def is_book_move(
    board_before,
    move,
    books_dir,
    *,
    san_history=None,
    prefixes=None,
    ply: int | None = None,
    max_ply: int = 30,
) -> bool:
    """Return True if `move` matches known ECO theory by SAN prefix or Polyglot transposition."""
    base_dir = Path(books_dir)
    if san_history is not None:
        if prefixes is None:
            sources_dir = base_dir / 'sources' if (base_dir / 'sources').is_dir() else base_dir
            prefixes = opening_prefixes(str(sources_dir))
        if tuple(san_history) in prefixes:
            return True

    if ply is None:
        if san_history is not None:
            ply = len(san_history)
        else:
            fullmove = getattr(board_before, 'fullmove_number', 1)
            turn = getattr(board_before, 'turn', True)
            ply = (max(1, fullmove) - 1) * 2 + (1 if turn else 2)

    if ply > max_ply:
        return False

    book_path = base_dir / 'lichess-all.bin'
    if not book_path.is_file() and base_dir.name == 'sources':
        book_path = base_dir.parent / 'lichess-all.bin'
    if not book_path.is_file():
        return False

    index = _polyglot_raw_moves(str(book_path))
    key = books.zobrist_hash(board_before)
    raw_moves = index.get(key)
    if not raw_moves:
        return False
    return books.encode_move(board_before, move) in raw_moves


_STARTING_PREFIX = rules.STARTING_FEN.split()[:4]


@lru_cache(maxsize=1)
def _opening_max_len(folder):
    return max(map(len, opening_lines(folder)), default=0)


def detect_opening(board, folder):
    """Return the deepest named line in this board's recorded move history."""
    root_fen = board.root_fen() if hasattr(board, 'root_fen') else board.root().fen()
    if root_fen.split()[:4] != _STARTING_PREFIX:
        return None
    folder_key = str(folder)
    lines = opening_lines(folder_key)
    longest = _opening_max_len(folder_key)
    replay = board.root()
    moves = []
    found = None
    for move in board.move_stack[:longest]:
        moves.append(replay.san(move))
        replay.push(move)
        found = lines.get(tuple(moves), found)
    return found
