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
INTERESTING = MoveClassification("!?", "Interesting", "#64b5f6")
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


def is_piece_sacrifice(board_before, board_after, move, mover: bool) -> bool:
    """Return True if `move` leaves a piece on `to_square` where the opponent can capture it for >= 200cp net gain."""
    to_sq = move.to_square
    moved_piece = board_after.piece_at(to_sq)
    if moved_piece is None:
        return False
    moved_val = MATERIAL_VALUES.get(moved_piece.piece_type, 0)
    if moved_val < 300:
        return False
    captured_piece = board_before.piece_at(to_sq)
    captured_val = MATERIAL_VALUES.get(captured_piece.piece_type, 0) if captured_piece is not None else 0
    captures = [m for m in board_after.legal_moves if m.to_square == to_sq]
    if not captures:
        return False
    defended = bool(board_after.attackers(mover, to_sq))
    if not defended:
        return (moved_val - captured_val) >= 200
    attacker_vals = [
        MATERIAL_VALUES.get(attacker.piece_type, 0)
        for m in captures
        if (attacker := board_after.piece_at(m.from_square)) is not None
    ]
    if not attacker_vals:
        return False
    return (moved_val - captured_val - min(attacker_vals)) >= 200


def classify_move(
    before_score: EngineScore,
    after_score: EngineScore,
    *,
    mover_is_white: bool,
    ply: int,
    played_move=None,
    best_move=None,
    material_delta: int = 0,
    is_sacrifice: bool = False,
    is_tactical: bool = False,
) -> MoveClassification | None:
    """Classify a completed-game move into ??, ?, !?, !!, !, or None."""
    before_win = score_to_win_chance(before_score, mover_is_white)
    after_win = score_to_win_chance(after_score, mover_is_white)
    win_drop = before_win - after_win

    before_cp = score_to_mover_cp(before_score, mover_is_white)
    after_cp = score_to_mover_cp(after_score, mover_is_white)
    cp_loss = max(0, before_cp - after_cp)

    if win_drop >= 20.0 or (abs(before_cp) < 1000 and cp_loss >= 300):
        return BLUNDER
    if win_drop >= 10.0 or (abs(before_cp) < 1000 and cp_loss >= 150):
        return MISTAKE
    if 5.0 <= win_drop < 10.0 or (abs(before_cp) < 1000 and 60 <= cp_loss < 150):
        return INTERESTING

    matches_best = best_move is None or played_move == best_move
    if (
        win_drop <= 2.0
        and cp_loss <= 20
        and (is_sacrifice or material_delta <= -200)
        and after_win >= 50.0
        and before_win < 90.0
        and matches_best
    ):
        return BRILLIANT

    if (
        win_drop <= 2.0
        and cp_loss <= 20
        and matches_best
        and (ply > 4 or after_win >= 65.0 or is_tactical)
    ):
        delivers_mate = after_score.mate is not None and ((after_score.mate > 0) == mover_is_white)
        if (
            delivers_mate
            or (after_win - before_win) >= 5.0
            or (is_tactical and after_win >= 55.0 and before_win < 88.0)
            or (ply > 6 and abs(after_cp) >= 100 and after_win >= 55.0 and before_win < 85.0)
        ):
            return GREAT

    return None
