"""Post-game chess move classification, annotation symbols, and display colors."""

from dataclasses import dataclass
import math

from otb_chess.chess_backend import rules as board_rules, values as chess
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
BEST = MoveClassification("★", "Best", "#43a047")
BOOK = MoveClassification("Bk", "Book", "#b08968")
MISS = MoveClassification("✖", "Miss", "#fbc02d")


_CLASSIFICATION_SIGMOID_K = 0.00368208


def score_to_win_chance(score: EngineScore, mover_is_white: bool) -> float:
    """Convert White-normalized EngineScore to mover win probability in [0, 100]."""
    if score.mate is not None:
        if score.mate == 0:
            return 50.0
        return 100.0 if (score.mate > 0) == mover_is_white else 0.0
    cp = int(score.centipawns or 0)
    if not mover_is_white:
        cp = -cp
    cp = max(-1200, min(1200, cp))
    return 100.0 / (1.0 + math.exp(-0.0045 * cp))


def classification_win_chance(score: EngineScore, mover_is_white: bool) -> float:
    """Convert White-normalized EngineScore to mover Expected Points in [0, 100]."""
    if score.mate is not None:
        if score.mate == 0:
            return 50.0
        return 100.0 if (score.mate > 0) == mover_is_white else 0.0
    cp = int(score.centipawns or 0)
    if not mover_is_white:
        cp = -cp
    cp = max(-1200, min(1200, cp))
    return 100.0 / (1.0 + math.exp(-_CLASSIFICATION_SIGMOID_K * cp))


def score_to_mover_cp(score: EngineScore, mover_is_white: bool) -> int:
    """Convert White-normalized EngineScore to mover centipawns (mate mapped to +-10000)."""
    if score.mate is not None:
        if score.mate == 0:
            return 0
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


def hanging_ally_squares(board, mover: bool, *, min_loss: int = 120) -> frozenset[int]:
    """Return squares of `mover`'s non-pawn pieces currently en prise by `min_loss`+ cp."""
    if board.turn == mover:
        return frozenset()
    hanging: set[int] = set()
    for sq, piece in board.piece_map().items():
        if piece.color == mover and MATERIAL_VALUES.get(piece.piece_type, 0) >= 300:
            if _see_loss_on_square(board, sq) >= min_loss:
                hanging.add(sq)
    return frozenset(hanging)


def _is_trapped_piece_desperado(board_before, move, mover: bool) -> bool:
    """Return True if a trapped piece was already lost and had no safe escape square."""
    moved = board_before.piece_at(move.from_square)
    if moved is None:
        return False
    moved_val = MATERIAL_VALUES.get(moved.piece_type, 0)
    if moved_val < 300:
        return False
    captured = board_before.piece_at(move.to_square)
    if captured is not None:
        cap_val = MATERIAL_VALUES.get(captured.piece_type, 0)
    elif board_before.is_en_passant(move):
        cap_val = MATERIAL_VALUES[chess.PAWN]
    else:
        cap_val = 0
    if cap_val >= moved_val - 119:
        return False

    fen_parts = board_before.fen().split()
    fen_parts[1] = "b" if mover else "w"
    fen_parts[3] = "-"
    probe = board_rules.Board(" ".join(fen_parts))
    if not probe.is_valid() or probe.is_check():
        return False
    if _see_loss_on_square(probe, move.from_square) < 120:
        return False

    for alt in board_before.legal_moves:
        if alt.from_square != move.from_square or alt == move:
            continue
        alt_captured = board_before.piece_at(alt.to_square)
        if alt_captured is not None:
            alt_cap_val = MATERIAL_VALUES.get(alt_captured.piece_type, 0)
        elif board_before.is_en_passant(alt):
            alt_cap_val = MATERIAL_VALUES[chess.PAWN]
        else:
            alt_cap_val = 0
        after_alt = board_before.copy(stack=False)
        after_alt.push(alt)
        alt_net_loss = _see_loss_on_square(after_alt, alt.to_square) - alt_cap_val
        if alt_net_loss < 120:
            return False
    return True


def _has_equal_counter_capture(board_after, sac_sq: int, mover: bool, net_sac_loss: int) -> bool:
    """Return True if after taking on `sac_sq`, `mover` immediately regains material via mutual tension."""
    opp_cap = _lva_capture_on_square(board_after, sac_sq)
    if opp_cap is None:
        return False
    sim = board_after.copy(stack=False)
    sim.push(opp_cap)
    for mv in sim.legal_moves:
        if mv.to_square == sac_sq:
            continue
        victim = sim.piece_at(mv.to_square)
        if victim is not None:
            victim_val = MATERIAL_VALUES.get(victim.piece_type, 0)
        elif sim.is_en_passant(mv):
            victim_val = MATERIAL_VALUES[chess.PAWN]
        else:
            continue
        if victim_val <= 0:
            continue
        promo = getattr(mv, "promotion", None)
        promo_gain = (MATERIAL_VALUES.get(promo, 0) - MATERIAL_VALUES[chess.PAWN]) if promo is not None else 0
        after_recap = sim.copy(stack=False)
        after_recap.push(mv)
        net_gain = victim_val + promo_gain - _see_loss_on_square(after_recap, mv.to_square)
        if net_gain >= net_sac_loss - 100:
            return True
    return False


def is_piece_sacrifice(
    board_before,
    board_after,
    move,
    mover: bool,
    *,
    previously_hanging_squares: frozenset[int] = frozenset(),
) -> bool:
    """Return True if `move` freshly sacrifices an ally piece for >= 120cp net loss."""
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

    to_net_loss = _hanging_net_loss(board_after, to_sq, mover, move_gain)
    if to_net_loss >= 120:
        if (
            not _is_trapped_piece_desperado(board_before, move, mover)
            and not _has_equal_counter_capture(board_after, to_sq, mover, to_net_loss)
        ):
            return True

    for sq, piece in board_after.piece_map().items():
        if sq == to_sq or sq in previously_hanging_squares:
            continue
        if piece.color == mover and MATERIAL_VALUES.get(piece.piece_type, 0) >= 300:
            net_loss = _hanging_net_loss(board_after, sq, mover, move_gain)
            if net_loss >= 120 and not _has_equal_counter_capture(board_after, sq, mover, net_loss):
                return True
    return False


def is_drawn_score(score: EngineScore | None, *, max_cp: int = 50) -> bool:
    """Return True when `score` is a non-mate dead-drawn evaluation within +-`max_cp`."""
    if score is None:
        return False
    if score.mate is not None:
        return score.mate == 0
    return abs(int(score.centipawns or 0)) <= max_cp


def is_elementary_endgame(board, mover: bool) -> bool:
    """Return True for elementary <=3-piece endgames (e.g. K+P vs K) or bare-king movers."""
    pieces = board.piece_map()
    if len(pieces) <= 3:
        return True
    return not any(
        piece.color == mover and piece.piece_type != chess.KING
        for piece in pieces.values()
    )


def is_simplified_drawn_endgame_material(board) -> bool:
    """Return True for standard theoretical/simplified endgame material (<=6-man or pure OCB)."""
    pieces = board.piece_map()
    total = len(pieces)
    if total <= 5:
        return True
    w_non_pawn = 0
    b_non_pawn = 0
    w_bishops: list[int] = []
    b_bishops: list[int] = []
    has_other_piece = False
    for sq, piece in pieces.items():
        pt = piece.piece_type
        if pt in (chess.KING, chess.PAWN):
            continue
        if piece.color == chess.WHITE:
            w_non_pawn += 1
            if pt == chess.BISHOP:
                w_bishops.append(sq)
            else:
                has_other_piece = True
        else:
            b_non_pawn += 1
            if pt == chess.BISHOP:
                b_bishops.append(sq)
            else:
                has_other_piece = True
    if total <= 6 and w_non_pawn <= 1 and b_non_pawn <= 1:
        return True
    if (
        total <= 8
        and not has_other_piece
        and len(w_bishops) == 1
        and len(b_bishops) == 1
    ):
        w_sq, b_sq = w_bishops[0], b_bishops[0]
        w_color = (chess.square_rank(w_sq) + chess.square_file(w_sq)) & 1
        b_color = (chess.square_rank(b_sq) + chess.square_file(b_sq)) & 1
        if w_color != b_color:
            return True
    return False


def is_drawn_endgame_holding_move(
    board_before,
    *,
    prev_before_score: EngineScore | None,
    before_score: EngineScore | None,
    after_score: EngineScore | None,
    is_simplified_endgame: bool | None = None,
) -> bool:
    """Return True for routine draw-holding moves in an already-drawn simplified endgame."""
    if is_simplified_endgame is None:
        is_simplified_endgame = is_simplified_drawn_endgame_material(board_before)
    if not is_simplified_endgame:
        return False
    return (
        is_drawn_score(prev_before_score)
        and is_drawn_score(before_score)
        and is_drawn_score(after_score)
    )


def trivial_great_move_threshold(board_before, board_after, move, mover: bool) -> float | None:
    """Return the minimum `before_win` threshold at which `move` is trivial, or None."""
    if is_elementary_endgame(board_before, mover):
        return 0.0

    is_cap = bool(board_before.is_capture(move))
    if is_cap:
        captured = board_before.piece_at(move.to_square)
        if captured is not None:
            cap_val = MATERIAL_VALUES.get(captured.piece_type, 0)
            to_see_loss = _see_loss_on_square(board_after, move.to_square)
            if cap_val >= 300 and (
                not board_after.is_attacked_by(not mover, move.to_square)
                or (cap_val - to_see_loss) >= 150
            ):
                return 0.0
            if (
                captured.piece_type == chess.PAWN
                and chess.square_rank(move.to_square) == (6 if captured.color == chess.WHITE else 1)
                and to_see_loss == 0
            ):
                return 0.0
            moved_cap = board_before.piece_at(move.from_square)
            if (
                moved_cap is not None
                and MATERIAL_VALUES.get(moved_cap.piece_type, 0) >= 300
                and cap_val >= 300
                and (cap_val - to_see_loss) >= -50
                and board_before.is_attacked_by(not mover, move.from_square)
            ):
                has_sane_alt = False
                for alt in board_before.legal_moves:
                    if alt == move:
                        continue
                    after_alt = board_before.copy(stack=False)
                    after_alt.push(alt)
                    alt_cap = board_before.piece_at(alt.to_square)
                    if alt_cap is not None:
                        alt_cap_val = MATERIAL_VALUES.get(alt_cap.piece_type, 0)
                    elif board_before.is_en_passant(alt):
                        alt_cap_val = MATERIAL_VALUES[chess.PAWN]
                    else:
                        alt_cap_val = 0
                    if _see_loss_on_square(after_alt, alt.to_square) - alt_cap_val >= 300:
                        continue
                    if (
                        alt.from_square != move.from_square
                        and _see_loss_on_square(after_alt, move.from_square) >= 300
                    ):
                        continue
                    has_sane_alt = True
                    break
                if not has_sane_alt:
                    return 0.0

    promo = getattr(move, "promotion", None)
    if promo == chess.QUEEN and (
        not board_after.is_attacked_by(not mover, move.to_square)
        or _see_loss_on_square(board_after, move.to_square) == 0
    ):
        return 75.0

    moved = board_before.piece_at(move.from_square)
    if (
        moved is not None
        and moved.piece_type == chess.KING
        and board_before.is_check()
        and not is_cap
        and not board_after.is_check()
    ):
        if board_before.legal_moves.count() <= 2:
            return 0.0
        sane_evasions = 0
        for alt in board_before.legal_moves:
            after_alt = board_before.copy(stack=False)
            after_alt.push(alt)
            alt_cap = board_before.piece_at(alt.to_square)
            alt_cap_val = MATERIAL_VALUES.get(alt_cap.piece_type, 0) if alt_cap is not None else 0
            if _see_loss_on_square(after_alt, alt.to_square) - alt_cap_val < 300:
                sane_evasions += 1
                if sane_evasions > 2:
                    break
        if sane_evasions <= 2:
            return 0.0
        return 80.0

    if moved is not None and not is_cap and not board_after.is_check():
        moved_val = MATERIAL_VALUES.get(moved.piece_type, 0)
        if moved_val >= 300:
            attacked_by_lesser = any(
                (att := board_before.piece_at(att_sq)) is not None
                and 0 < MATERIAL_VALUES.get(att.piece_type, 0) < moved_val
                for att_sq in board_before.attackers(not mover, move.from_square)
            )
            if attacked_by_lesser and _see_loss_on_square(board_after, move.to_square) == 0:
                return 0.0
    return None


def is_trivial_great_move(board_before, board_after, move, mover: bool, *, before_win: float = 50.0) -> bool:
    """Return True for obvious moves (free piece captures, forced check evasions, Q promos, safe retreats)."""
    threshold = trivial_great_move_threshold(board_before, board_after, move, mover)
    return threshold is not None and before_win >= threshold


def _format_score_short(score: EngineScore, mover_is_white: bool) -> str:
    if score.mate is not None:
        m = score.mate if mover_is_white else -score.mate
        return f"M{abs(m)}" if m > 0 else f"-M{abs(m)}"
    cp = score_to_mover_cp(score, mover_is_white)
    return f"{cp / 100:+.2f}"


def explain_move_classification(
    classification: MoveClassification | None,
    *,
    before_score: EngineScore | None = None,
    after_score: EngineScore | None = None,
    second_best_score: EngineScore | None = None,
    mover_is_white: bool = True,
    best_san: str = "",
    is_book: bool = False,
    is_best: bool = False,
    is_sacrifice: bool = False,
) -> str:
    """Return a concise 1-line explanation tooltip for a move annotation."""
    if is_book and classification is None:
        return "Book move"
    if classification is None:
        return "Best move (★)" if is_best else ""
    header = f"{classification.label} ({classification.symbol})"
    if classification == BRILLIANT:
        if after_score is not None and after_score.mate is not None and (after_score.mate > 0) == mover_is_white:
            return f"{header} · Sacrifices material for forced mate"
        if (
            after_score is not None
            and second_best_score is not None
            and classification_win_chance(after_score, mover_is_white)
            - classification_win_chance(second_best_score, mover_is_white)
            >= 6.0
        ):
            after_txt = _format_score_short(after_score, mover_is_white)
            sec_txt = _format_score_short(second_best_score, mover_is_white)
            return f"{header} · Sacrifice keeps {after_txt} (2nd best: {sec_txt})"
        if after_score is not None:
            return f"{header} · Strong piece sacrifice ({_format_score_short(after_score, mover_is_white)})"
        if is_sacrifice:
            return f"{header} · Strong piece sacrifice"
        return header
    if classification == GREAT:
        if after_score is not None and second_best_score is not None:
            after_txt = _format_score_short(after_score, mover_is_white)
            sec_txt = _format_score_short(second_best_score, mover_is_white)
            return f"{header} · Only strong move ({after_txt} vs {sec_txt})"
        return f"{header} · Only strong move"
    if best_san:
        return f"{header} · Best: {best_san}"
    return header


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
    is_trivial_move: bool = False,
    is_repetition_move: bool = False,
    is_stalemate: bool = False,
    opponent_errored: bool = False,
    mover_material_before: int | None = None,
) -> MoveClassification | None:
    """Classify a completed-game move using Stockfish 19 Expected Points & MultiPV=2 rules."""
    del ply, is_tactical  # Kept in signature for caller/test compatibility.
    before_win = classification_win_chance(before_score, mover_is_white)
    after_win = classification_win_chance(after_score, mover_is_white)
    win_drop = max(0.0, before_win - after_win)

    confirmed_best = best_move is not None and played_move is not None and played_move == best_move

    if not confirmed_best:
        cp_loss = max(
            0,
            score_to_mover_cp(before_score, mover_is_white)
            - score_to_mover_cp(after_score, mover_is_white),
        )
        if (
            not is_stalemate
            and before_win >= 62.0
            and after_win >= 42.0
            and (
                win_drop >= 14.0
                or (
                    opponent_errored
                    and (win_drop >= 10.0 or (win_drop >= 6.0 and cp_loss >= 250))
                )
            )
        ):
            return MISS
        before_is_mated = (
            before_score.mate is not None
            and before_score.mate != 0
            and ((before_score.mate > 0) != mover_is_white)
        )
        after_is_mated = (
            after_score.mate is not None
            and after_score.mate != 0
            and ((after_score.mate > 0) != mover_is_white)
        )
        walked_into_short_mate = (
            not before_is_mated
            and after_is_mated
            and abs(after_score.mate) <= 5
            and before_win >= 5.0
        )
        if win_drop >= 20.0 or walked_into_short_mate:
            return BLUNDER
        if win_drop >= 10.0:
            return MISTAKE
        if is_book:
            return None
        if win_drop >= 6.0:
            return INACCURACY

    if (
        is_book
        or is_repetition_move
        or (legal_move_count is not None and legal_move_count <= 1)
        or second_best_score is None
    ):
        return None

    is_sac = bool(is_sacrifice or material_delta <= -120)
    if (
        is_sac
        and best_move is not None
        and played_move is not None
        and mover_material_before is not None
        and mover_material_before <= 200
        and after_win >= 70.0
        and win_drop <= 3.5
    ):
        return BRILLIANT

    second_win = classification_win_chance(second_best_score, mover_is_white)
    if confirmed_best:
        if win_drop > 5.0:
            return None
        alt_score = second_best_score
        alt_win = second_win
        best_gap = min(before_win, after_win) - alt_win
    else:
        if best_move is None or played_move is None or after_win <= before_win + 5.0:
            return None
        alt_score = before_score
        alt_win = before_win
        best_gap = after_win - alt_win

    is_mating_sac = (
        after_score.mate is not None
        and (after_score.mate > 0) == mover_is_white
        and alt_score.mate is None
        and alt_win < 83.0
    )
    if (
        is_sac
        and after_win >= 45.0
        and (alt_win < 80.0 or is_mating_sac)
        and best_gap >= 8.0
    ):
        return BRILLIANT

    if (
        not is_recapture
        and not is_trivial_move
        and best_gap >= 15.0
        and alt_win < 80.0
        and after_win >= 35.0
    ):
        return GREAT

    return None
