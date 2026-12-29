"""Standalone UCI engine transport and client built on stdlib subprocess and otb_chess_core."""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import sys
import threading
from typing import Any

from otb_chess_core import Board, Move
from otb_chess.chess_backend import values
from otb_chess.document_state import History
from otb_chess.engine_state import EngineEvaluation, EngineResult, EngineScore


MANAGED_OPTIONS = frozenset({"uci_chess960", "uci_variant", "multipv", "ponder"})

_PROMOTION_FROM_CHAR = {
    "n": values.KNIGHT,
    "b": values.BISHOP,
    "r": values.ROOK,
    "q": values.QUEEN,
}
_PROMOTION_TO_CHAR = {
    values.KNIGHT: "n",
    values.BISHOP: "b",
    values.ROOK: "r",
    values.QUEEN: "q",
}
_UCI_MOVE_RE = re.compile(r"^[a-h][1-8][a-h][1-8][nbrq]?$")


def _square_from_alg(text: str) -> int:
    return values.square(ord(text[0]) - ord("a"), int(text[1]) - 1)


def _alg_from_square(sq: int) -> str:
    return chr(ord("a") + values.square_file(sq)) + str(values.square_rank(sq) + 1)


def _move_to_uci(move: Move) -> str:
    promo = _PROMOTION_TO_CHAR.get(move.promotion, "") if move.promotion is not None else ""
    return _alg_from_square(move.from_square) + _alg_from_square(move.to_square) + promo


def _parse_uci_move(token: str) -> Move | None:
    clean = (token or "").strip().lower()
    if clean in ("", "0000", "(none)", "none"):
        return None
    if not _UCI_MOVE_RE.match(clean):
        return None
    from_sq = _square_from_alg(clean[:2])
    to_sq = _square_from_alg(clean[2:4])
    promo = _PROMOTION_FROM_CHAR.get(clean[4]) if len(clean) == 5 else None
    return Move(from_sq, to_sq, promo)


def _to_owned_move(move) -> Move | None:
    if move is None:
        return None
    if isinstance(move, Move):
        return move
    if isinstance(move, str):
        return _parse_uci_move(move)
    return Move(move.from_square, move.to_square, getattr(move, "promotion", None))


def _validate_history(history) -> Board:
    board = Board(history.root_fen)
    for raw_move in history.moves:
        owned = _to_owned_move(raw_move)
        if owned is None:
            raise ValueError("Engine history contains an invalid move")
        board.push(owned)
    if board.fen() != history.final_fen:
        raise ValueError("Engine history does not match final FEN")
    return board


def synthetic_hustler_evaluation(history) -> tuple[bool, list[EngineEvaluation], Move | None]:
    """Intercept Hustler terminal or hanging-king positions before invoking a standard UCI engine."""
    final_fen = getattr(history, "final_fen", "") or ""
    if not final_fen:
        return False, [], None
    # Fast path: standard orthodox positions (both kings present, non-mover's king not in check)
    # are validated in Rust by otb_chess_core.Board and can never have a hanging/missing king.
    try:
        Board(final_fen)
        return False, [], None
    except ValueError:
        pass
    from . import rules

    hboard = rules.Board(final_fen, hustler_mode=True)
    if hboard.king(values.WHITE) is None or hboard.king(values.BLACK) is None:
        return True, [], None
    captures = rules.king_capture_moves(hboard)
    if captures:
        mate_val = 1 if hboard.turn == values.WHITE else -1
        score = EngineScore(mate=mate_val)
        evals = [
            EngineEvaluation(final_fen, score, depth=1, pv=(mv,))
            for mv in captures
        ]
        return True, evals, captures[0]
    return False, [], None


def _resolve_uci_history(history) -> tuple[Board, Any]:
    """Validate history for UCI; fall back to current FEN if an earlier move was Hustler-only."""
    try:
        return _validate_history(history), history
    except ValueError:
        board = Board(history.final_fen)
        return board, History(history.final_fen, (), history.final_fen)


def _white_to_move_from_fen(fen: str) -> bool:
    parts = (fen or "").split()
    return len(parts) < 2 or parts[1] != "b"


def _white_pov_score(cp: int | None, mate: int | None, white_to_move: bool) -> EngineScore | None:
    if mate is not None:
        return EngineScore(mate=mate if white_to_move else -mate)
    if cp is not None:
        return EngineScore(centipawns=cp if white_to_move else -cp)
    return None


def _pov_cp(score: EngineScore | None, white_to_move: bool) -> int | None:
    if score is None or score.centipawns is None:
        return None
    return int(score.centipawns) if white_to_move else -int(score.centipawns)


def _extract_score(value) -> EngineScore | None:
    if value is None:
        return None
    if isinstance(value, EngineScore):
        return value
    if hasattr(value, "white"):
        white = value.white()
        if hasattr(white, "is_mate") and white.is_mate():
            return EngineScore(mate=white.mate())
        return EngineScore(centipawns=white.score())
    return None


def _evaluation(source: str, info: dict) -> EngineEvaluation:
    score = _extract_score(info.get("score"))
    return EngineEvaluation(
        source,
        score,
        info.get("depth"),
        info.get("seldepth"),
        info.get("nodes"),
        info.get("nps"),
        tuple(_to_owned_move(mv) for mv in info.get("pv", ()) if _to_owned_move(mv) is not None),
    )


def _format_uci_option_value(opt_type: str, value: Any) -> str:
    if opt_type == "check":
        return "true" if value else "false"
    if opt_type == "spin":
        return str(int(value))
    text = "" if value is None else str(value)
    if "\r" in text or "\n" in text:
        raise ValueError("UCI option value contains illegal newline characters.")
    return text


@dataclass(frozen=True)
class UciOption:
    """UCI option schema parsed from an engine's initialization handshake."""

    name: str
    type: str
    default: Any = None
    min: int | None = None
    max: int | None = None
    var: tuple[str, ...] = ()

    def is_managed(self) -> bool:
        return self.name.lower() in MANAGED_OPTIONS

    def parse(self, value: Any) -> Any:
        kind = self.type
        if kind == "check":
            if not isinstance(value, bool):
                raise ValueError(f"Expected boolean value for option {self.name}")
            return value
        if kind == "spin":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"Expected integer value for option {self.name}")
            if self.min is not None and value < self.min:
                raise ValueError(f"Value {value} below minimum {self.min} for option {self.name}")
            if self.max is not None and value > self.max:
                raise ValueError(f"Value {value} above maximum {self.max} for option {self.name}")
            return value
        if kind == "combo":
            if not isinstance(value, str) or "\r" in value or "\n" in value:
                raise ValueError(f"Expected string value for option {self.name}")
            if self.var and value not in self.var:
                raise ValueError(f"Unsupported combo choice {value!r} for option {self.name}")
            return value
        if kind == "string":
            if not isinstance(value, str) or "\r" in value or "\n" in value:
                raise ValueError(f"Expected string value for option {self.name}")
            return value
        if kind == "button":
            if value is not None:
                raise ValueError(f"Button option {self.name} accepts None only")
            return None
        return value


@dataclass(frozen=True)
class SearchLimit:
    """Bounded time and/or depth limit compatible with test mocks."""

    time: float | None = None
    depth: int | None = None
    move_now: threading.Event | None = None


@dataclass(frozen=True)
class PlayResult:
    """Best move, ponder move, and search info dict returned by UciTransport.play()."""

    move: Move | None
    ponder: Move | None
    info: dict


def _parse_option_line(line: str) -> UciOption | None:
    if not line.startswith("option name "):
        return None
    body = line[len("option name "):]
    name, sep, rest = body.partition(" type ")
    if not sep or not name.strip():
        return None
    name = name.strip()
    rest_parts = rest.strip().split(None, 1)
    if not rest_parts:
        return None
    opt_type = rest_parts[0].lower()
    tail = rest_parts[1] if len(rest_parts) > 1 else ""

    default: Any = None
    minimum: int | None = None
    maximum: int | None = None
    variants: list[str] = []

    if opt_type == "string":
        if tail.startswith("default "):
            raw_def = tail[len("default "):].strip()
            default = "" if raw_def == "<empty>" else raw_def
        elif " default " in tail:
            raw_def = tail.split(" default ", 1)[1].strip()
            default = "" if raw_def == "<empty>" else raw_def
        else:
            default = ""
    elif opt_type == "check":
        tokens = tail.split()
        for idx, tok in enumerate(tokens[:-1]):
            if tok == "default":
                default = tokens[idx + 1].lower() == "true"
                break
    elif opt_type == "spin":
        tokens = tail.split()
        idx = 0
        while idx < len(tokens) - 1:
            tok = tokens[idx]
            val = tokens[idx + 1]
            if tok == "default":
                default = int(val)
                idx += 2
            elif tok == "min":
                minimum = int(val)
                idx += 2
            elif tok == "max":
                maximum = int(val)
                idx += 2
            else:
                idx += 1
    elif opt_type == "combo":
        var_chunks = tail.split(" var ")
        if tail.startswith("var "):
            head = ""
            raw_vars = tail[len("var "):].split(" var ")
        else:
            head = var_chunks[0]
            raw_vars = var_chunks[1:]
        variants = [v.strip() for v in raw_vars if v.strip()]
        if head.startswith("default "):
            default = head[len("default "):].strip()
        elif " default " in head:
            default = head.split(" default ", 1)[1].strip()
    elif opt_type == "button":
        default = None
    else:
        return None

    return UciOption(name=name, type=opt_type, default=default, min=minimum, max=maximum, var=tuple(variants))


def _parse_info_line(line: str, white_to_move: bool) -> tuple[int, dict] | None:
    tokens = line.split()
    if len(tokens) < 2 or tokens[0] != "info":
        return None

    multipv = 1
    parsed: dict[str, Any] = {}
    is_bound = False
    idx = 1
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "string":
            # UCI 'info string ...' consumes the rest of the line as free-form text.
            break
        if tok == "depth" and idx + 1 < len(tokens):
            try:
                parsed["depth"] = int(tokens[idx + 1])
            except ValueError:
                pass
            idx += 2
        elif tok == "seldepth" and idx + 1 < len(tokens):
            try:
                parsed["seldepth"] = int(tokens[idx + 1])
            except ValueError:
                pass
            idx += 2
        elif tok == "multipv" and idx + 1 < len(tokens):
            try:
                multipv = max(1, int(tokens[idx + 1]))
            except ValueError:
                pass
            idx += 2
        elif tok == "nodes" and idx + 1 < len(tokens):
            try:
                parsed["nodes"] = int(tokens[idx + 1])
            except ValueError:
                pass
            idx += 2
        elif tok == "nps" and idx + 1 < len(tokens):
            try:
                parsed["nps"] = int(tokens[idx + 1])
            except ValueError:
                pass
            idx += 2
        elif tok == "score" and idx + 2 < len(tokens):
            kind = tokens[idx + 1]
            val_tok = tokens[idx + 2]
            idx += 3
            cp_val = mate_val = None
            try:
                if kind == "cp":
                    cp_val = int(val_tok)
                elif kind == "mate":
                    mate_val = int(val_tok)
            except ValueError:
                pass
            while idx < len(tokens) and tokens[idx] in ("lowerbound", "upperbound"):
                is_bound = True
                idx += 1
            score_obj = _white_pov_score(cp_val, mate_val, white_to_move)
            if score_obj is not None:
                parsed["score"] = score_obj
        elif tok == "pv":
            pv_moves = []
            idx += 1
            while idx < len(tokens):
                mv = _parse_uci_move(tokens[idx])
                if mv is None:
                    break
                pv_moves.append(mv)
                idx += 1
            if pv_moves:
                parsed["pv"] = tuple(pv_moves)
        else:
            idx += 1

    if "score" not in parsed and "pv" not in parsed:
        return None
    if is_bound:
        parsed["_bound"] = True
    return multipv, parsed


class UciTransport:
    """Synchronous line-oriented UCI process driver using stdlib subprocess."""

    def __init__(self, process, id_info: dict[str, str], options: dict[str, UciOption]):
        self._process = process
        self.id = dict(id_info)
        self.options = dict(options)
        self._options_lower = {name.lower(): opt for name, opt in self.options.items()}
        self.target_config: dict[str, Any] = {}
        self._applied_config: dict[str, Any] = {}
        self._write_lock = threading.Lock()
        self._closed = False

    @classmethod
    def popen(cls, command, *, handshake_timeout: float = 15.0) -> "UciTransport":
        args = [str(Path(command))] if isinstance(command, (str, Path)) else list(command)
        kwargs: dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.DEVNULL,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        proc = subprocess.Popen(args, **kwargs)

        timed_out = threading.Event()

        def _kill_on_timeout():
            timed_out.set()
            try:
                proc.kill()
            except OSError:
                pass

        watchdog = threading.Timer(handshake_timeout, _kill_on_timeout)
        watchdog.daemon = True
        watchdog.start()
        try:
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write("uci\n")
            proc.stdin.flush()
            id_info: dict[str, str] = {}
            options: dict[str, UciOption] = {}
            while True:
                raw = proc.stdout.readline()
                if not raw:
                    if timed_out.is_set():
                        raise TimeoutError("UCI handshake timed out waiting for uciok.")
                    raise RuntimeError("Engine terminated during UCI handshake.")
                line = raw.strip()
                if line == "uciok":
                    break
                if line.startswith("id name "):
                    id_info["name"] = line[len("id name "):].strip()
                elif line.startswith("id author "):
                    id_info["author"] = line[len("id author "):].strip()
                elif line.startswith("option name "):
                    opt = _parse_option_line(line)
                    if opt is not None:
                        options[opt.name] = opt

            proc.stdin.write("isready\n")
            proc.stdin.flush()
            while True:
                raw = proc.stdout.readline()
                if not raw:
                    if timed_out.is_set():
                        raise TimeoutError("UCI handshake timed out waiting for readyok.")
                    raise RuntimeError("Engine terminated waiting for readyok.")
                if raw.strip() == "readyok":
                    break
            return cls(proc, id_info, options)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.0)
            except Exception:
                pass
            raise
        finally:
            watchdog.cancel()

    def _resolve_option(self, name: str) -> UciOption | None:
        return self.options.get(name) or self._options_lower.get(name.lower())

    def _send_line(self, line: str):
        if self._closed:
            raise RuntimeError("UCI engine process is closed.")
        with self._write_lock:
            if self._closed or self._process.stdin is None:
                raise RuntimeError("UCI engine process is closed.")
            self._process.stdin.write(line + "\n")
            self._process.stdin.flush()

    def _wait_ready(self, timeout: float = 15.0):
        if self._process.stdout is None:
            raise RuntimeError("UCI engine stdout is unavailable.")
        timed_out = threading.Event()

        def _kill_on_timeout():
            timed_out.set()
            self._closed = True
            try:
                self._process.kill()
            except OSError:
                pass

        watchdog = threading.Timer(timeout, _kill_on_timeout)
        watchdog.daemon = True
        watchdog.start()
        try:
            self._send_line("isready")
            while True:
                raw = self._process.stdout.readline()
                if not raw:
                    if timed_out.is_set():
                        raise TimeoutError("UCI engine timed out waiting for readyok.")
                    raise RuntimeError("UCI engine terminated waiting for readyok.")
                if raw.strip() == "readyok":
                    return
        finally:
            watchdog.cancel()

    def _send_option(self, opt: UciOption, value: Any) -> bool:
        if "\r" in opt.name or "\n" in opt.name:
            raise ValueError("Illegal character in UCI option name.")
        parsed = opt.parse(value)
        if opt.type == "button":
            self._send_line(f"setoption name {opt.name}")
            return True
        if opt.name.lower() == "personalityfile":
            # Rodent IV personality files reset other internal options when loaded.
            formatted = _format_uci_option_value(opt.type, parsed)
            self._send_line(f"setoption name {opt.name} value {formatted}")
            self._applied_config = {opt.name: parsed}
            return True
        if opt.name in self._applied_config and self._applied_config[opt.name] == parsed:
            return False
        formatted = _format_uci_option_value(opt.type, parsed)
        self._send_line(f"setoption name {opt.name} value {formatted}")
        self._applied_config[opt.name] = parsed
        return True

    def configure(self, options: dict[str, Any]):
        sent = False
        for key, value in (options or {}).items():
            opt = self._resolve_option(key)
            if opt is None:
                continue
            parsed = opt.parse(value)
            if not opt.is_managed():
                self.target_config[opt.name] = parsed
            if self._send_option(opt, parsed):
                sent = True
        if sent:
            self._wait_ready()

    def _prepare_search(self, temp_options: dict[str, Any] | None = None, multipv: int = 1):
        desired: dict[str, Any] = dict(self.target_config)
        for key, value in (temp_options or {}).items():
            opt = self._resolve_option(key)
            if opt is not None:
                desired[opt.name] = opt.parse(value)

        sent = False
        for prev_name in list(self._applied_config):
            if prev_name not in desired and prev_name.lower() != "personalityfile":
                opt = self.options.get(prev_name)
                if opt is not None and opt.type != "button":
                    if opt.is_managed() and opt.name.lower() != "multipv":
                        continue
                    if self._send_option(opt, opt.default):
                        sent = True

        for name, value in desired.items():
            opt = self.options.get(name)
            if opt is not None and self._send_option(opt, value):
                sent = True

        multipv_opt = self._resolve_option("MultiPV")
        if multipv_opt is not None:
            requested_pv = max(1, int(multipv))
            if multipv_opt.max is not None:
                requested_pv = min(requested_pv, multipv_opt.max)
            if self._send_option(multipv_opt, requested_pv):
                sent = True

        if sent:
            self._wait_ready()

    def _run_search(
        self,
        history,
        limit: SearchLimit,
        *,
        multipv: int = 1,
        temp_options: dict[str, Any] | None = None,
        root_moves: Iterable | None = None,
    ) -> tuple[Move | None, Move | None, list[dict]]:
        self._prepare_search(temp_options=temp_options, multipv=multipv)
        moves_uci = []
        for raw_mv in getattr(history, "moves", ()):
            owned = _to_owned_move(raw_mv)
            if owned is None:
                raise ValueError("Engine history contains an invalid move")
            moves_uci.append(_move_to_uci(owned))
        if moves_uci:
            self._send_line(f"position fen {history.root_fen} moves {' '.join(moves_uci)}")
        else:
            self._send_line(f"position fen {history.root_fen}")

        go_parts = ["go"]
        if limit.depth is not None and int(limit.depth) > 0:
            go_parts.extend(["depth", str(int(limit.depth))])
        if limit.time is not None:
            go_parts.extend(["movetime", str(max(1, int(round(float(limit.time) * 1000))))])
        if root_moves is not None:
            searchmoves = []
            for rm in root_moves:
                owned = _to_owned_move(rm)
                if owned is not None:
                    searchmoves.append(_move_to_uci(owned))
            if searchmoves:
                go_parts.append("searchmoves")
                go_parts.extend(searchmoves)
        self._send_line(" ".join(go_parts))
        # A stop sent during engine setup, before "go", may have been ignored.
        if limit.move_now is not None and limit.move_now.is_set():
            self.stop_search()

        white_to_move = _white_to_move_from_fen(history.final_fen)
        by_pv: dict[int, dict] = {}
        exact_by_depth: dict[int, dict[int, dict]] = {}
        assert self._process.stdout is not None
        while True:
            raw = self._process.stdout.readline()
            if not raw:
                raise RuntimeError("UCI engine terminated unexpectedly during search.")
            line = raw.strip()
            if not line:
                continue
            if line.startswith("bestmove "):
                parts = line.split()
                best = _parse_uci_move(parts[1]) if len(parts) >= 2 else None
                ponder = None
                if len(parts) >= 4 and parts[2] == "ponder":
                    ponder = _parse_uci_move(parts[3])
                ordered = None
                if multipv > 1 and exact_by_depth:
                    need = min(multipv, len(by_pv)) if by_pv else multipv
                    for d in sorted(exact_by_depth, reverse=True):
                        snap = exact_by_depth[d]
                        if len(snap) < need:
                            continue
                        if len(by_pv) >= 2:
                            first_moves = [
                                snap[idx]["pv"][0]
                                for idx in sorted(snap)
                                if snap[idx].get("pv")
                            ]
                            if first_moves and len(set(first_moves)) < min(2, len(snap)):
                                continue
                        ordered = [dict(snap[idx]) for idx in sorted(snap)]
                        break
                if ordered is None:
                    ordered = [dict(by_pv[idx]) for idx in sorted(by_pv)]
                    for item in ordered:
                        item.pop("_bound", None)
                return best, ponder, ordered
            if line.startswith("info "):
                info_res = _parse_info_line(line, white_to_move)
                if info_res is None:
                    continue
                pv_idx, fields = info_res
                prev = by_pv.get(pv_idx)
                is_bound = fields.get("_bound", False)
                if prev is None:
                    merged = dict(fields)
                else:
                    merged = dict(prev)
                    # Preserve an exact non-bound score over fail-high/low bounds at any depth.
                    for key, value in fields.items():
                        if key in ("score", "pv") and is_bound and "score" in prev and not prev.get("_bound"):
                            continue
                        merged[key] = value
                    if not is_bound:
                        merged.pop("_bound", None)
                by_pv[pv_idx] = merged
                if not is_bound and "score" in fields and "depth" in fields:
                    snap_item = dict(merged)
                    snap_item.pop("_bound", None)
                    exact_by_depth.setdefault(fields["depth"], {})[pv_idx] = snap_item

    def play(self, history, limit: SearchLimit) -> PlayResult:
        best, ponder, infos = self._run_search(history, limit, multipv=1)
        return PlayResult(move=best, ponder=ponder, info=infos[0] if infos else {})

    def analyse(
        self,
        history,
        limit: SearchLimit,
        *,
        multipv: int | None = None,
        options: dict[str, Any] | None = None,
        root_moves: Iterable | None = None,
    ):
        pv_count = 1 if multipv is None else max(1, int(multipv))
        _, _, infos = self._run_search(
            history, limit, multipv=pv_count, temp_options=options, root_moves=root_moves
        )
        if multipv is None:
            return infos[0] if infos else {}
        return infos

    def stop_search(self):
        if self._closed or self._process.stdin is None:
            return
        with self._write_lock:
            if not self._closed and self._process.stdin is not None:
                try:
                    self._process.stdin.write("stop\n")
                    self._process.stdin.flush()
                except OSError:
                    pass

    def quit(self):
        if self._closed:
            return
        self._closed = True
        with self._write_lock:
            if self._process.stdin is not None:
                try:
                    self._process.stdin.write("stop\nquit\n")
                    self._process.stdin.flush()
                except OSError:
                    pass
                try:
                    self._process.stdin.close()
                except OSError:
                    pass
        try:
            self._process.wait(timeout=2.0)
        except Exception:
            try:
                self._process.terminate()
                self._process.wait(timeout=1.0)
            except Exception:
                try:
                    self._process.kill()
                    self._process.wait(timeout=1.0)
                except Exception:
                    pass
        if self._process.stdout is not None:
            try:
                self._process.stdout.close()
            except OSError:
                pass


class Engine:
    """Application-facing UCI engine wrapper decoupled from python-chess."""

    def __init__(self, transport):
        self._transport = transport

    @classmethod
    def open(cls, command):
        return cls(UciTransport.popen(command))

    def strength_range(self):
        option = self._transport.options.get("UCI_Elo")
        return (option.min, option.max) if option and "UCI_LimitStrength" in self._transport.options else None

    def configuration_snapshot(self):
        """Persistent UCI settings, excluding temporary search/analysis overrides.

        Call while holding the engine manager's lock (no active search).
        """
        target_cfg = getattr(self._transport, "target_config", None)
        if target_cfg is None and hasattr(self._transport, "protocol"):
            target_cfg = self._transport.protocol.target_config
        return {
            "name": self._transport.id.get("name"),
            "uci_options": dict(target_cfg or {}),
        }

    def stop_search(self):
        """Request UCI stop without waiting for the manager's search lock."""
        if hasattr(self._transport, "stop_search"):
            self._transport.stop_search()
        else:
            self._transport.protocol.loop.call_soon_threadsafe(self._transport.protocol.send_line, "stop")

    def restore_options(self, options):
        # Managed options belong to the transport's per-search state.
        configured = {}
        for name, value in options.items():
            option = self._transport.options.get(name)
            if option is None:
                raise ValueError(f"Saved engine option is unavailable: {name}")
            if (isinstance(value, str) and value and value != option.default
                    and any(word in name.lower() for word in ("personalityfile", "weightsfile", "evalfile"))
                    and not Path(value).is_file()):
                raise ValueError(f"Saved engine resource is unavailable: {name}")
            if not option.is_managed():
                parsed = option.parse(value)
                if parsed != value:
                    raise ValueError(f"Saved engine option has changed: {name}")
                configured[name] = value
        self._transport.configure(configured)
        if "Skill Level" in configured:
            self.practice_skill = (
                configured["Skill Level"]
                if not configured.get("UCI_LimitStrength", False) and configured["Skill Level"] < 20
                else None
            )

    def configure_strength(self, elo=None):
        limits = self.strength_range()
        if limits:
            skill = getattr(self, "practice_skill", None)
            options = {"UCI_LimitStrength": elo is not None and skill is None}
            if "Skill Level" in self._transport.options:
                options["Skill Level"] = 20 if skill is None else skill
            if elo is not None and skill is None:
                options["UCI_Elo"] = max(limits[0], min(limits[1], elo))
            self._transport.configure(options)

    @staticmethod
    def style_preference(board, move, style):
        owned = _to_owned_move(move)
        if hasattr(board, "gives_check"):
            gives_check = bool(board.gives_check(move))
            is_capture = bool(board.is_capture(move))
        else:
            if owned is None or not board.is_legal(owned):
                return 0
            is_capture = bool(board.is_capture(owned))
            probe = board.copy()
            probe.push(owned)
            gives_check = bool(probe.is_check())
        activity = 2 * gives_check + is_capture
        return activity if style == "Active" else -activity

    def play(self, history, seconds=0.12, style="Balanced", *, move_now=None):
        handled, syn_evals, best_cap = synthetic_hustler_evaluation(history)
        if handled:
            info = syn_evals[0] if syn_evals else EngineEvaluation(history.final_fen, None, 0, pv=())
            return EngineResult(best_cap, None, info)
        board, search_history = _resolve_uci_history(history)
        limit = SearchLimit(time=seconds, move_now=move_now)
        result = self._transport.play(search_history, limit)
        best_move = _to_owned_move(result.move)
        ponder_move = _to_owned_move(result.ponder)
        best = EngineResult(best_move, ponder_move, _evaluation(history.final_fen, result.info))
        if move_now is not None and move_now.is_set():
            return best
        if style != "Balanced" and best_move is not None and "MultiPV" in self._transport.options:
            candidates = self._transport.analyse(search_history, limit, multipv=3)
            if move_now is not None and move_now.is_set():
                return best
            baseline = None
            for item in candidates or ():
                pv = item.get("pv")
                if isinstance(item, dict) and pv and _to_owned_move(pv[0]) == best_move and _extract_score(item.get("score")) is not None:
                    baseline = item
                    break
            if baseline is None and isinstance(result.info, dict) and _extract_score(result.info.get("score")) is not None:
                info_pv = result.info.get("pv")
                if info_pv and _to_owned_move(info_pv[0]) == best_move:
                    baseline = result.info
            if baseline is None:
                baseline = self._transport.analyse(search_history, limit, root_moves=[best_move])
                if move_now is not None and move_now.is_set():
                    return best
            white_to_move = board.turn
            base_score = _extract_score(baseline.get("score")) if isinstance(baseline, dict) else None
            value = _pov_cp(base_score, white_to_move)
            choices = [baseline] if isinstance(baseline, dict) else []
            if value is not None:
                for item in candidates or ():
                    cand_score = _extract_score(item.get("score"))
                    cand_val = _pov_cp(cand_score, white_to_move)
                    if cand_val is not None and abs(cand_val - value) <= 35:
                        choices.append(item)
            choices = [item for item in choices if item.get("pv")]
            if choices:
                chosen = max(
                    choices,
                    key=lambda item: self.style_preference(board, item["pv"][0], style),
                )
                return EngineResult(
                    _to_owned_move(chosen["pv"][0]),
                    None,
                    _evaluation(history.final_fen, chosen),
                )
        return best

    def analyse(self, history, seconds=0.25):
        handled, syn_evals, _ = synthetic_hustler_evaluation(history)
        if handled:
            return syn_evals[0] if syn_evals else EngineEvaluation(history.final_fen, None, 0, pv=())
        _, search_history = _resolve_uci_history(history)
        options = {"UCI_LimitStrength": False} if self.strength_range() else {}
        info = self._transport.analyse(search_history, SearchLimit(time=seconds), options=options)
        return _evaluation(history.final_fen, info)

    def quit(self):
        self._transport.quit()

    def analyse_variations(self, history, *, seconds=1.0, depth=20, multipv=3, threads=1, hash_mb=64):
        handled, syn_evals, _ = synthetic_hustler_evaluation(history)
        if handled:
            return tuple(syn_evals[:max(1, int(multipv))])
        _, search_history = _resolve_uci_history(history)
        options = {
            "UCI_LimitStrength": False,
            "Skill Level": 20,
            "Threads": threads,
            "Hash": hash_mb,
        }
        info = self._transport.analyse(
            search_history,
            SearchLimit(time=seconds, depth=depth or None),
            multipv=multipv,
            options=options,
        )
        return tuple(_evaluation(history.final_fen, item) for item in info)
