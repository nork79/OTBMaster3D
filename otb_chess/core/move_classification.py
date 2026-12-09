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


def _lva_capture_on_square(board, sq):
    """Return the lowest-value legal capture onto `sq`, preferring queen promotion."""
    best_move = None
    best_val = None
    for mv in board.legal_moves:
        if mv.to_square != sq:
            continue
        if mv.promotion is not None and mv.promotion != chess.QUEEN:
            continue
        attacker = board.piece_at(mv.from_square)
        if attacker is None:
            continue
        attacker_val = 10000 if attacker.piece_type == chess.KING else MATERIAL_VALUES.get(attacker.piece_type, 0)
        if best_val is None or attacker_val < best_val:
            best_val = attacker_val
            best_move = mv
    return best_move


def _see_loss_on_square(board, sq: int) -> int:
    """Compute non-negative Static Exchange Evaluation loss for the piece currently on `sq`."""
    if not board.is_attacked_by(board.turn, sq):
        return 0
    if board.piece_at(sq) is None:
        return 0
    first_capture = _lva_capture_on_square(board, sq)
    if first_capture is None:
        return 0

    sim = board.copy(stack=False)
    gains: list[int] = []
    next_capture = first_capture
    while next_capture is not None:
        victim = sim.piece_at(sq)
        if victim is None:
            break
        victim_val = MATERIAL_VALUES.get(victim.piece_type, 0)
        promo_gain = (
            MATERIAL_VALUES.get(next_capture.promotion, 0) - MATERIAL_VALUES[chess.PAWN]
            if next_capture.promotion is not None
            else 0
        )
        step_gain = victim_val + promo_gain
        gains.append(step_gain if not gains else step_gain - gains[-1])
        sim.push(next_capture)
        if not sim.is_attacked_by(sim.turn, sq):
            break
        next_capture = _lva_capture_on_square(sim, sq)

    for idx in range(len(gains) - 1, 0, -1):
        gains[idx - 1] = -max(-gains[idx - 1], gains[idx])
    return max(0, gains[0]) if gains else 0


def _hanging_net_loss(board, sq, mover: bool, move_gain: int = 0) -> int:
    if board.turn == mover:
        return 0
    piece = board.piece_at(sq)
    if piece is None or piece.color != mover:
        return 0
    if MATERIAL_VALUES.get(piece.piece_type, 0) < 300:
        return 0
    return _see_loss_on_square(board, sq) - move_gain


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

    promo = getattr(move, "promotion", None)
    promo_gain = (MATERIAL_VALUES.get(promo, 0) - MATERIAL_VALUES[chess.PAWN]) if promo is not None else 0
    move_gain = captured_val + promo_gain

    if _hanging_net_loss(board_after, to_sq, mover, move_gain) >= 170:
        return True

    for sq, piece in board_after.piece_map().items():
        if sq != to_sq and piece.color == mover and MATERIAL_VALUES.get(piece.piece_type, 0) >= 300:
            if _hanging_net_loss(board_after, sq, mover, move_gain) >= 170:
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
