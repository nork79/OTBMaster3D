# Copyright (C) 2026 nork79
# SPDX-License-Identifier: LicenseRef-OTBMaster3D-Proprietary
"""Pure-logic post-game accuracy, phase breakdown, and performance rating summary.

Estimated Game Rating is computed strictly from move accuracy, criticality-weighted
centipawn loss (ACPL), sharp-position decision quality, and tactical/blunder counts —
never from player or opponent Elo.
"""

from dataclasses import dataclass
import math

from otb_chess.chess_backend import values as chess
from otb_chess.chess_backend.position import ChessPosition
from otb_chess.core.move_classification import (
    BEST,
    BLUNDER,
    BOOK,
    BRILLIANT,
    GREAT,
    INACCURACY,
    MATERIAL_VALUES,
    MISS,
    MISTAKE,
    MoveClassification,
    score_to_mover_cp,
    score_to_win_chance,
)
from otb_chess.engine_state import EngineScore


PHASE_OPENING = "opening"
PHASE_MIDDLEGAME = "middlegame"
PHASE_ENDGAME = "endgame"

_PHASE_ORDER = {
    PHASE_OPENING: 0,
    PHASE_MIDDLEGAME: 1,
    PHASE_ENDGAME: 2,
}

_ACC_ELO_POINTS = (
    (0.0, 350.0),
    (40.0, 500.0),
    (55.0, 750.0),
    (65.0, 1000.0),
    (73.0, 1250.0),
    (80.0, 1500.0),
    (85.0, 1750.0),
    (89.5, 2000.0),
    (93.0, 2250.0),
    (95.5, 2500.0),
    (97.5, 2700.0),
    (100.0, 2950.0),
)


@dataclass(frozen=True)
class ReviewedMove:
    """Per-ply evaluation and classification snapshot used to aggregate a game review."""

    ply: int
    mover_is_white: bool
    before_score: EngineScore
    after_score: EngineScore
    classification: MoveClassification | None = None
    confirmed_best: bool = False
    is_book: bool = False
    legal_move_count: int | None = None
    phase: str = PHASE_MIDDLEGAME
    second_best_score: EngineScore | None = None


@dataclass(frozen=True)
class PlayerSummary:
    """Aggregated accuracy, pure-performance rating, phase scores, and move counts for one side."""

    accuracy: float
    estimated_rating: int
    acpl: float
    evaluated_moves: int
    brilliant: int
    great: int
    best: int
    book: int
    inaccuracies: int
    mistakes: int
    misses: int
    blunders: int
    opening_accuracy: float | None
    middlegame_accuracy: float | None
    endgame_accuracy: float | None
    plies_by_symbol: dict[str, tuple[int, ...]]


@dataclass(frozen=True)
class GameSummary:
    """Complete game summary across White and Black, plus ordered key moments."""

    white: PlayerSummary
    black: PlayerSummary
    key_moments: tuple[int, ...]
    total_reviewed_plies: int


def detect_game_phase(board_before, *, ply: int, is_book: bool = False) -> str:
    """Classify a move's game phase ('opening', 'middlegame', 'endgame') from board material."""
    pieces = ChessPosition.from_board(board_before).pieces()
    non_pawn_material = 0
    queens = 0
    for piece in pieces.values():
        if piece.piece_type in (chess.PAWN, chess.KING):
            continue
        non_pawn_material += MATERIAL_VALUES.get(piece.piece_type, 0)
        if piece.piece_type == chess.QUEEN:
            queens += 1
    if non_pawn_material <= 2600 or (queens == 0 and non_pawn_material <= 3000):
        return PHASE_ENDGAME
    if is_book or (ply <= 20 and non_pawn_material >= 4400):
        return PHASE_OPENING
    return PHASE_MIDDLEGAME


def assign_game_phases(boards_and_book: list[tuple[object, int, bool]]) -> list[str]:
    """Assign monotonically non-decreasing phases (opening -> middlegame -> endgame)."""
    phases: list[str] = []
    floor_rank = 0
    for board, ply, is_book in boards_and_book:
        detected = detect_game_phase(board, ply=ply, is_book=is_book)
        rank = max(floor_rank, _PHASE_ORDER.get(detected, 1))
        floor_rank = rank
        if rank == 0:
            phases.append(PHASE_OPENING)
        elif rank == 1:
            phases.append(PHASE_MIDDLEGAME)
        else:
            phases.append(PHASE_ENDGAME)
    return phases


def move_accuracy(before_score: EngineScore, after_score: EngineScore, mover_is_white: bool) -> float:
    """Convert expected-points drop into a CAPS2-style per-move accuracy percentage in [0, 100]."""
    before_win = score_to_win_chance(before_score, mover_is_white)
    after_win = score_to_win_chance(after_score, mover_is_white)
    win_drop = max(0.0, before_win - after_win)
    if win_drop <= 0.4:
        return 100.0
    raw = 100.0 * math.exp(-0.011 * (win_drop ** 1.42))
    return max(0.0, min(100.0, raw))


def move_centipawn_loss(before_score: EngineScore, after_score: EngineScore, mover_is_white: bool) -> int:
    """Return clamped non-negative centipawn loss in [0, 1000] for a single move."""
    before_cp = max(-1000, min(1000, score_to_mover_cp(before_score, mover_is_white)))
    after_cp = max(-1000, min(1000, score_to_mover_cp(after_score, mover_is_white)))
    return max(0, min(1000, before_cp - after_cp))


def _single_move_accuracy(item: ReviewedMove) -> float:
    if item.confirmed_best:
        return 100.0
    return move_accuracy(item.before_score, item.after_score, item.mover_is_white)


def compute_move_weights(moves: list[ReviewedMove]) -> tuple[list[float], float, float | None]:
    """Compute per-move criticality/volatility weights, effective decisions, and sharp-move accuracy."""
    if not moves:
        return [], 0.0, None
    bws: list[float] = []
    wds: list[float] = []
    accs: list[float] = []
    for m in moves:
        bw = score_to_win_chance(m.before_score, m.mover_is_white)
        aw = score_to_win_chance(m.after_score, m.mover_is_white)
        wd = 0.0 if m.confirmed_best else max(0.0, bw - aw)
        bws.append(bw)
        wds.append(wd)
        accs.append(_single_move_accuracy(m))

    n = len(moves)
    w_rad = max(1, min(3, n // 8))
    weights: list[float] = []
    eff_dec = 0.0
    sharp_accs: list[float] = []

    for i, m in enumerate(moves):
        bw = bws[i]
        wd = wds[i]
        acc = accs[i]
        mid = min(bw, 100.0 - bw)
        if wd >= 6.0 or mid >= 14.0:
            c = 1.0
        else:
            c = 0.04 + 0.96 * ((mid / 14.0) ** 1.8)

        win_slice = bws[max(0, i - w_rad) : min(n, i + w_rad + 1)]
        if len(win_slice) >= 2:
            mean_w = sum(win_slice) / len(win_slice)
            stdev = math.sqrt(sum((x - mean_w) ** 2 for x in win_slice) / len(win_slice))
        else:
            stdev = 0.0
        v = max(1.0, min(2.6, 1.0 + stdev / 12.0))

        if m.second_best_score is not None:
            gap = max(0.0, bw - score_to_win_chance(m.second_best_score, m.mover_is_white))
            sh = 1.0 + min(1.5, gap / 18.0)
            if gap >= 8.0 and (15.0 <= bw <= 85.0 or wd >= 10.0):
                sharp_accs.append(acc)
        else:
            sh = 1.0

        w = c * (0.50 * v + 0.50 * sh)
        if wd >= 18.0:
            w = max(w, 2.5)
        elif wd >= 11.0:
            w = max(w, 1.6)
        weights.append(w)
        eff_dec += c * min(1.3, 0.55 + 0.45 * sh)

    sharp_acc = (sum(sharp_accs) / len(sharp_accs)) if sharp_accs else None
    return weights, eff_dec, sharp_acc


def aggregate_accuracy(
    move_accuracies: list[float],
    weights: list[float] | None = None,
) -> float:
    """Blend criticality-weighted arithmetic and soft-floored harmonic mean in [0, 100]."""
    if not move_accuracies:
        return 0.0
    if weights is None or len(weights) != len(move_accuracies):
        use_w = [1.0] * len(move_accuracies)
    else:
        use_w = [max(0.0, float(w)) for w in weights]
    sw = sum(use_w)
    if sw <= 0.0:
        use_w = [1.0] * len(move_accuracies)
        sw = float(len(move_accuracies))
    w_arith = sum(w * a for w, a in zip(use_w, move_accuracies)) / sw
    w_harm = sw / sum(w / max(18.0, a) for w, a in zip(use_w, move_accuracies))
    return round(max(0.0, min(100.0, 0.55 * w_arith + 0.45 * w_harm)), 1)


def _accuracy_to_base_elo(accuracy: float) -> float:
    acc = max(0.0, min(100.0, float(accuracy)))
    for (x0, y0), (x1, y1) in zip(_ACC_ELO_POINTS, _ACC_ELO_POINTS[1:]):
        if acc <= x1:
            span = max(1e-6, x1 - x0)
            return y0 + (y1 - y0) * ((acc - x0) / span)
    return _ACC_ELO_POINTS[-1][1]


def estimate_game_rating(
    accuracy: float,
    acpl: float,
    *,
    blunders: int = 0,
    mistakes: int = 0,
    misses: int = 0,
    brilliant: int = 0,
    great: int = 0,
    evaluated_moves: int = 0,
    effective_decisions: float | None = None,
    sharp_accuracy: float | None = None,
) -> int:
    """Estimate performance rating in [400, 2950] strictly from game play (no player Elo)."""
    if evaluated_moves <= 0:
        return 0
    eff_dec = float(evaluated_moves) if effective_decisions is None else max(0.0, float(effective_decisions))
    acc_elo = _accuracy_to_base_elo(accuracy)
    acpl_elo = max(350.0, min(2950.0, 350.0 + 2600.0 * math.exp(-max(0.0, float(acpl)) / 80.0)))
    raw = 0.72 * acc_elo + 0.28 * acpl_elo
    if sharp_accuracy is not None:
        raw += max(-120.0, min(100.0, (float(sharp_accuracy) - float(accuracy)) * 3.0))

    err_scale = eff_dec / (eff_dec + 5.0)
    err_rate = (blunders * 1.0 + misses * 0.55 + mistakes * 0.25) / max(1.0, eff_dec)
    raw -= min(160.0, err_rate * 350.0) * err_scale
    raw += min(90.0, brilliant * 45.0 + great * 20.0)

    prior = 1350.0
    conf = 1.0 - math.exp(-eff_dec / (5.0 if raw > prior else 3.0))
    shrunk = prior + conf * (raw - prior)
    rounded = int(round(shrunk / 50.0) * 50)
    return max(400, min(2950, rounded))


def _summarize_side(moves: list[ReviewedMove]) -> PlayerSummary:
    brilliant = great = best = book = inaccuracies = mistakes = misses = blunders = 0
    plies_by_symbol: dict[str, list[int]] = {
        BRILLIANT.symbol: [],
        GREAT.symbol: [],
        BEST.symbol: [],
        BOOK.symbol: [],
        INACCURACY.symbol: [],
        MISTAKE.symbol: [],
        MISS.symbol: [],
        BLUNDER.symbol: [],
    }
    scored_moves: list[ReviewedMove] = []
    scored_accs: list[float] = []
    scored_cpls: list[int] = []
    fallback_moves: list[ReviewedMove] = []
    fallback_accs: list[float] = []
    fallback_cpls: list[int] = []
    phase_moves: dict[str, list[ReviewedMove]] = {
        PHASE_OPENING: [],
        PHASE_MIDDLEGAME: [],
        PHASE_ENDGAME: [],
    }
    phase_accs: dict[str, list[float]] = {
        PHASE_OPENING: [],
        PHASE_MIDDLEGAME: [],
        PHASE_ENDGAME: [],
    }

    for item in moves:
        acc = _single_move_accuracy(item)
        raw_cpl = 0 if item.confirmed_best else move_centipawn_loss(
            item.before_score, item.after_score, item.mover_is_white
        )
        capped_cpl = min(300, raw_cpl)
        fallback_moves.append(item)
        fallback_accs.append(acc)
        fallback_cpls.append(capped_cpl)

        sound_book = item.is_book and item.classification is None
        if sound_book:
            book += 1
            plies_by_symbol[BOOK.symbol].append(item.ply)
            phase_moves[PHASE_OPENING].append(item)
            phase_accs[PHASE_OPENING].append(100.0)

        if item.classification is not None:
            sym = item.classification.symbol
            if sym in plies_by_symbol:
                plies_by_symbol[sym].append(item.ply)
            if sym == BRILLIANT.symbol:
                brilliant += 1
            elif sym == GREAT.symbol:
                great += 1
            elif sym == INACCURACY.symbol:
                inaccuracies += 1
            elif sym == MISTAKE.symbol:
                mistakes += 1
            elif sym == MISS.symbol:
                misses += 1
            elif sym == BLUNDER.symbol:
                blunders += 1
        elif item.confirmed_best and not sound_book:
            best += 1
            plies_by_symbol[BEST.symbol].append(item.ply)

        forced = item.legal_move_count is not None and item.legal_move_count <= 1
        if not sound_book and not forced:
            scored_moves.append(item)
            scored_accs.append(acc)
            scored_cpls.append(capped_cpl)
            if item.phase in phase_accs:
                phase_moves[item.phase].append(item)
                phase_accs[item.phase].append(acc)

    use_moves = scored_moves if scored_moves else fallback_moves
    use_accs = scored_accs if scored_accs else fallback_accs
    use_cpls = scored_cpls if scored_cpls else fallback_cpls
    evaluated = len(use_accs)
    if evaluated:
        weights, eff_dec, sharp_acc = compute_move_weights(use_moves)
        sw = sum(weights)
        accuracy = aggregate_accuracy(use_accs, weights)
        acpl = round(
            (sum(w * c for w, c in zip(weights, use_cpls)) / sw)
            if sw > 0.0
            else (sum(use_cpls) / evaluated),
            1,
        )
    else:
        eff_dec = 0.0
        sharp_acc = None
        accuracy = 0.0
        acpl = 0.0

    rating = estimate_game_rating(
        accuracy,
        acpl,
        blunders=blunders,
        mistakes=mistakes,
        misses=misses,
        brilliant=brilliant,
        great=great,
        evaluated_moves=evaluated,
        effective_decisions=eff_dec,
        sharp_accuracy=sharp_acc,
    )

    def _phase_score(key: str) -> float | None:
        vals = phase_accs[key]
        if not vals:
            return None
        p_weights, _, _ = compute_move_weights(phase_moves[key])
        return aggregate_accuracy(vals, p_weights)

    return PlayerSummary(
        accuracy=accuracy,
        estimated_rating=rating,
        acpl=acpl,
        evaluated_moves=evaluated,
        brilliant=brilliant,
        great=great,
        best=best,
        book=book,
        inaccuracies=inaccuracies,
        mistakes=mistakes,
        misses=misses,
        blunders=blunders,
        opening_accuracy=_phase_score(PHASE_OPENING),
        middlegame_accuracy=_phase_score(PHASE_MIDDLEGAME),
        endgame_accuracy=_phase_score(PHASE_ENDGAME),
        plies_by_symbol={k: tuple(v) for k, v in plies_by_symbol.items()},
    )


def compute_game_summary(reviewed_moves: list[ReviewedMove]) -> GameSummary | None:
    """Aggregate a sequence of ReviewedMove items into a complete GameSummary."""
    if not reviewed_moves:
        return None
    white_moves = [m for m in reviewed_moves if m.mover_is_white]
    black_moves = [m for m in reviewed_moves if not m.mover_is_white]
    white_summary = _summarize_side(white_moves)
    black_summary = _summarize_side(black_moves)

    major_symbols = {BLUNDER.symbol, MISTAKE.symbol, MISS.symbol, BRILLIANT.symbol, GREAT.symbol}
    major_plies = [
        m.ply for m in reviewed_moves
        if m.classification is not None and m.classification.symbol in major_symbols
    ]
    if major_plies:
        key_moments = tuple(major_plies)
    else:
        key_moments = tuple(
            m.ply for m in reviewed_moves
            if m.classification is not None and m.classification.symbol == INACCURACY.symbol
        )
    return GameSummary(
        white=white_summary,
        black=black_summary,
        key_moments=key_moments,
        total_reviewed_plies=len(reviewed_moves),
    )
