"""Immutable move data; validation here does not determine chess legality."""

from dataclasses import dataclass
from .values import (
    BISHOP,
    KNIGHT,
    PROMOTION_TYPES,
    QUEEN,
    ROOK,
    square,
    square_file,
    square_rank,
    validate_square,
)

_PROMO_CHARS = {
    KNIGHT: 'n',
    BISHOP: 'b',
    ROOK: 'r',
    QUEEN: 'q',
}
_PROMO_FROM_CHAR = {
    'n': KNIGHT,
    'b': BISHOP,
    'r': ROOK,
    'q': QUEEN,
}


@dataclass(frozen=True, slots=True)
class Move:
    from_square: int
    to_square: int
    promotion: int | None = None

    def __post_init__(self):
        validate_square(self.from_square)
        validate_square(self.to_square)
        if self.promotion is not None and (
            type(self.promotion) is not int or self.promotion not in PROMOTION_TYPES
        ):
            raise ValueError('Promotion must be knight, bishop, rook or queen')

    @classmethod
    def from_uci(cls, text: str) -> 'Move':
        """Parse a 4- or 5-character UCI move string into an owned Move."""
        if not isinstance(text, str):
            raise ValueError('UCI move must be a string')
        clean = text.strip()
        if len(clean) not in (4, 5):
            raise ValueError(f'Invalid UCI move string: {text!r}')
        f_ch, r_ch, tf_ch, tr_ch = clean[:4]
        if not ('a' <= f_ch <= 'h' and '1' <= r_ch <= '8' and 'a' <= tf_ch <= 'h' and '1' <= tr_ch <= '8'):
            raise ValueError(f'Invalid UCI square in move: {text!r}')
        promo = None
        if len(clean) == 5:
            p_ch = clean[4].lower()
            if p_ch not in _PROMO_FROM_CHAR:
                raise ValueError(f'Invalid UCI promotion in move: {text!r}')
            promo = _PROMO_FROM_CHAR[p_ch]
        return cls(
            square(ord(f_ch) - ord('a'), int(r_ch) - 1),
            square(ord(tf_ch) - ord('a'), int(tr_ch) - 1),
            promo,
        )

    def uci(self) -> str:
        """Return the UCI coordinate string for this move."""
        promo = _PROMO_CHARS[self.promotion] if self.promotion is not None else ''
        return (
            f"{chr(ord('a') + square_file(self.from_square))}"
            f"{square_rank(self.from_square) + 1}"
            f"{chr(ord('a') + square_file(self.to_square))}"
            f"{square_rank(self.to_square) + 1}"
            f"{promo}"
        )
