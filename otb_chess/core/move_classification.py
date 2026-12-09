"""Post-game chess move classification, annotation symbols, and display colors."""

from dataclasses import dataclass
import math

from otb_chess.chess_backend import values as chess
from otb_chess.chess_backend.position import ChessPosition
from otb_chess.engine_state import EngineScore


MATERIAL_VALUES = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 330,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 0,
}


@dataclass(frozen=True)
class MoveClassification:
    """Annotation symbol, descriptive label, and font color for a move."""

    symbol: str
    label: str
    color: str


BLUNDER = MoveClassification("??", "Blunder", "#e53935")
MISTAKE = MoveClassification("?", "Mistake", "#fb8c00")
INACCURACY = MoveClassification("?!", "Inaccuracy", "#64b5f6")
INTERESTING = INACCURACY  # Backwards-compatible alias
BRILLIANT = MoveClassification("!!", "Brilliant", "#76ff03")
GREAT = MoveClassification("!", "Great move", "#1e60d5")


def score_to_win_chance(score: EngineScore, mover_is_white: bool) -> float:
    """Convert White-normalized EngineScore to mover win probability in [0, 100]."""
    if score.mate is not None:
        return 100.0 if (score.mate > 0) == mover_is_white else 0.0
    cp = int(score.centipawns or 0)
    if not mover_is_white:
        cp = -cp
    cp = max(-1000, min(1000, cp))
    return 50.0 + 50.0 * (2.0 / (1.0 + math.exp(-0.00368208 * cp)) - 1.0)


def score_to_mover_cp(score: EngineScore, mover_is_white: bool) -> int:
    """Convert White-normalized EngineScore to mover centipawns (mate mapped to +-10000)."""
    if score.mate is not None:
        return 10000 if (score.mate > 0) == mover_is_white else -10000
    cp = int(score.centipawns or 0)
    return cp if mover_is_white else -cp


def material_balance(board, color: bool) -> int:
    """Return non-king material sum for `color` minus opponent material in centipawns."""
    pieces = ChessPosition.from_board(board).pieces()
    total = 0
    for piece in pieces.values():
        val = MATERIAL_VALUES.get(piece.piece_type, 0)
        total += val if piece.color == color else -val
    return total


def _hanging_net_loss(board, sq, mover: bool, captured_val: int = 0) -> int:
    piece = board.piece_at(sq)
    if piece is None or piece.color != mover:
        return 0
    piece_val = MATERIAL_VALUES.get(piece.piece_type, 0)
    if piece_val < 300:
        return 0
    captures = [m for m in board.legal_moves if m.to_square == sq]
    if not captures:
        return 0
    if not board.attackers(mover, sq):
        return piece_val - captured_val
    attacker_vals = [
        MATERIAL_VALUES.get(attacker.piece_type, 0)
        for m in captures
        if (attacker := board.piece_at(m.from_square)) is not None
    ]
    if not attacker_vals:
        return 0
    return piece_val - captured_val - min(attacker_vals)


def is_piece_sacrifice(board_before, board_after, move, mover: bool) -> bool:
    """Return True if `move` leaves the moved piece or another ally piece en prise for >= 170cp net loss."""
    to_sq = move.to_square
    captured_piece = board_before.piece_at(to_sq)
    if captured_piece is not None:
        captured_val = MATERIAL_VALUES.get(captured_piece.piece_type, 0)
    elif board_before.is_en_passant(move):
        captured_val = MATERIAL_VALUES[chess.PAWN]
    else:
        captured_val = 0

    if _hanging_net_loss(board_after, to_sq, mover, captured_val) >= 170:
        return True

    for sq, piece in board_after.piece_map().items():
        if sq != to_sq and piece.color == mover and MATERIAL_VALUES.get(piece.piece_type, 0) >= 300:
            if _hanging_net_loss(board_after, sq, mover, captured_val) >= 170:
                return True
    return False


def classify_move(
    before_score: EngineScore,
    after_score: EngineScore,
    *,
    mover_is_white: bool,
    ply: int,
    played_move=None,
    best_move=None,
    second_best_score: EngineScore | None = None,
    legal_move_count: int | None = None,
    is_book: bool = False,
    is_recapture: bool = False,
    material_delta: int = 0,
    is_sacrifice: bool = False,
    is_tactical: bool = False,
) -> MoveClassification | None:
    """Classify a completed-game move using Chess.com-style Expected Points & MultiPV=2 gap rules."""
    before_win = score_to_win_chance(before_score, mover_is_white)
    after_win = score_to_win_chance(after_score, mover_is_white)
    win_drop = max(0.0, before_win - after_win)

    confirmed_best = best_move is not None and played_move is not None and played_move == best_move

    if not confirmed_best:
        if win_drop >= 20.0:
            return BLUNDER
        if win_drop >= 10.0:
            return MISTAKE
        if win_drop >= 5.0:
            return INACCURACY

    if (
        is_book
        or (legal_move_count is not None and legal_move_count <= 1)
        or not confirmed_best
        or win_drop > 2.0
        or second_best_score is None
    ):
        return None

    second_win = score_to_win_chance(second_best_score, mover_is_white)
    best_gap = before_win - second_win

    if (
        (is_sacrifice or material_delta <= -170)
        and before_win < 85.0
        and after_win >= 50.0
        and second_win < 85.0
        and best_gap >= 5.0
    ):
        return BRILLIANT

    if (
        not is_recapture
        and best_gap >= 15.0
        and second_win < 85.0
        and after_win >= 35.0
    ):
        return GREAT

    return None
