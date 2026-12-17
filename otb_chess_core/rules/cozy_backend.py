"""Private native boundary. Only owned values cross this module's interface."""
from importlib import import_module
from ..move import Move
from ..piece import Piece
from ..values import KING

PROVIDER_DISTRIBUTION = 'cozy-chess-py'
QUALIFIED_VERSION = '0.1.1'


_COZY = None
_SQUARES = None
_WHITE = None
_PIECES = None


def _cozy_env():
    global _COZY, _SQUARES, _WHITE, _PIECES
    if _COZY is None:
        c = import_module('cozy_chess')
        _COZY = c
        _SQUARES = tuple(c.Square.from_index(i) for i in range(64))
        _WHITE = c.Color.White
        _PIECES = (
            tuple(Piece(pt, False) for pt in range(1, 7)),
            tuple(Piece(pt, True) for pt in range(1, 7)),
        )
    return _COZY, _SQUARES, _WHITE, _PIECES


class _Position:
    __slots__ = ('_c', '_squares', '_white', '_pieces', '_native', '_legal_map', '_legal_tuple')

    def __init__(self, fen):
        self._c, self._squares, self._white, self._pieces = _cozy_env()
        self._native = self._c.Board.from_fen(fen)
        self._legal_map = None
        self._legal_tuple = None

    @property
    def turn(self):
        return self._native.side_to_move() == self._white

    def fen(self):
        return self._native.fen()

    def piece_at(self, square):
        sq = self._squares[square]
        piece = self._native.piece_on(sq)
        if piece is None:
            return None
        return self._pieces[self._native.color_on(sq) == self._white][int(piece)]

    def _owned_move(self, native):
        source, target = int(native.from_square), int(native.to_square)
        mover = self.piece_at(source)
        # Cozy castles onto its friendly rook. External orthodox moves land
        # the king on c/g; conversion is confined to this boundary.
        if mover is not None and mover.piece_type == KING:
            occupant = self.piece_at(target)
            if occupant is not None and occupant.color == mover.color:
                target = (source // 8) * 8 + (6 if target > source else 2)
        promotion = None if native.promotion is None else int(native.promotion) + 1
        return Move(source, target, promotion)

    def _ensure_legal(self):
        if self._legal_map is None:
            mapping = {}
            for native in self._native.generate_moves():
                mapping[self._owned_move(native)] = native
            self._legal_map = mapping
            self._legal_tuple = tuple(mapping.keys())

    def legal_moves(self):
        self._ensure_legal()
        return self._legal_tuple

    def is_legal(self, move):
        self._ensure_legal()
        return move in self._legal_map

    def play(self, move):
        # Matching legal moves also rejects king-to-rook input as a second
        # public castling convention. The provider owns all legality rules.
        self._ensure_legal()
        native = self._legal_map.get(move)
        if native is None:
            raise ValueError('Illegal move')
        self._native.play(native)
        self._legal_map = None
        self._legal_tuple = None

    def is_check(self):
        return bool(self._native.checkers())
