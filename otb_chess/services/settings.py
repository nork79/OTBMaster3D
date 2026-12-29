"""Application paths, defaults, time controls and configuration storage."""

from pathlib import Path
from dataclasses import dataclass
import json
import math
import sys
import os
import logging
import tempfile


def _resolve_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    override = os.environ.get("OTB_APP_DIR", "").strip()
    if override:
        return Path(override).resolve()
    return Path(__file__).resolve().parents[2]


APP_DIR = _resolve_app_dir()


USER_DATA_DIR = (Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "OTBMaster3D"
                 if getattr(sys, "frozen", False) else APP_DIR)
CONFIG_PATH = USER_DATA_DIR / "config.json"
LICHESS_AUTH_PATH = USER_DATA_DIR / "lichess_auth.json"
DEFAULT_LICHESS_URL = "https://lichess.org"
DEFAULT_LICHESS_CLIENT_ID = "otbmaster3d-desktop"


ENGINE_DIR = APP_DIR / "engines"


BOOK_DIR = APP_DIR / "books"


SOUND_DIR = USER_DATA_DIR / "sounds"


PIECE_DIR = APP_DIR / "assets" / "pieces"
PUZZLE_DB_PATH = APP_DIR / "assets" / "puzzles" / "puzzles.db"


WIDTH, HEIGHT = 1180, 800


BOARD_Y = 0.0


DEFAULT_LIGHT = (0.77, 0.68, 0.53)


DEFAULT_DARK = (0.31, 0.20, 0.12)


DEFAULT_FRAME = (0.22, 0.11, 0.05)


DEFAULT_BACKGROUND = (0.063, 0.078, 0.110)


SELECT = (0.25, 0.63, 0.92)


PREMOVE = (0.86, 0.22, 0.22)


LEGAL = (0.24, 0.78, 0.38)


COORD = (0.88, 0.84, 0.72)


TURN_INDICATOR = (1.00, 0.42, 0.08)


@dataclass
class TimeControl:
    name: str
    initial_seconds: float
    increment_seconds: float

    @property
    def clocks_disabled(self):
        return self.name == "Untimed"


def time_control_name(name):
    """Accept the old untimed preset name from saved games and settings."""
    return "Untimed" if name == "Infinite (clocks disabled)" else name


TIME_CONTROLS = {
    "Untimed": TimeControl("Untimed", 0, 0),
    "Hyperbullet 15+0": TimeControl("Hyperbullet 15+0", 15, 0),
    "Hyperbullet 20+0": TimeControl("Hyperbullet 20+0", 20, 0),
    "Hyperbullet 30+0": TimeControl("Hyperbullet 30+0", 30, 0),
    "Hyperbullet 30+1": TimeControl("Hyperbullet 30+1", 30, 1),
    "Bullet 1+0": TimeControl("Bullet 1+0", 60, 0),
    "Bullet 1+1": TimeControl("Bullet 1+1", 60, 1),
    "Bullet 2+0": TimeControl("Bullet 2+0", 120, 0),
    "Bullet 2+1": TimeControl("Bullet 2+1", 120, 1),
    "Blitz 3+0": TimeControl("Blitz 3+0", 180, 0),
    "Blitz 3+2": TimeControl("Blitz 3+2", 180, 2),
    "Blitz 5+0": TimeControl("Blitz 5+0", 300, 0),
    "Blitz 5+3": TimeControl("Blitz 5+3", 300, 3),
    "Rapid 10+0": TimeControl("Rapid 10+0", 600, 0),
    "Rapid 10+5": TimeControl("Rapid 10+5", 600, 5),
    "Rapid 15+10": TimeControl("Rapid 15+10", 900, 10),
    "Rapid 20+0": TimeControl("Rapid 20+0", 1200, 0),
    "Classical 30+0": TimeControl("Classical 30+0", 1800, 0),
    "Classical 30+20": TimeControl("Classical 30+20", 1800, 20),
    "Classical 45+15": TimeControl("Classical 45+15", 2700, 15),
    "Classical 60+0": TimeControl("Classical 60+0", 3600, 0),
    "Classical 60+30": TimeControl("Classical 60+30", 3600, 30),
    "Classical 90+30": TimeControl("Classical 90+30", 5400, 30),
}


def default_config():
    return {
        "player_name": "",
        "local_elo": 1500,
        "local_elo_ratings": {"bullet": 1500, "blitz": 1500, "rapid": 1500, "classical": 1500},
        "local_elo_deltas": {"bullet": None, "blitz": None, "rapid": None, "classical": None},
        "local_elo_games": 0,
        "local_elo_wins": 0,
        "local_elo_draws": 0,
        "local_elo_losses": 0,
        "local_elo_peak": 1500,
        "local_elo_last_delta": None,
        "local_elo_last_opponent": "",
        "show_local_elo": True,
        "lichess_url": DEFAULT_LICHESS_URL,
        "lichess_client_id": DEFAULT_LICHESS_CLIENT_ID,
        "lichess_username": "",
        "lichess_challenge_mode": "player",
        "lichess_time_control": "Rapid 10+0",
        "lichess_custom_minutes": 10,
        "lichess_custom_increment": 0,
        "lichess_color": "random",
        "lichess_rated": False,
        "lichess_ai_level": 3,
        "lichess_opponent": "",
        "light_square": list(DEFAULT_LIGHT),
        "dark_square": list(DEFAULT_DARK),
        "frame_color": list(DEFAULT_FRAME),
        "background_color": list(DEFAULT_BACKGROUND),
        "background_image": "",
        "background_style": "otb_studio",
        "flat_piece_set": "textbook",
        "blindfold_mode": "off",
        "blindfold_remove_squares": False,
        "move_animation_ms": 0,
        "piece_set": "tournament",
        "white_piece_color": None,
        "black_piece_color": None,
        "board_mode": "3D",
        "board_type": "tournament",
        "two_d_flipped": False,
        "fix_orientation": False,
        "three_d_facing": None,
        "two_d_scale": 1.0,
        "two_d_pan_x": 0.0,
        "two_d_pan_z": 0.0,
        "window_size": [1280, 840],
        "sidebar_width": 300,
        "bookmark_panel_geometry": None,
        "sidebar_visible": True,
        "focus_mode": False,
        "engine_panel_open": False,
        "engine_analysis_geometry": None,
        "analysis_enabled": False,
        "analysis_options": {"multipv": 3, "depth": 20, "seconds": 1.0, "threads": 1, "hash_mb": 64},
        "always_show_static_evaluation": False,
        "show_evaluation_bar": True,
        "interface_theme": "Dark",
        "show_coordinates": True,
        "show_move_indicator": True,
        "show_energetic_overlay": False,
        "ranked_play": False,
        "hustler_mode": False,
        "sound_enabled": True,
        "sound_profile": "01_Soft_Lichess_Like",
        "time_control": "Bullet 2+1",
        "engine_side": "Black",
        "engine_enabled": True,
        "engine_path": next((str(p) for p in sorted(ENGINE_DIR.rglob("stockfish*.exe"))), ""),
        "book_path": str(BOOK_DIR / "lichess-all.bin") if (BOOK_DIR / "lichess-all.bin").exists() else "",
        "engine_elo": None,
        "engine_difficulty": "custom",
        "engine_rating": 1500,
        "engine_style": "Balanced",
        "engine_min_thinking_seconds": 0.0,
        "engine_personality": "tal",
        "engine_book_mode": "personality",
        "engine_new_game_ratings": {},
        "engine_new_game_side": "",
        "engine_defaults_applied": False,
        "clock_mode": "Online",
        "clock_binding": "Spacebar",
        "custom_initial": 300.0,
        "custom_increment": 0.0,
        "camera_yaw": 0.0,
        "camera_pitch": math.radians(40),
        "camera_distance": 12.4,
        "camera_pan_x": 0.0,
        "camera_pan_z": 0.0,
    }


def load_config():
    config = default_config()
    if CONFIG_PATH.exists():
        try:
            saved_config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            config.update(
                {key: value for key, value in saved_config.items() if key in config}
            )
        except Exception:
            pass
    from otb_chess.services.local_elo import (
        clamp_elo,
        sanitize_local_elo_deltas,
        sanitize_local_elo_ratings,
    )

    def _nonneg_int(val) -> int:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            if isinstance(val, str):
                try:
                    val = int(val.strip())
                except ValueError:
                    return 0
            else:
                return 0
        try:
            num = int(val)
        except (ValueError, OverflowError):
            return 0
        return max(0, num)

    config["time_control"] = time_control_name(config["time_control"])
    config["local_elo"] = clamp_elo(config.get("local_elo"))
    config["local_elo_ratings"] = sanitize_local_elo_ratings(config.get("local_elo_ratings"))
    config["local_elo_deltas"] = sanitize_local_elo_deltas(config.get("local_elo_deltas"))
    config["local_elo_peak"] = max(
        config["local_elo"],
        clamp_elo(config.get("local_elo_peak"), config["local_elo"]),
    )
    for stat_key in ("local_elo_games", "local_elo_wins", "local_elo_draws", "local_elo_losses"):
        config[stat_key] = _nonneg_int(config.get(stat_key))
    raw_delta = config.get("local_elo_last_delta")
    config["local_elo_last_delta"] = (
        int(raw_delta) if isinstance(raw_delta, int) and not isinstance(raw_delta, bool) else None
    )
    config["local_elo_last_opponent"] = str(config.get("local_elo_last_opponent") or "")
    config["show_local_elo"] = bool(config.get("show_local_elo", True))
    config["ranked_play"] = bool(config.get("ranked_play", False))
    raw_new_game_side = config.get("engine_new_game_side", "")
    config["engine_new_game_side"] = (
        raw_new_game_side if raw_new_game_side in ("Black", "White", "Random", "None") else ""
    )
    if config.get("engine_path"):
        from otb_chess.services.engine import _is_unc_or_device_path, is_trusted_engine_path
        raw_ep = str(config["engine_path"]).strip()
        if _is_unc_or_device_path(raw_ep) or (ENGINE_DIR.exists() and not is_trusted_engine_path(raw_ep, ENGINE_DIR)[0]):
            config["engine_path"] = default_config()["engine_path"]
    if not config["engine_defaults_applied"]:
        defaults = default_config()
        if not config["engine_path"] and defaults["engine_path"]:
            config["engine_path"] = defaults["engine_path"]
            config["engine_side"] = "Black"
        if not config["book_path"]:
            config["book_path"] = defaults["book_path"]
        config["engine_defaults_applied"] = True
    # Retire unsupported saved presets without silently assigning a new rating.
    from otb_chess.services.difficulty import DIFFICULTIES
    if config.get('engine_difficulty', 'custom') not in (*DIFFICULTIES, 'custom', 'personality'):
        config['engine_difficulty'] = 'custom'
        config['engine_elo'] = None
        config['engine_path'] = default_config()['engine_path']
    # Resolve the selected preset's actual engine; do not retain a path from
    # another backend after changing preset mappings. Bookmarks remain separate.
    preset = DIFFICULTIES.get(config.get('engine_difficulty'))
    if config.get('engine_difficulty') == 'personality':
        from otb_chess.services.personalities import engine_path
        config['engine_path'] = str(engine_path())
    if preset:
        from otb_chess.services.difficulty import engine_path
        config['engine_path'] = str(engine_path(config['engine_difficulty']) or '')
        config['engine_elo'] = preset.rating if preset.engine in ('stockfish', 'fairy-stockfish') else None
    return config


def save_config(config):
    temporary = None
    try:
        payload = json.dumps(config, indent=2, allow_nan=False)
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=CONFIG_PATH.parent,
                                         prefix=CONFIG_PATH.name + ".", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, CONFIG_PATH)
        return True
    except (OSError, ValueError, TypeError) as exc:
        logging.getLogger(__name__).warning("Configuration could not be saved: %s", exc)
        return False
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                logging.getLogger(__name__).warning("Could not remove configuration temporary file %s", temporary)


def ensure_dirs():
    USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
    ENGINE_DIR.mkdir(exist_ok=True)
    BOOK_DIR.mkdir(exist_ok=True)
    SOUND_DIR.mkdir(exist_ok=True)



