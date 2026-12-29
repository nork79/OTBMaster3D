"""Local game lifecycle, position setup, bookmark restoration, and puzzle trainer mixin."""

from copy import deepcopy
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QMessageBox

from otb_chess.chess_backend import rules as chess


class GameActions:
    """MainWindow mixin handling local gameplay, position setup, bookmarks, and puzzles."""

    def hit_clock(self, color=None):
        g = self.game
        if g.clock_mode == "OTB" and (color is None or color == g.active_clock_color):
            g.hit_clock()

    def confirm(self, title, text):
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def setup_position(self):
        g = self.game
        if g.online_session is not None and g.online_session.active:
            g.result_text = "Setup Position is disabled during a live Lichess game."
            return
        if g.is_rated_game_active():
            g.result_text = "Setup Position is disabled during an active Rated Play game."
            return
        if g.engine_loading or self.new_game_pending:
            g.result_text = "Wait for the engine operation to finish before setting up a position."
            return
        from otb_chess.ui.position_setup import PositionSetup
        history = g.history_board()
        replacing_game = bool(history.move_stack or g.game_over)
        dialog = PositionSetup(self, history.root().fen(en_passant='fen'), flipped=g.board_facing == 'black')
        dialog.orientation_changed.connect(lambda flipped: g.set_board_facing('black' if flipped else 'white'))
        timer_running = self.timer.isActive()
        self.timer.stop()
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                if replacing_game and not self.confirm("Setup Position", "Replace the current game with this position? The current moves will be cleared."):
                    return
                # Discard results from a search that began before opening the editor.
                g.engine_manager.search_generation += 1
                if g.engine_manager.thinking:
                    g.engine_manager.stop_search()
                g.pending_engine_error = None
                g.load_document(dialog.board)
                if hasattr(self, "disable_ranked_play"):
                    self.disable_ranked_play()
                self.refresh_game_actions()
                self.refresh_navigation()
                if hasattr(self, "refresh_clock_summary"):
                    self.refresh_clock_summary()
                from otb_chess.bookmarks import capture_position
                self.last_selected_bookmark = {
                    "type": "bookmark", "name": "Setup position",
                    "position": capture_position(g.board), "facing": g.board_facing,
                }
                g.move_animation = None
                g.engine_output = None
                g.reset_clock()
                g.active_clock_color = g.board.turn
                g.result_text = "Position ready — press Start game."
                self.last_fen = self.last_output = self.last_search = None
                self.refresh_moves()
                self.session.save(g, force=True)
                self.board_widget.update()
        finally:
            g.last_clock_tick = time.perf_counter()
            dialog.deleteLater()
            if timer_running:
                self.timer.start()

    def open_new_game_dialog(self, initial_tab="engine"):
        from otb_chess.ui.new_game_dialog import NewGameDialog
        dialog = NewGameDialog(self, initial_tab=initial_tab)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.engine_launch_config is not None:
                self.apply_new_game_config(dialog.engine_launch_config)
        finally:
            dialog.deleteLater()

    def apply_new_game_config(self, cfg_data):
        g = self.game
        if g.online_session is not None and g.online_session.active:
            if not self.confirm("Active Lichess Game", "Leave the active Lichess game view and start a local game?"):
                return
            self.leave_lichess_game()

        g.time_control_var.set(cfg_data["time_control"])
        g.custom_initial_var.set(cfg_data["custom_initial"])
        g.custom_increment_var.set(cfg_data["custom_increment"])
        g.clock_mode_var.set(cfg_data["clock_mode"])
        g.clock_mode = cfg_data["clock_mode"]

        side_str = cfg_data["engine_side"]
        engine_path = str(cfg_data.get("engine_path") or "").strip()
        ranked = bool(cfg_data.get("ranked", False)) and side_str != "None" and bool(engine_path)
        g.ranked_play = ranked
        g.cfg["ranked_play"] = ranked
        g.sync_hustler_mode()

        side_choice = cfg_data.get("engine_side_choice")
        if side_choice not in ("Black", "White", "Random", "None"):
            side_choice = side_str
        if side_choice in ("Black", "White", "Random", "None"):
            g.cfg["engine_new_game_side"] = side_choice
        g.cfg["engine_side"] = side_str
        g.engine_side_var.set(side_str)
        g.engine_side = (
            None if side_str == "None"
            else (chess.WHITE if side_str == "White" else chess.BLACK)
        )
        g.engine_enabled = side_str != "None"
        g.cfg["engine_enabled"] = g.engine_enabled
        if g.engine_side is not None:
            g.set_board_facing("black" if g.engine_side == chess.WHITE else "white")
        else:
            g.set_board_facing("white")

        if "per_engine_ratings" in cfg_data:
            g.cfg["engine_new_game_ratings"] = dict(cfg_data["per_engine_ratings"])
        if cfg_data.get("personality"):
            g.cfg["engine_personality"] = cfg_data["personality"]
        if cfg_data.get("book_mode"):
            g.cfg["engine_book_mode"] = cfg_data["book_mode"]

        if side_str != "None":
            path = cfg_data["engine_path"]
            family = cfg_data["engine_family"]
            prev_difficulty = g.cfg.get("engine_difficulty", "custom")
            prev_elo = g.cfg.get("engine_elo")
            prev_personality = g.cfg.get("engine_personality")
            prev_book_mode = g.cfg.get("engine_book_mode")
            prev_book_path = g.cfg.get("book_path", "")
            self.pending_difficulty = None

            if family == "rodent":
                selected_book = cfg_data["custom_book"] if cfg_data["book_mode"] == "custom" else ""
                g.cfg.update(
                    engine_difficulty="personality",
                    engine_personality=cfg_data["personality"],
                    engine_book_mode=cfg_data["book_mode"],
                    engine_style="Balanced",
                    engine_rating=cfg_data["rating"],
                    engine_elo=cfg_data["elo"],
                    book_path=selected_book,
                )
                g.book_var.set(selected_book)
                g.book_path = selected_book
            else:
                g.cfg.update(
                    engine_difficulty="custom",
                    engine_rating=cfg_data["rating"],
                    engine_elo=cfg_data["elo"],
                    engine_style="Balanced",
                )
                if "opening_book" in cfg_data:
                    selected_book = str(cfg_data.get("opening_book") or "").strip()
                    g.cfg["book_path"] = selected_book
                    g.book_var.set(selected_book)
                    g.book_path = selected_book

            g.engine_var.set(path)
            g.persist()
            if hasattr(self, "refresh_difficulty_actions"):
                self.refresh_difficulty_actions()

            needs_reload = (
                path != g.engine_manager.path
                or g.engine_manager.engine is None
                or prev_difficulty != g.cfg.get("engine_difficulty")
                or prev_elo != g.cfg.get("engine_elo")
                or (family == "rodent" and (
                    prev_personality != g.cfg.get("engine_personality")
                    or prev_book_mode != g.cfg.get("engine_book_mode")
                    or prev_book_path != g.cfg.get("book_path", "")
                ))
            )
            if needs_reload and path:
                g.pending_engine_move = g.pending_engine_position = None
                g.pending_engine_error = g.last_engine_search = None
                g.engine_manager.search_generation += 1
                g.load_engine_path(path)
        else:
            g.persist()

        self.new_game_pending = True
        self.pending_continue_position = False
        self.pending_start_fen = None
        self.start_pending_game()

    def new_game(self, starting_fen=None):
        g = self.game
        if self.new_game_pending:
            return
        if g.online_session is not None and g.online_session.active:
            if not self.confirm("Active Lichess Game", "Leave the active Lichess game view and start a local game?"):
                return
            self.leave_lichess_game()
        elif g.board.move_stack and not self.confirm("New game", "Start a new game? The current moves will be cleared."):
            return
        self.new_game_pending = True
        self.pending_continue_position = False
        self.pending_start_fen = starting_fen
        self.start_pending_game()

    def continue_from_position(self):
        g = self.game
        if self.new_game_pending or not g.can_continue_from_position():
            return
        g.engine_manager.search_generation += 1
        if g.engine_manager.thinking:
            g.engine_manager.stop_search()
        if g.analysis_engine is not None and g.analysis_busy:
            g.analysis_revision += 1
            g.analysis_engine.stop_search()
        self.pending_continue_position = True
        self.pending_start_fen = None
        self.new_game_pending = True
        self.start_pending_game()

    def start_pending_game(self):
        if not self.new_game_pending:
            return
        g = self.game
        continuing = bool(getattr(self, "pending_continue_position", False))
        if (g.engine_loading or g.engine_manager.thinking or g.analysis_busy
                or g.engine_load_result is not None):
            g.result_text = (
                "Continuing from position when the engine is ready…"
                if continuing
                else "Starting a new game when the engine is ready…"
            )
            return
        self.new_game_pending = False
        self.pending_continue_position = False
        if continuing:
            if not g.can_continue_from_position():
                return
            # Persist the full completed previous game before clearing review/online/rated state.
            if hasattr(self, "maybe_record_local_elo"):
                self.maybe_record_local_elo()
            if hasattr(self, "maybe_auto_save_completed_game"):
                self.maybe_auto_save_completed_game()
            self._loaded_history_sig = None
            self._last_auto_saved_sig = None
            self._last_auto_save_checked_key = None
            self._last_saved_external_id = None
            self._manual_review_signature = None
            self._game_summary = None
            self._game_review_signature = None
            self._game_review_signature_multipv = False
            self._game_review_expected_keys = set()
            self._game_review_completed_keys = set()
            self._game_review_waiting_for_scores = False
            self._game_review_error = None
            if hasattr(g, "game_review_evaluator") and g.game_review_evaluator is not None:
                g.game_review_evaluator.clear()
            if hasattr(g, "analysis_move_evaluator") and g.analysis_move_evaluator is not None:
                g.analysis_move_evaluator.clear()
            if getattr(self, "move_variations_dialog", None) is not None:
                self.move_variations_dialog.close()
            self.leave_lichess_game()
            g.engine_manager.search_generation += 1
            g.pending_engine_move = None
            g.pending_engine_position = None
            g.pending_engine_error = None
            g.engine_output = None
            g.last_engine_search = None
            g.move_animation = None
            g.analysis_revision += 1
            g._analysis_completed_key = None
            g.cancel_selection()
            if hasattr(self, "engine_line"):
                self.engine_line.clear()
            self.last_fen = self.last_output = self.last_search = None
            if g.continue_from_position():
                if g.engine_enabled and g.engine_side is not None:
                    g.set_board_facing("black" if g.engine_side == chess.WHITE else "white")
                if hasattr(self, "_sync_ranked_fair_play_lock"):
                    self._sync_ranked_fair_play_lock()
                if hasattr(self, "refresh_clock_summary"):
                    self.refresh_clock_summary()
                self.refresh_game_actions()
                self.refresh_navigation()
                self.refresh_moves()
                if hasattr(self, "refresh_game_review"):
                    self.refresh_game_review()
                if hasattr(self, "evaluation_graph") and self.evaluation_graph is not None:
                    self.evaluation_graph.refresh()
                if hasattr(self, "white_clock"):
                    self.white_clock.refresh(g)
                if hasattr(self, "black_clock"):
                    self.black_clock.refresh(g)
                if hasattr(self, "local_elo_hud"):
                    self.local_elo_hud.refresh(g)
                self._last_play_button_state = None
                if hasattr(self, "refresh_play_button"):
                    self.refresh_play_button()
                self.session.save(g, force=True)
                self.board_widget.update()
            return
        self.leave_lichess_game()
        g.pending_engine_move = None
        g.pending_engine_position = None
        g.pending_engine_error = None
        g.engine_output = None
        g.last_engine_search = None
        g.move_animation = None
        g.cancel_selection()
        self.last_fen = self.last_output = self.last_search = None
        g.start_game(getattr(self, "pending_start_fen", None))
        self.pending_start_fen = None
        if g.engine_enabled and g.engine_side is not None:
            g.set_board_facing("black" if g.engine_side == chess.WHITE else "white")
        if hasattr(self, "_sync_ranked_fair_play_lock"):
            self._sync_ranked_fair_play_lock()
        if hasattr(self, "refresh_clock_summary"):
            self.refresh_clock_summary()
        self.board_widget.update()

    def play_pause(self):
        if self.game.can_continue_from_position():
            self.continue_from_position()
        elif not self.game.game_started or self.game.game_over:
            g = self.game
            starting_fen = (g.board.fen(en_passant='fen')
                            if not g.game_over and not g.history_board().move_stack else None)
            self.new_game(starting_fen)
        else:
            self.game.stop_clock()

    def human_player_color(self):
        g = self.game
        if g.online_session is not None and g.online_session.my_color is not None:
            return g.online_session.my_color
        engine_side = g.engine_side if g.engine_enabled and g.engine_manager.engine is not None else None
        return not engine_side if engine_side is not None else g.board.turn

    def can_force_engine_move(self):
        return (self.game.can_force_engine_move() and not self.game.engine_loading
                and not self.new_game_pending and self.pending_difficulty is None
                and self.bookmark_pending is None and self.puzzle_session is None)

    def force_engine_move(self):
        if self.can_force_engine_move():
            self.game.force_engine_move()
        self.refresh_game_actions()

    def refresh_game_actions(self):
        g = self.game
        online = g.online_session
        online_active = online is not None and online.active
        human_color = self.human_player_color()
        can_switch = self.can_switch_sides()
        has_engine_player = bool(g.engine_enabled and g.engine_side is not None and g.engine_manager.engine is not None)
        board_stack = getattr(g.board, "moves_tuple", None)
        if board_stack is None:
            board_stack = getattr(g.board, "move_stack", ())
        in_check = (g.position.is_check() and not g.effective_hustler_mode()) if not g.game_over else False
        ranked_game = bool(getattr(g, "_ranked_game_active", False))
        ranked_live = bool(g.is_rated_game_active())
        can_force_move = self.can_force_engine_move()
        action_state = (
            can_force_move,
            online_active,
            ranked_game,
            ranked_live,
            human_color,
            bool(online and online.opponent_offered_draw),
            bool(online and online.opponent_proposed_takeback),
            len(board_stack),
            board_stack[-1] if board_stack else None,
            g.board.turn,
            g.game_started,
            g.game_over,
            g.clock_paused,
            g.result_text,
            g._review_live is not None,
            can_switch,
            has_engine_player,
            g.engine_enabled,
            getattr(g, "_declared_result", None),
            in_check,
            g.effective_hustler_mode(),
        )
        if getattr(self, "_last_game_actions_state", None) == action_state:
            return
        self._last_game_actions_state = action_state
        side = "White" if human_color else "Black"
        draw_label = (
            f"Accept draw offer as {side}" if online_active and online.opponent_offered_draw
            else f"Offer draw as {side}"
        )
        takeback_label = (
            "Accept takeback request" if online_active and online.opponent_proposed_takeback
            else "Request takeback on Lichess" if online_active
            else "Takebacks are disabled in Rated Play" if ranked_game
            else "Take back one move"
        )
        history_len = len(g.history_board().move_stack)
        resign_label = (
            f"Abort or resign Lichess game ({side})" if online_active and history_len < 2
            else f"Abort rated game ({side}) — no Elo change" if ranked_live and history_len < 2
            else f"Resign {side}"
        )
        switch_label = "Switch sides and pause" if has_engine_player else "Flip board"
        takeback_enabled = (not ranked_game) and bool(history_len) and (not online_active or not g.game_over)
        for key, label in (("resign", resign_label), ("draw", draw_label),
                           ("takeback", takeback_label), ("switch_sides", switch_label)):
            button = self.clock_actions[key]
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setEnabled(can_switch if key == "switch_sides"
                              else takeback_enabled if key == "takeback"
                              else g.game_started and not g.game_over)

        if hasattr(self, "takeback_action"):
            self.takeback_action.setEnabled(takeback_enabled)
        if hasattr(self, "switch_sides_action"):
            self.switch_sides_action.setEnabled(can_switch)
        if hasattr(self, "reset_board_button"):
            self.reset_board_button.setEnabled(not online_active and not ranked_live)
        if hasattr(self, "reset_board_action"):
            self.reset_board_action.setEnabled(not online_active and not ranked_live)
        if hasattr(self, "reset_clock_action"):
            self.reset_clock_action.setEnabled(not online_active and not ranked_live)
        if hasattr(self, "engine_enabled_button"):
            self.engine_enabled_button.setEnabled(not online_active and not ranked_live)
        self.force_engine_move_button.setEnabled(can_force_move)
        self.force_engine_move_action.setEnabled(can_force_move)
        reason = g.result_text
        if g.game_over:
            if reason.startswith('Draw -') or reason == 'Stalemate' or g._declared_result == '1/2-1/2':
                detail = reason.removeprefix('Draw -').strip()
                status = 'Game Drawn' + (f' - {detail}' if detail else '')
            else:
                status = reason.replace('resigned', 'Resigned').replace('wins on time', 'Wins on Time')
        elif g._review_live is not None:
            status = 'Reviewing'
        elif online_active and online.opponent_offered_draw:
            status = 'Opponent Offered Draw'
        elif online_active and online.opponent_proposed_takeback:
            status = 'Takeback Requested'
        elif reason == 'Draw offered':
            status = 'Draw Offered'
        elif in_check:
            status = 'Check'
        elif online_active:
            status = 'Lichess Live'
        elif ranked_live:
            status = 'Rated Live'
        elif g.game_started:
            status = 'Paused' if g.clock_paused else 'Playing'
        else:
            status = 'Ready'
        self.game_status.setText(status)
        self.game_status.setToolTip(reason)

    def can_switch_sides(self):
        g = self.game
        if g.online_session is not None and g.online_session.active:
            return False
        if g.is_rated_game_active():
            return False
        if (g.engine_loading or getattr(self, "new_game_pending", False)
                or getattr(self, "bookmark_pending", None) is not None):
            return False
        has_engine_player = bool(g.engine_enabled and g.engine_side is not None and g.engine_manager.engine is not None)
        return (not g.game_over) if has_engine_player else True

    def human_game_action(self, action):
        g = self.game
        online = g.online_session
        if online is not None and online.active:
            self.lichess_game_action(action)
            self.refresh_game_actions()
            return
        if action == "switch_sides":
            if self.can_switch_sides():
                g.switch_sides()
                self.white_clock.refresh(g)
                self.black_clock.refresh(g)
                if hasattr(self, "board_widget"):
                    self.board_widget.update()
        elif action == "takeback":
            g.takeback()
        elif action == "resign":
            history_len = len(g.history_board().move_stack)
            if getattr(g, "_ranked_game_active", False) and history_len < 2:
                g.abort()
            else:
                g.resign(self.human_player_color())
                if hasattr(self, "maybe_record_local_elo"):
                    self.maybe_record_local_elo()
        elif action == "draw":
            g.offer_draw()
        self.refresh_game_actions()

    def resign(self):
        g = self.game
        if g.online_session is not None and g.online_session.active:
            if self.confirm("Resign Lichess game", "Resign or abort the current Lichess game?"):
                self.lichess_game_action("resign", confirmed=True)
            return
        if self.game.game_started:
            history_len = len(g.history_board().move_stack)
            if getattr(g, "_ranked_game_active", False) and history_len < 2:
                if self.confirm("Abort Game", "Abort the current rated game on move 1? Your Local Elo will not change."):
                    g.abort()
                return
            if self.confirm("Resign", "Resign the current game?"):
                self.game.resign()
                if hasattr(self, "maybe_record_local_elo"):
                    self.maybe_record_local_elo()

    def reset_board(self):
        if self.game.online_session is not None and self.game.online_session.active:
            self.game.result_text = "Cannot reset the board during an active Lichess game."
            return
        if self.game.is_rated_game_active():
            self.game.result_text = "Cannot reset the board during an active Rated Play game."
            return
        if self.game.engine_manager.thinking or self.game.engine_loading:
            self.game.result_text = "Wait for the current engine operation to finish."
            return
        if not self.game.board.move_stack or self.confirm("Reset board", "Clear the current moves and reset the board?"):
            self.leave_lichess_game()
            self.game.pending_engine_move = None
            self.game.last_engine_search = None
            self.game.engine_output = None
            self.game.reset_board()
            if hasattr(self, "_sync_ranked_fair_play_lock"):
                self._sync_ranked_fair_play_lock()
            self.refresh_game_actions()
            if hasattr(self, "refresh_clock_summary"):
                self.refresh_clock_summary()

    def reset_clock(self):
        if self.game.is_rated_game_active():
            self.game.result_text = "Cannot reset clocks during an active Rated Play game."
            return
        if self.confirm("Reset clock", "Reset both clocks to the selected time control?"):
            self.game.reset_clock()

    def get_bookmark_panel(self):
        if self.bookmark_panel is None:
            from otb_chess.ui.bookmark_panel import BookmarkPanel
            self.bookmark_panel = BookmarkPanel(self)
        return self.bookmark_panel

    def toggle_bookmarks(self, visible):
        if visible:
            self.get_bookmark_panel().show_panel()
        elif self.bookmark_panel is not None:
            self.bookmark_panel.hide()

    def get_puzzle_panel(self):
        if self.puzzle_panel is None:
            from otb_chess.ui.puzzle_panel import PuzzlePanel
            self.puzzle_panel = PuzzlePanel(self)
        return self.puzzle_panel

    def toggle_puzzles(self, visible):
        if visible:
            panel = self.get_puzzle_panel()
            panel.show_panel()
            if self.puzzle_session is None:
                panel.load_current()
        else:
            self.puzzle_session = None
            self.game.sync_hustler_mode()
            if self.puzzle_panel is not None:
                self.puzzle_panel.hide()
            self.board_widget.update()

    def open_puzzle_category(self, category: str):
        self.puzzles_action.setChecked(True)
        panel = self.get_puzzle_panel()
        panel.show_panel()
        panel.set_category(category)

    def load_puzzle(self, puzzle) -> bool:
        if self.game.online_session is not None and self.game.online_session.active:
            QMessageBox.information(
                self,
                "Online Game Active",
                "Finish or resign the active Lichess game before starting a puzzle.",
            )
            return False
        if self.game.engine_enabled:
            self.game.engine_enabled = False
        from otb_chess.core.documents import read_fen
        from otb_chess.services.puzzles import PuzzleSession
        self._puzzle_solution_seq += 1
        self.game.hint_squares = ()
        board = read_fen(puzzle.fen)
        self.game.load_document(board, None)
        if hasattr(self, "disable_ranked_play"):
            self.disable_ranked_play()
        self.game.paused = True
        self.puzzle_session = PuzzleSession(puzzle)
        self.game.sync_hustler_mode()
        self.game.result_text = f"Puzzle: {puzzle.title}"
        self.statusBar().showMessage(puzzle.prompt_text)
        self.board_widget.update()
        return True

    def show_puzzle_hint(self) -> bool:
        session = self.puzzle_session
        if session is None or session.solved:
            return False
        expected = session.expected_uci
        if not expected:
            return False
        try:
            mv = self.game.position.parse_uci(expected)
        except ValueError:
            return False
        session.hint_used = True
        self.game.hint_squares = (mv.from_square, mv.to_square)
        self.board_widget.update()
        return True

    def play_puzzle_solution(self) -> bool:
        session = self.puzzle_session
        if session is None:
            return False
        remaining = list(session.puzzle.solution_uci[session.ply_index:])
        if not remaining:
            return False
        self._puzzle_solution_seq += 1
        seq = self._puzzle_solution_seq
        self.game.hint_squares = ()
        session.solved = True
        self._step_puzzle_solution(remaining, seq, session)
        return True

    def _step_puzzle_solution(self, moves_left: list[str], seq: int, session):
        if self.closing or seq != self._puzzle_solution_seq or self.puzzle_session is not session:
            return
        if not moves_left:
            return
        uci = moves_left[0]
        try:
            mv = self.game.position.parse_uci(uci)
        except ValueError:
            return
        self.game.try_move(mv.from_square, mv.to_square, is_remote=True, promotion=mv.promotion)
        session.ply_index += 1
        self.board_widget.update()
        if len(moves_left) > 1:
            QTimer.singleShot(600, lambda: self._step_puzzle_solution(moves_left[1:], seq, session))

    def on_puzzle_move(self, uci_move: str | None):
        session = self.puzzle_session
        if session is None or not uci_move:
            return
        status, reply_uci = session.evaluate_player_move(self.game.position, uci_move)
        if status == "solved":
            if self.puzzle_panel is not None:
                self.puzzle_panel.notify_solved(session.puzzle)
            self.statusBar().showMessage(f"Solved: {session.puzzle.title}")
            return
        if status == "continue" and reply_uci:
            if self.puzzle_panel is not None:
                self.puzzle_panel.set_status("Good move! Opponent replying…", color="#80bfab")
            QTimer.singleShot(250, lambda r=reply_uci, s=session: self._play_puzzle_reply(r, s))
            return
        if self.puzzle_panel is not None:
            self.puzzle_panel.set_status("Not the winning move — try again.", color="#e36d65")
        QTimer.singleShot(250, lambda s=session: self._undo_wrong_puzzle_move(s))

    def _play_puzzle_reply(self, reply_uci: str, session):
        if self.puzzle_session is not session or self.closing:
            return
        try:
            mv = self.game.position.parse_uci(reply_uci)
        except ValueError:
            return
        self.game.try_move(mv.from_square, mv.to_square, is_remote=True, promotion=mv.promotion)
        if self.puzzle_panel is not None:
            self.puzzle_panel.set_status("Your turn — find the next move.", color="#9ba8b8")
        self.board_widget.update()

    def _undo_wrong_puzzle_move(self, session):
        if self.puzzle_session is not session or self.closing:
            return
        self.game.undo()
        self.board_widget.update()

    def on_puzzle_panel_closed(self):
        self._puzzle_solution_seq += 1
        self.game.hint_squares = ()
        self.puzzle_session = None
        self.game.sync_hustler_mode()
        if hasattr(self, "puzzles_action"):
            self.puzzles_action.setChecked(False)
        self.board_widget.update()

    def reset_board_and_clocks(self):
        if self.bookmark_pending is not None or self.new_game_pending:
            return
        node = self.last_selected_bookmark
        if node is not None and node.get("id") and self.bookmark_panel is not None:
            try:
                node = self.bookmark_panel.actions.collection.get(node["id"])
            except KeyError:
                node = None
        if node is None:
            from otb_chess.bookmarks import capture_position
            node = {"type": "bookmark", "name": "Initial position",
                    "position": capture_position(chess.Board()), "facing": self.game.board_facing}
        self.open_bookmark(node, reset_clocks=True,
                           facing_override=self.game.board_facing,
                           preserve_ranked=False)

    def open_bookmark(self, node, *, reset_clocks=False, facing_override=None, preserve_ranked=False):
        from otb_chess.services.bookmark_actions import validate_restore
        try:
            validate_restore(node)
            if self.bookmark_pending is not None:
                raise ValueError("A bookmark is already opening.")
        except (ValueError, KeyError, TypeError) as exc:
            QMessageBox.warning(self, "Bookmarks", str(exc))
            return
        g = self.game
        g.update_clock()
        g.clock_paused = True
        self.new_game_pending = False
        self.pending_continue_position = False
        self.pending_difficulty = None
        self.bookmark_pending = {"node": deepcopy(node), "analysis": g.analysis_enabled,
                                 "stage": "waiting", "reset_clocks": reset_clocks,
                                 "facing_override": facing_override,
                                 "preserve_ranked": bool(preserve_ranked)}
        g.analysis_enabled = False
        g.result_text = "Opening bookmark — clocks paused"
        self.board_widget.setEnabled(False)
        self.sidebar.setEnabled(False)
        self.menuBar().setEnabled(False)
        self.advance_bookmark_restore()

    def advance_bookmark_restore(self):
        pending = self.bookmark_pending
        g = self.game
        if pending["stage"] == "waiting":
            # Drain existing workers before discarding their results. No position
            # from an old search can arrive after the new board is installed.
            if g.engine_manager.thinking or g.analysis_busy:
                g.engine_manager.stop_search()
            if g.engine_loading or g.engine_manager.thinking or g.analysis_busy:
                return
            g.engine_load_result = None
            g.pending_engine_move = g.pending_engine_position = g.pending_engine_error = None
            g.engine_output = None
        try:
            from otb_chess.services.bookmark_actions import restore_bookmark
            self.board_widget.makeCurrent()
            restore_node = deepcopy(pending["node"])
            if pending["facing_override"] is not None:
                restore_node["facing"] = pending["facing_override"]
            restore_bookmark(g, restore_node, preserve_ranked=pending.get("preserve_ranked", False))
            if not pending.get("preserve_ranked", False) and hasattr(self, "disable_ranked_play"):
                if self.disable_ranked_play():
                    pending["analysis"] = g.analysis_enabled
            if pending.get("reset_clocks"):
                g.reset_clock()
                g.active_clock_color = g.board.turn
                g.clock_paused = True
                g.result_text = "Reset to " + pending["node"]["name"] + " — clocks paused"
            self.last_selected_bookmark = deepcopy(pending["node"])
            self.last_fen = self.last_output = self.last_search = None
            self.engine_line.clear()
            self.refresh_moves()
            self.refresh_difficulty_actions()
            self.black_clock.refresh(g)
            self.white_clock.refresh(g)
            has_moves = bool(g.history_board().move_stack)
            self.play_button.setText(
                ("Resume game" if has_moves else "Start game") if g.clocks_disabled
                else ("Resume clock" if has_moves else "Start clock")
            )
            self._last_play_button_state = None
            if hasattr(self, "refresh_clock_summary"):
                self.refresh_clock_summary()
            else:
                self.clock_summary.setText(f"{g.time_control_var.get()} · {'Manual clock' if g.clock_mode == 'OTB' else 'Automatic clock'}")
            self.statusBar().showMessage(g.result_text)
            self.session.save(g, force=True)
        except Exception as exc:
            QMessageBox.warning(self, "Could not open bookmark", str(exc))
        finally:
            g.clock_paused = True
            g.analysis_enabled = pending["analysis"]
            self.bookmark_pending = None
            self.board_widget.setEnabled(True)
            self.sidebar.setEnabled(True)
            self.menuBar().setEnabled(True)
            self.board_widget.update()
