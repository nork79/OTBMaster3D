"""Lichess authentication, live gameplay stream, chat, and fair-play lock mixin."""

import queue
import threading
import time

from PySide6.QtWidgets import QMessageBox

from otb_chess.chess_backend.position import ChessPosition
from otb_chess.services.settings import TIME_CONTROLS


class LichessController:
    """MainWindow mixin handling Lichess games, streams, chat, and authentication."""

    def open_lichess_login(self):
        from otb_chess.ui.lichess_dialog import LichessLoginDialog
        dialog = LichessLoginDialog(self)
        dialog.exec()
        dialog.deleteLater()
        self.lichess_menu.refresh()

    def open_lichess_challenge(self):
        if not (self.lichess.is_authenticated or self.lichess.token):
            self.open_lichess_login()
            if not (self.lichess.is_authenticated or self.lichess.token):
                return
        from otb_chess.ui.lichess_dialog import LichessChallengeDialog
        dialog = LichessChallengeDialog(self)
        dialog.exec()
        dialog.deleteLater()
        self.lichess_menu.refresh()

    def open_lichess_history(self):
        if self.game.online_session is not None and self.game.online_session.active:
            QMessageBox.information(
                self,
                "Online Game Active",
                "Finish or resign the active Lichess game before loading a historical game.",
            )
            return
        self.open_game_history(initial_tab="lichess")

    def load_lichess_history_game(self, summary, pgn_text: str) -> bool:
        if self.game.online_session is not None and self.game.online_session.active:
            QMessageBox.information(
                self,
                "Online Game Active",
                "Finish or resign the active Lichess game before loading a historical game.",
            )
            return False
        variant_key = str(getattr(summary, "variant", "standard") or "standard").strip()
        is_supported = getattr(summary, "is_supported_variant", variant_key.lower() in ("standard", "fromposition"))
        if not is_supported:
            QMessageBox.warning(
                self,
                "Unsupported Variant",
                f"Lichess variant '{variant_key}' is not supported on the local board. Only standard chess games can be loaded.",
            )
            return False
        text = (pgn_text or "").strip()
        if not text:
            QMessageBox.warning(self, "Lichess Game History", "Selected game has no PGN data available.")
            return False
        loaded = self.import_notation(text, "pgn")
        if loaded:
            self.game._lichess_loaded_game = True
            if hasattr(self, "game_history"):
                self.game_history.save_lichess_summary(
                    summary, text, server_url=self.lichess.server_url
                )
            if self.game._pgn_document is not None:
                from dataclasses import replace
                headers = dict(self.game._pgn_document.headers)
                if not headers.get("White") and getattr(summary, "white_name", ""):
                    headers["White"] = str(summary.white_name)
                if not headers.get("Black") and getattr(summary, "black_name", ""):
                    headers["Black"] = str(summary.black_name)
                if not headers.get("WhiteElo") and getattr(summary, "white_rating", None) is not None:
                    headers["WhiteElo"] = str(summary.white_rating)
                if not headers.get("BlackElo") and getattr(summary, "black_rating", None) is not None:
                    headers["BlackElo"] = str(summary.black_rating)
                self.game._pgn_document = replace(self.game._pgn_document, headers=headers)
            if not getattr(self.game, "ply_clocks", None) and getattr(summary, "ply_clocks", None):
                self.game.ply_clocks = list(summary.ply_clocks)
                self.game.clocks_disabled = False
                self.game.white_time, self.game.black_time = self.game.ply_clocks[-1]
            self.white_clock.refresh(self.game)
            self.black_clock.refresh(self.game)
            if hasattr(self, "local_elo_hud"):
                self.local_elo_hud.refresh(self.game)
            msg = f"Loaded Lichess game: {summary.white_name} vs {summary.black_name} ({summary.result_label})"
            self.game.result_text = msg
            self.statusBar().showMessage(msg)
        return loaded

    def on_lichess_game_matched(self, game_id: str, options, message: str = ""):
        self.lichess_active_game_id = game_id
        g = self.game
        if options is not None:
            if options.preset in TIME_CONTROLS:
                g.time_control_var.set(options.preset)
            else:
                limit_sec, inc_sec = options.resolve_clock()
                g.time_control_var.set("Custom")
                g.custom_initial_var.set(float(limit_sec))
                g.custom_increment_var.set(float(inc_sec))
            g.persist()
        if message:
            g.result_text = message
            self.statusBar().showMessage(message)
        self.start_lichess_game_stream(game_id)

    def start_lichess_game_stream(self, game_id: str):
        gid = (game_id or "").strip()
        if not gid:
            return
        self.lichess_active_game_id = gid

        def worker():
            try:
                for event in self.lichess.iter_game_stream(gid):
                    self.lichess_events.put(("stream_event", gid, event))
                self.lichess_events.put(("stream_closed", gid, None))
            except Exception as exc:
                self.lichess_events.put(("stream_error", gid, str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def submit_lichess_move(self, uci_move: str | None):
        g = self.game
        online = g.online_session
        if online is None or not online.active or not uci_move:
            return
        game_id = online.game_id
        online.move_in_flight = True

        def worker():
            try:
                self.lichess.send_move(game_id, uci_move)
                self.lichess_events.put(("move_sent", game_id, uci_move))
            except Exception as exc:
                self.lichess_events.put(("move_failed", game_id, str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def lichess_game_action(self, action: str, *, confirmed: bool = False):
        g = self.game
        online = g.online_session
        if online is None or not online.active:
            return
        gid = online.game_id
        if action == "resign":
            is_abort = len(g.history_board().move_stack) < 2
            label = "Abort" if is_abort else "Resign"
            if not confirmed and not self.confirm(f"{label} Lichess game", f"{label} the current Lichess game?"):
                return

            def worker():
                try:
                    if is_abort:
                        self.lichess.abort_game(gid)
                    else:
                        self.lichess.resign_game(gid)
                except Exception as exc:
                    self.lichess_events.put(("action_error", gid, str(exc)))

            threading.Thread(target=worker, daemon=True).start()
        elif action == "draw":
            accepting = online.opponent_offered_draw
            g.result_text = "Accepting draw…" if accepting else "Draw offered"

            def worker():
                try:
                    self.lichess.handle_draw_offer(gid, True)
                except Exception as exc:
                    self.lichess_events.put(("action_error", gid, str(exc)))

            threading.Thread(target=worker, daemon=True).start()
        elif action == "takeback":
            accepting = online.opponent_proposed_takeback
            g.result_text = "Accepting takeback…" if accepting else "Takeback requested on Lichess"

            def worker():
                try:
                    self.lichess.handle_takeback_offer(gid, True)
                except Exception as exc:
                    self.lichess_events.put(("action_error", gid, str(exc)))

            threading.Thread(target=worker, daemon=True).start()

    def _enforce_lichess_fair_play_lock(self):
        g = self.game
        if self._pre_lichess_state is None:
            self._pre_lichess_state = {
                "engine_enabled": g.engine_enabled,
                "analysis_enabled": g.analysis_enabled,
                "engine_panel_open": self.engine_toggle.isChecked(),
            }
        g.engine_enabled = False
        g.sync_hustler_mode()
        if hasattr(self, "hustler_mode_action"):
            self.hustler_mode_action.setEnabled(False)
        if hasattr(self, "ranked_play_action"):
            self.ranked_play_action.setEnabled(False)
        g.engine_manager.search_generation += 1
        if g.engine_manager.thinking:
            g.engine_manager.stop_search()
        g.pending_engine_move = g.pending_engine_position = g.pending_engine_error = None
        if g.analysis_enabled:
            g.analysis_enabled = False
            g.analysis_revision += 1
        g.release_analysis_engine(async_close=True)
        self.analysis_action.setChecked(False)
        self.analysis_action.setEnabled(False)
        self.analysis_button.setChecked(False)
        self.analysis_button.setEnabled(False)
        self.analysis_button.setText("Disabled (Online)")
        self.engine_metrics.setText("Engine analysis is disabled during live Lichess play.")
        self.engine_line.clear()
        self._position_engine_score = None
        self._last_position_score = ""
        self.static_evaluation.setText("")
        self.move_list_evaluation.setText("")
        if hasattr(self, "eval_bar_action"):
            self.eval_bar_action.setEnabled(False)
        if hasattr(self, "eval_bar"):
            self.eval_bar.set_evaluation("", "Engine evaluation is disabled during live Lichess games.", facing=g.board_facing)
            self.eval_bar.setVisible(False)
        if self.engine_panel.isVisible():
            self.engine_panel.close()
        self.engine_toggle.setChecked(False)
        if hasattr(self, "evaluation_graph") and self.evaluation_graph.isVisible():
            self.evaluation_graph.close()
        if hasattr(self, "sidebar_tabs"):
            self.sidebar_tabs.setCurrentIndex(0)
            locked_widgets = {
                getattr(self, name, None)
                for name in ("engine_panel", "evaluation_graph", "review_panel")
            }
            for idx in range(self.sidebar_tabs.count()):
                if self.sidebar_tabs.widget(idx) in locked_widgets:
                    self.sidebar_tabs.setTabEnabled(idx, False)
        self._manual_review_signature = None
        if hasattr(self, "refresh_game_review"):
            self.refresh_game_review()

    def get_lichess_chat_dialog(self):
        if self.lichess_chat_dialog is None:
            from otb_chess.ui.lichess_dialog import LichessChatDialog
            self.lichess_chat_dialog = LichessChatDialog(self)
        return self.lichess_chat_dialog

    def open_lichess_chat_window(self, session=None):
        target = session if session is not None else self.game.online_session
        if target is None or not getattr(target, "opponent_is_human", False):
            return
        my_user = (
            self.lichess.account.username
            if self.lichess.account is not None
            else self.game.cfg.get("lichess_username", "")
        )
        dialog = self.get_lichess_chat_dialog()
        dialog.show_for_game(
            target.game_id,
            target.opponent_name,
            my_username=my_user,
            opponent_title=getattr(target, "opponent_title", ""),
            opponent_rating=getattr(target, "opponent_rating", None),
            speed=getattr(target, "speed", "rapid"),
            rated=bool(getattr(target, "rated", False)),
        )
        opp_lookup = (getattr(target, "opponent_id", "") or getattr(target, "opponent_name", "")).strip()
        if opp_lookup:
            cache_key = (target.game_id, opp_lookup.lower())
            cached_dossier = getattr(self, "_lichess_opponent_dossiers", {}).get(cache_key)
            if cached_dossier is not None:
                dialog.set_opponent_dossier(cached_dossier, game_id=target.game_id)
            else:
                self._request_lichess_opponent_dossier(target.game_id, opp_lookup, getattr(target, "speed", "rapid"))

    def _request_lichess_opponent_dossier(self, game_id: str, username: str, perf_key: str):
        gid = (game_id or "").strip()
        opp = (username or "").strip()
        if not gid or not opp:
            return
        in_flight = getattr(self, "_lichess_dossier_in_flight", None)
        if in_flight is None:
            in_flight = set()
            self._lichess_dossier_in_flight = in_flight
        req_key = (gid, opp.lower())
        if req_key in in_flight:
            return
        in_flight.add(req_key)

        def worker():
            dossier = None
            try:
                dossier = self.lichess.fetch_opponent_dossier(opp, perf_key=perf_key)
            except Exception:
                dossier = None
            self.lichess_events.put(("opponent_dossier", gid, (opp.lower(), dossier)))

        threading.Thread(target=worker, daemon=True).start()

    def close_lichess_chat(self):
        if self.lichess_chat_dialog is not None:
            self.lichess_chat_dialog.undock_and_close()

    def send_lichess_chat_message(self, game_id: str, text: str):
        gid = (game_id or "").strip()
        msg = (text or "").strip()
        if not gid or not msg:
            return

        def worker():
            try:
                self.lichess.send_chat_message(gid, msg)
            except Exception as exc:
                self.lichess_events.put(("chat_failed", gid, str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def leave_lichess_game(self):
        self.lichess.stop_game_stream()
        self.lichess_active_game_id = None
        self.close_lichess_chat()
        if self.game.online_session is not None:
            self.game.online_session = None
        self.game._lichess_loaded_game = False
        if hasattr(self, "local_elo_hud"):
            self.local_elo_hud.refresh(self.game)
        self._release_lichess_fair_play_lock()
        if hasattr(self, "refresh_header_controls"):
            self.refresh_header_controls()

    def _release_lichess_fair_play_lock(self):
        saved = self._pre_lichess_state
        self._pre_lichess_state = None
        self.game.sync_hustler_mode()
        if hasattr(self, "hustler_mode_action"):
            self.hustler_mode_action.setEnabled(True)
            self.hustler_mode_action.blockSignals(True)
            self.hustler_mode_action.setChecked(self.game.hustler_mode)
            self.hustler_mode_action.blockSignals(False)
        if hasattr(self, "ranked_play_action"):
            self.ranked_play_action.setEnabled(True)
            self.ranked_play_action.blockSignals(True)
            self.ranked_play_action.setChecked(bool(getattr(self.game, "ranked_play", False)))
            self.ranked_play_action.blockSignals(False)
        self.analysis_action.setEnabled(True)
        self.analysis_button.setEnabled(True)
        self.analysis_button.setText("Stop analysis" if self.game.analysis_enabled else "Start analysis")
        if hasattr(self, "eval_bar_action"):
            self.eval_bar_action.setEnabled(True)
        if hasattr(self, "sidebar_tabs"):
            for idx in range(1, self.sidebar_tabs.count()):
                self.sidebar_tabs.setTabEnabled(idx, True)
        self.apply_visibility()
        if saved is not None:
            self.game.engine_enabled = bool(saved.get("engine_enabled", True))
            if saved.get("analysis_enabled"):
                self.toggle_analysis(True, open_window=False)
        if hasattr(self, "_sync_ranked_fair_play_lock"):
            self._sync_ranked_fair_play_lock()
        self.refresh_position_evaluation()

    def refresh_lichess_post_game_ratings(self, game_id: str):
        gid = (game_id or "").strip()
        session = self.game.online_session
        if not gid or session is None:
            return

        def worker():
            try:
                result = self.lichess.fetch_post_game_ratings(gid, session)
                self.lichess_events.put(("ratings_updated", gid, result))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def process_lichess_events(self):
        while True:
            try:
                kind, gid, payload = self.lichess_events.get_nowait()
            except queue.Empty:
                break
            if kind == "account_refreshed":
                if payload is not None and getattr(self, "game", None) is not None:
                    self.game.cfg["lichess_username"] = payload.username
                if hasattr(self, "local_elo_hud") and getattr(self, "game", None) is not None:
                    self.local_elo_hud.refresh(self.game)
                if hasattr(self, "lichess_menu"):
                    self.lichess_menu.refresh()
                elif hasattr(self, "refresh_header_controls"):
                    self.refresh_header_controls()
                continue
            if self.lichess_active_game_id and gid != self.lichess_active_game_id:
                continue
            if kind == "stream_event":
                self._handle_lichess_stream_event(payload)
            elif kind == "ratings_updated":
                g = self.game
                session = g.online_session
                if session is not None and isinstance(payload, dict):
                    w_new = payload.get("white_rating")
                    w_diff = payload.get("white_diff")
                    b_new = payload.get("black_rating")
                    b_diff = payload.get("black_diff")
                    if isinstance(w_new, int):
                        session.white_rating = w_new
                    if isinstance(w_diff, int):
                        session.white_rating_diff = w_diff
                    if isinstance(b_new, int):
                        session.black_rating = b_new
                    if isinstance(b_diff, int):
                        session.black_rating_diff = b_diff
                    if g._pgn_document is not None:
                        from dataclasses import replace
                        extra_headers = dict(g._pgn_document.headers)
                        if session.white_rating is not None:
                            extra_headers["WhiteElo"] = str(session.white_rating)
                        if session.black_rating is not None:
                            extra_headers["BlackElo"] = str(session.black_rating)
                        g._pgn_document = replace(g._pgn_document, headers=extra_headers)
                    self.white_clock.refresh(g)
                    self.black_clock.refresh(g)
                    if hasattr(self, "local_elo_hud"):
                        self.local_elo_hud.refresh(g)
                if self.lichess.account is not None:
                    self._lichess_account_refresh_stamp = time.monotonic()
                if hasattr(self, "lichess_menu"):
                    self.lichess_menu.refresh()
            elif kind == "move_sent":
                if self.game.online_session is not None:
                    self.game.online_session.move_in_flight = False
            elif kind == "move_failed":
                g = self.game
                if g.online_session is not None:
                    g.online_session.move_in_flight = False
                if g.board.move_stack:
                    g.position.undo()
                    if g.clock_history:
                        g.white_time, g.black_time, g.active_clock_color = g.clock_history.pop()
                    g._truncate_ply_clocks()
                    g.active_clock_color = g.board.turn
                    g.refresh_move_list()
                g.result_text = f"Lichess move rejected: {payload}"
                self.statusBar().showMessage(g.result_text)
            elif kind == "stream_closed":
                g = self.game
                session = g.online_session
                if session is not None and session.active:
                    ending = g.position.termination()
                    if ending is not None or g.game_over:
                        session.status = "finished"
                        g.game_started = False
                        g.game_over = True
                        if ending is not None and not g.result_text:
                            g.result_text = ending.reason
                        self._release_lichess_fair_play_lock()
                        if hasattr(self, "lichess_menu"):
                            self.lichess_menu.refresh()
            elif kind in ("stream_error", "action_error"):
                g = self.game
                g.result_text = str(payload)
                self.statusBar().showMessage(g.result_text)
                if kind == "stream_error" and g.online_session is not None and g.online_session.active:
                    if g.position.termination() is not None or g.game_over:
                        g.online_session.status = "finished"
                        g.game_started = False
                        g.game_over = True
                        self._release_lichess_fair_play_lock()
                        if hasattr(self, "lichess_menu"):
                            self.lichess_menu.refresh()
            elif kind == "chat_failed":
                if self.lichess_chat_dialog is not None:
                    self.lichess_chat_dialog.set_error(str(payload))
            elif kind == "opponent_dossier":
                opp_key, dossier = payload if isinstance(payload, tuple) and len(payload) == 2 else ("", payload)
                cache_key = (gid, opp_key)
                in_flight = getattr(self, "_lichess_dossier_in_flight", None)
                if isinstance(in_flight, set):
                    in_flight.discard(cache_key)
                if dossier is not None and opp_key:
                    cache = getattr(self, "_lichess_opponent_dossiers", None)
                    if cache is None:
                        cache = {}
                        self._lichess_opponent_dossiers = cache
                    cache[cache_key] = dossier
                if self.lichess_chat_dialog is not None:
                    self.lichess_chat_dialog.set_opponent_dossier(dossier, game_id=gid)

    def _handle_lichess_stream_event(self, event: dict):
        from datetime import date
        from otb_chess.services.lichess import LichessGameSession, format_lichess_termination
        g = self.game
        etype = event.get("type")
        if etype == "gameFull":
            my_user = (
                self.lichess.account.username
                if self.lichess.account is not None
                else g.cfg.get("lichess_username", "")
            )
            session = LichessGameSession.from_game_full(event, my_username=my_user)
            g.online_session = session
            g._lichess_loaded_game = False
            self._enforce_lichess_fair_play_lock()

            g.end_variation(resume=False)
            g.return_to_live()
            initial_fen = None if session.initial_fen in ("", "startpos") else session.initial_fen
            starting_position = ChessPosition(initial_fen) if initial_fen else ChessPosition()
            g.board = starting_position.legacy_board
            g._review_live = g._pgn_document = g._declared_result = None
            g.clear_analysis_variations()
            g.clock_history.clear()
            g.selected = g.drag_piece = g.drag_world = None
            g.premove = None
            g.move_animation = None

            clock_cfg = event.get("clock") or {}
            initial_ms = clock_cfg.get("initial")
            inc_ms = clock_cfg.get("increment")
            if isinstance(initial_ms, (int, float)):
                g.white_time = g.black_time = float(initial_ms) / 1000.0
                g.clocks_disabled = False
            g.ply_clocks = [(float(g.white_time), float(g.black_time))]
            if isinstance(inc_ms, (int, float)):
                g.increment = float(inc_ms) / 1000.0

            g.clock_mode = "Online"
            g.clock_paused = False
            g.awaiting_clock_press = False
            g.awaiting_clock_color = None
            g.active_clock_color = g.board.turn
            g.last_clock_tick = time.perf_counter()
            g.game_started = True
            g.game_over = False

            if session.my_color is not None:
                g.set_board_facing("white" if session.my_color else "black")

            details = {
                "Event": f"Lichess {'Rated' if session.rated else 'Casual'} {session.speed.capitalize()}",
                "Site": f"{self.lichess.server_url}/{session.game_id}",
                "Date": date.today().strftime("%Y.%m.%d"),
                "White": session.white_name,
                "Black": session.black_name,
                "Round": "?",
            }
            g.set_game_details(details)
            if g._pgn_document is not None:
                from dataclasses import replace
                extra_headers = dict(g._pgn_document.headers)
                if session.white_rating is not None:
                    extra_headers["WhiteElo"] = str(session.white_rating)
                if session.black_rating is not None:
                    extra_headers["BlackElo"] = str(session.black_rating)
                g._pgn_document = replace(g._pgn_document, headers=extra_headers)

            g.play_game_sound(g.sound_game_start)
            side_name = "White" if session.my_color else "Black"
            opponent = session.black_name if session.my_color else session.white_name
            g.result_text = f"Lichess game vs {opponent} ({side_name})"
            state = event.get("state")
            if isinstance(state, dict):
                self._apply_lichess_game_state(state, initial_sync=True)
            g.refresh_move_list()
            self.white_clock.refresh(g)
            self.black_clock.refresh(g)
            if hasattr(self, "local_elo_hud"):
                self.local_elo_hud.refresh(g)
            self.refresh_game_actions()
            if hasattr(self, "refresh_header_controls"):
                self.refresh_header_controls()
            if session.active and session.opponent_is_human:
                self.open_lichess_chat_window(session)
            else:
                self.close_lichess_chat()
        elif etype == "gameState":
            self._apply_lichess_game_state(event, initial_sync=False)
        elif etype == "chatLine":
            room = str(event.get("room") or "player").strip().lower()
            session = g.online_session
            if room == "player" and session is not None and session.opponent_is_human:
                username = str(event.get("username") or "").strip()
                text = str(event.get("text") or "").strip()
                if text and self.lichess_chat_dialog is not None:
                    self.lichess_chat_dialog.append_stream_message(username, text)
        elif etype == "opponentGone":
            if event.get("gone"):
                secs = event.get("claimWinInSeconds")
                suffix = f" (claim win in {secs}s)" if isinstance(secs, int) else ""
                g.result_text = f"Opponent disconnected from Lichess{suffix}."
            else:
                g.result_text = "Opponent reconnected."

    def _apply_lichess_game_state(self, state: dict, *, initial_sync: bool = False):
        from otb_chess.services.lichess import format_lichess_termination
        g = self.game
        session = g.online_session
        if session is None:
            return
        was_over = g.game_over
        g.return_to_live()
        moves_str = str(state.get("moves") or "").strip()
        server_moves = moves_str.split() if moves_str else []
        local_moves = [g.position.uci(m) for m in g.position.moves]

        # Reconcile takebacks or divergence if server moves do not start with local moves
        while local_moves and (
            len(local_moves) > len(server_moves)
            or server_moves[: len(local_moves)] != local_moves
        ):
            g.position.undo()
            local_moves.pop()
            g._declared_result = None
        g._truncate_ply_clocks()

        # Apply any new moves from server
        new_moves = server_moves[len(local_moves):]
        for idx, uci_text in enumerate(new_moves):
            try:
                mv = g.position.parse_uci(uci_text)
            except Exception:
                break
            animate_this = not initial_sync and idx == len(new_moves) - 1
            saved_anim = g.move_animation_ms
            if not animate_this:
                g.move_animation_ms = 0
            try:
                g.try_move(mv.from_square, mv.to_square, is_engine=False, promotion=mv.promotion, is_remote=True)
            finally:
                g.move_animation_ms = saved_anim

        session.move_in_flight = False
        wtime = state.get("wtime")
        btime = state.get("btime")
        winc = state.get("winc")
        binc = state.get("binc")
        if isinstance(wtime, (int, float)):
            g.white_time = max(0.0, float(wtime) / 1000.0)
        if isinstance(btime, (int, float)):
            g.black_time = max(0.0, float(btime) / 1000.0)
        if isinstance(winc, (int, float)):
            g.increment = float(winc) / 1000.0
        elif isinstance(binc, (int, float)):
            g.increment = float(binc) / 1000.0
        g.active_clock_color = g.board.turn
        g.last_clock_tick = time.perf_counter()
        g._record_ply_clock()

        session.wdraw = bool(state.get("wdraw", False))
        session.bdraw = bool(state.get("bdraw", False))
        session.wtakeback = bool(state.get("wtakeback", False))
        session.btakeback = bool(state.get("btakeback", False))
        session.status = str(state.get("status") or "started")
        session.winner = state.get("winner")

        if session.opponent_offered_draw and session.active:
            g.result_text = "Opponent offered a draw — click '=' to accept."
        elif session.opponent_proposed_takeback and session.active:
            g.result_text = "Opponent requested a takeback — click '−' to accept."

        if not session.active:
            g.premove = None
            g.game_started = False
            g.game_over = True
            g.awaiting_clock_press = False
            g.awaiting_clock_color = None
            reason, pgn_result = format_lichess_termination(session.status, session.winner)
            g.result_text = reason
            g._declared_result = None if pgn_result == "*" else pgn_result
            if not was_over:
                g.play_game_sound(g.sound_game_end)
            if session.rated and session.status != "aborted" and not session.ratings_refreshed:
                session.ratings_refreshed = True
                self.refresh_lichess_post_game_ratings(session.game_id)
            self._release_lichess_fair_play_lock()
            self.session.save(g, force=True)
            if hasattr(self, "lichess_menu"):
                self.lichess_menu.refresh()
        elif g.premove is not None and g.human_can_move():
            g.try_apply_premove()

        g.refresh_move_list()
        self.white_clock.refresh(g)
        self.black_clock.refresh(g)
        self.refresh_game_actions()

    def on_lichess_auth_changed(self, message=""):
        if self.lichess.account is not None:
            self._lichess_account_refresh_stamp = time.monotonic()
        if message:
            self.game.result_text = message
            self.statusBar().showMessage(message)
        if hasattr(self, "local_elo_hud") and getattr(self, "game", None) is not None:
            self.local_elo_hud.refresh(self.game)
        if hasattr(self, "lichess_menu"):
            self.lichess_menu.refresh()

    def refresh_lichess_account(self, *, silent: bool = True, min_interval: float = 0.0):
        if not self.lichess.token or self.lichess_verifying or self._lichess_account_refreshing:
            return
        now = time.monotonic()
        if min_interval > 0.0 and (now - self._lichess_account_refresh_stamp) < min_interval:
            return
        self._lichess_account_refreshing = True
        self._lichess_account_refresh_stamp = now
        expected_token = self.lichess.token

        def worker():
            try:
                account = self.lichess.refresh_account(expected_token=expected_token, persist=True)
                if account is not None:
                    self.lichess_events.put(("account_refreshed", "", account))
            except Exception as exc:
                if not silent:
                    self.lichess_events.put(("action_error", "", str(exc)))
            finally:
                self._lichess_account_refreshing = False

        threading.Thread(target=worker, daemon=True).start()

    def apply_lichess_login_parameters(self, params):
        try:
            url = params.normalized_url()
            cid = params.normalized_client_id()
        except ValueError as exc:
            self.game.result_text = str(exc)
            return False
        self.lichess.server_url = url
        self.lichess.client_id = cid
        self.game.cfg["lichess_url"] = url
        self.game.cfg["lichess_client_id"] = cid
        if params.username.strip():
            self.game.cfg["lichess_username"] = params.username.strip()
        if params.normalized_token():
            self.lichess.token = params.normalized_token()
            self.lichess.account = None
            from otb_chess.services.lichess import save_stored_auth
            save_stored_auth(self.lichess.token, None, url, cid)
            self.verify_lichess_session(expected_username=params.username.strip())
        self.game.persist()
        if hasattr(self, "local_elo_hud") and getattr(self, "game", None) is not None:
            self.local_elo_hud.refresh(self.game)
        if hasattr(self, "lichess_menu"):
            self.lichess_menu.refresh()
        return True

    def verify_lichess_session(self, expected_username=""):
        if self.lichess_verifying or not self.lichess.token:
            return
        self.lichess_verifying = True
        self.game.result_text = "Verifying Lichess connection…"
        from otb_chess.services.lichess import LichessLoginParameters
        params = LichessLoginParameters(
            server_url=self.lichess.server_url,
            client_id=self.lichess.client_id,
            token=self.lichess.token,
            username=expected_username or self.game.cfg.get("lichess_username", ""),
        )

        def worker():
            try:
                account = self.lichess.login_with_parameters(params, persist=True)
                self.lichess_verify_result = (True, f"Signed in to Lichess as {account.display_name}.")
            except Exception as exc:
                self.lichess_verify_result = (False, str(exc))
            finally:
                self.lichess_verifying = False

        threading.Thread(target=worker, daemon=True).start()

    def logout_lichess(self):
        self.lichess.logout()
        self.game.cfg["lichess_username"] = ""
        self.game.persist()
        self.on_lichess_auth_changed("Logged out of Lichess.")
