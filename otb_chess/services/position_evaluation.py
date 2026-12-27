"""Short, independent Stockfish searches, retaining only the latest request."""
from collections import deque
from dataclasses import replace
import os
import threading

from otb_chess.chess_backend import uci
from otb_chess.core.move_classification import score_to_win_chance
from otb_chess.services import settings


REVIEW_PASS1_SECONDS = 0.50
REVIEW_PASS1_DEPTH = 16
REVIEW_PASS1_HASH_MB = 128

REVIEW_PASS2_SECONDS = 1.20
REVIEW_PASS2_DEPTH = 20
REVIEW_PASS2_MULTIPV = 3
REVIEW_PASS2_MAX_CANDIDATES = 12


def _review_threads() -> int:
    return max(1, min(4, (os.cpu_count() or 2) // 2))


def _open_stockfish_engine():
    path = next(iter(sorted(settings.ENGINE_DIR.rglob('stockfish*.exe'))), None)
    if path is None:
        raise RuntimeError('Stockfish is unavailable in the engines folder.')
    return uci.Engine.open(str(path))


def _valid_eval(info, expected_fen):
    if (info is None or info.source_fen != expected_fen or info.score is None
            or (info.score.mate is None and info.score.centipawns is None)):
        raise RuntimeError('Stockfish returned no position score.')
    return info


def _is_elementary_endgame_fen(fen: str) -> bool:
    parts = fen.split()
    if len(parts) < 2:
        return False
    placement, turn = parts[0], parts[1]
    white_cnt = 0
    black_cnt = 0
    for ch in placement:
        if "A" <= ch <= "Z":
            white_cnt += 1
        elif "a" <= ch <= "z":
            black_cnt += 1
    if (white_cnt + black_cnt) <= 3:
        return True
    return (white_cnt <= 1) if turn == "w" else (black_cnt <= 1)


def _rank_score(score, white_to_move: bool):
    if score.mate is not None:
        m = score.mate if white_to_move else -score.mate
        if m > 0:
            return (2, -m)
        if m < 0:
            return (0, -m)
        return (1, 0)
    cp = int(score.centipawns or 0)
    return (1, cp if white_to_move else -cp)


class _BaseEvaluator:
    def __init__(self, idle_timeout: float | None = 15.0):
        self._condition = threading.Condition()
        self._thread = None
        self._engine = None
        self._pending = None
        self._closed = False
        self._idle_timeout = idle_timeout

    def _wait_for_work(self) -> bool:
        while True:
            should_quit = False
            with self._condition:
                if self._closed:
                    return False
                if self._pending is not None:
                    return True
                timeout = self._idle_timeout if self._engine is not None else None
                self._condition.wait(timeout=timeout)
                if self._closed:
                    return False
                if self._pending is not None:
                    return True
                should_quit = self._engine is not None and timeout is not None
            if should_quit:
                self._quit_engine()

    def _ensure_thread_locked(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def _ensure_engine(self):
        if self._engine is None:
            engine = _open_stockfish_engine()
            with self._condition:
                if self._closed:
                    try:
                        engine.quit()
                    except Exception:
                        pass
                    return None
                self._engine = engine
        return self._engine

    def _stop(self):
        if self._engine is not None:
            try:
                self._engine.stop_search()
            except Exception:
                pass  # A failed transport is reported by the worker.

    def close(self):
        with self._condition:
            self._closed = True
            self._pending = None
            self._stop()
            self._condition.notify()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _quit_engine(self):
        with self._condition:
            engine, self._engine = self._engine, None
        if engine is not None:
            try:
                engine.quit()
            except Exception:
                pass


class PositionEvaluator(_BaseEvaluator):
    def __init__(self, idle_timeout: float | None = 15.0):
        super().__init__(idle_timeout=idle_timeout)
        self._token = None
        self._result = None

    def request(self, history, token):
        with self._condition:
            if self._closed or token == self._token:
                return
            self._token = token
            self._result = None
            self._pending = (history, token)
            self._stop()
            self._ensure_thread_locked()
            self._condition.notify()

    def poll(self):
        with self._condition:
            result, self._result = self._result, None
            return result

    def _run(self):
        try:
            while True:
                if not self._wait_for_work():
                    return
                with self._condition:
                    if self._closed:
                        return
                    if self._pending is None:
                        continue
                    history, token = self._pending
                    self._pending = None
                info, error = None, None
                try:
                    handled, syn_evals, _ = uci.synthetic_hustler_evaluation(history)
                    if handled:
                        info = syn_evals[0] if syn_evals else None
                    else:
                        engine = self._ensure_engine()
                        if engine is None:
                            return
                        with self._condition:
                            if self._closed:
                                return
                            if token != self._token:
                                continue
                        results = engine.analyse_variations(
                            history, seconds=2.0, depth=0, multipv=1, threads=1, hash_mb=32)
                        info = _valid_eval(results[0] if results else None, history.final_fen)
                except Exception as exc:
                    error = str(exc)
                    self._quit_engine()
                if info is not None or error is not None:
                    with self._condition:
                        if not self._closed and token == self._token:
                            self._result = (token, info, error)
        finally:
            self._quit_engine()


class GameReviewEvaluator(_BaseEvaluator):
    """Two-pass reverse-order Stockfish evaluator for full-game review and evaluation graphs."""

    def __init__(self, idle_timeout: float | None = 3.0):
        super().__init__(idle_timeout=idle_timeout)
        self._signature = None
        self._signature_deep_refine = False
        self._results = deque()

    def request_game(
        self, signature, items, *, reverse: bool = False, deep_refine: bool = False,
        all_items=None, cached_pass1=None,
    ):
        items = tuple(items)
        all_items_t = tuple(all_items) if all_items is not None else items
        cached_map = dict(cached_pass1) if cached_pass1 else {}
        with self._condition:
            if self._closed or (not items and not (deep_refine and all_items_t)):
                return
            if signature == self._signature and (not deep_refine or self._signature_deep_refine):
                return
            self._signature = signature
            self._signature_deep_refine = bool(deep_refine)
            self._results.clear()
            self._pending = (signature, items, bool(reverse), bool(deep_refine), all_items_t, cached_map)
            self._stop()
            self._ensure_thread_locked()
            self._condition.notify()

    def clear(self):
        with self._condition:
            self._signature = None
            self._signature_deep_refine = False
            self._pending = None
            self._results.clear()
            self._stop()

    def poll_all(self):
        with self._condition:
            items = list(self._results)
            self._results.clear()
            return items

    @staticmethod
    def _rank_valid(results, expected_fen: str):
        valid = [
            item for item in (results or ())
            if (item is not None and item.source_fen == expected_fen
                and item.score is not None
                and (item.score.mate is not None or item.score.centipawns is not None))
        ]
        if not valid:
            _valid_eval(None, expected_fen)
        white_to_move = (expected_fen.split()[1] == 'w')
        valid.sort(key=lambda item: _rank_score(item.score, white_to_move), reverse=True)
        deduped = []
        seen_first_moves = set()
        for item in valid:
            first_mv = item.pv[0] if item.pv else None
            if first_mv is not None:
                if first_mv in seen_first_moves:
                    continue
                seen_first_moves.add(first_mv)
            deduped.append(item)
        info = deduped[0]
        if len(deduped) >= 2:
            info = replace(info, second_best_score=deduped[1].score)
        return info

    @staticmethod
    def _select_refinement_candidates(items, pass1_by_key) -> list[tuple]:
        priorities: dict = {}
        history_by_key = {key: history for key, history in items}
        fen4_by_key: dict = {}
        seen_fen4: set[str] = set()
        repeated_keys: set = set()

        for key, history in items:
            fen4 = " ".join(history.final_fen.split()[:4])
            fen4_by_key[key] = fen4
            if fen4 in seen_fen4:
                repeated_keys.add(key)
            else:
                seen_fen4.add(fen4)

        for key, history in items:
            if key in repeated_keys:
                continue
            info = pass1_by_key.get(key)
            if info is None:
                continue
            if _is_elementary_endgame_fen(history.final_fen):
                continue
            mover_is_white = (history.final_fen.split()[1] == 'w')
            bw = score_to_win_chance(info.score, mover_is_white)
            if info.depth is not None and info.depth < 12 and 8.0 <= bw <= 92.0:
                priorities[key] = max(priorities.get(key, 0.0), 16.0 + (12 - info.depth))
            if info.second_best_score is None:
                continue
            sw = score_to_win_chance(info.second_best_score, mover_is_white)
            gap = bw - sw
            if gap >= 7.0 and sw < 82.0:
                priorities[key] = max(priorities.get(key, 0.0), gap)

        for idx in range(len(items) - 1):
            key0, hist0 = items[idx]
            key1, hist1 = items[idx + 1]
            if hist0.root_fen != hist1.root_fen or len(hist1.moves) != len(hist0.moves) + 1:
                continue
            info0 = pass1_by_key.get(key0)
            info1 = pass1_by_key.get(key1)
            if info0 is None or info1 is None:
                continue
            mover_is_white = (hist0.final_fen.split()[1] == 'w')
            w0 = score_to_win_chance(info0.score, mover_is_white)
            w1 = score_to_win_chance(info1.score, mover_is_white)
            swing = abs(w0 - w1)
            mate_flip = (info0.score.mate is not None) != (info1.score.mate is not None)
            meaningful_mate_flip = mate_flip and (
                swing >= 8.0
                or (info0.score.mate is None and min(w0, 100.0 - w0) >= 8.0)
                or (info1.score.mate is None and min(w1, 100.0 - w1) >= 8.0)
            )
            if swing >= 10.0 or meaningful_mate_flip:
                weight = max(swing, 25.0 if meaningful_mate_flip else 0.0)
                if key0 not in repeated_keys:
                    priorities[key0] = max(priorities.get(key0, 0.0), weight)
                if key1 not in repeated_keys:
                    priorities[key1] = max(priorities.get(key1, 0.0), weight)

        ranked_keys = sorted(priorities, key=lambda k: priorities[k], reverse=True)
        selected = []
        used_fen4: set[str] = set()
        for key in ranked_keys:
            fen4 = fen4_by_key[key]
            if fen4 in used_fen4:
                continue
            used_fen4.add(fen4)
            selected.append((key, history_by_key[key]))
            if len(selected) >= REVIEW_PASS2_MAX_CANDIDATES:
                break
        return selected

    def _run(self):
        try:
            while True:
                if not self._wait_for_work():
                    return
                with self._condition:
                    if self._closed:
                        return
                    if self._pending is None:
                        continue
                    signature, items, reverse, deep_refine, all_items, cached_pass1 = self._pending
                    self._pending = None

                iter_items = tuple(reversed(items)) if reverse else items
                pass1_by_key = dict(cached_pass1)
                pass1_failed = False
                threads = _review_threads()

                for key, history in iter_items:
                    with self._condition:
                        if self._closed:
                            return
                        if signature != self._signature:
                            pass1_failed = True
                            break
                    try:
                        handled, syn_evals, _ = uci.synthetic_hustler_evaluation(history)
                        if handled:
                            if not syn_evals:
                                continue
                            info = self._rank_valid(syn_evals, history.final_fen)
                        else:
                            engine = self._ensure_engine()
                            if engine is None:
                                return
                            with self._condition:
                                if self._closed or signature != self._signature:
                                    pass1_failed = True
                                    break
                            results = engine.analyse_variations(
                                history,
                                seconds=REVIEW_PASS1_SECONDS,
                                depth=REVIEW_PASS1_DEPTH,
                                multipv=2,
                                threads=threads,
                                hash_mb=REVIEW_PASS1_HASH_MB,
                            )
                            info = self._rank_valid(results, history.final_fen)
                        pass1_by_key[key] = info
                        with self._condition:
                            if not self._closed and signature == self._signature:
                                self._results.append((signature, key, info, None))
                    except Exception as exc:
                        pass1_failed = True
                        self._quit_engine()
                        with self._condition:
                            if not self._closed and signature == self._signature:
                                self._results.append((signature, key, None, str(exc)))
                        break

                if pass1_failed or not deep_refine:
                    continue

                candidates = self._select_refinement_candidates(all_items or items, pass1_by_key)
                for key, history in candidates:
                    with self._condition:
                        if self._closed:
                            return
                        if signature != self._signature:
                            break
                    try:
                        handled, syn_evals, _ = uci.synthetic_hustler_evaluation(history)
                        if handled:
                            if not syn_evals:
                                continue
                            info = self._rank_valid(syn_evals, history.final_fen)
                        else:
                            engine = self._ensure_engine()
                            if engine is None:
                                return
                            with self._condition:
                                if self._closed or signature != self._signature:
                                    break
                            results = engine.analyse_variations(
                                history,
                                seconds=REVIEW_PASS2_SECONDS,
                                depth=REVIEW_PASS2_DEPTH,
                                multipv=REVIEW_PASS2_MULTIPV,
                                threads=threads,
                                hash_mb=REVIEW_PASS1_HASH_MB,
                            )
                            info = self._rank_valid(results, history.final_fen)
                        with self._condition:
                            if not self._closed and signature == self._signature:
                                self._results.append((signature, key, info, None))
                    except Exception:
                        self._quit_engine()
                        break
        finally:
            self._quit_engine()


class AnalysisMoveEvaluator(_BaseEvaluator):
    """Background MultiPV=2 evaluator for annotating analysis moves on the board."""

    def __init__(self, idle_timeout: float | None = 5.0):
        super().__init__(idle_timeout=idle_timeout)
        self._signature = None
        self._results = deque()

    def request(self, signature, items):
        items = tuple(items)
        with self._condition:
            if self._closed or not items or signature == self._signature:
                return
            self._signature = signature
            self._results.clear()
            self._pending = (signature, items)
            self._stop()
            self._ensure_thread_locked()
            self._condition.notify()

    def clear(self):
        with self._condition:
            self._signature = None
            self._pending = None
            self._results.clear()
            self._stop()

    def poll_all(self):
        with self._condition:
            items = list(self._results)
            self._results.clear()
            return items

    def _run(self):
        try:
            while True:
                if not self._wait_for_work():
                    return
                with self._condition:
                    if self._closed:
                        return
                    if self._pending is None:
                        continue
                    signature, items = self._pending
                    self._pending = None

                threads = _review_threads()
                for key, history in items:
                    with self._condition:
                        if self._closed or signature != self._signature:
                            break
                    try:
                        handled, syn_evals, _ = uci.synthetic_hustler_evaluation(history)
                        if handled:
                            if not syn_evals:
                                continue
                            info = GameReviewEvaluator._rank_valid(syn_evals, history.final_fen)
                        else:
                            engine = self._ensure_engine()
                            if engine is None:
                                return
                            with self._condition:
                                if self._closed or signature != self._signature:
                                    break
                            results = engine.analyse_variations(
                                history,
                                seconds=REVIEW_PASS1_SECONDS,
                                depth=REVIEW_PASS1_DEPTH,
                                multipv=2,
                                threads=threads,
                                hash_mb=REVIEW_PASS1_HASH_MB,
                            )
                            info = GameReviewEvaluator._rank_valid(results, history.final_fen)
                        with self._condition:
                            if not self._closed and signature == self._signature:
                                self._results.append((signature, key, info, None))
                    except Exception as exc:
                        self._quit_engine()
                        with self._condition:
                            if not self._closed and signature == self._signature:
                                self._results.append((signature, key, None, str(exc)))
                        break
        finally:
            self._quit_engine()
