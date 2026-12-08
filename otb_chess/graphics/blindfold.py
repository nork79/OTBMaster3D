"""Blindfold display mode definitions and per-piece visibility rules."""

from otb_chess.chess_backend import values as chess

MAJOR_MINOR_PIECE_TYPES = (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN, chess.KING)

BLINDFOLD_MODES = {
    "off": "Off",
    "blindfold": "Blindfold",
    "half_blindfold_black": "Half-Blindfold Black",
    "half_blindfold_white": "Half-Blindfold White",
    "blindfold_pawns": "Blindfold Pawns",
    "half_blindfold_pawns_black": "Half-Blindfold Pawns Black",
    "half_blindfold_pawns_white": "Half-Blindfold Pawns White",
    "blindfold_major_minor": "Blindfold Major & Minor Pieces",
    "half_blindfold_major_minor_black": "Half-Blindfold Major & Minor Pieces Black",
    "half_blindfold_major_minor_white": "Half-Blindfold Major & Minor Pieces White",
}

LEGACY_BLINDFOLD_PIECE_SETS = (
    "blindfold",
    "half_blindfold_black",
    "half_blindfold_white",
)

_BLINDFOLD_RULES = {
    "blindfold": (None, None),
    "half_blindfold_black": (None, chess.BLACK),
    "half_blindfold_white": (None, chess.WHITE),
    "blindfold_pawns": ((chess.PAWN,), None),
    "half_blindfold_pawns_black": ((chess.PAWN,), chess.BLACK),
    "half_blindfold_pawns_white": ((chess.PAWN,), chess.WHITE),
    "blindfold_major_minor": (MAJOR_MINOR_PIECE_TYPES, None),
    "half_blindfold_major_minor_black": (MAJOR_MINOR_PIECE_TYPES, chess.BLACK),
    "half_blindfold_major_minor_white": (MAJOR_MINOR_PIECE_TYPES, chess.WHITE),
}


def piece_hidden_by_blindfold(mode: str, piece) -> bool:
    """Return True if `piece` should not be rendered under `mode`."""
    rule = _BLINDFOLD_RULES.get(mode)
    if rule is None:
        return False
    piece_types, color = rule
    if piece_types is not None and piece.piece_type not in piece_types:
        return False
    if color is not None and piece.color != color:
        return False
    return True
