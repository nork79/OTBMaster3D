"""Standalone Polyglot (.bin) opening book reader and Zobrist hasher."""

from collections.abc import Iterator
from dataclasses import dataclass
import mmap
import os
import random
import struct

from otb_chess_core import Move
from otb_chess.chess_backend import values
from ._polyglot_keys import POLYGLOT_RANDOM_ARRAY

__all__ = [
    "Entry",
    "MemoryMappedReader",
    "open_reader",
    "zobrist_hash",
    "decode_move",
    "encode_move",
]

_ENTRY_STRUCT = struct.Struct(">QHHI")
_KEY_STRUCT = struct.Struct(">Q")

_FEN_PIECES = {
    "p": (values.PAWN, values.BLACK),
    "P": (values.PAWN, values.WHITE),
    "n": (values.KNIGHT, values.BLACK),
    "N": (values.KNIGHT, values.WHITE),
    "b": (values.BISHOP, values.BLACK),
    "B": (values.BISHOP, values.WHITE),
    "r": (values.ROOK, values.BLACK),
    "R": (values.ROOK, values.WHITE),
    "q": (values.QUEEN, values.BLACK),
    "Q": (values.QUEEN, values.WHITE),
    "k": (values.KING, values.BLACK),
    "K": (values.KING, values.WHITE),
}

_PROMOTION_FROM_CODE = {
    0: None,
    1: values.KNIGHT,
    2: values.BISHOP,
    3: values.ROOK,
    4: values.QUEEN,
}

# Polyglot encodes orthodox castling as king-to-rook (e1h1, e1a1, e8h8, e8a8).
_POLYGLOT_CASTLE_TO_ORTHODOX = {
    (4, 7, values.WHITE): 6,
    (4, 0, values.WHITE): 2,
    (60, 63, values.BLACK): 62,
    (60, 56, values.BLACK): 58,
}

_ORTHODOX_CASTLE_TO_POLYGLOT = {
    (4, 6, values.WHITE): 7,
    (4, 2, values.WHITE): 0,
    (60, 62, values.BLACK): 63,
    (60, 58, values.BLACK): 56,
}


@dataclass(frozen=True, slots=True)
class Entry:
    """Single 16-byte record decoded from a Polyglot opening book."""

    key: int
    raw_move: int
    weight: int
    learn: int
    move: Move


def _extract_fen(board) -> str:
    if isinstance(board, str):
        return board
    fen_fn = getattr(board, "fen", None)
    if fen_fn is None:
        raise TypeError("Expected a FEN string or board object with .fen()")
    try:
        return fen_fn(en_passant="fen")
    except TypeError:
        try:
            return fen_fn(raw_ep=True)
        except TypeError:
            return fen_fn()


def _parse_board_state(
    board,
) -> tuple[dict[int, tuple[int, bool]], bool, str, int | None]:
    fen = _extract_fen(board).strip()
    fields = fen.split()
    if len(fields) < 4 or len(fields) > 6:
        raise ValueError(f"Invalid FEN field count: {fen!r}")

    placement, active_color, castling, ep = fields[:4]
    ranks = placement.split("/")
    if len(ranks) != 8:
        raise ValueError(f"Invalid FEN piece placement: {placement!r}")

    pieces: dict[int, tuple[int, bool]] = {}
    for rank_idx, rank_str in enumerate(ranks):
        board_rank = 7 - rank_idx
        file_idx = 0
        for ch in rank_str:
            if "1" <= ch <= "8":
                file_idx += int(ch)
            elif ch in _FEN_PIECES:
                if file_idx >= 8:
                    raise ValueError(f"FEN rank overflow in {rank_str!r}")
                pieces[board_rank * 8 + file_idx] = _FEN_PIECES[ch]
                file_idx += 1
            else:
                raise ValueError(f"Invalid FEN piece character {ch!r}")
        if file_idx != 8:
            raise ValueError(f"Invalid FEN rank width in {rank_str!r}")

    if active_color == "w":
        turn = values.WHITE
    elif active_color == "b":
        turn = values.BLACK
    else:
        raise ValueError(f"Invalid active color {active_color!r}")

    if castling != "-" and (not castling or any(ch not in "KQkq" for ch in castling)):
        raise ValueError(f"Invalid castling rights {castling!r}")

    if ep == "-":
        ep_square = None
    elif len(ep) == 2 and "a" <= ep[0] <= "h" and "1" <= ep[1] <= "8":
        ep_square = (ord(ep[0]) - ord("a")) + 8 * (int(ep[1]) - 1)
    else:
        raise ValueError(f"Invalid en passant square {ep!r}")

    return pieces, turn, castling, ep_square


def _zobrist_hash_state(
    pieces: dict[int, tuple[int, bool]],
    turn: bool,
    castling: str,
    ep_square: int | None,
) -> int:
    key = 0
    for sq, (piece_type, color) in pieces.items():
        kind = 2 * (piece_type - 1) + (1 if color else 0)
        key ^= POLYGLOT_RANDOM_ARRAY[64 * kind + sq]

    if "K" in castling:
        key ^= POLYGLOT_RANDOM_ARRAY[768]
    if "Q" in castling:
        key ^= POLYGLOT_RANDOM_ARRAY[769]
    if "k" in castling:
        key ^= POLYGLOT_RANDOM_ARRAY[770]
    if "q" in castling:
        key ^= POLYGLOT_RANDOM_ARRAY[771]

    # Polyglot hashes the en passant file only when an enemy pawn sits beside the
    # target pawn on the expected rank (pseudo-legal EP capture check).
    if ep_square is not None:
        ep_file = ep_square % 8
        ep_rank = ep_square // 8
        expected_ep_rank = 5 if turn else 2
        pawn_rank = 4 if turn else 3
        if ep_rank == expected_ep_rank:
            has_ep_pawn = (
                (ep_file > 0 and pieces.get(pawn_rank * 8 + ep_file - 1) == (values.PAWN, turn))
                or (ep_file < 7 and pieces.get(pawn_rank * 8 + ep_file + 1) == (values.PAWN, turn))
            )
            if has_ep_pawn:
                key ^= POLYGLOT_RANDOM_ARRAY[772 + ep_file]

    if turn:
        key ^= POLYGLOT_RANDOM_ARRAY[780]

    return key


def zobrist_hash(board) -> int:
    """Compute the 64-bit Polyglot Zobrist hash for a board or FEN string."""
    pieces, turn, castling, ep_square = _parse_board_state(board)
    return _zobrist_hash_state(pieces, turn, castling, ep_square)


def decode_move(
    raw_move: int,
    *,
    pieces: dict[int, tuple[int, bool]] | None = None,
    turn: bool | None = None,
) -> Move:
    """Decode a 16-bit Polyglot raw move into an owned Move."""
    to_sq = raw_move & 0x3F
    from_sq = (raw_move >> 6) & 0x3F
    promo_code = (raw_move >> 12) & 0x7
    if promo_code not in _PROMOTION_FROM_CODE:
        raise ValueError(f"Invalid Polyglot promotion code: {promo_code}")
    promotion = _PROMOTION_FROM_CODE[promo_code]

    if promotion is None and pieces is not None and turn is not None:
        if pieces.get(from_sq) == (values.KING, turn):
            to_sq = _POLYGLOT_CASTLE_TO_ORTHODOX.get((from_sq, to_sq, turn), to_sq)

    return Move(from_sq, to_sq, promotion)


def encode_move(board, move) -> int:
    """Encode an orthodox move on ``board`` into its 16-bit Polyglot integer."""
    pieces, turn, _, _ = _parse_board_state(board)
    from_sq = move.from_square
    to_sq = move.to_square
    promotion = getattr(move, "promotion", None)

    if promotion is None and pieces.get(from_sq) == (values.KING, turn) and abs(to_sq - from_sq) == 2:
        to_sq = _ORTHODOX_CASTLE_TO_POLYGLOT.get((from_sq, to_sq, turn), to_sq)

    promo_bits = ((promotion or 1) - 1) << 12
    return to_sq | (from_sq << 6) | promo_bits


class MemoryMappedReader:
    """Memory-mapped reader for sorted Polyglot (.bin) opening books."""

    def __init__(self, path):
        self._file = open(os.fspath(path), "rb")
        self._mmap: mmap.mmap | None = None
        self._count = 0
        try:
            size = os.fstat(self._file.fileno()).st_size
            if size >= _ENTRY_STRUCT.size:
                self._mmap = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ)
                self._count = size // _ENTRY_STRUCT.size
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        if self._mmap is not None:
            self._mmap.close()
            self._mmap = None
        if self._file is not None:
            self._file.close()
            self._file = None

    def __enter__(self) -> "MemoryMappedReader":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def __len__(self) -> int:
        return self._count

    def _read_raw(self, index: int) -> tuple[int, int, int, int]:
        assert self._mmap is not None
        return _ENTRY_STRUCT.unpack_from(self._mmap, index * _ENTRY_STRUCT.size)

    def __getitem__(self, index: int) -> Entry:
        if index < 0:
            index += self._count
        if index < 0 or index >= self._count or self._mmap is None:
            raise IndexError("Polyglot entry index out of range")
        key, raw_move, weight, learn = self._read_raw(index)
        return Entry(key, raw_move, weight, learn, decode_move(raw_move))

    def __iter__(self) -> Iterator[Entry]:
        for index in range(self._count):
            yield self[index]

    def _bisect_left(self, key: int) -> int:
        if self._mmap is None or self._count == 0:
            return 0
        low = 0
        high = self._count
        while low < high:
            mid = (low + high) // 2
            mid_key = _KEY_STRUCT.unpack_from(self._mmap, mid * _ENTRY_STRUCT.size)[0]
            if mid_key < key:
                low = mid + 1
            else:
                high = mid
        return low

    def find_all(
        self,
        board,
        *,
        minimum_weight: int = 1,
        exclude_moves=(),
    ) -> Iterator[Entry]:
        if self._mmap is None or self._count == 0:
            return

        if isinstance(board, int):
            key = board
            pieces = None
            turn = None
        else:
            pieces, turn, castling, ep_square = _parse_board_state(board)
            key = _zobrist_hash_state(pieces, turn, castling, ep_square)

        excluded = {
            (m.from_square, m.to_square, getattr(m, "promotion", None))
            for m in exclude_moves
        }

        index = self._bisect_left(key)
        while index < self._count:
            entry_key, raw_move, weight, learn = self._read_raw(index)
            index += 1
            if entry_key != key:
                break
            if weight < minimum_weight:
                continue
            try:
                move = decode_move(raw_move, pieces=pieces, turn=turn)
            except ValueError:
                continue
            if (move.from_square, move.to_square, move.promotion) in excluded:
                continue
            yield Entry(entry_key, raw_move, weight, learn, move)

    def find(
        self,
        board,
        *,
        minimum_weight: int = 1,
        exclude_moves=(),
    ) -> Entry:
        entries = list(self.find_all(board, minimum_weight=minimum_weight, exclude_moves=exclude_moves))
        if not entries:
            raise IndexError("No matching entries in opening book")
        return max(entries, key=lambda entry: entry.weight)

    def get(
        self,
        board,
        *,
        minimum_weight: int = 1,
        exclude_moves=(),
    ) -> Entry | None:
        try:
            return self.find(board, minimum_weight=minimum_weight, exclude_moves=exclude_moves)
        except IndexError:
            return None

    def choice(
        self,
        board,
        *,
        minimum_weight: int = 1,
        exclude_moves=(),
        rng=None,
    ) -> Entry:
        entries = list(self.find_all(board, minimum_weight=minimum_weight, exclude_moves=exclude_moves))
        if not entries:
            raise IndexError("No matching entries in opening book")
        chooser = rng if rng is not None else random
        return chooser.choice(entries)

    def weighted_choice(
        self,
        board,
        *,
        exclude_moves=(),
        rng=None,
    ) -> Entry:
        entries = list(self.find_all(board, exclude_moves=exclude_moves))
        if not entries:
            raise IndexError("No matching entries in opening book")
        chooser = rng if rng is not None else random
        weights = [max(1, entry.weight) for entry in entries]
        return chooser.choices(entries, weights=weights, k=1)[0]


def open_reader(path) -> MemoryMappedReader:
    """Open a Polyglot (.bin) opening book reader context manager."""
    return MemoryMappedReader(path)
