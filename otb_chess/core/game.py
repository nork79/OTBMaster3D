"""Game controller: position, moves, game lifecycle and engine coordination."""

from otb_chess.chess_backend import books
from otb_chess.chess_backend import values as chess
from otb_chess.chess_backend.position import ChessPosition
from otb_chess_core import Move

from otb_chess.graphics.blindfold import BLINDFOLD_MODES, LEGACY_BLINDFOLD_PIECE_SETS
from otb_chess.graphics.annotation_badges import AnnotationBadgeRenderer
from otb_chess.graphics.board_2d import FlatPieceRenderer, FLAT_SETS
from pathlib import Path
from otb_chess.graphics.piece_sets import PieceRenderer
from otb_chess.version import __version__
from otb_chess.graphics.piece_sets import discover_sets
import glfw
import math
import random
import time
from otb_chess.services.settings import DEFAULT_BACKGROUND, HEIGHT, PIECE_DIR, TIME_CONTROLS, WIDTH, ensure_dirs, load_config
from otb_chess.services.audio import ensure_sounds, play_sound, prepare_sounds, SOUND_PROFILES, DEFAULT_SOUND_PROFILE
from otb_chess.graphics.gl_primitives import setup_gl
from otb_chess.services.engine import EngineManager
from otb_chess.graphics.rendering import BoardRendering
from otb_chess.core.board_input import BoardInput
from otb_chess.core.appearance import AppearanceSettings
from otb_chess.ui.legacy_ui import LegacyUI
from otb_chess.core.clocks import ClockControls
from otb_chess.core.documents import GameDocuments
from otb_chess.graphics.board_types import BOARD_TYPES, BoardSurfaceRenderer


class Chess3D(GameDocuments, LegacyUI, BoardRendering, BoardInput, AppearanceSettings, ClockControls):
    """Own game state and coordinate focused behaviour components.

    The mixins share this controller's state, keeping existing Qt and GLFW
    integrations compatible without forwarding or duplicating mutable values.
    """

    engine_enabled = True

    def __init__(self, render_widget=None):
        ensure_dirs()
        self.cfg = load_config()
        self.render_widget = render_widget
        self.window = None
        self.width, self.height = WIDTH, HEIGHT
        if render_widget is None:
            if not glfw.init():
                raise RuntimeError("GLFW init failed.")
            glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 2)
            glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 1)
            glfw.window_hint(glfw.SAMPLES, 4)
            glfw.window_hint(glfw.RESIZABLE, glfw.TRUE)
            self.window = glfw.create_window(WIDTH, HEIGHT, f"OTBMaster3D v{__version__}", None, None)
            if not self.window:
                glfw.terminate()
                raise RuntimeError("Could not create OpenGL window.")
            glfw.make_context_current(self.window)
            glfw.swap_interval(1)
            setup_gl(WIDTH, HEIGHT)
        self.ranked_play = False
        self._ranked_game_active = False
        self.hustler_mode = bool(self.cfg.get("hustler_mode", False))
        self.board = ChessPosition(hustler_mode=self.effective_hustler_mode()).legacy_board
        self.move_animation_ms = max(0,min(1500,int(self.cfg.get("move_animation_ms",0))))
        self.move_animation = None
        self.board_type = self.cfg.get("board_type","tournament")
        if self.board_type not in BOARD_TYPES:
            self.board_type = "tournament"
        self.board_surface_renderer = BoardSurfaceRenderer()
        self.board_mode = self.cfg.get("board_mode", "3D")
        if self.board_mode not in ("2D", "3D"):
            self.board_mode = "3D"
        self.two_d_flipped = bool(self.cfg.get("two_d_flipped", False))
        self.fix_orientation = bool(self.cfg.get("fix_orientation", False))
        self.two_d_scale = max(0.4, min(2.5, float(self.cfg.get("two_d_scale", 1.0))))
        self.two_d_pan_x = float(self.cfg.get("two_d_pan_x", 0.0))
        self.two_d_pan_z = float(self.cfg.get("two_d_pan_z", 0.0))
        self.flat_piece_renderer = FlatPieceRenderer()
        self.annotation_badge_renderer = AnnotationBadgeRenderer()
        self.blindfold_mode = self.cfg.get("blindfold_mode", "off")
        if self.blindfold_mode not in BLINDFOLD_MODES:
            self.blindfold_mode = "off"
        self.blindfold_remove_squares = bool(self.cfg.get("blindfold_remove_squares", False))
        if self.blindfold_mode == "off":
            legacy_order = (
                (self.cfg.get("flat_piece_set"), self.cfg.get("piece_set"))
                if self.board_mode == "2D"
                else (self.cfg.get("piece_set"), self.cfg.get("flat_piece_set"))
            )
            for candidate in legacy_order:
                if candidate in LEGACY_BLINDFOLD_PIECE_SETS:
                    self.blindfold_mode = candidate
                    break
        self.flat_piece_set = self.cfg.get("flat_piece_set","textbook")
        if self.flat_piece_set not in FLAT_SETS:
            self.flat_piece_set = "textbook"
        self.piece_sets = discover_sets(PIECE_DIR)
        self.piece_set = self.cfg.get("piece_set", "tournament")
        if self.piece_set not in self.piece_sets:
            self.piece_set = "tournament"
        self.piece_renderer = PieceRenderer()
        self.piece_load_error = None
        if render_widget is None:
            try:
                self.piece_renderer.prepare(self.piece_sets[self.piece_set])
            except (OSError, ValueError, RuntimeError) as exc:
                self.piece_load_error = f"Could not load saved pieces: {exc}"
                self.piece_set = "club"
                self.piece_renderer.prepare(self.piece_sets[self.piece_set])
        self.light_square = tuple(self.cfg["light_square"])
        self.dark_square = tuple(self.cfg["dark_square"])
        self.frame_color = tuple(self.cfg["frame_color"])
        self.background_color = tuple(
            self.cfg.get("background_color", DEFAULT_BACKGROUND)
        )
        self.background_image_path = self.cfg.get("background_image", "")
        from otb_chess.graphics.backgrounds import BACKGROUNDS
        self.background_style = self.cfg.get("background_style", "otb_studio")
        if self.background_style not in BACKGROUNDS:
            self.background_style = "otb_studio"
        self.background_preset_key = None
        self.background_texture = None
        self.background_texture_size = None
        self.show_coordinates = bool(self.cfg["show_coordinates"])
        self.show_move_indicator = bool(self.cfg.get("show_move_indicator", True))
        self.show_energetic_overlay = bool(self.cfg.get("show_energetic_overlay", False))
        self.sound_enabled = bool(self.cfg.get("sound_enabled", True))
        self.sound_profile = self.cfg.get("sound_profile", DEFAULT_SOUND_PROFILE)
        if self.sound_profile not in SOUND_PROFILES:
            self.sound_profile = DEFAULT_SOUND_PROFILE
        if self.sound_enabled:
            prepare_sounds(self.sound_profile)
        self.yaw = float(self.cfg.get("camera_yaw", 0.0))
        self._three_d_facing = self.cfg.get("three_d_facing")
        if self._three_d_facing not in ("white", "black"):
            self._three_d_facing = "black" if math.cos(self.yaw) < 0 else "white"
        self.pitch = float(self.cfg.get("camera_pitch", math.radians(40)))
        self.distance = float(self.cfg.get("camera_distance", 12.4))
        self.pan_x = float(self.cfg.get("camera_pan_x", 0.0))
        self.pan_z = float(self.cfg.get("camera_pan_z", 0.0))
        self.target_y = 0.25
        self.selected = self.drag_piece = self.drag_world = self.left_down_pos = None
        self.hint_squares = ()
        self.best_move_arrow = None
        self.move_annotation = None
        self.user_arrows = []
        self.arrow_drag = None
        self.was_drag = False
        self.right_drag = False
        self.ctrl_left_rotate = False
        self.last_mouse = (0, 0)
        self.board_pan_drag = False
        self.pan_start_world = None
        self.pan_start_offset = (0.0, 0.0)
        self.camera_dirty = False
        self.last_camera_change = 0.0
        for event, path in ensure_sounds(self.sound_profile).items():
            setattr(self, "sound_" + event, path)
        tc = TIME_CONTROLS.get(self.cfg["time_control"], TIME_CONTROLS["Bullet 1+0"])
        self.white_time = tc.initial_seconds
        self.clocks_disabled = tc.clocks_disabled
        self.black_time = tc.initial_seconds
        self.increment = tc.increment_seconds
        self.active_clock_color = chess.WHITE
        self.last_clock_tick = time.perf_counter()
        self.clock_history = []
        self.ply_clocks = [(float(self.white_time), float(self.black_time))]
        self.clock_paused = False
        self.clock_mode = self.cfg.get("clock_mode", "Online")
        self.clock_binding = self.cfg.get("clock_binding", "Spacebar")
        self.awaiting_clock_press = False
        self.awaiting_clock_color = None
        self.game_started = False
        self.game_over = False
        self._local_elo_recorded = False
        self.result_text = "Ready"
        self.engine_enabled = bool(self.cfg.get("engine_enabled", True))
        self.engine_side = {
            "None": None,
            "White": chess.WHITE,
            "Black": chess.BLACK,
        }.get(self.cfg["engine_side"])
        self.engine_manager = EngineManager(self)
        self.pending_engine_move = None
        self.pending_engine_position = None
        self.pending_engine_ready_at = 0.0
        self.last_engine_search = None
        self.pending_engine_error = None
        self.book_path = self.cfg.get("book_path", "")
        self.online_session = None
        self._lichess_loaded_game = False
        self.last_local_uci_move = None
        self.premove = None
        self.ui = None
        if render_widget is None:
            glfw.set_window_user_pointer(self.window, self)
            glfw.set_framebuffer_size_callback(self.window, self._resize)
            glfw.set_scroll_callback(self.window, self._scroll)
            glfw.set_mouse_button_callback(self.window, self._mouse)
            glfw.set_cursor_pos_callback(self.window, self._cursor)
            glfw.set_key_callback(self.window, self._key)

    @property
    def local_elo(self) -> int:
        from otb_chess.services.local_elo import clamp_elo
        return clamp_elo(self.cfg.get("local_elo"))

    @local_elo.setter
    def local_elo(self, value: int) -> None:
        from otb_chess.services.local_elo import clamp_elo
        clamped = clamp_elo(value)
        self.cfg["local_elo"] = clamped
        prev_peak = clamp_elo(self.cfg.get("local_elo_peak"), clamped)
        self.cfg["local_elo_peak"] = max(prev_peak, clamped)

    def local_elo_for(self, category: str) -> int:
        from otb_chess.services.local_elo import ELO_CATEGORIES, sanitize_local_elo_ratings
        cat = category if category in ELO_CATEGORIES else "blitz"
        return sanitize_local_elo_ratings(self.cfg.get("local_elo_ratings"))[cat]

    def legal_targets(self):
        if self.selected is None:
            return set()
        if self.human_can_premove():
            return self.premove_targets(self.selected)
        return self.position.legal_targets(self.selected)

    def is_rated_game_active(self) -> bool:
        if self.online_session is not None and self.online_session.active:
            return False
        if getattr(self, "_lichess_loaded_game", False):
            return False
        owner = getattr(self, "owner", None)
        if owner is not None and getattr(owner, "puzzle_session", None) is not None:
            return False
        return bool(
            getattr(self, "_ranked_game_active", False)
            and self.game_started
            and not self.game_over
            and self.engine_enabled
            and self.engine_side is not None
            and self.engine_manager.engine is not None
        )

    def effective_hustler_mode(self):
        if getattr(self, "_ranked_game_active", False):
            return False
        online_session = getattr(self, "online_session", None)
        if online_session is not None and online_session.active:
            return False
        owner = getattr(self, "owner", None)
        if owner is not None and getattr(owner, "puzzle_session", None) is not None:
            return False
        return bool(getattr(self, "hustler_mode", False))

    def sync_hustler_mode(self):
        active = self.effective_hustler_mode()
        if hasattr(self.board, "hustler_mode"):
            self.board.hustler_mode = active
        if self._review_live is not None and hasattr(self._review_live, "hustler_mode"):
            self._review_live.hustler_mode = active
        return active

    def set_hustler_mode(self, enabled):
        self.hustler_mode = bool(enabled)
        self.cfg["hustler_mode"] = self.hustler_mode
        self.sync_hustler_mode()
        self.analysis_revision += 1
        self._analysis_completed_key = None
        self.engine_output = None
        self.analysis_stamp = 0
        self.persist()

    def free_analysis_active(self):
        if self.online_session is not None and self.online_session.active:
            return False
        if getattr(self, "_ranked_game_active", False) and not self.game_over:
            return False
        owner = getattr(self, "owner", None)
        if getattr(owner, "puzzle_session", None) is not None:
            return False
        return bool((self.game_started and self.clock_paused) or self.game_over)

    def human_premove_color(self):
        if self._review_live is not None or self.game_over or self.clock_paused:
            return None
        if self.online_session is not None and self.online_session.active:
            if self.online_session.my_color is None:
                return None
            if self.board.turn != self.online_session.my_color or self.online_session.move_in_flight:
                return self.online_session.my_color
            return None
        if (
            self.engine_enabled and self.game_started
            and self.engine_manager.engine is not None
            and self.engine_side is not None
        ):
            if self.board.turn == self.engine_side or self.awaiting_clock_press:
                return not self.engine_side
        return None

    def human_can_premove(self):
        return self.human_premove_color() is not None and not self.human_can_move()

    def premove_targets(self, sq=None):
        if sq is None:
            sq = self.selected
        if sq is None:
            return set()
        my_color = self.human_premove_color()
        if my_color is None:
            return set()
        p = self.position.piece_at(sq)
        if not p or p.color != my_color:
            return set()
        f0, r0 = chess.square_file(sq), chess.square_rank(sq)
        targets = set()
        pt = p.piece_type
        for dst in range(64):
            if dst == sq:
                continue
            f1, r1 = chess.square_file(dst), chess.square_rank(dst)
            df, dr = f1 - f0, r1 - r0
            adf, adr = abs(df), abs(dr)
            if pt == chess.KNIGHT:
                if (adf, adr) in ((1, 2), (2, 1)):
                    targets.add(dst)
            elif pt == chess.BISHOP:
                if adf == adr:
                    targets.add(dst)
            elif pt == chess.ROOK:
                if df == 0 or dr == 0:
                    targets.add(dst)
            elif pt == chess.QUEEN:
                if df == 0 or dr == 0 or adf == adr:
                    targets.add(dst)
            elif pt == chess.KING:
                if max(adf, adr) == 1:
                    targets.add(dst)
                elif adr == 0 and adf == 2 and f0 == 4 and r0 == (0 if my_color == chess.WHITE else 7):
                    targets.add(dst)
            elif pt == chess.PAWN:
                step = 1 if my_color == chess.WHITE else -1
                start_rank = 1 if my_color == chess.WHITE else 6
                if dr == step and adf <= 1:
                    targets.add(dst)
                elif dr == 2 * step and df == 0 and r0 == start_rank:
                    targets.add(dst)
        return targets

    def set_premove(self, fr, to, promotion=None):
        if fr is None or to is None or fr == to or not self.human_can_premove():
            return False
        if to not in self.premove_targets(fr):
            return False
        p = self.position.piece_at(fr)
        if not p:
            return False
        if p.piece_type == chess.PAWN and chess.square_rank(to) in (0, 7) and promotion is None:
            promotion = chess.QUEEN
        self.premove = (fr, to, promotion)
        self.selected = None
        return True

    def clear_premove(self):
        self.premove = None

    def try_apply_premove(self):
        if self.premove is None or not self.human_can_move():
            return False
        fr, to, promo = self.premove
        self.premove = None
        return self.try_move(fr, to, is_engine=False, promotion=promo, is_remote=False, silent_illegal=True)

    def human_can_move(self):
        if self.online_session is not None and self.online_session.active:
            if self._review_live is not None or self.game_over:
                return False
            if self.online_session.my_color is None or self.online_session.move_in_flight:
                return False
            return self.board.turn == self.online_session.my_color
        if self.free_analysis_active():
            return True
        if self._review_live is not None or self.game_over:
            return False
        engine_has_turn = (
            self.engine_enabled and self.game_started
            and self.engine_manager.engine is not None
            and self.engine_side == self.board.turn
        )
        return (
            not (self.engine_enabled and self.awaiting_clock_press) and not engine_has_turn
        )

    def try_move(self, fr, to, is_engine=False, promotion=None, is_remote=False, silent_illegal=False):
        if is_engine and (
            not self.engine_enabled
            or self.clock_paused
            or self.game_over
            or self._review_live is not None
            or (self.online_session is not None and self.online_session.active)
        ):
            return False
        analyzing = not is_engine and not is_remote and self.free_analysis_active()
        if self.game_over and not analyzing and not is_remote:
            return False
        if fr is None or to is None or fr == to:
            return False
        if not is_engine and not is_remote and not self.human_can_move():
            return False
        p = self.position.piece_at(fr)
        if not p:
            return False
        if p.piece_type == chess.PAWN and chess.square_rank(to) in (0, 7):
            choices = self.position.promotion_choices(fr, to)
            if not choices:
                if not silent_illegal:
                    self.play_game_sound(self.sound_illegal)
                return False
            if promotion is None and not is_engine and not is_remote:
                position = self.board.fen()
                was_over = self.game_over
                promotion = self.choose_promotion(p.color, to)
                # A modal chooser runs the UI timer: the clock can expire meanwhile.
                if self.board.fen() != position or self.game_over != was_over or not self.human_can_move():
                    return False
            if promotion not in choices:
                return False
        try:
            mv = Move(fr, to, promotion=promotion)
        except ValueError:
            if not is_engine and not is_remote and not silent_illegal:
                self.play_game_sound(self.sound_illegal)
            return False
        if not self.position.is_legal(mv):
            if not is_engine and not is_remote and not silent_illegal:
                self.play_game_sound(self.sound_illegal)
            return False
        mover = self.board.turn
        details = self.position.move_details(mv)
        capture, castle = details.capture, details.castling
        if analyzing:
            pre_moves = self.position.moves
            move_fullmove = self.position.fullmove_number
            move_san = self.position.san(mv)
            if self._review_live is None:
                self._review_live = self.position.copy().legacy_board
        if self.game_started and not analyzing:
            self.clock_history.append(
                (self.white_time, self.black_time, self.active_clock_color)
            )
        origins = dict(details.origins)
        self.position.apply(mv)
        if not is_engine and not is_remote:
            self.last_local_uci_move = self.position.uci(mv)
        self.move_animation = (self.board, self.board.fen(),time.perf_counter(),
                               self.move_animation_ms / 1000,origins) if self.move_animation_ms else None
        if analyzing:
            self.premove = None
            node = self.record_analysis_move(pre_moves, mv, move_san, move_fullmove, mover)
            if node.is_mainline and self._review_live is not None and node.ply == len(self._review_live.move_stack):
                self._review_live = None
            if not self.game_over:
                self.result_text = (
                    "Analyzing moves — continue from here or return to latest move"
                    if self.can_continue_from_position()
                    else "Analyzing moves — resume clock to return to the game"
                )
            self.refresh_move_list()
            if self.position.termination() is not None:
                self.play_game_sound(self.sound_game_end)
            else:
                sound = (self.sound_promote if promotion else self.sound_castle if castle
                         else self.sound_check if (not self.effective_hustler_mode() and self.position.is_check())
                         else self.sound_capture if capture else self.sound_move)
                self.play_game_sound(sound)
            return True
        online_active = self.online_session is not None and self.online_session.active
        if self.game_started:
            if len(self.board.move_stack) == 1:
                self.last_clock_tick = time.perf_counter()
            if (self.clock_mode == "OTB" and not online_active and not self.clocks_disabled
                    and not is_engine and not is_remote and self.engine_enabled):
                self.awaiting_clock_press = True
                self.awaiting_clock_color = mover
                self.active_clock_color = mover
                mover_name = "White" if mover == chess.WHITE else "Black"
                self.result_text = (
                    f"{mover_name} moved - hit clock ({self.clock_binding})"
                )
            else:
                if not online_active or len(self.board.move_stack) > 2:
                    if mover == chess.WHITE:
                        self.white_time += self.increment
                    else:
                        self.black_time += self.increment
                self.active_clock_color = self.board.turn
                self.last_clock_tick = time.perf_counter()
        self._record_ply_clock()
        self.refresh_move_list()
        self.update_game_end()
        if not self.game_over:
            sound = (self.sound_promote if promotion else self.sound_castle if castle
                     else self.sound_check if (not self.effective_hustler_mode() and self.position.is_check())
                     else self.sound_capture if capture else self.sound_move)
            self.play_game_sound(sound)
        if self.game_started and not self.game_over and not self.awaiting_clock_press and not online_active:
            self.maybe_request_engine_move()
        return True

    def update_game_end(self):
        was_over = self.game_over
        ending = self.position.termination()
        if ending is not None:
            self.game_over = True
            self.game_started = False
            self.premove = None
            self.awaiting_clock_press = False
            self.awaiting_clock_color = None
            self.result_text = ending.reason
        if self.game_over and not was_over:
            self.play_game_sound(self.sound_game_end)

    def play_game_sound(self, path):
        if self.sound_enabled:
            play_sound(path)

    def switch_sides(self):
        has_engine_player = (
            self.engine_enabled
            and self.engine_side is not None
            and self.engine_manager.engine is not None
        )
        if not has_engine_player:
            self.flip_board()
            return
        if self.game_over:
            return
        if self.is_rated_game_active():
            self.result_text = "Switching sides is disabled during Rated Play."
            return
        self.return_to_live()
        self.update_clock()
        if self.game_over:
            return
        self.clock_paused = True
        self.engine_manager.search_generation += 1
        if self.engine_manager.thinking:
            self.engine_manager.stop_search()
        self.pending_engine_move = self.pending_engine_position = self.pending_engine_error = None
        self.last_engine_search = None
        self.move_animation = None
        self.cancel_selection()
        self.engine_side = not self.engine_side
        if not self.board.move_stack and self._pgn_document is not None:
            from dataclasses import replace
            headers = dict(self._pgn_document.headers)
            for white, black in (('White', 'Black'), ('WhiteElo', 'BlackElo')):
                old_white, old_black = headers.pop(white, None), headers.pop(black, None)
                if old_black is not None:
                    headers[white] = old_black
                if old_white is not None:
                    headers[black] = old_white
            self._pgn_document = replace(self._pgn_document, headers=headers)
        self.engine_side_var.set("White" if self.engine_side else "Black")
        self.set_board_facing("black" if self.engine_side else "white")
        self.last_clock_tick = time.perf_counter()
        self.result_text = "Sides switched - clocks paused"

    def takeback(self):
        if getattr(self, "_ranked_game_active", False):
            self.result_text = "Takebacks are disabled in Rated Play."
            return
        self.return_to_live()
        self.clear_analysis_variations()
        if not self.board.move_stack:
            return
        self.clock_paused = True
        self.engine_manager.search_generation += 1
        if self.engine_manager.thinking:
            self.engine_manager.stop_search()
        self.pending_engine_move = self.pending_engine_position = self.pending_engine_error = None
        self.last_engine_search = None
        self.move_animation = None
        self.position.undo()
        self._declared_result = None
        if self.clock_history:
            self.white_time, self.black_time, self.active_clock_color = self.clock_history.pop()
        self._truncate_ply_clocks()
        self.active_clock_color = self.board.turn
        self.game_started = True
        self.selected = None
        self.premove = None
        self.clear_arrows()
        self.game_over = False
        self.awaiting_clock_press = False
        self.awaiting_clock_color = None
        self.result_text = "Move taken back — clocks paused"
        self.last_clock_tick = time.perf_counter()
        self.refresh_move_list()

        self.update_game_end()

    def reset_board(self):
        self.online_session = None
        self._lichess_loaded_game = False
        self._declared_result = None
        self._review_live = self._pgn_document = None
        self.clear_analysis_variations()
        self._pgn_imported = False
        self._pgn_user_edited = False
        self.position.reset()
        self.sync_hustler_mode()
        self.clock_history.clear()
        self.ply_clocks = [(float(self.white_time), float(self.black_time))]
        self.selected = None
        self.premove = None
        self.clear_arrows()
        self.move_annotation = None
        self.game_started = False
        self.game_over = False
        self._local_elo_recorded = False
        self.ranked_play = False
        self._ranked_game_active = False
        self.clock_paused = False
        self.awaiting_clock_press = False
        self.awaiting_clock_color = None
        self.result_text = "Board reset"
        self.refresh_move_list()

    def start_game(self, starting_fen=None):
        self.online_session = None
        self._lichess_loaded_game = False
        self.premove = None
        self.clear_arrows()
        self.move_annotation = None
        setup_details = (self.game_details() if self._pgn_document is not None
                         and not self.game_started and not self.game_over and not self.board.move_stack else None)
        was_user_edited = bool(setup_details is not None and getattr(self, "_pgn_user_edited", False))
        requested_engine_side = {
            "None": None,
            "White": chess.WHITE,
            "Black": chess.BLACK,
        }[self.engine_side_var.get()]
        engine_unavailable = (
            requested_engine_side is not None and self.engine_manager.engine is None
        )
        effective_engine_side = None if engine_unavailable else requested_engine_side
        has_engine_opponent = bool(
            self.engine_enabled
            and effective_engine_side is not None
            and self.engine_manager.engine is not None
        )
        can_be_rated = bool(
            getattr(self, "ranked_play", False)
            and starting_fen is None
            and has_engine_opponent
        )
        starting_position = (
            ChessPosition(starting_fen, hustler_mode=(False if can_be_rated else self.effective_hustler_mode()))
            if starting_fen is not None
            else ChessPosition(hustler_mode=(False if can_be_rated else self.effective_hustler_mode()))
        )
        if not starting_position.is_valid():
            raise ValueError("The starting position is not valid")
        self._review_live = self._pgn_document = None
        self.clear_analysis_variations()
        time_control = self.selected_time_control()
        if time_control is None:
            return

        if not can_be_rated and getattr(self, "ranked_play", False):
            self.ranked_play = False
            self.cfg["ranked_play"] = False
        if engine_unavailable:
            requested_engine_side = None
            self.engine_side_var.set("None")

        self.board = starting_position.legacy_board
        self._declared_result = None
        self.clock_history.clear()
        self.white_time = time_control.initial_seconds
        self.clocks_disabled = time_control.clocks_disabled
        self.black_time = time_control.initial_seconds
        self.ply_clocks = [(float(self.white_time), float(self.black_time))]
        self.increment = time_control.increment_seconds
        self.active_clock_color = self.board.turn
        self.last_clock_tick = time.perf_counter()
        self.clock_paused = False
        self.awaiting_clock_press = False
        self.awaiting_clock_color = None
        self.game_started = True
        self.game_over = False
        self._local_elo_recorded = False
        self._ranked_game_active = can_be_rated
        self.sync_hustler_mode()
        if engine_unavailable:
            self.result_text = (
                f"Game started - {time_control.name}; no engine loaded, "
                "both sides are human"
            )
        else:
            self.result_text = f"Game started - {time_control.name}"
        self.clock_mode = self.clock_mode_var.get()
        self.clock_binding = self.clock_binding_var.get()
        self.engine_side = requested_engine_side
        self.initialize_game_details()
        if setup_details is not None:
            from otb_chess.services.pgn_details import DEFAULT_EVENT_NAMES
            if not was_user_edited and setup_details.get("Event") in DEFAULT_EVENT_NAMES:
                setup_details = {**setup_details, "Event": self.game_details()["Event"]}
            self.set_game_details(setup_details)
        self._pgn_user_edited = was_user_edited
        self._pgn_imported = False
        self.book_path = self.book_var.get()
        self.play_game_sound(self.sound_game_start)
        self.refresh_move_list()
        self.persist()
        self.update_game_end()
        self.maybe_request_engine_move()

    def can_continue_from_position(self) -> bool:
        paused_unrated_active = (
            self.game_started
            and self.clock_paused
            and not getattr(self, "_ranked_game_active", False)
            and not self.is_rated_game_active()
        )
        if not (self.game_over or paused_unrated_active):
            return False
        if self.online_session is not None and self.online_session.active:
            return False
        owner = getattr(self, "owner", None)
        if owner is not None and getattr(owner, "puzzle_session", None) is not None:
            return False
        if self._review_live is None:
            return False
        if self.position.termination() is not None:
            return False
        return True

    def continue_from_position(self) -> bool:
        if not self.can_continue_from_position():
            return False
        time_control = self.selected_time_control()
        if time_control is None:
            return False
        hist_moves = self.history_position().moves
        cur_moves = self.position.moves
        common = 0
        while common < len(cur_moves) and common < len(hist_moves) and cur_moves[common] == hist_moves[common]:
            common += 1
        was_imported = bool(getattr(self, "_pgn_imported", False))
        self.online_session = None
        self._lichess_loaded_game = False
        self.ranked_play = False
        self._ranked_game_active = False
        if isinstance(getattr(self, "cfg", None), dict):
            self.cfg["ranked_play"] = False
        self._local_elo_recorded = False
        self.premove = None
        self.selected = self.drag_piece = self.drag_world = None
        self.hint_squares = ()
        self.best_move_arrow = None
        self.clear_arrows()
        self.move_annotation = None
        requested_engine_side = {
            "None": None,
            "White": chess.WHITE,
            "Black": chess.BLACK,
        }[self.engine_side_var.get()]
        engine_unavailable = (
            requested_engine_side is not None and self.engine_manager.engine is None
        )
        if engine_unavailable:
            requested_engine_side = None
            self.engine_side_var.set("None")
        continued = ChessPosition.from_board(self.board, copy=True).legacy_board
        if hasattr(continued, "hustler_mode"):
            continued.hustler_mode = self.effective_hustler_mode()
        self._review_live = None
        self._pgn_document = None
        self.clear_analysis_variations()
        self.board = continued
        self._declared_result = None
        ply_clocks = getattr(self, "ply_clocks", None)
        restored_clocks = False
        if (
            not self.clocks_disabled
            and isinstance(ply_clocks, (list, tuple))
            and 0 <= common < len(ply_clocks)
        ):
            w_time, b_time = float(ply_clocks[common][0]), float(ply_clocks[common][1])
            if w_time > 0 and b_time > 0:
                self.white_time = w_time
                self.black_time = b_time
                if was_imported:
                    self.increment = time_control.increment_seconds
                truncated = [(float(w), float(b)) for w, b in ply_clocks[:common + 1]]
                target_len = len(self.board.move_stack) + 1
                while len(truncated) < target_len:
                    truncated.append((self.white_time, self.black_time))
                self.ply_clocks = truncated
                self.clock_history = list(self.clock_history[:common])
                restored_clocks = True
        if not restored_clocks:
            self.white_time = self.black_time = float(time_control.initial_seconds)
            self.clocks_disabled = time_control.clocks_disabled
            self.increment = time_control.increment_seconds
            self.ply_clocks = [(self.white_time, self.black_time)] * (len(self.board.move_stack) + 1)
            self.clock_history.clear()
        self.active_clock_color = self.board.turn
        self.last_clock_tick = time.perf_counter()
        self.clock_paused = False
        self.awaiting_clock_press = False
        self.awaiting_clock_color = None
        self.game_started = True
        self.game_over = False
        self.sync_hustler_mode()
        if engine_unavailable:
            self.result_text = (
                "Continued from position (unrated); no engine loaded, both sides are human"
            )
        else:
            self.result_text = "Continued from position (unrated)"
        self.clock_mode = self.clock_mode_var.get()
        self.clock_binding = self.clock_binding_var.get()
        self.engine_side = requested_engine_side
        self.initialize_game_details()
        self._pgn_user_edited = False
        self._pgn_imported = False
        self.book_path = self.book_var.get()
        self.play_game_sound(self.sound_game_start)
        self.refresh_move_list()
        self.persist()
        self.update_game_end()
        self.maybe_request_engine_move()
        return True

    def resign(self, color=None):
        if self.game_started and not self.game_over:
            color = self.board.turn if color is None else color
            self.game_started = False
            self.game_over = True
            ending = self.position.loss_outcome(color)
            self.result_text, self._declared_result = ending.reason, ending.result
            self.play_game_sound(self.sound_game_end)
            self.refresh_move_list()

    def abort(self):
        if self.game_started and not self.game_over:
            self.game_started = False
            self.game_over = True
            self.premove = None
            self.awaiting_clock_press = False
            self.awaiting_clock_color = None
            self.engine_manager.search_generation += 1
            if self.engine_manager.thinking:
                self.engine_manager.stop_search()
            self.pending_engine_move = self.pending_engine_position = None
            self.result_text, self._declared_result = "Game aborted", "*"
            self.play_game_sound(self.sound_game_end)
            self.refresh_move_list()

    def offer_draw(self):
        if self.game_started and not self.game_over:
            self.result_text = "Draw offered"


    def pick_book_move(self):
        if self.online_session is not None and self.online_session.active:
            return None
        if (self.engine_manager.loaded_configuration or {}).get("engine_id") == "rodent":
            if self.cfg.get("engine_book_mode", "personality") != "custom":
                return None
        elif self.cfg.get("engine_difficulty", "custom") != "custom":
            return None  # Presets should play at their chosen strength from move one.
        path = self.book_var.get() if self.book_var else self.book_path
        if not path or not Path(path).exists():
            return None
        try:
            with books.open_reader(path) as rd:
                es = list(rd.find_all(self.board))
                if not es:
                    return None
                return random.choices(es, weights=[max(1, e.weight) for e in es], k=1)[
                    0
                ].move
        except Exception:
            return None

    def set_engine_enabled(self, enabled):
        if self.online_session is not None and self.online_session.active and enabled:
            return
        if not enabled and self.is_rated_game_active():
            self.result_text = "Engine cannot be disabled in Rated Play."
            return
        enabled = bool(enabled)
        if enabled == self.engine_enabled:
            return
        self.engine_enabled = enabled
        self._engine_resume_pending = enabled and self.engine_manager.thinking
        self.cfg["engine_enabled"] = enabled
        if not enabled:
            self.ranked_play = False
            self._ranked_game_active = False
            self.cfg["ranked_play"] = False
        self.engine_manager.search_generation += 1
        self.pending_engine_move = self.pending_engine_position = self.pending_engine_error = None
        if not enabled:
            self.engine_manager.stop_search()
            self.awaiting_clock_press = False
            self.awaiting_clock_color = None
            self.active_clock_color = self.board.turn
        elif self.engine_side is None:
            self.engine_side = self.engine_side_var.get() == "White"
            self.engine_side_var.set("White" if self.engine_side else "Black")
        if not self.game_over and self._review_live is None:
            self.result_text = "Engine on" if enabled else "Engine off - free play"
        self.persist()
        if enabled:
            self.maybe_request_engine_move()

    def can_force_engine_move(self):
        return (
            self.engine_enabled and self.game_started and not self.game_over
            and self.board.turn == self.engine_side
            and not self.clock_paused and not self.awaiting_clock_press
            and self._review_live is None and getattr(self, "variation_preview", None) is None
            and not (self.online_session is not None and self.online_session.active)
            and not self.is_rated_game_active()
            and (self.pending_engine_move is not None or self.engine_manager.can_interrupt_move)
        )

    def force_engine_move(self):
        """Finish this turn early while preserving normal move validation and premoves."""
        if not self.can_force_engine_move():
            return
        self.update_clock()
        if self.game_over:
            return
        self.pending_engine_ready_at = 0.0
        if self.engine_manager.thinking:
            self.engine_manager.stop_search()
        self.apply_pending_engine_move()

    def maybe_request_engine_move(self):
        if not self.engine_enabled or (self.online_session is not None and self.online_session.active):
            return
        if self.clock_paused or self._review_live is not None or self.pending_engine_move is not None:
            return
        if not (
            self.game_started
            and not self.game_over
            and self.engine_side is not None
            and self.board.turn == self.engine_side
        ):
            return
        if self.effective_hustler_mode() and self.position.king_capture_moves():
            bm = None
        else:
            bm = self.pick_book_move()
        if bm:
            min_think = max(0.0, float(self.cfg.get("engine_min_thinking_seconds", 0.0) or 0.0))
            self.pending_engine_generation = self.engine_manager.search_generation
            self.pending_engine_position = self.board.fen()
            self.pending_engine_ready_at = time.perf_counter() + min_think
            self.pending_engine_move = bm
        elif self.engine_manager.engine:
            self.engine_manager.request_move()

    def apply_pending_engine_move(self):
        if not self.engine_enabled:
            self.pending_engine_move = self.pending_engine_position = self.pending_engine_error = None
            return
        if self.clock_paused or self._review_live is not None:
            return
        if self.pending_engine_error:
            self.result_text = f"Engine error: {self.pending_engine_error}"
            self.pending_engine_error = None
        mv = self.pending_engine_move
        if mv is None:
            return
        if self.game_over:
            self.pending_engine_move = self.pending_engine_position = None
            return
        min_think = max(0.0, float(self.cfg.get("engine_min_thinking_seconds", 0.0) or 0.0))
        if min_think > 0 and time.perf_counter() < getattr(self, "pending_engine_ready_at", 0.0):
            return
        self.pending_engine_move = None
        generation = getattr(self, "pending_engine_generation", self.engine_manager.search_generation)
        if generation != self.engine_manager.search_generation:
            self.pending_engine_position = None
            return
        source = self.pending_engine_position
        self.pending_engine_position = None
        if source is not None and source != self.board.fen():
            return
        if self.position.is_legal(mv):
            self.try_move(mv.from_square, mv.to_square, True, promotion=mv.promotion)
            self.try_apply_premove()

