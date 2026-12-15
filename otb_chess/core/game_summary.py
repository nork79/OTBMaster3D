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

_WIN_DROP_CP_SLOPE = 0.1125

_ACC_ELO_POINTS = (
    (0.0, 350.0),
    (50.0, 450.0),
    (65.0, 675.0),
    (74.0, 925.0),
    (80.5, 1200.0),
    (85.5, 1500.0),
    (89.5, 1800.0),
    (92.5, 2100.0),
    (95.0, 2400.0),
    (97.2, 2650.0),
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
    is_recapture: bool = False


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


def _position_criticality(before_win: float, win_drop: float) -> float:
    mid = min(before_win, 100.0 - before_win)
    if win_drop >= 6.0 or mid >= 14.0:
        return 1.0
    return 0.04 + 0.96 * ((mid / 14.0) ** 1.8)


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
        c = _position_criticality(bw, wd)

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
            if gap >= 8.0 and 15.0 <= bw <= 85.0:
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


def _compute_rating_signals(
    moves: list[ReviewedMove],
) -> tuple[list[float], float, float, float, float | None, int, float | None]:
    """Extract criticality-weighted baseline, sustained 85% precision, equivalent ACPL, sharp, and complexity signals."""
    if not moves:
        return [], 0.0, 0.0, 0.0, None, 0, None

    c_weights: list[float] = []
    accs: list[float] = []
    eq_cpls: list[float] = []
    sharp_accs: list[float] = []
    with_second = 0
    sum_gap = 0.0

    for m in moves:
        bw = score_to_win_chance(m.before_score, m.mover_is_white)
        aw = score_to_win_chance(m.after_score, m.mover_is_white)
        wd = 0.0 if m.confirmed_best else max(0.0, bw - aw)
        acc = _single_move_accuracy(m)
        c = _position_criticality(bw, wd)
        c_weights.append(c)
        accs.append(acc)
        eq_cpls.append(min(500.0, wd / _WIN_DROP_CP_SLOPE))
        if m.second_best_score is not None:
            with_second += 1
            gap = max(0.0, bw - score_to_win_chance(m.second_best_score, m.mover_is_white))
            if not m.is_recapture and 15.0 <= bw <= 85.0:
                sum_gap += c * min(25.0, gap)
            if gap >= 8.0 and 15.0 <= bw <= 85.0:
                sharp_accs.append(acc)

    scw = sum(c_weights)
    if scw <= 0.0:
        c_weights = [1.0] * len(moves)
        scw = float(len(moves))

    baseline_acc = sum(w * a for w, a in zip(c_weights, accs)) / scw
    eq_acpl = sum(w * e for w, e in zip(c_weights, eq_cpls)) / scw

    rem = 0.15 * scw
    trim_num = 0.0
    trim_den = 0.0
    for acc, w in sorted(zip(accs, c_weights), key=lambda item: item[0]):
        if rem >= w:
            rem -= w
            continue
        keep = w - rem
        rem = 0.0
        trim_num += acc * keep
        trim_den += keep
    sustained_acc = (trim_num / trim_den) if trim_den > 0.0 else baseline_acc
    sharp_acc = (sum(sharp_accs) / len(sharp_accs)) if sharp_accs else None
    complexity_score = sum_gap if with_second >= max(1, len(moves) // 2) else None
    return c_weights, baseline_acc, sustained_acc, eq_acpl, sharp_acc, len(sharp_accs), complexity_score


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
    sharp_moves: int | None = None,
    baseline_accuracy: float | None = None,
    sustained_accuracy: float | None = None,
    equivalent_acpl: float | None = None,
    complexity_score: float | None = None,
) -> int:
    """Estimate performance rating in [400, 2950] strictly from game play (no player Elo)."""
    if evaluated_moves <= 0:
        return 0
    eff_dec = float(evaluated_moves) if effective_decisions is None else max(0.0, float(effective_decisions))
    base_acc = float(accuracy) if baseline_accuracy is None else float(baseline_accuracy)
    eff_acc = 0.48 * float(accuracy) + 0.52 * base_acc
    acc_elo = _accuracy_to_base_elo(eff_acc)

    use_acpl = max(0.0, float(acpl) if equivalent_acpl is None else float(equivalent_acpl))
    if equivalent_acpl is not None:
        acpl_elo = max(350.0, min(2950.0, 350.0 + 2600.0 * math.exp(-math.pow(use_acpl / 62.0, 1.30))))
    else:
        acpl_elo = max(350.0, min(2950.0, 350.0 + 2600.0 * math.exp(-math.pow(use_acpl / 78.0, 1.15))))

    raw = 0.50 * acc_elo + 0.50 * acpl_elo

    if sustained_accuracy is not None and eff_dec > 0.0:
        s_acc = max(0.0, min(100.0, float(sustained_accuracy)))
        if s_acc > 97.3:
            depth_gate = eff_dec / (eff_dec + 16.0)
            blun_density = (blunders + 0.5 * misses) / max(1.0, eff_dec)
            clean_gate = max(0.0, 1.0 - blun_density * 11.5)
            s_frac = (s_acc - 97.3) / 2.7
            raw += 115.0 * math.pow(s_frac, 1.25) * depth_gate * clean_gate

    if sharp_accuracy is not None:
        if sharp_moves is None:
            sh_shrink = 0.5
        else:
            n_sh = max(0, int(sharp_moves))
            sh_shrink = (n_sh / (n_sh + 4.0)) if n_sh > 0 else 0.0
        raw += max(-100.0, min(100.0, (float(sharp_accuracy) - float(accuracy)) * 2.5 * sh_shrink))

    err_scale = eff_dec / (eff_dec + 4.0)
    err_rate = (blunders * 1.0 + misses * 0.55 + mistakes * 0.22) / max(1.0, eff_dec)
    raw -= min(250.0, err_rate * 520.0) * err_scale
    raw += min(90.0, brilliant * 45.0 + great * 20.0)

    prior = 1350.0
    conf = 1.0 - math.exp(-eff_dec / (7.0 if raw > prior else 3.0))
    shrunk = prior + conf * (raw - prior)
    if complexity_score is not None and shrunk > 2300.0:
        evidence = max(0.0, float(complexity_score)) + 25.0 * brilliant + 15.0 * great
        proof = 0.20 + 0.80 * (1.0 - math.exp(-evidence / 55.0))
        shrunk = 2300.0 + proof * (shrunk - 2300.0)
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
        weights, eff_dec, _ = compute_move_weights(use_moves)
        (
            c_weights,
            baseline_acc,
            sustained_acc,
            eq_acpl,
            sharp_acc,
            sharp_moves,
            complexity_score,
        ) = _compute_rating_signals(use_moves)
        scw = sum(c_weights)
        accuracy = aggregate_accuracy(use_accs, weights)
        acpl = round(
            (sum(w * c for w, c in zip(c_weights, use_cpls)) / scw)
            if scw > 0.0
            else (sum(use_cpls) / evaluated),
            1,
        )
    else:
        eff_dec = 0.0
        baseline_acc = 0.0
        sustained_acc = 0.0
        eq_acpl = 0.0
        sharp_acc = None
        sharp_moves = 0
        complexity_score = None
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
        sharp_moves=sharp_moves,
        baseline_accuracy=baseline_acc,
        sustained_accuracy=sustained_acc,
        equivalent_acpl=eq_acpl,
        complexity_score=complexity_score,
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
