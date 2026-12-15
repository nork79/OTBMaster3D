"""Lichess authentication, login parameters, OAuth2 PKCE flow and token storage."""

import argparse
import base64
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import html
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from otb_chess.services import settings
from otb_chess.version import __version__

log = logging.getLogger(__name__)

LICHESS_SCOPES = "board:play challenge:read challenge:write"

MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_NDJSON_BYTES = 10 * 1024 * 1024
MAX_STREAM_LINE_BYTES = 256 * 1024
MAX_ASSET_BYTES = 2 * 1024 * 1024
MAX_ERROR_BYTES = 64 * 1024
MAX_PROTECTED_TOKEN_CHARS = 16384
TRUSTED_ASSET_HOSTS = frozenset({"lichess1.org", "lichess.org", "github.com", "avatars.githubusercontent.com"})
_LOCALHOST_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,29}$")
_GAME_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,32}$")
_FLAIR_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_COUNTRY_RE = re.compile(r"^[A-Za-z0-9_-]{2,16}$")
_GITHUB_OWNER_RE = re.compile(r"https://(?:www\.)?github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))(?:/|$|\s)", re.IGNORECASE)


def validate_lichess_username(username: str) -> str:
    clean = (username or "").strip()
    if not clean or not _USERNAME_RE.fullmatch(clean):
        raise ValueError(
            "Lichess username must be 2-30 characters using letters, digits, hyphens, or underscores."
        )
    return clean


def validate_game_id(game_id: str) -> str:
    clean = (game_id or "").strip()
    if not clean or not _GAME_ID_RE.fullmatch(clean):
        raise ValueError("Invalid Lichess game ID.")
    return clean


def sanitize_external_url(url: str, *, allow_localhost_http: bool = False) -> str | None:
    candidate = (url or "").strip()
    if not candidate or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in candidate):
        return None
    try:
        parsed = urllib.parse.urlparse(candidate)
    except ValueError:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    host = (parsed.hostname or "").lower()
    if not host:
        return None
    scheme = parsed.scheme.lower()
    if scheme == "https":
        return candidate
    if allow_localhost_http and scheme == "http" and host in _LOCALHOST_HOSTS:
        return candidate
    return None


def _is_safe_asset_url(url: str) -> bool:
    clean = sanitize_external_url(url, allow_localhost_http=False)
    if not clean:
        return False
    parsed = urllib.parse.urlparse(clean)
    host = (parsed.hostname or "").lower()
    if host not in TRUSTED_ASSET_HOSTS:
        return False
    if parsed.path.lower().endswith(".svg"):
        return False
    return True


def _read_bounded(response, max_bytes: int) -> bytes:
    reader = getattr(response, "read", None)
    if reader is None:
        return b""
    try:
        raw = reader(max_bytes + 1)
    except TypeError:
        raw = reader()
    if isinstance(raw, str):
        data = raw.encode("utf-8", errors="replace")
    elif isinstance(raw, (bytes, bytearray)):
        data = bytes(raw)
    else:
        data = bytes(raw or b"")
    if len(data) > max_bytes:
        raise ValueError("Response size exceeded safety limit.")
    return data


def _iter_bounded_lines(response, max_line_bytes: int = MAX_STREAM_LINE_BYTES):
    """Yield lines from an HTTP stream while capping each individual line size."""
    readline = getattr(response, "readline", None)
    if readline is not None:
        while True:
            raw_line = readline(max_line_bytes + 1)
            if not raw_line:
                break
            if len(raw_line) > max_line_bytes:
                raise ValueError("Stream line exceeded safety limit.")
            yield raw_line
    else:
        for raw_line in response:
            if len(raw_line) > max_line_bytes:
                raise ValueError("Stream line exceeded safety limit.")
            yield raw_line


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Strip Bearer tokens on cross-origin redirects and enforce HTTPS / asset host policies."""

    def __init__(self, *, asset_mode: bool = False, max_redirects: int = 3):
        super().__init__()
        self.asset_mode = asset_mode
        self.max_redirects = max_redirects

    @staticmethod
    def _origin(parsed) -> tuple[str, str, int]:
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").lower()
        port = parsed.port or (443 if scheme == "https" else 80)
        return scheme, host, port

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        count = int(getattr(req, "_safe_redirect_count", 0)) + 1
        if count > self.max_redirects:
            raise urllib.error.HTTPError(req.full_url, code, "Too many redirects.", headers, fp)

        clean = sanitize_external_url(resolved, allow_localhost_http=(not self.asset_mode))
        if not clean:
            raise urllib.error.HTTPError(req.full_url, code, "Blocked unsafe redirect target.", headers, fp)

        orig_parsed = urllib.parse.urlparse(req.full_url)
        dest_parsed = urllib.parse.urlparse(clean)
        if orig_parsed.scheme.lower() == "https" and dest_parsed.scheme.lower() != "https":
            raise urllib.error.HTTPError(req.full_url, code, "Blocked HTTPS to HTTP downgrade redirect.", headers, fp)

        if self.asset_mode and not _is_safe_asset_url(clean):
            raise urllib.error.HTTPError(req.full_url, code, "Blocked redirect to untrusted asset host.", headers, fp)

        redirected = super().redirect_request(req, fp, code, msg, headers, clean)
        if redirected is None:
            return None
        redirected._safe_redirect_count = count
        if self._origin(orig_parsed) != self._origin(dest_parsed):
            for header_map in (redirected.headers, redirected.unredirected_hdrs):
                for key in list(header_map.keys()):
                    if key.lower() == "authorization":
                        del header_map[key]
        return redirected


_SAFE_API_OPENER = urllib.request.build_opener(_SafeRedirectHandler(asset_mode=False))
_SAFE_ASSET_OPENER = urllib.request.build_opener(_SafeRedirectHandler(asset_mode=True))

# Common time controls from settings.TIME_CONTROLS.
# Direct challenges (/api/challenge/*) accept Blitz, Rapid, and Classical (Bullet/Hyperbullet are not supported).
# Lobby seeks (/api/board/seek) on the Lichess Board API only accept Rapid and Classical (>= 480s estimated).
LICHESS_CHALLENGE_PRESETS = (
    "Blitz 3+0",
    "Blitz 3+2",
    "Blitz 5+0",
    "Blitz 5+3",
    "Rapid 10+0",
    "Rapid 10+5",
    "Rapid 15+10",
    "Rapid 20+0",
    "Classical 30+0",
    "Classical 30+20",
    "Classical 45+15",
    "Classical 60+0",
    "Classical 60+30",
    "Classical 90+30",
)

LICHESS_SEEK_PRESETS = (
    "Rapid 10+0",
    "Rapid 10+5",
    "Rapid 15+10",
    "Rapid 20+0",
    "Classical 30+0",
    "Classical 30+20",
    "Classical 45+15",
    "Classical 60+0",
    "Classical 60+30",
    "Classical 90+30",
)


@dataclass(frozen=True)
class LichessChallengeOptions:
    mode: str = "player"  # "player" or "seek"
    preset: str = "Rapid 10+0"  # Preset name from TIME_CONTROLS or "Custom"
    custom_minutes: int = 10
    custom_increment: int = 0
    color: str = "random"  # "random", "white", "black"
    rated: bool = False
    opponent_username: str = ""

    def resolve_clock(self) -> tuple[int, int]:
        """Return (limit_seconds, increment_seconds) and validate against Lichess API rules."""
        if self.preset != "Custom":
            tc = settings.TIME_CONTROLS.get(self.preset)
            if self.preset not in LICHESS_CHALLENGE_PRESETS or tc is None or tc.initial_seconds <= 0:
                raise ValueError(f"Unsupported time control preset: {self.preset}")
            limit_sec = int(round(tc.initial_seconds))
            inc_sec = int(round(tc.increment_seconds))
        else:
            if self.custom_minutes < 3 or self.custom_minutes > 180:
                raise ValueError("Custom initial time must be between 3 and 180 minutes.")
            if self.custom_increment < 0 or self.custom_increment > 180:
                raise ValueError("Custom increment must be between 0 and 180 seconds.")
            limit_sec = int(self.custom_minutes) * 60
            inc_sec = int(self.custom_increment)

        estimated = limit_sec + 40 * inc_sec
        if estimated < 180:
            raise ValueError("Bullet and Hyperbullet time controls are not supported for Lichess challenges.")
        if self.mode == "seek" and (estimated < 480 or limit_sec < 60):
            raise ValueError(
                "Lichess Quick Pairing (Lobby Seek) only accepts Rapid or Classical time controls "
                "(at least 8 minutes estimated duration, e.g. Rapid 10+0 or slower)."
            )
        return limit_sec, inc_sec

    def normalized_color(self) -> str:
        c = (self.color or "random").strip().lower()
        if c not in ("random", "white", "black"):
            raise ValueError("Color must be random, white, or black.")
        return c

    def to_challenge_payload(self) -> dict[str, str]:
        limit_sec, inc_sec = self.resolve_clock()
        color = self.normalized_color()
        if self.mode == "player":
            opponent = (self.opponent_username or "").strip()
            if not opponent:
                raise ValueError("Enter a Lichess username to challenge.")
            validate_lichess_username(opponent)
            return {
                "rated": "true" if self.rated else "false",
                "clock.limit": str(limit_sec),
                "clock.increment": str(inc_sec),
                "color": color,
                "variant": "standard",
            }
        if self.mode == "seek":
            minutes_str = str(limit_sec // 60) if limit_sec % 60 == 0 else f"{limit_sec / 60:g}"
            return {
                "rated": "true" if self.rated else "false",
                "time": minutes_str,
                "increment": str(inc_sec),
                "color": color,
                "variant": "standard",
            }
        raise ValueError(f"Unknown challenge mode: {self.mode}")


def _format_player_info(side_data: dict) -> tuple[str, str, int | None, str]:
    """Return (user_id, display_name, rating, title) from Lichess gameFull white/black object."""
    if not isinstance(side_data, dict):
        return "", "Anonymous", None, ""
    if side_data.get("aiLevel"):
        level = int(side_data["aiLevel"])
        return f"ai_{level}", f"Stockfish Level {level}", None, "AI"
    user_id = str(side_data.get("id") or side_data.get("name") or "").strip().lower()
    name = str(side_data.get("name") or side_data.get("id") or "Anonymous").strip()
    title = str(side_data.get("title") or "").strip()
    display = f"{title} {name}".strip() if title else name
    rating = side_data.get("rating")
    return user_id, display, int(rating) if isinstance(rating, int) else None, title


@dataclass
class LichessGameSession:
    game_id: str
    my_color: bool | None  # True = White, False = Black, None = Spectator
    white_id: str = ""
    black_id: str = ""
    white_name: str = "White"
    black_name: str = "Black"
    white_title: str = ""
    black_title: str = ""
    white_rating: int | None = None
    black_rating: int | None = None
    white_rating_diff: int | None = None
    black_rating_diff: int | None = None
    rated: bool = False
    initial_fen: str = "startpos"
    speed: str = "rapid"
    status: str = "started"
    winner: str | None = None
    wdraw: bool = False
    bdraw: bool = False
    wtakeback: bool = False
    btakeback: bool = False
    move_in_flight: bool = False
    ratings_refreshed: bool = False

    @property
    def active(self) -> bool:
        return self.status in ("created", "started")

    @property
    def opponent_id(self) -> str:
        if self.my_color is True:
            return self.black_id
        if self.my_color is False:
            return self.white_id
        return ""

    @property
    def opponent_name(self) -> str:
        if self.my_color is True:
            return self.black_name
        if self.my_color is False:
            return self.white_name
        return ""

    @property
    def opponent_title(self) -> str:
        if self.my_color is True:
            return self.black_title
        if self.my_color is False:
            return self.white_title
        return ""

    @property
    def opponent_rating(self) -> int | None:
        if self.my_color is True:
            return self.black_rating
        if self.my_color is False:
            return self.white_rating
        return None

    @property
    def opponent_is_bot(self) -> bool:
        opp_id = (self.opponent_id or "").strip().lower()
        opp_title = (self.opponent_title or "").strip().upper()
        opp_name = (self.opponent_name or "").strip().upper()
        return opp_id.startswith("ai_") or opp_title in ("BOT", "AI") or opp_name.startswith("BOT ")

    @property
    def opponent_is_human(self) -> bool:
        if self.my_color is None:
            return False
        return (bool(self.opponent_id) or bool(self.opponent_name)) and not self.opponent_is_bot

    @property
    def opponent_offered_draw(self) -> bool:
        if self.my_color is None:
            return False
        return self.bdraw if self.my_color else self.wdraw

    @property
    def opponent_proposed_takeback(self) -> bool:
        if self.my_color is None:
            return False
        return self.btakeback if self.my_color else self.wtakeback

    def clock_label(self, color: bool) -> str:
        name = self.white_name if color else self.black_name
        rating = self.white_rating if color else self.black_rating
        diff = self.white_rating_diff if color else self.black_rating_diff
        if rating is not None:
            diff_text = f" {diff:+d}" if isinstance(diff, int) and diff != 0 else ""
            tag = f"{name} ({rating}{diff_text})"
        else:
            tag = name
        return f"Lichess · {tag}"

    @classmethod
    def from_game_full(cls, event: dict, my_username: str = "") -> "LichessGameSession":
        game_id = str(event.get("id") or "").strip()
        white_id, white_name, white_rating, white_title = _format_player_info(event.get("white") or {})
        black_id, black_name, black_rating, black_title = _format_player_info(event.get("black") or {})
        me = (my_username or "").strip().lower()
        my_color: bool | None = None
        if me and white_id == me:
            my_color = True
        elif me and black_id == me:
            my_color = False
        elif white_id.startswith("ai_"):
            my_color = False
        elif black_id.startswith("ai_"):
            my_color = True
        else:
            my_color = True
        state = event.get("state") if isinstance(event.get("state"), dict) else event
        return cls(
            game_id=game_id,
            my_color=my_color,
            white_id=white_id,
            black_id=black_id,
            white_name=white_name,
            black_name=black_name,
            white_title=white_title,
            black_title=black_title,
            white_rating=white_rating,
            black_rating=black_rating,
            rated=bool(event.get("rated", False)),
            initial_fen=str(event.get("initialFen") or "startpos"),
            speed=str(event.get("speed") or "rapid"),
            status=str(state.get("status") or "started"),
            winner=state.get("winner"),
            wdraw=bool(state.get("wdraw", False)),
            bdraw=bool(state.get("bdraw", False)),
            wtakeback=bool(state.get("wtakeback", False)),
            btakeback=bool(state.get("btakeback", False)),
        )


def format_lichess_termination(status: str, winner: str | None) -> tuple[str, str]:
    """Map Lichess gameState status and winner to (result_text, pgn_result)."""
    win_color = "White" if winner == "white" else "Black" if winner == "black" else None
    lose_color = "Black" if winner == "white" else "White" if winner == "black" else None
    pgn = "1-0" if winner == "white" else "0-1" if winner == "black" else "1/2-1/2"
    if status == "mate" and win_color:
        return f"Checkmate - {win_color} wins", pgn
    if status == "resign" and lose_color and win_color:
        return f"{lose_color} resigned - {win_color} wins", pgn
    if status in ("outoftime", "timeout") and win_color:
        return f"{win_color} wins on time", pgn
    if status == "stalemate":
        return "Stalemate", "1/2-1/2"
    if status == "draw":
        return "Draw - agreement or repetition", "1/2-1/2"
    if status in ("aborted", "noStart"):
        return "Game aborted on Lichess", "*"
    if status == "cheat" and win_color:
        return f"{win_color} wins (fair play violation)", pgn
    if win_color:
        return f"{win_color} wins ({status})", pgn
    return f"Draw - {status}", "1/2-1/2"


@dataclass
class LichessAccount:
    user_id: str
    username: str
    title: str = ""
    perfs: dict[str, int] = field(default_factory=dict)
    perf_games: dict[str, int] = field(default_factory=dict)
    bio: str = ""
    real_name: str = ""
    location: str = ""
    country: str = ""
    links: str = ""
    flair: str = ""
    patron: bool = False
    profile_url: str = ""
    image_url: str = ""
    total_games: int = 0
    wins: int = 0
    losses: int = 0
    draws: int = 0

    @property
    def display_name(self) -> str:
        return f"{self.title} {self.username}".strip() if self.title else self.username

    def asset_urls(self) -> dict[str, str]:
        """Return candidate trusted Lichess/GitHub imagery URLs ('avatar', 'flair', 'flag') for this account/bot."""
        urls: dict[str, str] = {}
        flair_clean = (self.flair or "").strip()
        if flair_clean and ".." not in flair_clean and _FLAIR_RE.fullmatch(flair_clean):
            urls["flair"] = f"https://lichess1.org/assets/flair/img/{urllib.parse.quote(flair_clean, safe='._-')}.webp"
        country_clean = (self.country or "").strip()
        if country_clean and ".." not in country_clean and _COUNTRY_RE.fullmatch(country_clean):
            urls["flag"] = f"https://lichess1.org/assets/images/flags/{urllib.parse.quote(country_clean, safe='_-')}.png"
        avatar = (self.image_url or "").strip()
        if avatar and not _is_safe_asset_url(avatar):
            avatar = ""
        if not avatar:
            combined_text = f"{self.bio}\n{self.links}"
            gh_match = _GITHUB_OWNER_RE.search(combined_text)
            if gh_match:
                owner = gh_match.group(1)
                if owner.lower() not in ("topics", "features", "orgs", "settings", "marketplace"):
                    avatar = f"https://github.com/{owner}.png?size=128"
        if not avatar and "flair" in urls:
            avatar = urls["flair"]
        if avatar and _is_safe_asset_url(avatar):
            urls["avatar"] = avatar
        return {k: v for k, v in urls.items() if _is_safe_asset_url(v)}

    @classmethod
    def from_api(cls, payload: dict) -> "LichessAccount":
        if not isinstance(payload, dict) or not payload.get("username"):
            raise ValueError("Invalid Lichess account response.")
        username = str(payload["username"])
        user_id = str(payload.get("id") or username.lower())
        title = str(payload.get("title") or "")
        perfs: dict[str, int] = {}
        perf_games: dict[str, int] = {}
        raw_perfs = payload.get("perfs")
        if isinstance(raw_perfs, dict):
            for key, info in raw_perfs.items():
                if isinstance(info, dict):
                    if isinstance(info.get("rating"), int):
                        perfs[str(key)] = int(info["rating"])
                    if isinstance(info.get("games"), int):
                        perf_games[str(key)] = int(info["games"])
        profile = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
        bio = str(profile.get("bio") or payload.get("bio") or payload.get("description") or "").strip()
        real_name = str(profile.get("realName") or "").strip()
        if not real_name:
            first_name = str(profile.get("firstName") or "").strip()
            last_name = str(profile.get("lastName") or "").strip()
            real_name = f"{first_name} {last_name}".strip()
        location = str(profile.get("location") or "").strip()
        country = str(profile.get("flag") or profile.get("country") or "").strip()
        links = str(profile.get("links") or "").strip()
        flair = str(payload.get("flair") or "").strip()
        patron = bool(payload.get("patron") or payload.get("patronColor"))
        profile_url = str(payload.get("url") or f"https://lichess.org/@/{username}").strip()
        image_url = str(
            payload.get("image")
            or payload.get("avatar")
            or payload.get("avatarUrl")
            or profile.get("image")
            or profile.get("avatar")
            or ""
        ).strip()
        counts = payload.get("count") if isinstance(payload.get("count"), dict) else {}
        total_games = int(counts["all"]) if isinstance(counts.get("all"), int) else 0
        wins = int(counts["win"]) if isinstance(counts.get("win"), int) else 0
        losses = int(counts["loss"]) if isinstance(counts.get("loss"), int) else 0
        draws = int(counts["draw"]) if isinstance(counts.get("draw"), int) else 0
        return cls(
            user_id=user_id,
            username=username,
            title=title,
            perfs=perfs,
            perf_games=perf_games,
            bio=bio,
            real_name=real_name,
            location=location,
            country=country,
            links=links,
            flair=flair,
            patron=patron,
            profile_url=profile_url,
            image_url=image_url,
            total_games=total_games,
            wins=wins,
            losses=losses,
            draws=draws,
        )

    def to_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "username": self.username,
            "title": self.title,
            "perfs": dict(self.perfs),
            "perf_games": dict(self.perf_games),
            "bio": self.bio,
            "real_name": self.real_name,
            "location": self.location,
            "country": self.country,
            "links": self.links,
            "flair": self.flair,
            "patron": self.patron,
            "profile_url": self.profile_url,
            "image_url": self.image_url,
            "total_games": self.total_games,
            "wins": self.wins,
            "losses": self.losses,
            "draws": self.draws,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "LichessAccount":
        return cls(
            user_id=str(data.get("user_id") or data.get("username", "").lower()),
            username=str(data["username"]),
            title=str(data.get("title") or ""),
            perfs={str(k): int(v) for k, v in (data.get("perfs") or {}).items() if isinstance(v, int)},
            perf_games={str(k): int(v) for k, v in (data.get("perf_games") or {}).items() if isinstance(v, int)},
            bio=str(data.get("bio") or ""),
            real_name=str(data.get("real_name") or ""),
            location=str(data.get("location") or ""),
            country=str(data.get("country") or ""),
            links=str(data.get("links") or ""),
            flair=str(data.get("flair") or ""),
            patron=bool(data.get("patron", False)),
            profile_url=str(data.get("profile_url") or ""),
            image_url=str(data.get("image_url") or ""),
            total_games=int(data.get("total_games") or 0),
            wins=int(data.get("wins") or 0),
            losses=int(data.get("losses") or 0),
            draws=int(data.get("draws") or 0),
        )


@dataclass(frozen=True)
class LichessOpponentDossier:
    """Rich opponent profile, ratings, streak, and recent-form snapshot for live game chat."""

    account: LichessAccount
    assets: dict[str, bytes] = field(default_factory=dict)
    perf_key: str = "rapid"
    current_streak: int = 0
    best_win_streak: int = 0
    peak_rating: int | None = None
    recent_results: tuple[str, ...] = ()


def format_bot_summary(bot: LichessAccount) -> str:
    """Format a Lichess bot account for the challenge dropdown as 'BotName: Bullet X, Blitz Y, Rapid Z, Classical W'."""
    parts = []
    for key, label in (
        ("bullet", "Bullet"),
        ("blitz", "Blitz"),
        ("rapid", "Rapid"),
        ("classical", "Classical"),
    ):
        if key in bot.perfs:
            parts.append(f"{label} {bot.perfs[key]}")
    ratings_str = ", ".join(parts) if parts else "Unrated"
    return f"{bot.username}"


@dataclass
class LichessLoginParameters:
    server_url: str = settings.DEFAULT_LICHESS_URL
    client_id: str = settings.DEFAULT_LICHESS_CLIENT_ID
    token: str = ""
    username: str = ""

    def normalized_url(self) -> str:
        raw = (self.server_url or settings.DEFAULT_LICHESS_URL).strip().rstrip("/")
        clean = sanitize_external_url(raw, allow_localhost_http=True)
        if not clean:
            raise ValueError("Lichess server URL must start with https:// (or http:// for localhost only).")
        return clean.rstrip("/")

    def normalized_client_id(self) -> str:
        cid = (self.client_id or settings.DEFAULT_LICHESS_CLIENT_ID).strip()
        if not cid:
            raise ValueError("Client ID cannot be empty.")
        if len(cid) > 128 or any(ord(c) < 32 or ord(c) == 127 for c in cid):
            raise ValueError("Client ID contains invalid characters.")
        return cid

    def normalized_token(self) -> str:
        token = (self.token or "").strip()
        if len(token) > 512 or any(ord(c) < 32 or ord(c) == 127 for c in token):
            raise ValueError("Lichess token contains invalid characters.")
        return token


def parse_cli_login_args(argv=None) -> tuple[LichessLoginParameters | None, list[str]]:
    """Extract optional Lichess CLI login parameters while preserving remaining args."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--lichess-token", default=None)
    parser.add_argument("--lichess-url", default=None)
    parser.add_argument("--lichess-client-id", default=None)
    parser.add_argument("--lichess-username", default=None)
    known, remaining = parser.parse_known_args(argv)
    env_token = os.environ.get("LICHESS_TOKEN") or os.environ.get("OTB_LICHESS_TOKEN")
    env_url = os.environ.get("LICHESS_URL")
    env_client_id = os.environ.get("LICHESS_CLIENT_ID")
    token = known.lichess_token if known.lichess_token is not None else env_token
    url = known.lichess_url if known.lichess_url is not None else env_url
    client_id = known.lichess_client_id if known.lichess_client_id is not None else env_client_id
    username = known.lichess_username
    if any(v is not None for v in (token, url, client_id, username)):
        if known.lichess_token is not None:
            log.warning("Passing a Lichess token via --lichess-token exposes it in process listings; prefer OAuth or OTB_LICHESS_TOKEN.")
        return LichessLoginParameters(
            server_url=url or settings.DEFAULT_LICHESS_URL,
            client_id=client_id or settings.DEFAULT_LICHESS_CLIENT_ID,
            token=token or "",
            username=username or "",
        ), remaining
    return None, remaining


def generate_pkce_pair() -> tuple[str, str]:
    """Return (code_verifier, code_challenge) for OAuth2 S256 PKCE."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


class CredentialProtectionError(ValueError):
    """Raised when Lichess credential encryption or decryption fails."""


class CredentialProtector:
    """Abstract interface for encrypting and decrypting stored Lichess tokens."""

    scheme: str = "abstract"

    def protect(self, plaintext: str) -> str:
        raise NotImplementedError

    def unprotect(self, protected: str) -> str:
        raise NotImplementedError


class WindowsDPAPIProtector(CredentialProtector):
    """Protect Lichess tokens at rest using Windows DPAPI (CurrentUser context)."""

    scheme = "dpapi"
    _ENTROPY = b"OTBMaster3D.LichessToken.v1"

    @staticmethod
    def _dpapi_call(data_bytes: bytes, *, encrypt: bool) -> bytes:
        if sys.platform != "win32":
            raise CredentialProtectionError("Windows DPAPI is only available on Windows.")
        import ctypes
        from ctypes import wintypes

        class _DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
            ]

        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_DATA_BLOB),
            wintypes.LPCWSTR,
            ctypes.POINTER(_DATA_BLOB),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DATA_BLOB),
        ]
        crypt32.CryptProtectData.restype = wintypes.BOOL
        crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(_DATA_BLOB),
            ctypes.POINTER(wintypes.LPWSTR),
            ctypes.POINTER(_DATA_BLOB),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DATA_BLOB),
        ]
        crypt32.CryptUnprotectData.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p

        in_buf = ctypes.create_string_buffer(data_bytes, len(data_bytes))
        in_blob = _DATA_BLOB(len(data_bytes), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_ubyte)))
        entropy_buf = ctypes.create_string_buffer(WindowsDPAPIProtector._ENTROPY, len(WindowsDPAPIProtector._ENTROPY))
        entropy_blob = _DATA_BLOB(
            len(WindowsDPAPIProtector._ENTROPY),
            ctypes.cast(entropy_buf, ctypes.POINTER(ctypes.c_ubyte)),
        )
        out_blob = _DATA_BLOB()

        if encrypt:
            ok = crypt32.CryptProtectData(
                ctypes.byref(in_blob),
                "OTBMaster3D Lichess Token",
                ctypes.byref(entropy_blob),
                None,
                None,
                0,
                ctypes.byref(out_blob),
            )
        else:
            ok = crypt32.CryptUnprotectData(
                ctypes.byref(in_blob),
                None,
                ctypes.byref(entropy_blob),
                None,
                None,
                0,
                ctypes.byref(out_blob),
            )

        if not ok:
            err = ctypes.get_last_error()
            action = "encryption" if encrypt else "decryption"
            raise CredentialProtectionError(f"Windows DPAPI {action} failed (code {err}).")

        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            if out_blob.pbData:
                kernel32.LocalFree(out_blob.pbData)

    def protect(self, plaintext: str) -> str:
        raw = (plaintext or "").encode("utf-8")
        if not raw:
            raise CredentialProtectionError("Cannot encrypt an empty Lichess token.")
        encrypted = self._dpapi_call(raw, encrypt=True)
        return base64.b64encode(encrypted).decode("ascii")

    def unprotect(self, protected: str) -> str:
        if not isinstance(protected, str) or not protected.strip():
            raise CredentialProtectionError("Encrypted Lichess token payload is missing.")
        if len(protected) > MAX_PROTECTED_TOKEN_CHARS:
            raise CredentialProtectionError("Encrypted Lichess token payload exceeds maximum size.")
        try:
            encrypted = base64.b64decode(protected.strip().encode("ascii"), validate=True)
        except Exception as exc:
            raise CredentialProtectionError("Encrypted Lichess token payload is malformed.") from exc
        decrypted = self._dpapi_call(encrypted, encrypt=False)
        try:
            return decrypted.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CredentialProtectionError("Decrypted Lichess token is not valid UTF-8.") from exc


class _UnavailableCredentialProtector(CredentialProtector):
    """Fail-closed protector used when no platform encryption backend is available."""

    scheme = "unavailable"

    def protect(self, plaintext: str) -> str:
        raise CredentialProtectionError("No secure credential storage backend is available on this platform.")

    def unprotect(self, protected: str) -> str:
        raise CredentialProtectionError("No secure credential storage backend is available on this platform.")


def get_default_credential_protector() -> CredentialProtector:
    """Return the default credential protector for the current platform."""
    if sys.platform == "win32":
        return WindowsDPAPIProtector()
    return _UnavailableCredentialProtector()


def load_stored_auth(path: Path | None = None, *, protector: CredentialProtector | None = None) -> dict | None:
    auth_path = path or settings.LICHESS_AUTH_PATH
    if not auth_path.exists():
        return None
    try:
        raw_text = auth_path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except (OSError, UnicodeDecodeError, ValueError):
        log.warning("Stored Lichess credentials file could not be read or parsed.")
        return None
    if not isinstance(data, dict):
        log.warning("Stored Lichess credentials file has an invalid format.")
        return None

    active_protector = protector or get_default_credential_protector()
    if "encrypted_token" in data or data.get("version") == 2:
        scheme = str(data.get("token_scheme") or "").strip()
        encrypted_token = data.get("encrypted_token")
        if scheme != active_protector.scheme or not isinstance(encrypted_token, str) or not encrypted_token.strip():
            log.warning("Stored Lichess credentials have an incompatible or missing protection scheme.")
            return None
        try:
            raw_secret = active_protector.unprotect(encrypted_token).strip()
        except CredentialProtectionError as exc:
            log.warning("Stored Lichess credentials could not be decrypted: %s", exc)
            return None
        if not raw_secret:
            log.warning("Stored Lichess credentials decrypted to an empty token.")
            return None
        resolved = dict(data)
        if raw_secret.startswith("{"):
            try:
                envelope = json.loads(raw_secret)
            except ValueError:
                log.warning("Stored Lichess credential envelope is malformed.")
                return None
            if not isinstance(envelope, dict):
                log.warning("Stored Lichess credential envelope has an invalid format.")
                return None
            token = str(envelope.get("t") or "").strip()
            bound_url = sanitize_external_url(str(envelope.get("u") or ""), allow_localhost_http=True)
            if not token or not bound_url:
                log.warning("Stored Lichess credential envelope is incomplete.")
                return None
            bound_url = bound_url.rstrip("/")
            outer_url = str(data.get("server_url") or "").strip().rstrip("/")
            if outer_url and outer_url != bound_url:
                log.warning("Stored Lichess server_url does not match encrypted credential binding.")
                return None
            resolved["token"] = token
            resolved["server_url"] = bound_url
        else:
            resolved["token"] = raw_secret
        return resolved

    legacy_token = data.get("token")
    if not isinstance(legacy_token, str) or not legacy_token.strip():
        return None
    token = legacy_token.strip()
    account_obj = None
    account_data = data.get("account")
    if isinstance(account_data, dict) and account_data.get("username"):
        try:
            account_obj = LichessAccount.from_dict(account_data)
        except Exception:
            account_obj = None
    migrated = save_stored_auth(
        token,
        account=account_obj,
        server_url=str(data.get("server_url") or settings.DEFAULT_LICHESS_URL),
        client_id=str(data.get("client_id") or settings.DEFAULT_LICHESS_CLIENT_ID),
        path=auth_path,
        protector=active_protector,
    )
    if not migrated:
        log.warning("Legacy Lichess credentials could not be migrated to encrypted storage; existing file preserved.")
    resolved = dict(data)
    resolved["token"] = token
    return resolved


def save_stored_auth(token: str, account: LichessAccount | None = None,
                     server_url: str = settings.DEFAULT_LICHESS_URL,
                     client_id: str = settings.DEFAULT_LICHESS_CLIENT_ID,
                     path: Path | None = None,
                     *,
                     protector: CredentialProtector | None = None) -> bool:
    auth_path = path or settings.LICHESS_AUTH_PATH
    clean_token = (token or "").strip()
    if not clean_token:
        log.warning("Lichess credentials could not be saved: access token is empty.")
        return False
    active_protector = protector or get_default_credential_protector()
    clean_server = sanitize_external_url(str(server_url or settings.DEFAULT_LICHESS_URL), allow_localhost_http=True)
    clean_server = (clean_server or settings.DEFAULT_LICHESS_URL).rstrip("/")
    temporary = None
    try:
        envelope = json.dumps({"t": clean_token, "u": clean_server}, separators=(",", ":"))
        encrypted_token = active_protector.protect(envelope)
        payload = json.dumps({
            "version": 2,
            "token_scheme": active_protector.scheme,
            "encrypted_token": encrypted_token,
            "server_url": clean_server,
            "client_id": client_id.strip(),
            "account": account.to_dict() if account is not None else None,
        }, indent=2)
        auth_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=auth_path.parent,
                                         prefix=auth_path.name + ".", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, auth_path)
        return True
    except (CredentialProtectionError, OSError, ValueError, TypeError) as exc:
        log.warning("Lichess credentials could not be saved: %s", exc)
        return False
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def clear_stored_auth(path: Path | None = None) -> bool:
    auth_path = path or settings.LICHESS_AUTH_PATH
    try:
        auth_path.unlink(missing_ok=True)
        return True
    except OSError as exc:
        log.warning("Could not remove Lichess credentials file %s: %s", auth_path, exc)
        return False


class _OAuthCallbackServer(HTTPServer):
    allow_reuse_address = True
    timeout = 1.0

    def __init__(self, server_address, RequestHandlerClass):
        super().__init__(server_address, RequestHandlerClass)
        self.oauth_result: dict[str, str] = {}
        self.received_event = threading.Event()
        self._stopped = False
        self._requests_handled = 0

    def process_request(self, request, client_address):
        self._requests_handled += 1
        super().process_request(request, client_address)

    def serve_until_callback(self, max_requests: int = 10):
        while not self.received_event.is_set() and not self._stopped and self._requests_handled < max_requests:
            try:
                self.handle_request()
            except OSError:
                break

    def record_callback(self, code: str = "", state: str = "", error: str = "", error_description: str = ""):
        self.oauth_result = {
            "code": code,
            "state": state,
            "error": error,
            "error_description": error_description,
        }
        self.received_event.set()


class _OAuthCallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/callback":
            self.send_response(404)
            self.end_headers()
            return
        params = urllib.parse.parse_qs(parsed.query)
        self.server.record_callback(
            code=params.get("code", [""])[0],
            state=params.get("state", [""])[0],
            error=params.get("error", [""])[0],
            error_description=params.get("error_description", [""])[0],
        )
        success = bool(self.server.oauth_result.get("code") and not self.server.oauth_result.get("error"))
        title = "Login Successful" if success else "Login Cancelled"
        error_desc = str(
            self.server.oauth_result.get("error_description") or self.server.oauth_result.get("error") or ""
        )[:200]
        message = (
            "You are now signed in to Lichess in OTBMaster3D. You can close this browser tab."
            if success else f"Lichess authorization did not complete ({error_desc or 'cancelled'})."
        )
        safe_title = html.escape(title, quote=True)
        safe_message = html.escape(message, quote=True)
        body = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            f"<title>OTBMaster3D - {safe_title}</title>"
            "<style>body{background:#171b22;color:#e8eaf0;font-family:'Segoe UI',sans-serif;"
            "display:flex;align-items:center;justify-content:center;height:100vh;margin:0;}"
            ".card{background:#1e242e;border:1px solid #414b5b;border-radius:8px;padding:28px 36px;"
            "max-width:440px;text-align:center;}h2{color:#d5944a;margin-top:0;}</style></head>"
            f"<body><div class='card'><h2>{safe_title}</h2><p>{safe_message}</p></div></body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


class LichessClient:
    """Manage Lichess authentication, account verification and API requests."""

    def __init__(self, server_url: str = settings.DEFAULT_LICHESS_URL,
                 client_id: str = settings.DEFAULT_LICHESS_CLIENT_ID,
                 token: str = "",
                 account: LichessAccount | None = None,
                 opener=None):
        self.server_url = (server_url or settings.DEFAULT_LICHESS_URL).rstrip("/")
        self.client_id = (client_id or settings.DEFAULT_LICHESS_CLIENT_ID).strip()
        self.token = (token or "").strip()
        self.account = account
        self._opener = opener or _SAFE_API_OPENER.open
        self._asset_opener = opener or _SAFE_ASSET_OPENER.open
        self._oauth_server: _OAuthCallbackServer | None = None
        self._active_seek_response = None
        self._seek_cancelled = threading.Event()
        self._seek_state = None
        self._seek_seq = 0
        self._event_stream_response = None
        self._game_stream_response = None
        self._game_stream_cancelled = threading.Event()
        self._lock = threading.Lock()

    @property
    def is_authenticated(self) -> bool:
        return bool(self.token and self.account is not None)

    @property
    def user_agent(self) -> str:
        return f"OTBMaster3D/{__version__} ({self.client_id})"

    def configure(self, params: LichessLoginParameters):
        self.server_url = params.normalized_url()
        self.client_id = params.normalized_client_id()
        if params.normalized_token():
            self.token = params.normalized_token()

    def _request_json(self, method: str, path: str, *, data: dict | None = None,
                      token: str | None = None, timeout: float = 10.0) -> dict:
        url = f"{self.server_url}{path}"
        headers = {
            "Accept": "application/json",
            "User-Agent": self.user_agent,
        }
        active_token = self.token if token is None else token
        if active_token:
            headers["Authorization"] = f"Bearer {active_token}"
        body = None
        if data is not None:
            body = urllib.parse.urlencode(data).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with self._opener(request, timeout=timeout) as response:
                raw = _read_bounded(response, MAX_JSON_BYTES).decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                error_body = _read_bounded(exc, MAX_ERROR_BYTES).decode("utf-8", errors="replace")
                parsed = json.loads(error_body)
                detail = parsed.get("error_description") or parsed.get("error") or ""
            except Exception:
                pass
            if exc.code == 401:
                raise ValueError("Invalid or expired Lichess access token.") from None
            raise ValueError(f"Lichess API error ({exc.code})" + (f": {detail}" if detail else ".")) from None
        except urllib.error.URLError as exc:
            raise ValueError(f"Could not connect to Lichess ({exc.reason}).") from None

    def verify_token(self, token: str | None = None) -> LichessAccount:
        candidate = (self.token if token is None else token).strip()
        if not candidate:
            raise ValueError("Enter a Lichess personal access token or sign in with OAuth.")
        payload = self._request_json("GET", "/api/account", token=candidate)
        account = LichessAccount.from_api(payload)
        with self._lock:
            self.token = candidate
            self.account = account
        return account

    def refresh_account(self, *, expected_token: str | None = None,
                        persist: bool = True) -> LichessAccount | None:
        """Fetch live profile and rating stats for the active token without overwriting newer sessions."""
        with self._lock:
            candidate = (self.token if expected_token is None else expected_token).strip()
            server_url = self.server_url
            client_id = self.client_id
        if not candidate:
            raise ValueError("Enter a Lichess personal access token or sign in with OAuth.")
        payload = self._request_json("GET", "/api/account", token=candidate)
        account = LichessAccount.from_api(payload)
        with self._lock:
            if self.token.strip() != candidate:
                return None
            self.account = account
        if persist:
            save_stored_auth(candidate, account, server_url, client_id)
        return account

    def login_with_parameters(self, params: LichessLoginParameters, *, persist: bool = True) -> LichessAccount:
        """Validate login parameters and authenticate against the Lichess account API."""
        self.server_url = params.normalized_url()
        self.client_id = params.normalized_client_id()
        token = params.normalized_token()
        if not token:
            raise ValueError("A personal access token is required for direct token login.")
        account = self.verify_token(token)
        expected_user = (params.username or "").strip()
        if expected_user and expected_user.lower() != account.username.lower():
            with self._lock:
                self.token = ""
                self.account = None
            raise ValueError(
                f"Token belongs to '{account.username}', which does not match expected username '{expected_user}'."
            )
        if persist:
            save_stored_auth(self.token, account, self.server_url, self.client_id)
        return account

    def cancel_oauth(self):
        with self._lock:
            server = self._oauth_server
            self._oauth_server = None
        if server is not None:
            server._stopped = True
            server.received_event.set()
            try:
                server.server_close()
            except OSError:
                pass

    def login_with_oauth_pkce(self, params: LichessLoginParameters | None = None, *,
                              open_browser=webbrowser.open,
                              timeout: float = 120.0,
                              persist: bool = True) -> LichessAccount:
        """Run the OAuth2 Authorization Code + PKCE flow via a loopback HTTP callback."""
        if params is not None:
            self.server_url = params.normalized_url()
            self.client_id = params.normalized_client_id()
        verifier, challenge = generate_pkce_pair()
        state = secrets.token_urlsafe(24)
        self.cancel_oauth()
        server = _OAuthCallbackServer(("127.0.0.1", 0), _OAuthCallbackHandler)
        with self._lock:
            self._oauth_server = server
        try:
            port = server.server_address[1]
            redirect_uri = f"http://127.0.0.1:{port}/callback"
            query = urllib.parse.urlencode({
                "response_type": "code",
                "client_id": self.client_id,
                "redirect_uri": redirect_uri,
                "scope": LICHESS_SCOPES,
                "code_challenge_method": "S256",
                "code_challenge": challenge,
                "state": state,
            })
            if params is not None and params.username.strip():
                query += "&" + urllib.parse.urlencode({"username": params.username.strip()})
            auth_url = f"{self.server_url}/oauth?{query}"

            thread = threading.Thread(target=server.serve_until_callback, daemon=True)
            thread.start()
            open_browser(auth_url)

            if not server.received_event.wait(timeout=timeout):
                raise ValueError("Lichess browser login timed out or was cancelled.")
            result = server.oauth_result
            if not result:
                raise ValueError("Lichess browser login was cancelled.")
            if result.get("error"):
                desc = result.get("error_description") or result["error"]
                raise ValueError(f"Lichess authorization failed: {desc}")
            if not secrets.compare_digest(str(result.get("state") or ""), state) or not result.get("code"):
                raise ValueError("Invalid OAuth callback state from Lichess.")

            token_response = self._request_json(
                "POST",
                "/api/token",
                data={
                    "grant_type": "authorization_code",
                    "code": result["code"],
                    "code_verifier": verifier,
                    "redirect_uri": redirect_uri,
                    "client_id": self.client_id,
                },
                token="",
            )
            access_token = str(token_response.get("access_token") or "").strip()
            if not access_token:
                raise ValueError("Lichess did not return an access token.")
            account = self.verify_token(access_token)
            if persist:
                save_stored_auth(self.token, account, self.server_url, self.client_id)
            return account
        finally:
            self.cancel_oauth()

    def restore_saved_session(self, path: Path | None = None, *,
                              protector: CredentialProtector | None = None) -> LichessAccount | None:
        stored = load_stored_auth(path, protector=protector)
        if not stored:
            return None
        safe_server = sanitize_external_url(str(stored.get("server_url") or ""), allow_localhost_http=True)
        self.server_url = (safe_server or settings.DEFAULT_LICHESS_URL).rstrip("/")
        self.client_id = str(stored.get("client_id") or self.client_id).strip()
        self.token = str(stored["token"]).strip()
        account_data = stored.get("account")
        if isinstance(account_data, dict) and account_data.get("username"):
            try:
                self.account = LichessAccount.from_dict(account_data)
            except Exception:
                self.account = None
        return self.account

    def logout(self, *, revoke_remote: bool = True, path: Path | None = None):
        self.cancel_oauth()
        self.cancel_seek()
        self.stop_event_stream()
        self.stop_game_stream()
        with self._lock:
            token = self.token
            self.token = ""
            self.account = None
        clear_stored_auth(path)
        if revoke_remote and token:
            try:
                self._request_json("DELETE", "/api/token", token=token, timeout=5.0)
            except Exception:
                pass

    def _require_auth(self):
        if not self.token:
            raise ValueError("Please log in to Lichess first.")

    def fetch_online_bots(self, nb: int = 50, *, timeout: float = 10.0) -> list[LichessAccount]:
        """Fetch online Lichess bot accounts and their ratings from GET /api/bot/online."""
        limit = max(1, min(int(nb), 200))
        url = f"{self.server_url}/api/bot/online?nb={limit}"
        headers = {
            "Accept": "application/x-ndjson",
            "User-Agent": self.user_agent,
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(url, headers=headers, method="GET")
        bots: list[LichessAccount] = []
        my_id = self.account.user_id.lower() if self.account is not None else ""
        try:
            with self._opener(request, timeout=timeout) as response:
                if hasattr(response, "read"):
                    text = _read_bounded(response, MAX_NDJSON_BYTES).decode("utf-8", errors="replace")
                    raw_lines = text.splitlines()
                else:
                    raw_lines = [
                        line.decode("utf-8", errors="replace") if isinstance(line, bytes) else str(line)
                        for line in response
                    ]
                for raw_line in raw_lines:
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        parsed = json.loads(line)
                    except ValueError:
                        continue
                    items = parsed if isinstance(parsed, list) else [parsed]
                    for item in items:
                        if not isinstance(item, dict) or not item.get("username"):
                            continue
                        try:
                            bot = LichessAccount.from_api(item)
                        except ValueError:
                            continue
                        if my_id and bot.user_id.lower() == my_id:
                            continue
                        bots.append(bot)
            return bots
        except urllib.error.HTTPError as exc:
            raise ValueError(f"Could not fetch online bots ({exc.code}).") from None
        except urllib.error.URLError as exc:
            raise ValueError(f"Could not connect to Lichess ({exc.reason}).") from None

    def _download_account_assets(
        self,
        account: LichessAccount,
        *,
        timeout: float = 6.0,
    ) -> dict[str, bytes]:
        """Download safe, size-bounded avatar/flair/flag assets for a Lichess account."""
        assets: dict[str, bytes] = {}
        downloaded_by_url: dict[str, bytes] = {}
        for key, asset_url in account.asset_urls().items():
            if not _is_safe_asset_url(asset_url):
                continue
            if asset_url in downloaded_by_url:
                assets[key] = downloaded_by_url[asset_url]
                continue
            try:
                request = urllib.request.Request(
                    asset_url,
                    headers={"User-Agent": self.user_agent, "Accept": "image/*,*/*;q=0.8"},
                    method="GET",
                )
                opener = self._opener if self._opener is not _SAFE_API_OPENER.open else self._asset_opener
                with opener(request, timeout=timeout) as response:
                    raw = _read_bounded(response, MAX_ASSET_BYTES)
                    if raw:
                        downloaded_by_url[asset_url] = raw
                        assets[key] = raw
            except Exception:
                continue
        return assets

    def fetch_bot_details_and_assets(self, bot: LichessAccount, *,
                                     timeout: float = 6.0) -> tuple[LichessAccount, dict[str, bytes]]:
        """Enrich a bot's Lichess profile if needed and fetch its Lichess visual assets (avatar, flair, flag)."""
        enriched = bot
        if not (bot.bio or bot.flair or bot.country or bot.real_name or bot.total_games):
            try:
                user_payload = self._request_json(
                    "GET",
                    f"/api/user/{urllib.parse.quote(bot.username, safe='')}",
                    timeout=timeout,
                )
                if isinstance(user_payload, dict) and user_payload.get("username"):
                    enriched = LichessAccount.from_api(user_payload)
            except Exception:
                enriched = bot
        return enriched, self._download_account_assets(enriched, timeout=timeout)

    def fetch_opponent_dossier(
        self,
        username: str,
        *,
        perf_key: str = "rapid",
        timeout: float = 6.0,
    ) -> LichessOpponentDossier | None:
        """Fetch opponent profile, assets, active-speed streak/peak, and recent form."""
        raw_user = (username or "").strip()
        if not raw_user:
            return None
        try:
            clean_user = validate_lichess_username(raw_user)
        except ValueError:
            return None

        encoded_user = urllib.parse.quote(clean_user, safe="")
        try:
            user_payload = self._request_json("GET", f"/api/user/{encoded_user}", timeout=timeout)
        except Exception:
            return None
        if not isinstance(user_payload, dict) or not user_payload.get("username"):
            return None

        account = LichessAccount.from_api(user_payload)
        assets = self._download_account_assets(account, timeout=timeout)

        perf_clean = (perf_key or "rapid").strip().lower()
        if perf_clean not in ("ultraBullet", "bullet", "blitz", "rapid", "classical", "correspondence"):
            perf_clean = "rapid"

        current_streak = 0
        best_win_streak = 0
        peak_rating: int | None = None
        try:
            perf_payload = self._request_json(
                "GET",
                f"/api/user/{encoded_user}/perf/{urllib.parse.quote(perf_clean, safe='')}",
                timeout=timeout,
            )
            if isinstance(perf_payload, dict):
                stat = perf_payload.get("stat") if isinstance(perf_payload.get("stat"), dict) else {}
                highest = stat.get("highest") if isinstance(stat.get("highest"), dict) else {}
                if isinstance(highest.get("int"), int):
                    peak_rating = int(highest["int"])
                r_streak = stat.get("resultStreak") if isinstance(stat.get("resultStreak"), dict) else {}
                win_s = r_streak.get("win") if isinstance(r_streak.get("win"), dict) else {}
                loss_s = r_streak.get("loss") if isinstance(r_streak.get("loss"), dict) else {}
                win_cur = win_s.get("cur") if isinstance(win_s.get("cur"), dict) else {}
                loss_cur = loss_s.get("cur") if isinstance(loss_s.get("cur"), dict) else {}
                win_max = win_s.get("max") if isinstance(win_s.get("max"), dict) else {}
                if isinstance(win_max.get("v"), int):
                    best_win_streak = max(0, int(win_max["v"]))
                w_cur_v = int(win_cur["v"]) if isinstance(win_cur.get("v"), int) else 0
                l_cur_v = int(loss_cur["v"]) if isinstance(loss_cur.get("v"), int) else 0
                if w_cur_v > 0:
                    current_streak = w_cur_v
                elif l_cur_v > 0:
                    current_streak = -l_cur_v
        except Exception:
            pass

        recent_results: list[str] = []
        try:
            recent_games = self.fetch_user_games(
                clean_user, max_games=5, perf_type=perf_clean, timeout=timeout
            )
            low_user = account.username.lower()
            for g in recent_games:
                res = g.result_label
                if res == "*":
                    continue
                is_white = low_user in g.white_name.lower().split()
                is_black = low_user in g.black_name.lower().split()
                if not is_white and not is_black:
                    continue
                if res == "1/2-1/2":
                    recent_results.append("D")
                elif (res == "1-0" and is_white) or (res == "0-1" and is_black):
                    recent_results.append("W")
                else:
                    recent_results.append("L")
        except Exception:
            pass

        # Reverse so oldest -> newest (rightmost dot is latest game)
        recent_tuple = tuple(reversed(recent_results[:5]))
        return LichessOpponentDossier(
            account=account,
            assets=assets,
            perf_key=perf_clean,
            current_streak=current_streak,
            best_win_streak=best_win_streak,
            peak_rating=peak_rating,
            recent_results=recent_tuple,
        )

    def create_challenge(self, options: LichessChallengeOptions) -> dict:
        """Issue a direct player/bot challenge using common time controls."""
        self._require_auth()
        payload = options.to_challenge_payload()
        if options.mode == "player":
            opponent = options.opponent_username.strip()
            if self.account and opponent.lower() == self.account.username.lower():
                raise ValueError("You cannot challenge your own Lichess account.")
            encoded_user = urllib.parse.quote(opponent, safe="")
            response = self._request_json("POST", f"/api/challenge/{encoded_user}", data=payload)
            challenge_obj = response.get("challenge") if isinstance(response.get("challenge"), dict) else response
            challenge_id = str(challenge_obj.get("id") or "").strip()
            return {"kind": "challenge", "challenge_id": challenge_id, "raw": response}
        raise ValueError("Use start_seek() for Quick Pairing lobby seeks.")

    def cancel_challenge(self, challenge_id: str) -> None:
        self._require_auth()
        cid = (challenge_id or "").strip()
        if not cid:
            return
        self._request_json("POST", f"/api/challenge/{urllib.parse.quote(cid, safe='')}/cancel", data={})

    def accept_challenge(self, challenge_id: str) -> None:
        self._require_auth()
        cid = (challenge_id or "").strip()
        if not cid:
            raise ValueError("Challenge ID is required.")
        self._request_json("POST", f"/api/challenge/{urllib.parse.quote(cid, safe='')}/accept", data={})

    def decline_challenge(self, challenge_id: str, reason: str = "generic") -> None:
        self._require_auth()
        cid = (challenge_id or "").strip()
        if not cid:
            return
        self._request_json(
            "POST",
            f"/api/challenge/{urllib.parse.quote(cid, safe='')}/decline",
            data={"reason": reason},
        )

    @staticmethod
    def _matches_seek_event(game_obj: dict, options: LichessChallengeOptions) -> bool:
        """Return True unless Lichess metadata marks the gameStart as unrelated to this seek."""
        if not isinstance(game_obj, dict):
            return False
        compat = game_obj.get("compat")
        if isinstance(compat, dict) and compat.get("board") is False:
            return False
        source = str(game_obj.get("source") or "").strip().lower()
        if source and source not in ("lobby", "pool"):
            return False
        variant_raw = game_obj.get("variant")
        if isinstance(variant_raw, dict):
            variant_key = str(variant_raw.get("key") or "").strip().lower()
        else:
            variant_key = str(variant_raw or "").strip().lower()
        expected_variant = str(getattr(options, "variant", "standard") or "standard").strip().lower()
        if variant_key and variant_key != expected_variant:
            return False
        rated_val = game_obj.get("rated")
        if isinstance(rated_val, bool) and rated_val != bool(options.rated):
            return False
        return True

    def cancel_seek(self) -> None:
        self._seek_cancelled.set()
        with self._lock:
            state = self._seek_state
            resp = self._active_seek_response
            self._active_seek_response = None
        if state is not None:
            state.cancelled.set()
            state.stream_ready.set()
            state.wake_event.set()
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass
        self.stop_event_stream()

    def start_seek(self, options: LichessChallengeOptions, *, timeout: float = 300.0) -> str | None:
        """Open a Board API lobby seek (/api/board/seek) and block until matched or cancelled."""
        self._require_auth()
        if options.mode != "seek":
            raise ValueError("LichessChallengeOptions.mode must be 'seek'.")
        payload = options.to_challenge_payload()
        self.cancel_seek()
        self._seek_cancelled.clear()

        class _SeekState:
            def __init__(self, seq: int):
                self.seq = seq
                self.stream_ready = threading.Event()
                self.stream_ended = threading.Event()
                self.matched_event = threading.Event()
                self.cancelled = threading.Event()
                self.wake_event = threading.Event()
                self.stream_error: BaseException | None = None
                self.matched_game_id: str = ""

        with self._lock:
            self._seek_seq += 1
            state = _SeekState(self._seek_seq)
            self._seek_state = state

        def _close_active_seek_response():
            with self._lock:
                active_resp = self._active_seek_response
            if active_resp is not None:
                try:
                    active_resp.close()
                except Exception:
                    pass

        def _watch_event_stream():
            try:
                for event in self.iter_incoming_events(timeout=timeout, ready_event=state.stream_ready):
                    if state.cancelled.is_set() or self._seek_cancelled.is_set() or state.matched_event.is_set():
                        return
                    if event.get("type") == "gameStart":
                        game_obj = event.get("game") or {}
                        gid = str(game_obj.get("gameId") or game_obj.get("id") or "").strip()
                        if gid and self._matches_seek_event(game_obj, options):
                            state.matched_game_id = gid
                            state.matched_event.set()
                            state.wake_event.set()
                            _close_active_seek_response()
                            return
            except Exception as exc:
                if not state.cancelled.is_set() and not self._seek_cancelled.is_set() and not state.matched_event.is_set():
                    state.stream_error = exc
                    _close_active_seek_response()
            finally:
                state.stream_ended.set()
                state.stream_ready.set()
                state.wake_event.set()

        watcher = threading.Thread(target=_watch_event_stream, daemon=True)
        watcher.start()

        try:
            if not state.stream_ready.wait(timeout=timeout):
                state.cancelled.set()
                self.stop_event_stream()
                raise ValueError("Timed out connecting to Lichess event stream.")
            if state.cancelled.is_set() or self._seek_cancelled.is_set():
                return None
            if state.stream_error is not None:
                raise ValueError(f"Could not connect to Lichess event stream ({state.stream_error}).")
            if state.matched_event.is_set() and state.matched_game_id:
                return state.matched_game_id

            url = f"{self.server_url}/api/board/seek"
            headers = {
                "Accept": "text/plain, application/json, application/x-ndjson, */*",
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": self.user_agent,
            }
            body = urllib.parse.urlencode(payload).encode("utf-8")
            request = urllib.request.Request(url, data=body, headers=headers, method="POST")

            with self._opener(request, timeout=timeout) as response:
                with self._lock:
                    self._active_seek_response = response
                for raw_line in _iter_bounded_lines(response):
                    if state.cancelled.is_set() or self._seek_cancelled.is_set():
                        return None
                    if state.matched_event.is_set() and state.matched_game_id:
                        return state.matched_game_id
                    if state.stream_error is not None:
                        raise ValueError(f"Lichess event stream interrupted ({state.stream_error}).")
                    line = raw_line.decode("utf-8", errors="replace").strip() if isinstance(raw_line, bytes) else str(raw_line).strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict) and event.get("id"):
                        return str(event["id"])

            if state.cancelled.is_set() or self._seek_cancelled.is_set():
                return None
            if state.matched_event.is_set() and state.matched_game_id:
                return state.matched_game_id
            if state.stream_error is not None:
                raise ValueError(f"Lichess event stream interrupted ({state.stream_error}).")
            if not state.stream_ended.is_set():
                state.wake_event.wait(timeout=min(timeout, 2.0))
            if state.cancelled.is_set() or self._seek_cancelled.is_set():
                return None
            if state.matched_event.is_set() and state.matched_game_id:
                return state.matched_game_id
            if state.stream_error is not None:
                raise ValueError(f"Lichess event stream interrupted ({state.stream_error}).")
            return None
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                error_body = _read_bounded(exc, MAX_ERROR_BYTES).decode("utf-8", errors="replace")
                parsed = json.loads(error_body)
                detail = parsed.get("error_description") or parsed.get("error") or ""
            except Exception:
                pass
            raise ValueError(f"Lichess seek error ({exc.code})" + (f": {detail}" if detail else ".")) from None
        except ValueError:
            raise
        except Exception as exc:
            if state.cancelled.is_set() or self._seek_cancelled.is_set():
                return None
            if state.matched_event.is_set() and state.matched_game_id:
                return state.matched_game_id
            if state.stream_error is not None:
                raise ValueError(f"Lichess event stream interrupted ({state.stream_error}).") from None
            if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
                raise ValueError("Quick pairing timed out without a matched opponent.") from None
            raise ValueError(f"Seek connection interrupted ({exc}).") from None
        finally:
            state.cancelled.set()
            state.wake_event.set()
            with self._lock:
                self._active_seek_response = None
                if self._seek_state is state:
                    self._seek_state = None
            self.stop_event_stream()
            watcher.join(timeout=1.0)

    def stop_event_stream(self) -> None:
        with self._lock:
            resp = self._event_stream_response
            self._event_stream_response = None
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass

    def iter_incoming_events(self, *, timeout: float = 60.0,
                             ready_event: threading.Event | None = None):
        """Yield parsed JSON events from GET /api/stream/event until closed."""
        self._require_auth()
        self.stop_event_stream()
        url = f"{self.server_url}/api/stream/event"
        headers = {
            "Accept": "application/x-ndjson",
            "Authorization": f"Bearer {self.token}",
            "User-Agent": self.user_agent,
        }
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with self._opener(request, timeout=timeout) as response:
                with self._lock:
                    self._event_stream_response = response
                if ready_event is not None:
                    ready_event.set()
                for raw_line in _iter_bounded_lines(response):
                    line = raw_line.decode("utf-8", errors="replace").strip() if isinstance(raw_line, bytes) else str(raw_line).strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict):
                        yield event
        finally:
            if ready_event is not None:
                ready_event.set()
            with self._lock:
                self._event_stream_response = None

    def stop_game_stream(self) -> None:
        self._game_stream_cancelled.set()
        with self._lock:
            resp = self._game_stream_response
            self._game_stream_response = None
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass

    def iter_game_stream(self, game_id: str, *, timeout: float = 90.0):
        """Yield parsed NDJSON events (gameFull, gameState, chatLine, opponentGone) for a Lichess board game."""
        self._require_auth()
        gid = (game_id or "").strip()
        if not gid:
            raise ValueError("Game ID is required to stream a Lichess game.")
        self.stop_game_stream()
        self._game_stream_cancelled.clear()
        url = f"{self.server_url}/api/board/game/stream/{urllib.parse.quote(gid, safe='')}"
        headers = {
            "Accept": "application/x-ndjson",
            "Authorization": f"Bearer {self.token}",
            "User-Agent": self.user_agent,
        }
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with self._opener(request, timeout=timeout) as response:
                with self._lock:
                    self._game_stream_response = response
                for raw_line in _iter_bounded_lines(response):
                    if self._game_stream_cancelled.is_set():
                        return
                    line = raw_line.decode("utf-8", errors="replace").strip() if isinstance(raw_line, bytes) else str(raw_line).strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict):
                        yield event
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                error_body = _read_bounded(exc, MAX_ERROR_BYTES).decode("utf-8", errors="replace")
                parsed = json.loads(error_body)
                detail = parsed.get("error_description") or parsed.get("error") or ""
            except Exception:
                pass
            raise ValueError(f"Lichess game stream error ({exc.code})" + (f": {detail}" if detail else ".")) from None
        except Exception as exc:
            if self._game_stream_cancelled.is_set():
                return
            raise ValueError(f"Lichess game stream disconnected ({exc}).") from None
        finally:
            with self._lock:
                self._game_stream_response = None

    def send_move(self, game_id: str, uci_move: str, *, offering_draw: bool = False) -> dict:
        self._require_auth()
        gid = urllib.parse.quote((game_id or "").strip(), safe="")
        mv = urllib.parse.quote((uci_move or "").strip(), safe="")
        query = "?offeringDraw=true" if offering_draw else ""
        return self._request_json("POST", f"/api/board/game/{gid}/move/{mv}{query}", data={})

    def resign_game(self, game_id: str) -> dict:
        self._require_auth()
        gid = urllib.parse.quote((game_id or "").strip(), safe="")
        return self._request_json("POST", f"/api/board/game/{gid}/resign", data={})

    def abort_game(self, game_id: str) -> dict:
        self._require_auth()
        gid = urllib.parse.quote((game_id or "").strip(), safe="")
        return self._request_json("POST", f"/api/board/game/{gid}/abort", data={})

    def handle_draw_offer(self, game_id: str, accept: bool = True) -> dict:
        self._require_auth()
        gid = urllib.parse.quote((game_id or "").strip(), safe="")
        flag = "yes" if accept else "no"
        return self._request_json("POST", f"/api/board/game/{gid}/draw/{flag}", data={})

    def handle_takeback_offer(self, game_id: str, accept: bool = True) -> dict:
        self._require_auth()
        gid = urllib.parse.quote((game_id or "").strip(), safe="")
        flag = "yes" if accept else "no"
        return self._request_json("POST", f"/api/board/game/{gid}/takeback/{flag}", data={})

    def send_chat_message(self, game_id: str, text: str, *, room: str = "player") -> dict:
        """Send a chat message in an active Lichess Board API game."""
        self._require_auth()
        gid = urllib.parse.quote((game_id or "").strip(), safe="")
        if not gid:
            raise ValueError("Game ID is required to send chat.")
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("Chat message cannot be empty.")
        clean_room = room if room in ("player", "spectator") else "player"
        return self._request_json(
            "POST",
            f"/api/board/game/{gid}/chat",
            data={"room": clean_room, "text": clean_text[:140]},
        )

    def fetch_post_game_ratings(self, game_id: str, session: LichessGameSession | None = None) -> dict:
        """Fetch updated player and account ratings immediately after a rated Lichess game finishes."""
        self._require_auth()
        gid = urllib.parse.quote((game_id or "").strip(), safe="")
        white_new: int | None = None
        white_diff: int | None = None
        black_new: int | None = None
        black_diff: int | None = None

        # 1. Query exported game JSON for pre-game rating + ratingDiff on both sides
        if gid:
            try:
                export_data = self._request_json(
                    "GET",
                    f"/game/export/{gid}?moves=false&clocks=false&evals=false&opening=false",
                )
                players = export_data.get("players") or {}
                w_info = players.get("white") or {}
                b_info = players.get("black") or {}
                w_base = w_info.get("rating")
                w_delta = w_info.get("ratingDiff")
                if isinstance(w_base, int) and isinstance(w_delta, int):
                    white_new = w_base + w_delta
                    white_diff = w_delta
                b_base = b_info.get("rating")
                b_delta = b_info.get("ratingDiff")
                if isinstance(b_base, int) and isinstance(b_delta, int):
                    black_new = b_base + b_delta
                    black_diff = b_delta
            except Exception:
                pass

        # 2. Refresh our own Lichess account profile (for LichessMenu and fallback clock rating)
        account: LichessAccount | None = None
        try:
            account = self.verify_token(self.token)
        except Exception:
            account = self.account

        if session is not None and account is not None:
            speed_key = (session.speed or "").strip().lower()
            my_perf_rating = account.perfs.get(speed_key)
            if isinstance(my_perf_rating, int):
                if session.my_color is True and white_new is None:
                    white_new = my_perf_rating
                    if isinstance(session.white_rating, int):
                        white_diff = white_new - session.white_rating
                elif session.my_color is False and black_new is None:
                    black_new = my_perf_rating
                    if isinstance(session.black_rating, int):
                        black_diff = black_new - session.black_rating
            # Ensure account.perfs[speed_key] also reflects the new rating from the game export
            if speed_key:
                if session.my_color is True and isinstance(white_new, int):
                    account.perfs[speed_key] = white_new
                elif session.my_color is False and isinstance(black_new, int):
                    account.perfs[speed_key] = black_new
            save_stored_auth(self.token, account, self.server_url, self.client_id)

        # 3. If opponent's updated rating is still unknown, query /api/user/{opponent_id}
        if session is not None:
            speed_key = (session.speed or "").strip().lower()
            for is_white, opp_id, old_rating, known_new in (
                (True, session.white_id, session.white_rating, white_new),
                (False, session.black_id, session.black_rating, black_new),
            ):
                if known_new is not None or not opp_id or opp_id.startswith("ai_"):
                    continue
                if account is not None and opp_id == account.user_id.lower():
                    continue
                try:
                    user_payload = self._request_json(
                        "GET", f"/api/user/{urllib.parse.quote(opp_id, safe='')}"
                    )
                    opp_account = LichessAccount.from_api(user_payload)
                    opp_perf = opp_account.perfs.get(speed_key)
                    if isinstance(opp_perf, int):
                        if is_white:
                            white_new = opp_perf
                            if isinstance(old_rating, int):
                                white_diff = white_new - old_rating
                        else:
                            black_new = opp_perf
                            if isinstance(old_rating, int):
                                black_diff = black_new - old_rating
                except Exception:
                    pass

        return {
            "account": account,
            "white_rating": white_new,
            "white_diff": white_diff,
            "black_rating": black_new,
            "black_diff": black_diff,
        }

    def fetch_user_games(self, username: str = "", *, max_games: int = 30,
                         perf_type: str = "", rated: bool | None = None,
                         timeout: float = 15.0) -> list["LichessGameSummary"]:
        """Fetch recent games for a Lichess user from GET /api/games/user/{username}."""
        target = (username or "").strip()
        if not target and self.account is not None:
            target = self.account.username
        if not target:
            raise ValueError("Enter a Lichess username to load game history.")
        target = validate_lichess_username(target)

        limit = max(1, min(int(max_games), 200))
        params: dict[str, str] = {
            "max": str(limit),
            "pgnInJson": "true",
            "opening": "true",
            "clocks": "true",
            "evals": "false",
            "moves": "true",
        }
        perf_clean = (perf_type or "").strip().lower()
        if perf_clean:
            params["perfType"] = perf_clean
        if rated is not None:
            params["rated"] = "true" if rated else "false"

        encoded_user = urllib.parse.quote(target, safe="")
        query = urllib.parse.urlencode(params)
        url = f"{self.server_url}/api/games/user/{encoded_user}?{query}"
        headers = {
            "Accept": "application/x-ndjson",
            "User-Agent": self.user_agent,
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(url, headers=headers, method="GET")
        games: list[LichessGameSummary] = []
        try:
            with self._opener(request, timeout=timeout) as response:
                if hasattr(response, "read"):
                    text = _read_bounded(response, MAX_NDJSON_BYTES).decode("utf-8", errors="replace")
                    raw_lines = text.splitlines()
                else:
                    raw_lines = [
                        line.decode("utf-8", errors="replace") if isinstance(line, bytes) else str(line)
                        for line in response
                    ]
                for raw_line in raw_lines:
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        parsed = json.loads(line)
                    except ValueError:
                        continue
                    items = parsed if isinstance(parsed, list) else [parsed]
                    for item in items:
                        if not isinstance(item, dict) or not item.get("id"):
                            continue
                        games.append(LichessGameSummary.from_api(item))
            return games
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise ValueError(f"Lichess user '{target}' was not found.") from None
            raise ValueError(f"Could not fetch game history ({exc.code}).") from None
        except urllib.error.URLError as exc:
            raise ValueError(f"Could not connect to Lichess ({exc.reason}).") from None

    def fetch_game_pgn(self, game_id: str, *, timeout: float = 10.0) -> str:
        """Fetch raw PGN for a single Lichess game from GET /game/export/{gameId}."""
        gid = urllib.parse.quote(validate_game_id(game_id), safe="")
        url = f"{self.server_url}/game/export/{gid}?clocks=true&opening=true"
        headers = {
            "Accept": "application/x-chess-pgn, text/plain, */*",
            "User-Agent": self.user_agent,
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with self._opener(request, timeout=timeout) as response:
                return _read_bounded(response, MAX_JSON_BYTES).decode("utf-8", errors="replace") if hasattr(response, "read") else ""
        except urllib.error.HTTPError as exc:
            raise ValueError(f"Could not export Lichess game ({exc.code}).") from None
        except urllib.error.URLError as exc:
            raise ValueError(f"Could not connect to Lichess ({exc.reason}).") from None


SUPPORTED_HISTORY_VARIANTS = frozenset({"standard", "fromposition"})


@dataclass
class LichessGameSummary:
    """Summary of a completed or exported Lichess game from /api/games/user/{username}."""

    game_id: str
    created_at_ms: int = 0
    speed: str = "rapid"
    perf: str = "rapid"
    rated: bool = False
    status: str = ""
    winner: str | None = None
    white_name: str = "White"
    white_rating: int | None = None
    black_name: str = "Black"
    black_rating: int | None = None
    opening_eco: str = ""
    opening_name: str = ""
    moves: str = ""
    pgn: str = ""
    variant: str = "standard"
    ply_clocks: tuple[tuple[float, float], ...] = ()

    @property
    def ply_count(self) -> int:
        if self.moves.strip():
            return len(self.moves.split())
        if self.pgn.strip():
            # Strip headers [...], comments {...}, line comments ;..., and nested variations (...) in O(n)
            buf: list[str] = []
            bracket = False
            brace = False
            semicolon = False
            paren_depth = 0
            for ch in self.pgn:
                if semicolon:
                    if ch == "\n":
                        semicolon = False
                        buf.append(" ")
                elif brace:
                    if ch == "}":
                        brace = False
                        buf.append(" ")
                elif bracket:
                    if ch == "]":
                        bracket = False
                        buf.append(" ")
                elif ch == "[":
                    bracket = True
                elif ch == "{":
                    brace = True
                elif ch == ";":
                    semicolon = True
                elif ch == "(":
                    paren_depth += 1
                elif ch == ")":
                    if paren_depth > 0:
                        paren_depth -= 1
                        if paren_depth == 0:
                            buf.append(" ")
                elif paren_depth == 0:
                    buf.append(ch)
            text = "".join(buf)
            count = 0
            for token in text.split():
                if token in ("1-0", "0-1", "1/2-1/2", "*"):
                    continue
                if token.startswith("$") or re.fullmatch(r"\d+\.+", token):
                    continue
                cleaned = re.sub(r"^\d+\.+", "", token)
                if cleaned:
                    count += 1
            return count
        return 0

    @property
    def move_count(self) -> int:
        plies = self.ply_count
        return (plies + 1) // 2 if plies > 0 else 0

    @property
    def is_supported_variant(self) -> bool:
        return (self.variant or "standard").strip().lower() in SUPPORTED_HISTORY_VARIANTS

    @property
    def date_label(self) -> str:
        if self.created_at_ms <= 0:
            return "Unknown"
        try:
            dt = datetime.fromtimestamp(self.created_at_ms / 1000.0)
            return dt.strftime("%Y-%m-%d %H:%M")
        except Exception:
            return "Unknown"

    @property
    def result_label(self) -> str:
        if self.winner == "white":
            return "1-0"
        if self.winner == "black":
            return "0-1"
        if self.status in ("draw", "stalemate"):
            return "1/2-1/2"
        if self.status in ("aborted", "noStart"):
            return "*"
        return "1/2-1/2" if self.status else "*"

    @property
    def opening_label(self) -> str:
        parts = [p for p in (self.opening_eco, self.opening_name) if p]
        return " ".join(parts) if parts else "—"

    def side_label(self, color: bool) -> str:
        name = self.white_name if color else self.black_name
        rating = self.white_rating if color else self.black_rating
        return f"{name} ({rating})" if isinstance(rating, int) else name

    @classmethod
    def from_api(cls, payload: dict) -> "LichessGameSummary":
        players = payload.get("players") if isinstance(payload.get("players"), dict) else {}

        def _parse_side(side_obj: dict, fallback: str) -> tuple[str, int | None]:
            if not isinstance(side_obj, dict):
                return fallback, None
            if side_obj.get("aiLevel"):
                return f"Stockfish Level {int(side_obj['aiLevel'])}", None
            user = side_obj.get("user") if isinstance(side_obj.get("user"), dict) else {}
            name = str(user.get("name") or user.get("id") or side_obj.get("name") or fallback).strip()
            title = str(user.get("title") or "").strip()
            display = f"{title} {name}".strip() if title else name
            rating = side_obj.get("rating")
            return display, int(rating) if isinstance(rating, int) else None

        white_name, white_rating = _parse_side(players.get("white") or {}, "White")
        black_name, black_rating = _parse_side(players.get("black") or {}, "Black")
        opening = payload.get("opening") if isinstance(payload.get("opening"), dict) else {}
        variant_raw = payload.get("variant")
        if isinstance(variant_raw, dict):
            variant = str(variant_raw.get("key") or "standard")
        else:
            variant = str(variant_raw or "standard")
        ply_clocks: list[tuple[float, float]] = []
        raw_clocks = payload.get("clocks")
        if isinstance(raw_clocks, list) and raw_clocks:
            clock_cfg = payload.get("clock") if isinstance(payload.get("clock"), dict) else {}
            init_sec = clock_cfg.get("initial")
            w_cur = float(init_sec) if isinstance(init_sec, (int, float)) else max(0.0, float(raw_clocks[0]) / 100.0)
            b_cur = (
                float(init_sec)
                if isinstance(init_sec, (int, float))
                else max(0.0, float(raw_clocks[1 if len(raw_clocks) > 1 else 0]) / 100.0)
            )
            ply_clocks.append((w_cur, b_cur))
            for idx, centis in enumerate(raw_clocks):
                if isinstance(centis, (int, float)):
                    secs = max(0.0, float(centis) / 100.0)
                    if idx % 2 == 0:
                        w_cur = secs
                    else:
                        b_cur = secs
                ply_clocks.append((w_cur, b_cur))
        return cls(
            game_id=str(payload.get("id") or "").strip(),
            created_at_ms=int(payload.get("createdAt") or 0),
            speed=str(payload.get("speed") or "rapid"),
            perf=str(payload.get("perf") or payload.get("speed") or "rapid"),
            rated=bool(payload.get("rated", False)),
            status=str(payload.get("status") or ""),
            winner=payload.get("winner"),
            white_name=white_name,
            white_rating=white_rating,
            black_name=black_name,
            black_rating=black_rating,
            opening_eco=str(opening.get("eco") or "").strip(),
            opening_name=str(opening.get("name") or "").strip(),
            moves=str(payload.get("moves") or "").strip(),
            pgn=str(payload.get("pgn") or "").strip(),
            variant=variant,
            ply_clocks=tuple(ply_clocks),
        )
