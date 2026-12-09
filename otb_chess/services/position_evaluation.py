"""Short, independent Stockfish searches, retaining only the latest request."""
from collections import deque
from dataclasses import replace
import threading

from otb_chess.chess_backend import uci
from otb_chess.services import settings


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
                with self._condition:
                    if not self._closed and token == self._token:
                        self._result = (token, info, error)
        finally:
            self._quit_engine()


class GameReviewEvaluator(_BaseEvaluator):
    """Sequential background Stockfish evaluator for full-game review and evaluation graphs."""

    def __init__(self, idle_timeout: float | None = 3.0):
        super().__init__(idle_timeout=idle_timeout)
        self._signature = None
        self._results = deque()

    def request_game(self, signature, items):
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
                for key, history in items:
                    with self._condition:
                        if self._closed:
                            return
                        if signature != self._signature:
                            break
                    try:
                        engine = self._ensure_engine()
                        if engine is None:
                            return
                        with self._condition:
                            if self._closed or signature != self._signature:
                                break
                        results = engine.analyse_variations(
                            history, seconds=0.45, depth=14, multipv=2, threads=1, hash_mb=32)
                        valid = [
                            item for item in (results or ())
                            if (item is not None and item.source_fen == history.final_fen
                                and item.score is not None
                                and (item.score.mate is not None or item.score.centipawns is not None))
                        ]
                        if not valid:
                            _valid_eval(None, history.final_fen)
                        white_to_move = (history.final_fen.split()[1] == 'w')
                        valid.sort(key=lambda item: _rank_score(item.score, white_to_move), reverse=True)
                        info = valid[0]
                        if len(valid) >= 2:
                            info = replace(info, second_best_score=valid[1].score)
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
