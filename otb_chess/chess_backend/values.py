"""Application-owned chess vocabulary, independent of the rules library.

Squares are integers a1=0 through h8=63; colours are White=True, Black=False.
These are data conventions, not move-generation or legality implementations.
"""

WHITE, BLACK = True, False
COLORS = (WHITE, BLACK)
PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING = range(1, 7)
PIECE_TYPES = (PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING)
SQUARES = tuple(range(64))
STARTING_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

_PIECE_SYMBOLS = {
    PAWN: "p",
    KNIGHT: "n",
    BISHOP: "b",
    ROOK: "r",
    QUEEN: "q",
    KING: "k",
}


def square(file_index, rank_index):
    return rank_index * 8 + file_index


def square_file(index):
    return index % 8


def square_rank(index):
    return index // 8


def square_name(index: int) -> str:
    return chr(ord("a") + (index % 8)) + str((index // 8) + 1)


def piece_symbol(piece_type: int) -> str:
    return _PIECE_SYMBOLS[piece_type]


for _rank in range(8):
    for _file in range(8):
        globals()[f"{chr(ord('A') + _file)}{_rank + 1}"] = _rank * 8 + _file
del _rank, _file
