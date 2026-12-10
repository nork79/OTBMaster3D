"""Standalone chess rules provider backed by otb_chess_core (MIT)."""

from otb_chess_core import Board as _CoreBoard, Move, Piece
from otb_chess.document_state import History
import otb_chess.chess_backend.values as _values
from otb_chess.chess_backend.values import (
    BISHOP,
    BLACK,
    COLORS,
    KING,
    KNIGHT,
    PAWN,
    PIECE_TYPES,
    QUEEN,
    ROOK,
    SQUARES,
    STARTING_FEN,
    WHITE,
    piece_symbol,
    square,
    square_file,
    square_name,
    square_rank,
)
from . import notation

_CASTLING_BITS = (
    ("K", 1 << 7),
    ("Q", 1 << 0),
    ("k", 1 << 63),
    ("q", 1 << 56),
)
_KNIGHT_OFFSETS = (
    (-2, -1), (-2, 1), (-1, -2), (-1, 2),
    (1, -2), (1, 2), (2, -1), (2, 1),
)
_KING_OFFSETS = (
    (-1, -1), (-1, 0), (-1, 1),
    (0, -1),           (0, 1),
    (1, -1),  (1, 0),  (1, 1),
)
_ORTHO_DIRS = ((-1, 0), (1, 0), (0, -1), (0, 1))
_DIAG_DIRS = ((-1, -1), (-1, 1), (1, -1), (1, 1))


def _coerce_move(move) -> Move:
    if isinstance(move, Move):
        return move
    return Move(move.from_square, move.to_square, getattr(move, "promotion", None))


def _rep_key(core: _CoreBoard) -> tuple[str, ...]:
    return tuple(core.fen(raw_ep=False).split()[:4])


def _ep_from_raw_fen(fen: str) -> int | None:
    ep = fen.split()[3]
    if ep == "-":
        return None
    return (ord(ep[0]) - ord("a")) + 8 * (int(ep[1]) - 1)


def _format_draft_fen(
    pieces: dict[int, Piece],
    turn: bool,
    castling_rights: int,
    ep_square: int | None,
    halfmove_clock: int,
    fullmove_number: int,
) -> str:
    rows: list[str] = []
    for rank in range(7, -1, -1):
        empty = 0
        row_chars: list[str] = []
        for file_idx in range(8):
            piece = pieces.get(rank * 8 + file_idx)
            if piece is None:
                empty += 1
            else:
                if empty:
                    row_chars.append(str(empty))
                    empty = 0
                row_chars.append(piece.symbol())
        if empty:
            row_chars.append(str(empty))
        rows.append("".join(row_chars))
    turn_str = "w" if turn == WHITE else "b"
    castle_str = "".join(letter for letter, mask in _CASTLING_BITS if castling_rights & mask) or "-"
    ep_str = square_name(ep_square) if ep_square is not None else "-"
    return f"{'/'.join(rows)} {turn_str} {castle_str} {ep_str} {halfmove_clock} {fullmove_number}"


def _parse_fen_fields(fen: str) -> tuple[dict[int, Piece], bool, int, int | None, int, int, str]:
    if not isinstance(fen, str):
        raise ValueError("FEN must be a string")
    fields = fen.strip().split()
    if len(fields) == 4:
        fields = fields + ["0", "1"]
    elif len(fields) != 6:
        raise ValueError("FEN must have six fields")

    placement, active_color, castling, ep, half_s, full_s = fields
    ranks = placement.split("/")
    if len(ranks) != 8:
        raise ValueError("FEN placement must have 8 ranks")

    pieces: dict[int, Piece] = {}
    for rank_idx, rank_str in enumerate(ranks):
        board_rank = 7 - rank_idx
        file_idx = 0
        for ch in rank_str:
            if "1" <= ch <= "8":
                file_idx += int(ch)
            else:
                try:
                    piece = Piece.from_symbol(ch)
                except ValueError as exc:
                    raise ValueError(f"Invalid piece character {ch!r} in FEN") from exc
                if file_idx >= 8:
                    raise ValueError("FEN rank exceeds 8 files")
                pieces[board_rank * 8 + file_idx] = piece
                file_idx += 1
        if file_idx != 8:
            raise ValueError("FEN rank must span exactly 8 files")

    if active_color == "w":
        turn = WHITE
    elif active_color == "b":
        turn = BLACK
    else:
        raise ValueError(f"Invalid active color {active_color!r}")

    if castling == "-":
        castling_rights = 0
    elif castling and all(ch in "KQkq" for ch in castling):
        castling_rights = 0
        for letter, mask in _CASTLING_BITS:
            if letter in castling:
                castling_rights |= mask
    else:
        raise ValueError(f"Invalid castling rights {castling!r}")

    if ep == "-":
        ep_square = None
    elif len(ep) == 2 and "a" <= ep[0] <= "h" and "1" <= ep[1] <= "8":
        ep_square = (ord(ep[0]) - ord("a")) + 8 * (int(ep[1]) - 1)
    else:
        raise ValueError(f"Invalid en passant square {ep!r}")

    if not half_s.isascii() or not half_s.isdecimal() or not full_s.isascii() or not full_s.isdecimal():
        raise ValueError("FEN move counters must be nonnegative integers")
    halfmove = int(half_s)
    fullmove = int(full_s)
    if fullmove < 1:
        raise ValueError("FEN fullmove number must be positive")

    canonical = _format_draft_fen(pieces, turn, castling_rights, ep_square, halfmove, fullmove)
    return pieces, turn, castling_rights, ep_square, halfmove, fullmove, canonical


class _LegalMoveSet:
    """Iterable legal-move collection supporting ``len``, ``in``, and ``count``."""

    __slots__ = ("_moves", "_lookup")

    def __init__(self, moves: tuple[Move, ...]):
        self._moves = moves
        self._lookup = frozenset(moves)

    def __iter__(self):
        return iter(self._moves)

    def __len__(self) -> int:
        return len(self._moves)

    def __bool__(self) -> bool:
        return bool(self._moves)

    def count(self) -> int:
        return len(self._moves)

    def __contains__(self, move) -> bool:
        try:
            return _coerce_move(move) in self._lookup
        except (AttributeError, ValueError, TypeError):
            return False


class Board:
    """Chess board supporting full move legality, history, and draft setup editing."""

    def __init__(self, fen: str | None = STARTING_FEN):
        self._core: _CoreBoard | None = None
        self._rep_stack: list[tuple[str, ...]] = []
        self._history_snapshots: list[tuple[str, Move]] = []
        self._draft_pieces: dict[int, Piece] = {}
        self._draft_turn: bool = WHITE
        self._draft_castling: int = 0
        self._draft_ep: int | None = None
        self._draft_half: int = 0
        self._draft_full: int = 1
        if fen is None:
            self.clear()
        else:
            self.set_fen(fen)

    @classmethod
    def empty(cls) -> "Board":
        return cls(None)

    @classmethod
    def _from_core(
        cls,
        core: _CoreBoard,
        rep_stack: list[tuple[str, ...]],
        history_snapshots: list[tuple[str, Move]] | None = None,
    ) -> "Board":
        obj = cls.__new__(cls)
        obj._core = core
        obj._rep_stack = rep_stack
        obj._history_snapshots = list(history_snapshots) if history_snapshots is not None else []
        obj._draft_pieces = {}
        obj._draft_turn = WHITE
        obj._draft_castling = 0
        obj._draft_ep = None
        obj._draft_half = 0
        obj._draft_full = 1
        return obj

    def _enter_draft(self) -> None:
        if self._core is None:
            return
        raw = self._core.fen(raw_ep=True)
        pieces, turn, castling_rights, ep_square, half, full, _ = _parse_fen_fields(raw)
        self._draft_pieces = pieces
        self._draft_turn = turn
        self._draft_castling = castling_rights
        self._draft_ep = ep_square
        self._draft_half = half
        self._draft_full = full
        self._core = None
        self._rep_stack = []

    def _recompile_draft(self, *, keep_history: bool = False) -> None:
        fen_str = _format_draft_fen(
            self._draft_pieces,
            self._draft_turn,
            self._draft_castling,
            self._draft_ep,
            self._draft_half,
            self._draft_full,
        )
        try:
            core = _CoreBoard(fen_str)
        except ValueError:
            self._core = None
            if not keep_history:
                self._rep_stack = []
            return
        self._core = core
        if keep_history and self._rep_stack:
            self._rep_stack[-1] = _rep_key(core)
        else:
            self._rep_stack = [_rep_key(core)]

    def set_fen(self, fen: str) -> None:
        pieces, turn, castling_rights, ep_square, half, full, canonical = _parse_fen_fields(fen)
        self._draft_pieces = pieces
        self._draft_turn = turn
        self._draft_castling = castling_rights
        self._draft_ep = ep_square
        self._draft_half = half
        self._draft_full = full
        self._history_snapshots = []
        try:
            core = _CoreBoard(canonical)
        except ValueError:
            self._core = None
            self._rep_stack = []
            return
        self._core = core
        self._rep_stack = [_rep_key(core)]

    def reset(self) -> None:
        self.set_fen(STARTING_FEN)

    def clear(self) -> None:
        self._core = None
        self._rep_stack = []
        self._history_snapshots = []
        self._draft_pieces = {}
        self._draft_turn = WHITE
        self._draft_castling = 0
        self._draft_ep = None
        self._draft_half = 0
        self._draft_full = 1

    def clear_board(self) -> None:
        self.clear()

    @property
    def turn(self) -> bool:
        return self._core.turn if self._core is not None else self._draft_turn

    @turn.setter
    def turn(self, value: bool) -> None:
        self._enter_draft()
        self._draft_turn = bool(value)
        self._recompile_draft(keep_history=True)

    @property
    def castling_rights(self) -> int:
        if self._core is not None:
            castle_str = self._core.fen(raw_ep=True).split()[2]
            mask = 0
            for letter, bit in _CASTLING_BITS:
                if letter in castle_str:
                    mask |= bit
            return mask
        return self._draft_castling

    @castling_rights.setter
    def castling_rights(self, mask: int) -> None:
        self._enter_draft()
        self._draft_castling = int(mask)
        self._recompile_draft()

    @property
    def ep_square(self) -> int | None:
        if self._core is not None:
            return _ep_from_raw_fen(self._core.fen(raw_ep=True))
        return self._draft_ep

    @ep_square.setter
    def ep_square(self, value: int | None) -> None:
        self._enter_draft()
        self._draft_ep = int(value) if value is not None else None
        self._recompile_draft()

    @property
    def halfmove_clock(self) -> int:
        return self._core.halfmove_clock if self._core is not None else self._draft_half

    @halfmove_clock.setter
    def halfmove_clock(self, value: int) -> None:
        self._enter_draft()
        self._draft_half = max(0, int(value))
        self._recompile_draft()

    @property
    def fullmove_number(self) -> int:
        return self._core.fullmove_number if self._core is not None else self._draft_full

    @fullmove_number.setter
    def fullmove_number(self, value: int) -> None:
        self._enter_draft()
        self._draft_full = max(1, int(value))
        self._recompile_draft()

    @property
    def move_stack(self) -> list[Move]:
        return [mv for _, mv in self._history_snapshots]

    @property
    def legal_moves(self) -> _LegalMoveSet:
        return _LegalMoveSet(self._core.legal_moves() if self._core is not None else ())

    def piece_at(self, sq: int) -> Piece | None:
        if self._core is not None:
            return self._core.piece_at(sq)
        if not 0 <= sq < 64:
            raise ValueError("Square must be an integer from 0 to 63")
        return self._draft_pieces.get(sq)

    def piece_map(self) -> dict[int, Piece]:
        if self._core is not None:
            return self._core.piece_map()
        return dict(self._draft_pieces)

    def set_piece_at(self, sq: int, piece: Piece | None) -> None:
        if not 0 <= sq < 64:
            raise ValueError("Square must be an integer from 0 to 63")
        self._enter_draft()
        if piece is None:
            self._draft_pieces.pop(sq, None)
        else:
            self._draft_pieces[sq] = Piece(piece.piece_type, piece.color)
        self._recompile_draft()

    def remove_piece_at(self, sq: int) -> Piece | None:
        if not 0 <= sq < 64:
            raise ValueError("Square must be an integer from 0 to 63")
        self._enter_draft()
        removed = self._draft_pieces.pop(sq, None)
        self._recompile_draft()
        return removed

    def king(self, color: bool) -> int | None:
        target = Piece(KING, color)
        if self._core is not None:
            for sq in range(64):
                if self._core.piece_at(sq) == target:
                    return sq
            return None
        for sq, piece in self._draft_pieces.items():
            if piece == target:
                return sq
        return None

    def is_valid(self) -> bool:
        return self._core is not None

    def fen(self, *, en_passant: str = "legal") -> str:
        if self._core is not None:
            return self._core.fen(raw_ep=(en_passant == "fen"))
        return _format_draft_fen(
            self._draft_pieces,
            self._draft_turn,
            self._draft_castling,
            self._draft_ep,
            self._draft_half,
            self._draft_full,
        )

    def push(self, move) -> None:
        if self._core is None:
            raise ValueError("Cannot push move onto an invalid board")
        owned = _coerce_move(move)
        prev_fen = self._core.fen(raw_ep=True)
        self._core.push(owned)
        self._history_snapshots.append((prev_fen, owned))
        self._rep_stack.append(_rep_key(self._core))

    def push_uci(self, uci: str) -> Move:
        move = Move.from_uci(uci)
        self.push(move)
        return move

    def push_san(self, text: str) -> Move:
        move = self.parse_san(text)
        self.push(move)
        return move

    def pop(self) -> Move:
        if not self._history_snapshots:
            raise IndexError("No moves to undo")
        prev_fen, move = self._history_snapshots.pop()
        if len(self._rep_stack) > 1:
            self._rep_stack.pop()
        if self._core is not None and self._core.move_stack:
            self._core.pop()
        else:
            pieces, turn, castling_rights, ep_square, half, full, canonical = _parse_fen_fields(prev_fen)
            self._draft_pieces = pieces
            self._draft_turn = turn
            self._draft_castling = castling_rights
            self._draft_ep = ep_square
            self._draft_half = half
            self._draft_full = full
            self._core = _CoreBoard(canonical)
        return move

    def peek(self) -> Move:
        if not self._history_snapshots:
            raise IndexError("No moves on move stack")
        return self._history_snapshots[-1][1]

    def copy(self, *, stack: bool = True) -> "Board":
        if self._core is not None:
            if not stack:
                return Board(self._core.fen(raw_ep=True))
            return Board._from_core(
                self._core.copy(),
                list(self._rep_stack),
                self._history_snapshots,
            )
        clone = Board(None)
        clone._draft_pieces = dict(self._draft_pieces)
        clone._draft_turn = self._draft_turn
        clone._draft_castling = self._draft_castling
        clone._draft_ep = self._draft_ep
        clone._draft_half = self._draft_half
        clone._draft_full = self._draft_full
        if stack:
            clone._rep_stack = list(self._rep_stack)
            clone._history_snapshots = list(self._history_snapshots)
        return clone

    def root(self) -> "Board":
        if self._history_snapshots:
            return Board(self._history_snapshots[0][0])
        if self._core is not None:
            root_core = self._core.root()
            return Board._from_core(root_core, [_rep_key(root_core)], [])
        return self.copy(stack=False)

    def mirror(self) -> "Board":
        pieces = {sq ^ 56: Piece(p.piece_type, not p.color) for sq, p in self.piece_map().items()}
        old_mask = self.castling_rights
        new_mask = 0
        if old_mask & (1 << 7):
            new_mask |= 1 << 63
        if old_mask & (1 << 0):
            new_mask |= 1 << 56
        if old_mask & (1 << 63):
            new_mask |= 1 << 7
        if old_mask & (1 << 56):
            new_mask |= 1 << 0
        ep = self.ep_square
        new_ep = (ep ^ 56) if ep is not None else None
        mirrored_fen = _format_draft_fen(
            pieces,
            not self.turn,
            new_mask,
            new_ep,
            self.halfmove_clock,
            self.fullmove_number,
        )
        return Board(mirrored_fen)

    def san(self, move) -> str:
        if self._core is None:
            raise ValueError("Cannot format SAN on an invalid board")
        return notation.format_san(self._core, _coerce_move(move))

    def parse_san(self, text: str) -> Move:
        if self._core is None:
            raise ValueError("Cannot parse SAN on an invalid board")
        return notation.parse_san(self._core, text)

    def is_legal(self, move) -> bool:
        if self._core is None:
            return False
        try:
            return self._core.is_legal(_coerce_move(move))
        except (AttributeError, ValueError, TypeError):
            return False

    def is_capture(self, move) -> bool:
        if self._core is None:
            return False
        try:
            return self._core.is_capture(_coerce_move(move))
        except (AttributeError, ValueError, TypeError):
            return False

    def is_en_passant(self, move) -> bool:
        if self._core is None:
            return False
        try:
            return self._core.is_en_passant(_coerce_move(move))
        except (AttributeError, ValueError, TypeError):
            return False

    def is_castling(self, move) -> bool:
        if self._core is None:
            return False
        try:
            return self._core.is_castling(_coerce_move(move))
        except (AttributeError, ValueError, TypeError):
            return False

    def is_kingside_castling(self, move) -> bool:
        owned = _coerce_move(move)
        return self.is_castling(owned) and square_file(owned.to_square) > square_file(owned.from_square)

    def is_queenside_castling(self, move) -> bool:
        owned = _coerce_move(move)
        return self.is_castling(owned) and square_file(owned.to_square) < square_file(owned.from_square)

    def gives_check(self, move) -> bool:
        if self._core is None:
            return False
        try:
            owned = _coerce_move(move)
        except (AttributeError, ValueError, TypeError):
            return False
        if not self._core.is_legal(owned):
            return False
        self._core.push(owned)
        try:
            return self._core.is_check()
        finally:
            self._core.pop()

    def has_legal_en_passant(self) -> bool:
        if self._core is None:
            return False
        return any(self._core.is_en_passant(m) for m in self._core.legal_moves())

    def _iter_attackers(self, color: bool, sq: int):
        if not 0 <= sq < 64:
            raise ValueError("Square must be an integer from 0 to 63")
        f = sq % 8
        r = sq // 8

        pawn_rank = r - 1 if color == WHITE else r + 1
        if 0 <= pawn_rank < 8:
            for df in (-1, 1):
                pf = f + df
                if 0 <= pf < 8:
                    src = pawn_rank * 8 + pf
                    piece = self.piece_at(src)
                    if piece is not None and piece.color == color and piece.piece_type == PAWN:
                        yield src

        for df, dr in _KNIGHT_OFFSETS:
            nf, nr = f + df, r + dr
            if 0 <= nf < 8 and 0 <= nr < 8:
                src = nr * 8 + nf
                piece = self.piece_at(src)
                if piece is not None and piece.color == color and piece.piece_type == KNIGHT:
                    yield src

        for df, dr in _KING_OFFSETS:
            kf, kr = f + df, r + dr
            if 0 <= kf < 8 and 0 <= kr < 8:
                src = kr * 8 + kf
                piece = self.piece_at(src)
                if piece is not None and piece.color == color and piece.piece_type == KING:
                    yield src

        for dirs, targets in ((_ORTHO_DIRS, (ROOK, QUEEN)), (_DIAG_DIRS, (BISHOP, QUEEN))):
            for df, dr in dirs:
                cf, cr = f + df, r + dr
                while 0 <= cf < 8 and 0 <= cr < 8:
                    src = cr * 8 + cf
                    piece = self.piece_at(src)
                    if piece is not None:
                        if piece.color == color and piece.piece_type in targets:
                            yield src
                        break
                    cf += df
                    cr += dr

    def attackers(self, color: bool, sq: int) -> set[int]:
        return set(self._iter_attackers(color, sq))

    def is_attacked_by(self, color: bool, sq: int) -> bool:
        return next(self._iter_attackers(color, sq), None) is not None

    def attacks(self, sq: int) -> set[int]:
        if not 0 <= sq < 64:
            raise ValueError("Square must be an integer from 0 to 63")
        piece = self.piece_at(sq)
        if piece is None:
            return set()
        f = sq % 8
        r = sq // 8
        hits: set[int] = set()
        if piece.piece_type == PAWN:
            nr = r + 1 if piece.color == WHITE else r - 1
            if 0 <= nr < 8:
                for df in (-1, 1):
                    nf = f + df
                    if 0 <= nf < 8:
                        hits.add(nr * 8 + nf)
            return hits
        if piece.piece_type == KNIGHT:
            for df, dr in _KNIGHT_OFFSETS:
                nf, nr = f + df, r + dr
                if 0 <= nf < 8 and 0 <= nr < 8:
                    hits.add(nr * 8 + nf)
            return hits
        if piece.piece_type == KING:
            for df, dr in _KING_OFFSETS:
                nf, nr = f + df, r + dr
                if 0 <= nf < 8 and 0 <= nr < 8:
                    hits.add(nr * 8 + nf)
            return hits
        ray_dirs: tuple[tuple[int, int], ...] = ()
        if piece.piece_type in (ROOK, QUEEN):
            ray_dirs = ray_dirs + _ORTHO_DIRS
        if piece.piece_type in (BISHOP, QUEEN):
            ray_dirs = ray_dirs + _DIAG_DIRS
        for df, dr in ray_dirs:
            cf, cr = f + df, r + dr
            while 0 <= cf < 8 and 0 <= cr < 8:
                dst = cr * 8 + cf
                hits.add(dst)
                if self.piece_at(dst) is not None:
                    break
                cf += df
                cr += dr
        return hits

    def is_check(self) -> bool:
        return self._core.is_check() if self._core is not None else False

    def is_checkmate(self) -> bool:
        return self._core.is_checkmate() if self._core is not None else False

    def is_stalemate(self) -> bool:
        return self._core.is_stalemate() if self._core is not None else False

    def is_insufficient_material(self) -> bool:
        if self._core is not None:
            return self._core.is_insufficient_material()
        material = [(sq, p.piece_type) for sq, p in self._draft_pieces.items() if p.piece_type != KING]
        if not material:
            return True
        if len(material) == 1:
            return material[0][1] in (BISHOP, KNIGHT)
        if any(kind != BISHOP for _, kind in material):
            return False
        return len({((sq // 8) + (sq % 8)) % 2 for sq, _ in material}) == 1

    def has_insufficient_material(self, color: bool) -> bool:
        pmap = self.piece_map()
        mine = [(sq, p.piece_type) for sq, p in pmap.items() if p.color == color and p.piece_type != KING]
        if not mine:
            return True
        if len(mine) == 1:
            sq, kind = mine[0]
            opp = [(osq, op.piece_type) for osq, op in pmap.items() if op.color != color and op.piece_type != KING]
            if kind == KNIGHT:
                return len(opp) == 0
            if kind == BISHOP:
                if not opp:
                    return True
                if any(okind != BISHOP for _, okind in opp):
                    return False
                my_sq_color = ((sq // 8) + (sq % 8)) % 2
                return all(((osq // 8) + (osq % 8)) % 2 == my_sq_color for osq, _ in opp)
        return False

    def is_fifty_moves(self) -> bool:
        return self._core is not None and self.halfmove_clock >= 100 and bool(self._core.legal_moves())

    def is_seventyfive_moves(self) -> bool:
        return self._core is not None and self.halfmove_clock >= 150 and bool(self._core.legal_moves())

    def is_repetition(self, count: int = 3) -> bool:
        if not self._rep_stack:
            return False
        return self._rep_stack.count(self._rep_stack[-1]) >= count

    def is_fivefold_repetition(self) -> bool:
        return self.is_repetition(5)

    def can_claim_fifty_moves(self) -> bool:
        return self.is_fifty_moves()

    def can_claim_threefold_repetition(self) -> bool:
        return self.is_repetition(3)

    def can_claim_draw(self) -> bool:
        return self.can_claim_fifty_moves() or self.can_claim_threefold_repetition()

    def result(self, *, claim_draw: bool = False) -> str:
        if self.is_checkmate():
            return "0-1" if self.turn == WHITE else "1-0"
        if (
            self.is_stalemate()
            or self.is_insufficient_material()
            or self.is_seventyfive_moves()
            or self.is_fivefold_repetition()
        ):
            return "1/2-1/2"
        if claim_draw and self.can_claim_draw():
            return "1/2-1/2"
        return "*"


def owned_move(move) -> Move:
    """Snapshot the rules move into an immutable Move."""
    return _coerce_move(move)


def provider_move(move) -> Move:
    """Normalize any move object to the owned Move type."""
    return _coerce_move(move)


def snapshot_history(board: Board) -> History:
    return History(board.root().fen(), tuple(owned_move(m) for m in board.move_stack), board.fen())


def termination_reason(board: Board) -> str | None:
    """Strict FIDE automatic endings (checkmate/stalemate/material precede 75-move & 5-fold)."""
    if board.is_checkmate():
        return "Checkmate"
    if board.is_stalemate():
        return "Stalemate"
    if board.is_insufficient_material():
        return "Draw - insufficient material"
    if board.is_seventyfive_moves():
        return "Draw - seventy-five-move rule"
    if board.is_fivefold_repetition():
        return "Draw - fivefold repetition"
    return None


def claimable_draw_reason(board: Board) -> str | None:
    """Strict FIDE claimable draw reasons (50-move rule & threefold repetition)."""
    if termination_reason(board) is not None:
        return None
    if board.can_claim_fifty_moves():
        return "Draw - fifty-move rule"
    if board.can_claim_threefold_repetition():
        return "Draw - threefold repetition"
    return None


def restore_history(history: History) -> Board:
    """Materialize transfer state using the owned Board implementation."""
    board = Board(history.root_fen)
    for move in history.moves:
        native = _coerce_move(move)
        if native not in board.legal_moves:
            raise ValueError("History contains an illegal move")
        board.push(native)
    if board.fen() != history.final_fen:
        raise ValueError("History does not match its final position")
    return board


for _rank in range(8):
    for _file in range(8):
        _sq_name = f"{chr(ord('A') + _file)}{_rank + 1}"
        globals()[_sq_name] = getattr(_values, _sq_name)
del _rank, _file, _sq_name

__all__ = [
    "Board",
    "Move",
    "Piece",
    "WHITE",
    "BLACK",
    "COLORS",
    "PAWN",
    "KNIGHT",
    "BISHOP",
    "ROOK",
    "QUEEN",
    "KING",
    "PIECE_TYPES",
    "SQUARES",
    "STARTING_FEN",
    "square",
    "square_file",
    "square_rank",
    "square_name",
    "piece_symbol",
    "owned_move",
    "provider_move",
    "snapshot_history",
    "termination_reason",
    "claimable_draw_reason",
    "restore_history",
] + [f"{chr(ord('A') + f)}{r + 1}" for r in range(8) for f in range(8)]
