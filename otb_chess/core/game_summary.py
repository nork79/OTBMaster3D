# Copyright (C) 2026 nork79
# SPDX-License-Identifier: LicenseRef-OTBMaster3D-Proprietary
"""Pure-logic post-game accuracy, phase breakdown, and performance rating summary.

Estimated Game Rating is computed strictly from move accuracy, average centipawn
loss (ACPL), and tactical/blunder counts — never from player or opponent Elo.
"""

from dataclasses import dataclass
import math

from otb_chess.chess_backend import values as chess
from otb_chess.chess_backend.position import ChessPosition
from otb_chess.core.move_classification import (
    BLUNDER,
    BRILLIANT,
    GREAT,
    INACCURACY,
    MATERIAL_VALUES,
    MISTAKE,
    MoveClassification,
    score_to_mover_cp,
    score_to_win_chance,
)
from otb_chess.engine_state import EngineScore


PHASE_OPENING = "opening"
PHASE_MIDDLEGAME = "middlegame"
PHASE_ENDGAME = "endgame"

_ACC_ELO_POINTS = (
    (0.0, 300.0),
    (35.0, 450.0),
    (50.0, 650.0),
    (60.0, 850.0),
    (70.0, 1150.0),
    (78.0, 1450.0),
    (85.0, 1750.0),
    (90.0, 2050.0),
    (94.0, 2350.0),
    (97.0, 2600.0),
    (100.0, 2900.0),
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


def move_accuracy(before_score: EngineScore, after_score: EngineScore, mover_is_white: bool) -> float:
    """Convert expected-points drop into a per-move accuracy percentage in [0, 100]."""
    before_win = score_to_win_chance(before_score, mover_is_white)
    after_win = score_to_win_chance(after_score, mover_is_white)
    win_drop = max(0.0, before_win - after_win)
    raw = 103.1668 * math.exp(-0.04354 * win_drop) - 3.1669
    return max(0.0, min(100.0, raw))


def move_centipawn_loss(before_score: EngineScore, after_score: EngineScore, mover_is_white: bool) -> int:
    """Return clamped non-negative centipawn loss in [0, 1000] for a single move."""
    before_cp = max(-1000, min(1000, score_to_mover_cp(before_score, mover_is_white)))
    after_cp = max(-1000, min(1000, score_to_mover_cp(after_score, mover_is_white)))
    return max(0, min(1000, before_cp - after_cp))


def aggregate_accuracy(move_accuracies: list[float]) -> float:
    """Blend arithmetic and harmonic mean so blunders weigh meaningfully without zeroing out."""
    if not move_accuracies:
        return 0.0
    arith = sum(move_accuracies) / len(move_accuracies)
    harm = len(move_accuracies) / sum(1.0 / max(1.0, acc) for acc in move_accuracies)
    return round(max(0.0, min(100.0, 0.55 * arith + 0.45 * harm)), 1)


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
    brilliant: int = 0,
    great: int = 0,
    evaluated_moves: int = 0,
) -> int:
    """Estimate performance rating in [400, 2950] strictly from game play (no player Elo)."""
    if evaluated_moves <= 0:
        return 0
    acc_elo = _accuracy_to_base_elo(accuracy)
    acpl_elo = max(300.0, min(2900.0, 2650.0 * math.exp(-max(0.0, float(acpl)) / 100.0)))
    raw = 0.65 * acc_elo + 0.35 * acpl_elo
    if evaluated_moves >= 3:
        blunder_rate = blunders / evaluated_moves
        mistake_rate = mistakes / evaluated_moves
        raw -= min(320.0, blunder_rate * 900.0 + mistake_rate * 150.0)
        raw += min(75.0, brilliant * 45.0 + great * 15.0)
    rounded = int(round(raw / 50.0) * 50)
    return max(400, min(2950, rounded))


def _summarize_side(moves: list[ReviewedMove]) -> PlayerSummary:
    brilliant = great = best = book = inaccuracies = mistakes = blunders = 0
    plies_by_symbol: dict[str, list[int]] = {
        BRILLIANT.symbol: [],
        GREAT.symbol: [],
        INACCURACY.symbol: [],
        MISTAKE.symbol: [],
        BLUNDER.symbol: [],
    }
    scored_accs: list[float] = []
    scored_cpls: list[int] = []
    fallback_accs: list[float] = []
    fallback_cpls: list[int] = []
    phase_accs: dict[str, list[float]] = {
        PHASE_OPENING: [],
        PHASE_MIDDLEGAME: [],
        PHASE_ENDGAME: [],
    }

    for item in moves:
        acc = 100.0 if item.confirmed_best else move_accuracy(
            item.before_score, item.after_score, item.mover_is_white
        )
        cpl = 0 if item.confirmed_best else move_centipawn_loss(
            item.before_score, item.after_score, item.mover_is_white
        )
        fallback_accs.append(acc)
        fallback_cpls.append(cpl)

        if item.is_book:
            book += 1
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
            elif sym == BLUNDER.symbol:
                blunders += 1
        elif item.confirmed_best and not item.is_book:
            best += 1

        forced = item.legal_move_count is not None and item.legal_move_count <= 1
        if not item.is_book and not forced:
            scored_accs.append(acc)
            scored_cpls.append(cpl)
            if item.phase in phase_accs:
                phase_accs[item.phase].append(acc)

    use_accs = scored_accs if scored_accs else fallback_accs
    use_cpls = scored_cpls if scored_cpls else fallback_cpls
    evaluated = len(use_accs)
    accuracy = aggregate_accuracy(use_accs) if evaluated else 0.0
    acpl = round(sum(use_cpls) / evaluated, 1) if evaluated else 0.0
    rating = estimate_game_rating(
        accuracy,
        acpl,
        blunders=blunders,
        mistakes=mistakes,
        brilliant=brilliant,
        great=great,
        evaluated_moves=evaluated,
    )

    def _phase_score(key: str) -> float | None:
        vals = phase_accs[key]
        return aggregate_accuracy(vals) if vals else None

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

    major_symbols = {BLUNDER.symbol, MISTAKE.symbol, BRILLIANT.symbol, GREAT.symbol}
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
