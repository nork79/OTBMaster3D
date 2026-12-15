# Copyright (C) 2026 nork79
# SPDX-License-Identifier: LicenseRef-OTBMaster3D-Proprietary
"""Unified local SQLite game archive for Lichess, completed engine games, and saved PGNs."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
import hashlib
from pathlib import Path
import sqlite3
import time

from otb_chess.chess_backend import rules as chess
from otb_chess.chess_backend.openings import detect_opening
from otb_chess.chess_backend.position import ChessPosition
from otb_chess.core.documents import read_pgn
from otb_chess.services import settings


SOURCE_LABELS = {
    "lichess": "Lichess",
    "engine": "Engine",
    "pgn": "PGN",
    "local": "Local",
}


@dataclass(frozen=True)
class GameHistoryRecord:
    """Single archived chess game stored locally in games_history.db."""

    id: int
    source: str
    external_id: str
    date_str: str
    created_at_ms: int
    white: str
    black: str
    white_elo: str
    black_elo: str
    result: str
    moves_count: int
    opening: str
    speed: str
    rated: bool
    final_fen: str
    pgn: str
    favorite: bool
    white_accuracy: float | None
    black_accuracy: float | None
    lichess_url: str

    def side_label(self, is_white: bool) -> str:
        name = (self.white if is_white else self.black).strip() or ("White" if is_white else "Black")
        elo = (self.white_elo if is_white else self.black_elo).strip()
        if elo and elo not in ("?", "-", "0"):
            return f"{name} ({elo})"
        return name

    @property
    def source_label(self) -> str:
        return SOURCE_LABELS.get(self.source, self.source.title())


def _infer_speed(event: str, time_control: str) -> str:
    ev = (event or "").lower()
    for speed in ("bullet", "blitz", "rapid", "classical", "correspondence"):
        if speed in ev:
            return speed
    tc = (time_control or "").strip()
    if "+" in tc or tc.isdigit():
        try:
            initial = int(tc.split("+", 1)[0])
            inc = int(tc.split("+", 1)[1]) if "+" in tc else 0
            estimated = initial + 40 * inc
            if estimated < 180:
                return "bullet"
            if estimated < 480:
                return "blitz"
            if estimated < 1500:
                return "rapid"
            return "classical"
        except ValueError:
            pass
    return ""


def _parse_date_ms(date_str: str, created_at_ms: int | None) -> tuple[str, int]:
    cleaned = (date_str or "").strip()
    if created_at_ms and created_at_ms > 0:
        if not cleaned or "?" in cleaned:
            try:
                cleaned = datetime.fromtimestamp(created_at_ms / 1000.0).strftime("%Y-%m-%d")
            except Exception:
                cleaned = datetime.now().strftime("%Y-%m-%d")
        return cleaned.replace(".", "-"), int(created_at_ms)
    normalized = cleaned.replace(".", "-")
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y"):
        try:
            dt = datetime.strptime(normalized, fmt)
            return normalized, int(dt.timestamp() * 1000)
        except ValueError:
            continue
    now_ms = int(time.time() * 1000)
    fallback_str = cleaned.replace(".", "-") if cleaned and cleaned not in ("?", "????.??.??") else datetime.now().strftime("%Y-%m-%d")
    return fallback_str, now_ms


def _content_external_id(source: str, root_fen: str, move_ucis: tuple[str, ...], date_str: str, white: str, black: str, result: str) -> str:
    payload = "|".join([
        source,
        root_fen,
        ",".join(move_ucis),
        date_str,
        white,
        black,
        result,
    ])
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
    return f"{source}:{digest}"


def _row_to_record(row: sqlite3.Row) -> GameHistoryRecord:
    return GameHistoryRecord(
        id=int(row["id"]),
        source=str(row["source"]),
        external_id=str(row["external_id"]),
        date_str=str(row["date_str"]),
        created_at_ms=int(row["created_at_ms"]),
        white=str(row["white"]),
        black=str(row["black"]),
        white_elo=str(row["white_elo"]),
        black_elo=str(row["black_elo"]),
        result=str(row["result"]),
        moves_count=int(row["moves_count"]),
        opening=str(row["opening"]),
        speed=str(row["speed"]),
        rated=bool(row["rated"]),
        final_fen=str(row["final_fen"]),
        pgn=str(row["pgn"]),
        favorite=bool(row["favorite"]),
        white_accuracy=float(row["white_accuracy"]) if row["white_accuracy"] is not None else None,
        black_accuracy=float(row["black_accuracy"]) if row["black_accuracy"] is not None else None,
        lichess_url=str(row["lichess_url"]),
    )


class GameHistoryStore:
    """SQLite persistence layer for unified game history, engine games, PGNs, and Lichess sync."""

    def __init__(self, path: Path | str | None = None):
        self.db_path = Path(path) if path is not None else settings.CONFIG_PATH.with_name("games_history.db")
        self.ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return closing(conn)

    def ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS games (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    external_id TEXT UNIQUE NOT NULL,
                    source TEXT NOT NULL,
                    date_str TEXT NOT NULL,
                    created_at_ms INTEGER NOT NULL,
                    white TEXT NOT NULL,
                    black TEXT NOT NULL,
                    white_elo TEXT NOT NULL DEFAULT '',
                    black_elo TEXT NOT NULL DEFAULT '',
                    result TEXT NOT NULL DEFAULT '*',
                    moves_count INTEGER NOT NULL DEFAULT 0,
                    opening TEXT NOT NULL DEFAULT '',
                    speed TEXT NOT NULL DEFAULT '',
                    rated INTEGER NOT NULL DEFAULT 0,
                    final_fen TEXT NOT NULL DEFAULT '',
                    pgn TEXT NOT NULL,
                    favorite INTEGER NOT NULL DEFAULT 0,
                    white_accuracy REAL,
                    black_accuracy REAL,
                    lichess_url TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_games_source ON games(source)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_games_created ON games(created_at_ms DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_games_favorite ON games(favorite)")
            conn.commit()

    def save_record(
        self,
        *,
        source: str,
        external_id: str,
        date_str: str,
        created_at_ms: int,
        white: str,
        black: str,
        white_elo: str = "",
        black_elo: str = "",
        result: str = "*",
        moves_count: int = 0,
        opening: str = "",
        speed: str = "",
        rated: bool = False,
        final_fen: str = "",
        pgn: str = "",
        white_accuracy: float | None = None,
        black_accuracy: float | None = None,
        lichess_url: str = "",
    ) -> GameHistoryRecord:
        clean_source = source if source in SOURCE_LABELS else "pgn"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO games (
                    external_id, source, date_str, created_at_ms,
                    white, black, white_elo, black_elo, result,
                    moves_count, opening, speed, rated, final_fen,
                    pgn, favorite, white_accuracy, black_accuracy, lichess_url
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                ON CONFLICT(external_id) DO UPDATE SET
                    source = excluded.source,
                    date_str = excluded.date_str,
                    created_at_ms = excluded.created_at_ms,
                    white = excluded.white,
                    black = excluded.black,
                    white_elo = CASE WHEN excluded.white_elo != '' THEN excluded.white_elo ELSE games.white_elo END,
                    black_elo = CASE WHEN excluded.black_elo != '' THEN excluded.black_elo ELSE games.black_elo END,
                    result = excluded.result,
                    moves_count = excluded.moves_count,
                    opening = CASE WHEN excluded.opening != '' THEN excluded.opening ELSE games.opening END,
                    speed = CASE WHEN excluded.speed != '' THEN excluded.speed ELSE games.speed END,
                    rated = excluded.rated,
                    final_fen = excluded.final_fen,
                    pgn = excluded.pgn,
                    white_accuracy = COALESCE(excluded.white_accuracy, games.white_accuracy),
                    black_accuracy = COALESCE(excluded.black_accuracy, games.black_accuracy),
                    lichess_url = CASE WHEN excluded.lichess_url != '' THEN excluded.lichess_url ELSE games.lichess_url END
                """,
                (
                    external_id,
                    clean_source,
                    date_str,
                    int(created_at_ms),
                    white or "White",
                    black or "Black",
                    white_elo or "",
                    black_elo or "",
                    result or "*",
                    int(moves_count),
                    opening or "",
                    (speed or "").lower(),
                    1 if rated else 0,
                    final_fen or "",
                    pgn,
                    white_accuracy,
                    black_accuracy,
                    lichess_url or "",
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM games WHERE external_id = ?", (external_id,)).fetchone()
            return _row_to_record(row)

    def _inspect_document(self, doc) -> tuple[str, int, str]:
        pos = ChessPosition(doc.history.root_fen)
        for mv in doc.history.moves:
            pos.apply(chess.owned_move(mv))
        board = pos.legacy_board
        final_fen = board.fen()
        moves_count = (len(doc.history.moves) + 1) // 2 if doc.history.moves else 0
        opening = detect_opening(board, settings.APP_DIR / "books" / "sources") or ""
        if not opening:
            opening_hdr = str(doc.headers.get("Opening") or "").strip()
            eco_hdr = str(doc.headers.get("ECO") or "").strip()
            opening = f"{opening_hdr} ({eco_hdr})".strip() if opening_hdr and eco_hdr else (opening_hdr or eco_hdr)
        return final_fen, moves_count, opening

    def save_from_pgn(
        self,
        pgn_text: str,
        *,
        source: str = "pgn",
        external_id: str | None = None,
        speed: str = "",
        rated: bool = False,
        lichess_url: str = "",
        created_at_ms: int | None = None,
        white_accuracy: float | None = None,
        black_accuracy: float | None = None,
    ) -> list[GameHistoryRecord]:
        docs = read_pgn(pgn_text)
        saved: list[GameHistoryRecord] = []
        for idx, doc in enumerate(docs):
            headers = doc.headers or {}
            white = str(headers.get("White") or "White").strip()
            if white == "?":
                white = "White"
            black = str(headers.get("Black") or "Black").strip()
            if black == "?":
                black = "Black"
            white_elo = str(headers.get("WhiteElo") or "").strip()
            black_elo = str(headers.get("BlackElo") or "").strip()
            if white_elo in ("?", "-"):
                white_elo = ""
            if black_elo in ("?", "-"):
                black_elo = ""
            result = str(headers.get("Result") or "*").strip()
            event = str(headers.get("Event") or "").strip()
            site = str(headers.get("Site") or "").strip()
            tc = str(headers.get("TimeControl") or "").strip()
            date_str, ts_ms = _parse_date_ms(str(headers.get("Date") or ""), created_at_ms)
            final_fen, moves_count, opening = self._inspect_document(doc)
            inferred_speed = (speed or _infer_speed(event, tc)).lower()
            inferred_rated = bool(rated or "rated" in event.lower() and "unrated" not in event.lower())
            inferred_url = lichess_url or (site if "lichess.org" in site.lower() else "")
            move_ucis = tuple(m.uci() for m in doc.history.moves)
            rec_id = (
                external_id
                if external_id and idx == 0 and len(docs) == 1
                else _content_external_id(source, doc.history.root_fen, move_ucis, date_str, white, black, result)
            )
            saved.append(
                self.save_record(
                    source=source,
                    external_id=rec_id,
                    date_str=date_str,
                    created_at_ms=ts_ms,
                    white=white,
                    black=black,
                    white_elo=white_elo,
                    black_elo=black_elo,
                    result=result,
                    moves_count=moves_count,
                    opening=opening,
                    speed=inferred_speed,
                    rated=inferred_rated,
                    final_fen=final_fen,
                    pgn=doc.annotated_pgn,
                    white_accuracy=white_accuracy,
                    black_accuracy=black_accuracy,
                    lichess_url=inferred_url,
                )
            )
        return saved

    def save_lichess_summary(self, summary, pgn_text: str, *, server_url: str = "https://lichess.org") -> GameHistoryRecord:
        gid = str(getattr(summary, "game_id", "") or "").strip()
        base_url = (server_url or "https://lichess.org").rstrip("/")
        lichess_url = f"{base_url}/{gid}" if gid else ""
        date_str, ts_ms = _parse_date_ms("", getattr(summary, "created_at_ms", 0))
        text = (pgn_text or "").strip()
        if text:
            docs = read_pgn(text)
            if docs:
                doc = docs[0]
                headers = doc.headers or {}
                final_fen, moves_count, opening = self._inspect_document(doc)
                white = str(headers.get("White") or getattr(summary, "white_name", "White") or "White").strip()
                black = str(headers.get("Black") or getattr(summary, "black_name", "Black") or "Black").strip()
                white_elo = str(headers.get("WhiteElo") or (summary.white_rating if summary.white_rating is not None else "")).strip()
                black_elo = str(headers.get("BlackElo") or (summary.black_rating if summary.black_rating is not None else "")).strip()
                result = str(headers.get("Result") or summary.result_label or "*").strip()
                if not opening:
                    opening = summary.opening_label if summary.opening_label != "—" else ""
                return self.save_record(
                    source="lichess",
                    external_id=f"lichess:{gid}" if gid else _content_external_id("lichess", doc.history.root_fen, tuple(m.uci() for m in doc.history.moves), date_str, white, black, result),
                    date_str=date_str,
                    created_at_ms=ts_ms,
                    white=white,
                    black=black,
                    white_elo=white_elo if white_elo not in ("?", "-") else "",
                    black_elo=black_elo if black_elo not in ("?", "-") else "",
                    result=result,
                    moves_count=moves_count or summary.move_count,
                    opening=opening,
                    speed=str(getattr(summary, "speed", "") or "").lower(),
                    rated=bool(getattr(summary, "rated", False)),
                    final_fen=final_fen,
                    pgn=doc.annotated_pgn,
                    lichess_url=lichess_url,
                )
        fallback_pgn = (
            f'[Event "Lichess {getattr(summary, "speed", "").title()} game"]\n'
            f'[Site "{lichess_url or base_url}"]\n'
            f'[Date "{date_str.replace("-", ".")}"]\n'
            f'[White "{summary.white_name}"]\n'
            f'[Black "{summary.black_name}"]\n'
            f'[Result "{summary.result_label}"]\n\n'
            f'{summary.moves} {summary.result_label}\n'
        ).strip()
        return self.save_record(
            source="lichess",
            external_id=f"lichess:{gid}" if gid else _content_external_id("lichess", chess.Board().fen(), (), date_str, summary.white_name, summary.black_name, summary.result_label),
            date_str=date_str,
            created_at_ms=ts_ms,
            white=summary.white_name,
            black=summary.black_name,
            white_elo=str(summary.white_rating) if summary.white_rating is not None else "",
            black_elo=str(summary.black_rating) if summary.black_rating is not None else "",
            result=summary.result_label,
            moves_count=summary.move_count,
            opening=summary.opening_label if summary.opening_label != "—" else "",
            speed=str(getattr(summary, "speed", "") or "").lower(),
            rated=bool(getattr(summary, "rated", False)),
            final_fen="",
            pgn=fallback_pgn,
            lichess_url=lichess_url,
        )

    def save_current_game(self, game, *, summary=None, source: str | None = None) -> GameHistoryRecord | None:
        history_board = game.history_board()
        if not history_board.move_stack:
            return None
        pgn_text = game.export_pgn()
        online = getattr(game, "online_session", None)
        if source is None:
            if online is not None or getattr(game, "_lichess_loaded_game", False):
                source = "lichess"
            elif (
                getattr(game, "engine_enabled", True)
                and game.engine_side is not None
                and (game.engine_manager.engine is not None or bool(game.cfg.get("engine_path")))
            ):
                source = "engine"
            else:
                source = "local"
        ext_id = None
        lichess_url = ""
        if online is not None and getattr(online, "game_id", ""):
            ext_id = f"lichess:{online.game_id}"
            lichess_url = f"https://lichess.org/{online.game_id}"
        w_acc = summary.white.accuracy if summary is not None and summary.white.evaluated_moves else None
        b_acc = summary.black.accuracy if summary is not None and summary.black.evaluated_moves else None
        tc_name = str(game.cfg.get("time_control") or "").lower()
        speed = next((s for s in ("bullet", "blitz", "rapid", "classical") if s in tc_name), "")
        now_ms = int(time.time() * 1000)
        records = self.save_from_pgn(
            pgn_text,
            source=source,
            external_id=ext_id,
            speed=speed,
            lichess_url=lichess_url,
            created_at_ms=now_ms,
            white_accuracy=w_acc,
            black_accuracy=b_acc,
        )
        return records[0] if records else None

    def update_accuracy(self, external_id: str, white_acc: float | None, black_acc: float | None) -> None:
        if not external_id:
            return
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE games
                SET white_accuracy = COALESCE(?, white_accuracy),
                    black_accuracy = COALESCE(?, black_accuracy)
                WHERE external_id = ?
                """,
                (white_acc, black_acc, external_id),
            )
            conn.commit()

    def counts(self) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute("SELECT source, COUNT(*) AS cnt FROM games GROUP BY source").fetchall()
            fav_row = conn.execute("SELECT COUNT(*) AS cnt FROM games WHERE favorite = 1").fetchone()
        by_source = {str(r["source"]): int(r["cnt"]) for r in rows}
        return {
            "all": sum(by_source.values()),
            "favorites": int(fav_row["cnt"]) if fav_row is not None else 0,
            "engine": by_source.get("engine", 0) + by_source.get("local", 0),
            "pgn": by_source.get("pgn", 0),
            "lichess": by_source.get("lichess", 0),
        }

    def list_games(
        self,
        *,
        tab: str = "all",
        source_filter: str = "all",
        search: str = "",
        result_filter: str = "all",
        speed_filter: str = "all",
        limit: int = 500,
    ) -> list[GameHistoryRecord]:
        clauses: list[str] = []
        params: list[object] = []

        if tab == "favorites":
            clauses.append("favorite = 1")
        elif tab == "engine":
            clauses.append("source IN ('engine', 'local')")
        elif tab == "pgn":
            clauses.append("source = 'pgn'")
        elif tab == "lichess":
            clauses.append("source = 'lichess'")

        if source_filter and source_filter != "all":
            clauses.append("source = ?")
            params.append(source_filter)

        if result_filter and result_filter != "all":
            clauses.append("result = ?")
            params.append(result_filter)

        if speed_filter and speed_filter != "all":
            clauses.append("speed = ?")
            params.append(speed_filter.lower())

        query = search.strip()
        if query:
            like = f"%{query}%"
            clauses.append("(white LIKE ? OR black LIKE ? OR opening LIKE ? OR date_str LIKE ? OR source LIKE ?)")
            params.extend([like, like, like, like, like])

        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM games {where} ORDER BY created_at_ms DESC, id DESC LIMIT ?"
        params.append(max(1, int(limit)))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [_row_to_record(row) for row in rows]

    def get(self, record_id: int) -> GameHistoryRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM games WHERE id = ?", (int(record_id),)).fetchone()
        return _row_to_record(row) if row is not None else None

    def set_favorite(self, record_id: int, favorite: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE games SET favorite = ? WHERE id = ?",
                (1 if favorite else 0, int(record_id)),
            )
            conn.commit()

    def delete(self, record_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM games WHERE id = ?", (int(record_id),))
            conn.commit()
