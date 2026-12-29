"""Volatile local Elo rating system for local games against engines.

Uses K = 50 for rating gaps up to 200 Elo (so 4 wins or losses against an
equal-strength opponent shift the rating by approximately ±100 Elo) and scales
K linearly for larger rating discrepancies.
"""

from __future__ import annotations

from dataclasses import dataclass
import math


DEFAULT_LOCAL_ELO = 1500
MIN_LOCAL_ELO = 100
MAX_LOCAL_ELO = 4000
VOLATILE_K_FACTOR = 50.0
DISCREPANCY_K_THRESHOLD = 200.0
DISCREPANCY_K_STEP = 300.0

ELO_CATEGORIES = ("bullet", "blitz", "rapid", "classical")
CATEGORY_LABELS = {
    "bullet": "Bullet",
    "blitz": "Blitz",
    "rapid": "Rapid",
    "classical": "Classical",
}

FULL_STRENGTH_ELO_BY_ENGINE = {
    "stockfish": 3200,
    "fairy-stockfish": 2850,
    "rodent": 2800,
}
DEFAULT_FULL_STRENGTH_ELO = 2800

_ENGINE_DISPLAY_NAMES = {
    "stockfish": "Stockfish",
    "fairy-stockfish": "Fairy-Stockfish",
    "rodent": "Rodent IV",
}


@dataclass(frozen=True)
class EloUpdate:
    """Result of applying a single local game outcome to the player's Elo."""

    old_elo: int
    new_elo: int
    delta: int
    opponent_elo: int
    opponent_label: str
    score: float
    expected_score: float
    category: str = "blitz"


def _is_finite_number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _round_half_away_from_zero(value: float) -> int:
    if value >= 0:
        return int(math.floor(value + 0.5))
    return -int(math.floor(-value + 0.5))


def clamp_elo(value, default: int = DEFAULT_LOCAL_ELO) -> int:
    """Parse a numeric rating, round to nearest int, and clamp to valid bounds."""
    if not _is_finite_number(value):
        if isinstance(value, str):
            try:
                parsed = float(value.strip())
            except ValueError:
                return int(max(MIN_LOCAL_ELO, min(MAX_LOCAL_ELO, default)))
            if not math.isfinite(parsed):
                return int(max(MIN_LOCAL_ELO, min(MAX_LOCAL_ELO, default)))
            value = parsed
        else:
            return int(max(MIN_LOCAL_ELO, min(MAX_LOCAL_ELO, default)))
    rounded = _round_half_away_from_zero(float(value))
    return max(MIN_LOCAL_ELO, min(MAX_LOCAL_ELO, rounded))


def expected_score(player_elo: float, opponent_elo: float) -> float:
    """Standard logistic Elo expected score for the player."""
    exponent = (float(opponent_elo) - float(player_elo)) / 400.0
    exponent = max(-20.0, min(20.0, exponent))
    return 1.0 / (1.0 + 10.0 ** exponent)


def effective_k_factor(
    player_elo: float,
    opponent_elo: float,
    *,
    base_k: float = VOLATILE_K_FACTOR,
) -> float:
    """Scale K linearly once the rating gap exceeds DISCREPANCY_K_THRESHOLD."""
    gap = abs(float(opponent_elo) - float(player_elo))
    excess = max(0.0, gap - DISCREPANCY_K_THRESHOLD)
    return float(base_k) * (1.0 + excess / DISCREPANCY_K_STEP)


def default_local_elo_ratings() -> dict[str, int]:
    """Return initial rating mapping across all supported time-control categories."""
    return {cat: DEFAULT_LOCAL_ELO for cat in ELO_CATEGORIES}


def default_local_elo_deltas() -> dict[str, int | None]:
    """Return initial last-delta mapping across all supported time-control categories."""
    return {cat: None for cat in ELO_CATEGORIES}


def sanitize_local_elo_ratings(raw) -> dict[str, int]:
    """Return a clean dict containing clamped integer Elo values for every category."""
    source = raw if isinstance(raw, dict) else {}
    return {cat: clamp_elo(source.get(cat)) for cat in ELO_CATEGORIES}


def sanitize_local_elo_deltas(raw) -> dict[str, int | None]:
    """Return a clean dict containing int deltas or None for every category."""
    source = raw if isinstance(raw, dict) else {}
    cleaned: dict[str, int | None] = {}
    for cat in ELO_CATEGORIES:
        val = source.get(cat)
        cleaned[cat] = int(val) if isinstance(val, int) and not isinstance(val, bool) else None
    return cleaned


def classify_time_control(
    name: str,
    *,
    initial_seconds: float = 0.0,
    increment_seconds: float = 0.0,
    clocks_disabled: bool = False,
) -> str:
    """Map a time control name/duration to one of bullet, blitz, rapid, or classical."""
    if clocks_disabled:
        return "classical"
    low = (name or "").strip().lower()
    if "bullet" in low:
        return "bullet"
    if "blitz" in low:
        return "blitz"
    if "rapid" in low:
        return "rapid"
    if "classical" in low or "infinite" in low or low == "untimed":
        return "classical"
    init_s = float(initial_seconds) if _is_finite_number(initial_seconds) else 0.0
    inc_s = float(increment_seconds) if _is_finite_number(increment_seconds) else 0.0
    estimated = init_s + 40.0 * inc_s
    if estimated < 180.0:
        return "bullet"
    if estimated < 480.0:
        return "blitz"
    if estimated < 1500.0:
        return "rapid"
    return "classical"


def resolve_game_elo_category(game) -> str:
    """Determine the active game's Elo category from its selected time control."""
    clocks_disabled = bool(getattr(game, "clocks_disabled", False))
    cfg = getattr(game, "cfg", None)
    cfg = cfg if isinstance(cfg, dict) else {}
    tc_var = getattr(game, "time_control_var", None)
    name = str(tc_var.get() if tc_var is not None else cfg.get("time_control", ""))
    init_s = cfg.get("custom_initial", 0.0)
    inc_s = cfg.get("custom_increment", 0.0)
    selected_fn = getattr(game, "selected_time_control", None)
    if callable(selected_fn):
        try:
            tc = selected_fn()
        except Exception:
            tc = None
        if tc is not None:
            name = str(getattr(tc, "name", name) or name)
            init_s = getattr(tc, "initial_seconds", init_s)
            inc_s = getattr(tc, "increment_seconds", inc_s)
    return classify_time_control(
        name,
        initial_seconds=init_s,
        increment_seconds=inc_s,
        clocks_disabled=clocks_disabled,
    )


def calculate_local_elo_update(
    player_elo: int,
    opponent_elo: int,
    score: float,
    *,
    k_factor: float = VOLATILE_K_FACTOR,
    opponent_label: str = "",
    category: str = "blitz",
) -> EloUpdate:
    """Compute a volatile Elo update using symmetric half-away-from-zero rounding."""
    if isinstance(score, bool) or score not in (0.0, 0.5, 1.0):
        raise ValueError(f"Invalid game score {score!r}; expected 0.0, 0.5, or 1.0.")
    cat = category if category in ELO_CATEGORIES else "blitz"
    score_f = float(score)
    old_elo = clamp_elo(player_elo)
    opp_elo = clamp_elo(opponent_elo)
    exp = expected_score(old_elo, opp_elo)
    eff_k = effective_k_factor(old_elo, opp_elo, base_k=float(k_factor))
    raw_delta = eff_k * (score_f - exp)
    new_elo = clamp_elo(old_elo + _round_half_away_from_zero(raw_delta))
    return EloUpdate(
        old_elo=old_elo,
        new_elo=new_elo,
        delta=new_elo - old_elo,
        opponent_elo=opp_elo,
        opponent_label=opponent_label,
        score=score_f,
        expected_score=exp,
        category=cat,
    )


def human_score_from_result(pgn_result: str | None, human_color: bool) -> float | None:
    """Convert a PGN result string into the human player's score (1.0, 0.5, 0.0)."""
    if pgn_result == "1-0":
        return 1.0 if human_color else 0.0
    if pgn_result == "0-1":
        return 0.0 if human_color else 1.0
    if pgn_result == "1/2-1/2":
        return 0.5
    return None


def resolve_opponent_elo(game) -> tuple[int, str]:
    """Resolve the active engine's effective Elo and a concise display label."""
    cfg = getattr(game, "cfg", None)
    cfg = cfg if isinstance(cfg, dict) else {}
    manager = getattr(game, "engine_manager", None)
    loaded_cfg = getattr(manager, "loaded_configuration", None) if manager is not None else None
    loaded_cfg = loaded_cfg if isinstance(loaded_cfg, dict) else {}
    engine_id = str(loaded_cfg.get("engine_id") or "").strip().lower()

    raw_engine_elo = cfg.get("engine_elo")
    loaded_elo = loaded_cfg.get("elo")
    rating = None
    is_full_strength = False

    if _is_finite_number(raw_engine_elo) and float(raw_engine_elo) > 0:
        rating = float(raw_engine_elo)
    elif _is_finite_number(loaded_elo) and float(loaded_elo) > 0:
        rating = float(loaded_elo)
    else:
        from otb_chess.services.difficulty import DIFFICULTIES

        profile_key = loaded_cfg.get("profile") or cfg.get("engine_difficulty")
        preset = DIFFICULTIES.get(profile_key)
        if preset is not None and preset.rating is not None:
            rating = float(preset.rating)
        else:
            is_full_strength = True
            if engine_id in FULL_STRENGTH_ELO_BY_ENGINE:
                rating = float(FULL_STRENGTH_ELO_BY_ENGINE[engine_id])
            else:
                engine_obj = getattr(manager, "engine", None) if manager is not None else None
                limits = None
                if engine_obj is not None and hasattr(engine_obj, "strength_range"):
                    try:
                        limits = engine_obj.strength_range()
                    except Exception:
                        limits = None
                if (
                    isinstance(limits, tuple)
                    and len(limits) == 2
                    and _is_finite_number(limits[0])
                    and _is_finite_number(limits[1])
                    and float(limits[1]) > 0
                ):
                    rating = float(limits[1])
                else:
                    rating = float(DEFAULT_FULL_STRENGTH_ELO)

    resolved_elo = clamp_elo(rating)
    base_name = (
        _ENGINE_DISPLAY_NAMES.get(engine_id)
        or str(loaded_cfg.get("name") or "").strip()
        or "Engine"
    )
    if engine_id == "rodent":
        from otb_chess.services.personalities import PERSONALITIES

        rodent_settings = loaded_cfg.get("settings", {}).get("rodent", {})
        if not isinstance(rodent_settings, dict):
            rodent_settings = {}
        pkey = rodent_settings.get("personality") or cfg.get("engine_personality", "default")
        if pkey in PERSONALITIES:
            short = PERSONALITIES[pkey][0].split(" — ")[0]
            base_name = f"{base_name} ({short})"

    if is_full_strength:
        label = f"{base_name} · Full (~{resolved_elo})"
    else:
        label = f"{base_name} · {resolved_elo}"
    return resolved_elo, label


def apply_local_elo_to_config(cfg: dict, update: EloUpdate) -> dict:
    """Apply an EloUpdate to the mutable configuration dictionary in place."""
    cat = update.category if update.category in ELO_CATEGORIES else "blitz"
    ratings = sanitize_local_elo_ratings(cfg.get("local_elo_ratings"))
    deltas = sanitize_local_elo_deltas(cfg.get("local_elo_deltas"))
    ratings[cat] = int(update.new_elo)
    deltas[cat] = int(update.delta)
    cfg["local_elo_ratings"] = ratings
    cfg["local_elo_deltas"] = deltas

    cfg["local_elo"] = int(update.new_elo)
    prev_games = int(cfg.get("local_elo_games", 0) or 0)
    prev_wins = int(cfg.get("local_elo_wins", 0) or 0)
    prev_draws = int(cfg.get("local_elo_draws", 0) or 0)
    prev_losses = int(cfg.get("local_elo_losses", 0) or 0)
    prev_peak = clamp_elo(cfg.get("local_elo_peak"), update.old_elo)

    cfg["local_elo_games"] = max(0, prev_games) + 1
    if update.score == 1.0:
        cfg["local_elo_wins"] = max(0, prev_wins) + 1
    elif update.score == 0.5:
        cfg["local_elo_draws"] = max(0, prev_draws) + 1
    else:
        cfg["local_elo_losses"] = max(0, prev_losses) + 1

    cfg["local_elo_peak"] = max(prev_peak, int(update.new_elo))
    cfg["local_elo_last_delta"] = int(update.delta)
    cfg["local_elo_last_opponent"] = str(update.opponent_label or "")
    return cfg


def reset_local_elo_config(
    cfg: dict,
    rating: int = DEFAULT_LOCAL_ELO,
    *,
    clear_record: bool = False,
) -> dict:
    """Set or reset the local Elo rating in the configuration dictionary."""
    clamped = clamp_elo(rating)
    cfg["local_elo"] = clamped
    cfg["local_elo_ratings"] = {cat: clamped for cat in ELO_CATEGORIES}
    cfg["local_elo_deltas"] = default_local_elo_deltas()
    cfg["local_elo_last_delta"] = None
    cfg["local_elo_last_opponent"] = ""
    if clear_record:
        cfg["local_elo_games"] = 0
        cfg["local_elo_wins"] = 0
        cfg["local_elo_draws"] = 0
        cfg["local_elo_losses"] = 0
        cfg["local_elo_peak"] = clamped
    else:
        prev_peak = clamp_elo(cfg.get("local_elo_peak"), clamped)
        cfg["local_elo_peak"] = max(prev_peak, clamped)
    return cfg


def is_lichess_hud_active(game) -> bool:
    """Return True when playing a Lichess game or observing a historical Lichess game."""
    if getattr(game, "online_session", None) is not None:
        return True
    return bool(getattr(game, "_lichess_loaded_game", False))


def _infer_pgn_elo_category(headers: dict) -> str | None:
    """Infer bullet/blitz/rapid/classical category from PGN Event or TimeControl headers."""
    event = str(headers.get("Event") or "").strip().lower()
    if "bullet" in event:
        return "bullet"
    if "blitz" in event:
        return "blitz"
    if "rapid" in event:
        return "rapid"
    if "classical" in event:
        return "classical"
    tc = str(headers.get("TimeControl") or "").strip()
    if not tc or tc in ("?", "-"):
        return None
    parts = tc.split("+", 1)
    try:
        init_s = float(parts[0].strip())
        inc_s = float(parts[1].strip()) if len(parts) > 1 else 0.0
    except ValueError:
        return None
    cat = classify_time_control("", initial_seconds=init_s, increment_seconds=inc_s)
    return cat if cat in ELO_CATEGORIES else None


def _header_matches_username(header_value, known_user_low: str) -> bool:
    clean = str(header_value or "").strip().lower()
    if not clean or clean == "?":
        return False
    if clean == known_user_low:
        return True
    return clean.split()[-1] == known_user_low


def _parse_unsigned_int_header(value) -> int | None:
    text = str(value or "").strip()
    if not text or text in ("?", "-"):
        return None
    if not text.isdigit():
        return None
    return int(text)


def _parse_signed_int_header(value) -> int | None:
    text = str(value or "").strip()
    if not text or text in ("?", "-"):
        return None
    try:
        return int(text)
    except ValueError:
        return None


def resolve_lichess_hud_ratings(
    game,
    lichess=None,
) -> tuple[dict[str, int | None], dict[str, int | None]]:
    """Resolve Lichess Elo ratings and optional deltas across bullet/blitz/rapid/classical."""
    ratings: dict[str, int | None] = {cat: None for cat in ELO_CATEGORIES}
    deltas: dict[str, int | None] = {cat: None for cat in ELO_CATEGORIES}

    client = lichess if lichess is not None else getattr(getattr(game, "owner", None), "lichess", None)
    account = getattr(client, "account", None) if client is not None else None
    if account is not None:
        perfs = getattr(account, "perfs", None)
        perf_games = getattr(account, "perf_games", None)
        if isinstance(perfs, dict):
            for cat in ELO_CATEGORIES:
                val = perfs.get(cat)
                games = perf_games.get(cat, 1) if isinstance(perf_games, dict) else 1
                if (
                    isinstance(val, int)
                    and not isinstance(val, bool)
                    and (not isinstance(games, int) or isinstance(games, bool) or games > 0)
                ):
                    ratings[cat] = int(val)

    online = getattr(game, "online_session", None)
    if online is not None:
        speed_key = str(getattr(online, "speed", "") or "").strip().lower()
        if speed_key in ("ultrabullet", "hyperbullet"):
            speed_key = "bullet"
        if speed_key in ELO_CATEGORIES:
            my_color = getattr(online, "my_color", None)
            if my_color is True:
                my_rating = getattr(online, "white_rating", None)
                my_diff = getattr(online, "white_rating_diff", None)
            elif my_color is False:
                my_rating = getattr(online, "black_rating", None)
                my_diff = getattr(online, "black_rating_diff", None)
            else:
                my_rating = None
                my_diff = None
            if isinstance(my_rating, int) and not isinstance(my_rating, bool):
                ratings[speed_key] = int(my_rating)
            if isinstance(my_diff, int) and not isinstance(my_diff, bool):
                deltas[speed_key] = int(my_diff)
    elif bool(getattr(game, "_lichess_loaded_game", False)):
        doc = getattr(game, "_pgn_document", None)
        headers = getattr(doc, "headers", None) if doc is not None else None
        if isinstance(headers, dict):
            known_user = str(getattr(account, "username", "") or "").strip().lower()
            if not known_user:
                cfg = getattr(game, "cfg", None)
                known_user = str(cfg.get("lichess_username", "") if isinstance(cfg, dict) else "").strip().lower()
            if known_user:
                side_prefix = None
                if _header_matches_username(headers.get("White"), known_user):
                    side_prefix = "White"
                elif _header_matches_username(headers.get("Black"), known_user):
                    side_prefix = "Black"
                if side_prefix is not None:
                    cat = _infer_pgn_elo_category(headers)
                    if cat in ELO_CATEGORIES and ratings[cat] is None:
                        elo_val = _parse_unsigned_int_header(headers.get(f"{side_prefix}Elo"))
                        if elo_val is not None:
                            ratings[cat] = elo_val
                        if deltas[cat] is None:
                            diff_val = _parse_signed_int_header(headers.get(f"{side_prefix}RatingDiff"))
                            if diff_val is not None:
                                deltas[cat] = diff_val

    return ratings, deltas
