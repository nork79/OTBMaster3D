"""Move list navigation, engine analysis, post-game review, and board info mixin."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTableWidgetItem

from otb_chess.chess_backend import notation, rules as chess
from otb_chess.chess_backend.position import ChessPosition
from otb_chess.core.evaluation import evaluate_position
from otb_chess.core.move_classification import classify_move, is_piece_sacrifice
from otb_chess.engine_state import EngineScore
from otb_chess.services.settings import APP_DIR
from otb_chess.ui.engine_analysis import MoveVariationsDialog
from otb_chess.ui.interface_themes import THEMES


class AnalysisController:
    """MainWindow mixin handling move history display, Stockfish review, and analysis UI."""

    def open_evaluation_graph(self):
        if self.game.online_session is not None and self.game.online_session.active:
            self.game.result_text = "Evaluation graph is disabled during an active Lichess game."
            return
        from otb_chess.ui.evaluation_graph import EvaluationGraph
        if not hasattr(self, "evaluation_graph"):
            self.evaluation_graph = EvaluationGraph(self)
        else:
            self.evaluation_graph.refresh()
        self.evaluation_graph.show()
        self.evaluation_graph.raise_()
        self.evaluation_graph.activateWindow()

    def navigate_history(self, step):
        cur_moves = self.game.position.moves
        hist_moves = self.game.history_position().moves
        diverged = self.game._review_live is not None and (
            len(cur_moves) > len(hist_moves) or hist_moves[:len(cur_moves)] != cur_moves
        )
        end = len(hist_moves)
        if diverged:
            common = 0
            while common < len(cur_moves) and common < end and cur_moves[common] == hist_moves[common]:
                common += 1
            current = common
        else:
            current = len(cur_moves)
        target = {"<<": 0, "<": max(0, current - 1), ">": min(end, current + 1), ">>": end}[step]
        self.game.navigate_to_ply(target)
        self.refresh_position_evaluation()
        self.refresh_navigation()
        self.board_widget.update()

    def open_move_variations(self, row, column):
        if column not in (1, 2):
            return
        item = self.moves.item(row, column)
        ply = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if ply is None:
            return
        g = self.game
        if g.online_session is not None and g.online_session.active:
            g.result_text = "Engine analysis is disabled during live Lichess play."
            return
        target_ply = max(0, ply - 1)
        if not g.navigate_to_ply(target_ply):
            self.statusBar().showMessage("Pause the clock to inspect move variations.")
            return
        history = g.history_position()
        pos_before = history.at_ply(ply - 1)
        san_text = notation.san(pos_before.legacy_board.fen(), chess.owned_move(history.moves[ply - 1]))
        move_label = (f"{pos_before.fullmove_number}. {san_text}" if pos_before.turn
                      else f"{pos_before.fullmove_number}... {san_text}")
        self.refresh_position_evaluation()
        self.refresh_navigation()
        self.board_widget.update()
        if self.move_variations_dialog is None:
            self.move_variations_dialog = MoveVariationsDialog(self)
        was_visible = self.move_variations_dialog.isVisible()
        self.move_variations_dialog.open_for_move(ply, move_label, mode="before")
        if not was_visible:
            self.move_variations_dialog.position_to_right()
        self.move_variations_dialog.show()
        self.move_variations_dialog.raise_()
        self.move_variations_dialog.activateWindow()
        g.request_move_variations()

    @staticmethod
    def _board_position_key(board):
        stack = getattr(board, "move_stack", ())
        return (
            id(board),
            len(stack),
            stack[-1] if stack else None,
            board.fen() if not stack and hasattr(board, "fen") else None,
        )

    def _evaluation_ui_visible(self) -> bool:
        return bool(
            (hasattr(self, "eval_bar_action") and self.eval_bar_action.isChecked())
            or (hasattr(self, "static_evaluation_action") and self.static_evaluation_action.isChecked())
            or (hasattr(self, "engine_panel") and self.engine_panel.isVisible())
            or (hasattr(self, "evaluation_graph") and self.evaluation_graph.isVisible())
        )

    def refresh_navigation(self):
        g = self.game
        cur_moves = g.position.moves
        hist_moves = g.history_position().moves
        diverged = g._review_live is not None and (
            len(cur_moves) > len(hist_moves) or hist_moves[:len(cur_moves)] != cur_moves
        )
        current = len(cur_moves)
        end = len(hist_moves)
        setup_enabled = not (g.engine_loading or self.new_game_pending)
        allowed = not (g.game_started and not g.game_over and not g.clock_paused and current)
        back_enabled = allowed and (current > 0 or diverged)
        fwd_enabled = allowed and (current < end or diverged)
        nav_state = (setup_enabled, back_enabled, fwd_enabled)
        if getattr(self, "_last_navigation_state", None) == nav_state:
            return
        self._last_navigation_state = nav_state
        self.setup_position_action.setEnabled(setup_enabled)
        for symbol in ("<<", "<"):
            self.move_navigation[symbol].setEnabled(back_enabled)
        for symbol in (">", ">>"):
            self.move_navigation[symbol].setEnabled(fwd_enabled)

    @staticmethod
    def _format_engine_score(score):
        if score.mate is not None:
            return f"Mate {score.mate:+d}"
        return f"{score.centipawns / 100:+.2f}"

    def _record_stockfish_score(self, key, score, depth=None, best_move=None,
                                second_best_score=None, has_multipv=False):
        if score is None or (score.mate is None and score.centipawns is None):
            return False
        depth_val = depth or 0
        existing = self._stockfish_scores.get(key)
        if existing is not None and existing[1] > depth_val:
            changed = False
            if second_best_score is not None and key not in self._stockfish_second_scores:
                self._stockfish_second_scores[key] = second_best_score
                changed = True
            if best_move is not None and key not in self._stockfish_best_moves:
                self._stockfish_best_moves[key] = best_move
                changed = True
            if has_multipv:
                self._stockfish_multipv_keys.add(key)
            return changed
        if len(self._stockfish_scores) >= 2000 and key not in self._stockfish_scores:
            self._stockfish_scores.clear()
            self._stockfish_best_moves.clear()
            self._stockfish_second_scores.clear()
            self._stockfish_multipv_keys.clear()
        self._stockfish_scores[key] = (score, depth_val)
        if best_move is not None:
            self._stockfish_best_moves[key] = best_move
        if second_best_score is not None:
            self._stockfish_second_scores[key] = second_best_score
        if has_multipv:
            self._stockfish_multipv_keys.add(key)
        self._stockfish_scores_version += 1
        return True

    def request_game_evaluation(self):
        if self.game.online_session is not None and self.game.online_session.active:
            return
        history_board = self.game.history_board()
        root_fen = history_board.root().fen()
        move_ucis = tuple(move.uci() for move in history_board.move_stack)
        signature = (root_fen, move_ucis)
        if signature == self._game_review_signature:
            return
        self._game_review_signature = signature
        self._game_review_error = None
        pos = ChessPosition(root_fen)
        items = []
        for index in range(len(history_board.move_stack) + 1):
            board = pos.legacy_board
            history = pos.history()
            key = (history.root_fen, history.moves)
            if not evaluate_position(board).result and (
                key not in self._stockfish_scores
                or (self.game.game_over and key not in self._stockfish_multipv_keys)
            ):
                items.append((key, history))
            if index < len(history_board.move_stack):
                pos.apply(chess.owned_move(history_board.move_stack[index]))
        if items:
            self.game.game_review_evaluator.request_game(signature, items)

    def refresh_position_evaluation(self):
        if self.game.online_session is not None and self.game.online_session.active:
            self.static_evaluation.setText("")
            self.move_list_evaluation.setText("")
            self.static_evaluation.setToolTip("Engine evaluation is disabled during live Lichess games.")
            self.move_list_evaluation.setToolTip("Engine evaluation is disabled during live Lichess games.")
            if hasattr(self, "eval_bar"):
                self.eval_bar.set_evaluation("", "Engine evaluation is disabled during live Lichess games.", facing=self.game.board_facing)
                self.eval_bar.setVisible(False)
            return
        history = self.game.position.history()
        cache_key = (history.root_fen, history.moves)
        cached_graph = self._stockfish_scores.get(cache_key)
        result = evaluate_position(self.game.board).result
        token = self.game.analysis_position_token()
        ui_visible = self._evaluation_ui_visible()
        if token != getattr(self, "_position_evaluation_token", None):
            if cached_graph is None and not result:
                if ui_visible:
                    self._position_evaluation_token = token
                    self._position_evaluation_error = None
                    self.game.position_evaluator.request(history, token)
                else:
                    self._position_evaluation_token = None
                    self._position_evaluation_error = None
            else:
                self._position_evaluation_token = token
                self._position_evaluation_error = None
        cached = getattr(self, "_position_engine_score", None)
        if result:
            text = result
            tooltip = "Result of the current position."
        elif cached_graph is not None:
            text = self._format_engine_score(cached_graph[0])
            self._last_position_score = text
            self._position_engine_score = (token, text)
            tooltip = "Stockfish analysis of the current position. Positive values favour White."
        elif cached is not None and cached[0] == token:
            text = cached[1]
            self._last_position_score = text
            tooltip = "Stockfish analysis of the current position. Positive values favour White."
        else:
            self._position_engine_score = None
            text = getattr(self, "_last_position_score", "")
            tooltip = self._position_evaluation_error or "Stockfish searches each new position for two seconds."
        self.static_evaluation.setText(text)
        self.move_list_evaluation.setText(text)
        self.static_evaluation.setToolTip(tooltip)
        self.move_list_evaluation.setToolTip(tooltip)
        if hasattr(self, "eval_bar"):
            self.eval_bar.set_evaluation(text, tooltip, facing=self.game.board_facing)
            if hasattr(self, "eval_bar_action"):
                self.eval_bar.setVisible(self.eval_bar_action.isChecked())

    def poll_position_evaluation(self):
        if self.game.online_session is not None and self.game.online_session.active:
            return
        graph_visible = hasattr(self, "evaluation_graph") and self.evaluation_graph.isVisible()
        if graph_visible or (self.game.game_over and self.game.history_board().move_stack):
            self.request_game_evaluation()
        scores_updated = False
        for sig, key, info, error in self.game.game_review_evaluator.poll_all():
            if sig == self._game_review_signature:
                if not error and info is not None and info.score is not None:
                    best_move = info.pv[0] if info.pv else None
                    if self._record_stockfish_score(
                        key, info.score, info.depth, best_move=best_move,
                        second_best_score=info.second_best_score, has_multipv=True,
                    ):
                        scores_updated = True
                elif error and self._game_review_error != error:
                    self._game_review_error = error
                    scores_updated = True
        token = self.game.analysis_position_token()
        if token != getattr(self, "_position_evaluation_token", None) and self._evaluation_ui_visible():
            self.refresh_position_evaluation()
        result = self.game.position_evaluator.poll()
        if result is not None and result[0] == token:
            _, info, error = result
            self._position_evaluation_error = error
            cached = getattr(self, "_position_engine_score", None)
            if not error and info is not None and info.score is not None:
                history = self.game.position.history()
                best_move = info.pv[0] if info.pv else None
                if self._record_stockfish_score((history.root_fen, history.moves), info.score, info.depth, best_move=best_move):
                    scores_updated = True
                if cached is None or cached[0] != token:
                    text = self._format_engine_score(info.score)
                    self._position_engine_score = (token, text)
            if scores_updated and self.game.game_over:
                self.refresh_moves()
            else:
                self.refresh_position_evaluation()
        elif scores_updated:
            if self.game.game_over:
                self.refresh_moves()
            else:
                self.refresh_position_evaluation()
        if scores_updated and graph_visible:
            self.evaluation_graph.refresh()

    def _ply_eval_score(self, pos, key, *, allow_static_fallback: bool):
        static_eval = evaluate_position(pos.legacy_board)
        if static_eval.result:
            if pos.is_checkmate():
                return EngineScore(mate=-1 if pos.turn == chess.WHITE else 1)
            return EngineScore(centipawns=0)
        cached = self._stockfish_scores.get(key)
        if cached is not None:
            return cached[0]
        if allow_static_fallback:
            return EngineScore(centipawns=static_eval.centipawns or 0)
        return None

    def refresh_moves(self):
        self.refresh_position_evaluation()
        self.refresh_navigation()
        if hasattr(self, "white_clock") and hasattr(self, "black_clock"):
            self.white_clock.refresh(self.game)
            self.black_clock.refresh(self.game)
        history = self.game.history_board()
        root_fen = history.root().fen()
        pos = ChessPosition(root_fen)
        cur_moves = self.game.position.moves
        hist_moves = self.game.history_position().moves
        diverged = self.game._review_live is not None and (
            len(cur_moves) > len(hist_moves) or hist_moves[:len(cur_moves)] != cur_moves
        )
        active_ply = None if diverged else len(cur_moves)
        palette = THEMES.get(self.interface_theme, THEMES["Blue"])
        online_active = self.game.online_session is not None and self.game.online_session.active
        annotate = bool(self.game.game_over and not online_active)
        fallback = bool(self._game_review_error)
        is_standard_root = False
        book_prefixes = frozenset()
        if annotate:
            from otb_chess.chess_backend.openings import opening_prefixes
            is_standard_root = (root_fen.split()[:4] == ChessPosition().legacy_board.fen().split()[:4])
            if is_standard_root:
                book_prefixes = opening_prefixes(str(APP_DIR / "books" / "sources"))
        starts_black = bool(history.move_stack) and pos.legacy_board.turn == chess.BLACK
        needed_rows = ((len(history.move_stack) + (2 if starts_black else 1)) // 2) if history.move_stack else 0
        if self.moves.rowCount() != needed_rows:
            self.moves.setRowCount(needed_rows)
        current = None
        active_row = None
        active_best_arrow = None
        last_column = None
        san_history = []
        prev_move = None
        prev_was_capture = False
        row = -1
        for ply, move in enumerate(history.move_stack, 1):
            board = pos.legacy_board
            mover = board.turn
            if row < 0 or mover == chess.WHITE:
                row += 1
                num_item = self.moves.item(row, 0)
                if num_item is None:
                    num_item = QTableWidgetItem()
                    self.moves.setItem(row, 0, num_item)
                num_item.setText(str(board.fullmove_number))
                num_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                num_item.setData(Qt.ItemDataRole.BackgroundRole, None)
                num_item.setForeground(QColor(palette["muted"]))
                num_font = num_item.font()
                num_font.setBold(False)
                num_item.setFont(num_font)
            column = 1 if mover == chess.WHITE else 2
            last_column = column
            owned_mv = chess.owned_move(move)
            san_text = notation.san(board.fen(), owned_mv)
            classification = None
            best_san = ""
            best_move_candidate = None
            if annotate:
                before_key = (root_fen, pos.moves)
                before_score = self._ply_eval_score(pos, before_key, allow_static_fallback=fallback)
                best_move = self._stockfish_best_moves.get(before_key)
                second_best_score = self._stockfish_second_scores.get(before_key)
                board_before = pos.copy().legacy_board
                legal_move_count = board_before.legal_moves.count()
                is_recapture = prev_was_capture and prev_move is not None and owned_mv.to_square == prev_move.to_square
                san_history.append(san_text)
                is_book = is_standard_root and tuple(san_history) in book_prefixes
                details = pos.move_details(owned_mv)
                if best_move is not None and best_move != owned_mv and pos.is_legal(best_move):
                    best_san = notation.san(board.fen(), best_move)
                    best_move_candidate = (best_move.from_square, best_move.to_square)
                pos.apply(owned_mv)
                after_key = (root_fen, pos.moves)
                after_score = self._ply_eval_score(pos, after_key, allow_static_fallback=fallback)
                sacrificed = is_piece_sacrifice(board_before, pos.legacy_board, owned_mv, mover)
                is_tactical = details.capture or owned_mv.promotion is not None or pos.is_check()
                prev_move = owned_mv
                prev_was_capture = details.capture
                if before_score is not None and after_score is not None:
                    classification = classify_move(
                        before_score,
                        after_score,
                        mover_is_white=mover,
                        ply=ply,
                        played_move=owned_mv,
                        best_move=best_move,
                        second_best_score=second_best_score,
                        legal_move_count=legal_move_count,
                        is_book=is_book,
                        is_recapture=is_recapture,
                        is_sacrifice=sacrificed,
                        is_tactical=is_tactical,
                    )
            else:
                pos.apply(owned_mv)
            label_text = f"{san_text} {classification.symbol}" if classification is not None else san_text
            item = self.moves.item(row, column)
            if item is None:
                item = QTableWidgetItem()
                self.moves.setItem(row, column, item)
            item.setText(label_text)
            item.setData(Qt.ItemDataRole.UserRole, ply)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if classification is not None:
                item.setForeground(QColor(classification.color))
                tip = f"{classification.label} ({classification.symbol})"
                if best_san:
                    tip += f" · Best: {best_san}"
                item.setToolTip(tip)
            else:
                item.setData(Qt.ItemDataRole.ForegroundRole, None)
                item.setToolTip("")
            is_active = active_ply is not None and ply == active_ply
            font = item.font()
            font.setBold(is_active)
            item.setFont(font)
            if is_active:
                active_row = row
                current = item
                if (classification is not None and classification.symbol not in ("!", "!!")
                        and best_move_candidate is not None):
                    active_best_arrow = best_move_candidate
        if starts_black and self.moves.item(0, 1) is not None:
            self.moves.takeItem(0, 1)
        if needed_rows and last_column == 1 and self.moves.item(row, 2) is not None:
            self.moves.takeItem(row, 2)
        if active_row is not None:
            num_item = self.moves.item(active_row, 0)
            if num_item is not None:
                num_font = num_item.font()
                num_font.setBold(True)
                num_item.setFont(num_font)
                num_item.setForeground(QColor("#ffffff"))
        if getattr(self.game, "best_move_arrow", None) != active_best_arrow:
            self.game.best_move_arrow = active_best_arrow
            if hasattr(self, "board_widget"):
                self.board_widget.update()
        if current:
            self.moves.scrollToItem(current)

    def toggle_analysis(self, enabled, *, open_window=True):
        if enabled and self.game.online_session is not None and self.game.online_session.active:
            self.analysis_action.setChecked(False)
            self.analysis_button.setChecked(False)
            self.game.result_text = "Engine analysis is disabled during live Lichess play."
            return
        self.game.analysis_enabled = enabled
        self.game.analysis_revision += 1
        self.game._analysis_completed_key = None
        if not enabled:
            panel_open = hasattr(self, "engine_panel") and self.engine_panel.isVisible()
            variations_open = self.move_variations_dialog is not None and self.move_variations_dialog.isVisible()
            if panel_open or variations_open:
                if self.game.analysis_engine is not None:
                    self.game.analysis_engine.stop_search()
                    import time as _time
                    self.game._analysis_last_used_at = _time.monotonic()
            else:
                self.game.release_analysis_engine(async_close=True)
        self.game.cfg["analysis_enabled"] = enabled
        self.game.persist()
        self.analysis_action.setChecked(enabled)
        self.analysis_button.setChecked(enabled)
        self.analysis_button.setText("Stop analysis" if enabled else "Start analysis")
        if enabled:
            if open_window:
                self.open_engine_analysis()
        else:
            self.engine_metrics.setText("Analysis paused")

    def open_engine_analysis(self):
        if self.game.online_session is not None and self.game.online_session.active:
            self.engine_toggle.setChecked(False)
            self.game.result_text = "Engine analysis is disabled during live Lichess play."
            return
        self.engine_toggle.setChecked(True)
        self.engine_panel.show()
        self.engine_panel.raise_()
        self.engine_panel.activateWindow()

    def set_analysis_window_visible(self, visible):
        if visible and self.game.online_session is not None and self.game.online_session.active:
            self.engine_toggle.setChecked(False)
            self.game.result_text = "Engine analysis is disabled during live Lichess play."
            return
        if visible:
            self.engine_panel.show()
            self.engine_panel.raise_()
        else:
            self.engine_panel.close()

    def sync_engine_output(self):
        """Playing-engine searches do not populate the Stockfish analysis panel."""
        if self.game.analysis_enabled:
            return
        return

    def show_engine_info(self, source, info, prefix=""):
        evaluations = info if isinstance(info, (tuple, list)) else (info,)
        if not evaluations:
            return
        info = evaluations[0]
        score = info.score
        if score is not None and (score.mate is not None or score.centipawns is not None):
            score_text = f"Mate {score.mate:+d}" if score.mate is not None else f"{score.centipawns/100:+.2f}"
        else:
            score_text = "—"
        self.engine_metrics.setText(f"{prefix}Engine evaluation: {score_text}   ·   Depth {info.depth if info.depth is not None else '—'}")
        token = self.game.analysis_position_token() if source == self.game.board.fen() else None
        if token is not None and info.source_fen == source and score_text != "—":
            history = self.game.position.history()
            best_move = info.pv[0] if info.pv else None
            updated = self._record_stockfish_score((history.root_fen, history.moves), score, info.depth, best_move=best_move)
            self._position_engine_score = (token, score_text)
            if updated and self.game.game_over:
                self.refresh_moves()
            else:
                self.refresh_position_evaluation()
            if updated and hasattr(self, "evaluation_graph") and self.evaluation_graph.isVisible():
                self.evaluation_graph.refresh()
        self.engine_panel.present(source, evaluations, token, prefix)

    def refresh_material(self):
        from otb_chess.ui.material import material_summary
        board = self.game.display_board
        key = self._board_position_key(board)
        if key == self._material_position:
            return
        self._material_position = key
        captured, balance = material_summary(board)
        self.captured_white.setText(captured[chess.WHITE])
        self.captured_black.setText(captured[chess.BLACK])
        self.material_balance.setText(f"{balance:+d}" if balance else "0")

    def refresh_opening(self):
        from otb_chess.chess_backend.openings import detect_opening
        board = self.game.display_board
        key = self._board_position_key(board)
        if key != self._opening_position:
            self._opening_position = key
            name = detect_opening(board, APP_DIR / "books" / "sources")
            self.opening_name.setText(name or "")
