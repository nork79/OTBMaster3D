"""Immutable piece data independent of any provider enum."""

from dataclasses import dataclass
from .values import (
    BISHOP,
    BLACK,
    KING,
    KNIGHT,
    PAWN,
    PIECE_TYPES,
    QUEEN,
    ROOK,
    WHITE,
)

_TYPE_TO_CHAR = {
    PAWN: 'p',
    KNIGHT: 'n',
    BISHOP: 'b',
    ROOK: 'r',
    QUEEN: 'q',
    KING: 'k',
}
_CHAR_TO_TYPE = {ch: kind for kind, ch in _TYPE_TO_CHAR.items()}


@dataclass(frozen=True, slots=True)
class Piece:
    piece_type: int
    color: bool

    def __post_init__(self):
        if type(self.piece_type) is not int or self.piece_type not in PIECE_TYPES:
            raise ValueError('Unknown piece type')
        if type(self.color) is not bool:
            raise ValueError('Colour must be a Boolean')

    def symbol(self) -> str:
        """Return FEN single-character piece symbol (uppercase White, lowercase Black)."""
        ch = _TYPE_TO_CHAR[self.piece_type]
        return ch.upper() if self.color else ch

    @classmethod
    def from_symbol(cls, symbol: str) -> 'Piece':
        """Construct a Piece from a single-character FEN symbol."""
        if not isinstance(symbol, str) or len(symbol) != 1:
            raise ValueError(f'Invalid piece symbol: {symbol!r}')
        lower = symbol.lower()
        if lower not in _CHAR_TO_TYPE:
            raise ValueError(f'Invalid piece symbol: {symbol!r}')
        return cls(_CHAR_TO_TYPE[lower], symbol.isupper())
