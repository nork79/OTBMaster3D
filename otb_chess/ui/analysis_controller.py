"""Move list navigation, engine analysis, post-game review, and board info mixin."""

import html

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel, QTableWidgetItem

from otb_chess.chess_backend import notation, openings, rules as chess
from otb_chess.chess_backend.position import ChessPosition
from otb_chess.core.evaluation import evaluate_position
from otb_chess.core.game_summary import (
    ReviewedMove,
    assign_game_phases,
    compute_game_summary,
)
from otb_chess.core.move_classification import (
    BEST,
    BLUNDER,
    BOOK,
    BRILLIANT,
    GREAT,
    MISTAKE,
    classify_move,
    explain_move_classification,
    hanging_ally_squares,
    is_drawn_endgame_holding_move,
    is_piece_sacrifice,
    is_simplified_drawn_endgame_material,
    material_balance,
    score_to_mover_cp,
    score_to_win_chance,
    trivial_great_move_threshold,
)
from otb_chess.engine_state import EngineEvaluation, EngineScore
from otb_chess.services.position_evaluation import GameReviewEvaluator
from otb_chess.services.settings import APP_DIR
from otb_chess.ui.engine_analysis import MoveVariationsDialog
from otb_chess.ui.interface_themes import THEMES


class AnalysisController:
    """MainWindow mixin handling move history display, Stockfish review, and analysis UI."""

    def open_game_review(self):
        if self.is_fair_play_locked():
            self.game.result_text = f"Game review is disabled during {self._fair_play_block_reason()}."
            return
        if hasattr(self, "sidebar_action") and not self.sidebar_action.isChecked():
            self.sidebar_action.setChecked(True)
            self.apply_visibility()
        if hasattr(self, "focus_action") and self.focus_action.isChecked():
            self.focus_action.setChecked(False)
            self.apply_visibility()
        if hasattr(self, "sidebar_tabs") and hasattr(self, "review_panel"):
            self.sidebar_tabs.setCurrentWidget(self.review_panel)
        history_board = self.game.history_board()
        sig = self._history_signature(history_board)
        if self.game.game_over or getattr(self, "_manual_review_signature", None) == sig:
            self.request_game_evaluation()
        self.refresh_game_review()

    def start_manual_game_review(self):
        if self.is_fair_play_locked():
            self.game.result_text = f"Game review is disabled during {self._fair_play_block_reason()}."
            return
        history_board = self.game.history_board()
        sig = self._history_signature(history_board)
        if not sig[1]:
            return
        self._manual_review_signature = sig
        self.request_game_evaluation(force_multipv=True)
        self.refresh_moves()

    def jump_to_review_ply(self, ply: int):
        g = self.game
        if not g.game_over and not g.clock_paused:
            g.clock_paused = True
        if not g.navigate_to_ply(int(ply)):
            self.statusBar().showMessage("Pause the clock to inspect this move.")
            return
        self.refresh_moves()
        self.refresh_position_evaluation()
        self.refresh_navigation()
        if hasattr(self, "board_widget"):
            self.board_widget.update()

    def open_evaluation_graph(self):
        if self.is_fair_play_locked():
            self.game.result_text = f"Evaluation graph is disabled during {self._fair_play_block_reason()}."
            return
        from otb_chess.ui.evaluation_graph import EvaluationGraph
        if not hasattr(self, "evaluation_graph"):
            self.evaluation_graph = EvaluationGraph(self)
        if hasattr(self, "sidebar_action") and not self.sidebar_action.isChecked():
            self.sidebar_action.setChecked(True)
            self.apply_visibility()
        if hasattr(self, "focus_action") and self.focus_action.isChecked():
            self.focus_action.setChecked(False)
            self.apply_visibility()
        if hasattr(self, "sidebar_tabs"):
            self.sidebar_tabs.setCurrentWidget(self.evaluation_graph)
        self.evaluation_graph.refresh()
        if not self.evaluation_graph.timer.isActive():
            self.evaluation_graph.timer.start()

    def navigate_history(self, step):
        if self.game.has_analysis_variations():
            if not self.game.navigate_variation_step(step):
                return
            self.refresh_position_evaluation()
            self.refresh_navigation()
            self.board_widget.update()
            return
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

    def navigate_to_variation_node(self, node_id: int):
        if not self.game.navigate_to_variation_node(node_id):
            return
        self.refresh_position_evaluation()
        self.refresh_navigation()
        self.board_widget.update()

    def _on_variation_link_clicked(self, href: str):
        if href.startswith("var:"):
            try:
                node_id = int(href[4:])
            except ValueError:
                return
            self.navigate_to_variation_node(node_id)

    def open_move_variations(self, row, column):
        if column not in (1, 2):
            return
        item = self.moves.item(row, column)
        ply = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if ply is None:
            return
        g = self.game
        if self.is_fair_play_locked():
            g.result_text = f"Engine analysis is disabled during {self._fair_play_block_reason()}."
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
        ver = getattr(board, "_version", None)
        if ver is not None:
            return (id(board), ver)
        stack = getattr(board, "move_stack", ())
        return (
            id(board),
            len(stack),
            stack[-1] if stack else None,
            board.fen() if not stack and hasattr(board, "fen") else None,
        )

    def _history_signature(self, history_board):
        ver = getattr(history_board, "_version", None)
        cache_key = (id(history_board), ver) if ver is not None else None
        if cache_key is not None:
            cached = getattr(self, "_history_sig_cache", None)
            if cached is not None and cached[0] == cache_key:
                return cached[1]
        root_fen = history_board.root_fen() if hasattr(history_board, "root_fen") else history_board.root().fen()
        moves = history_board.moves_tuple if hasattr(history_board, "moves_tuple") else history_board.move_stack
        sig = (root_fen, tuple(move.uci() for move in moves))
        if cache_key is not None:
            self._history_sig_cache = (cache_key, sig)
        return sig

    def _evaluation_ui_visible(self) -> bool:
        return bool(
            (hasattr(self, "eval_bar_action") and self.eval_bar_action.isChecked())
            or (hasattr(self, "static_evaluation_action") and self.static_evaluation_action.isChecked())
            or (hasattr(self, "engine_panel") and self.engine_panel.isVisible())
            or (hasattr(self, "evaluation_graph") and self.evaluation_graph.isVisible())
        )

    def refresh_navigation(self):
        g = self.game
        cur_board = g.board
        hist_board = g.history_board()
        cur_ver = getattr(cur_board, "_version", None)
        hist_ver = getattr(hist_board, "_version", None)
        has_vars = g.has_analysis_variations()
        var_tree = g.analysis_variations() if has_vars else None
        online_active = bool(g.online_session is not None and g.online_session.active)
        ranked_live = bool(g.is_rated_game_active())
        if cur_ver is not None and hist_ver is not None:
            var_key = (
                (var_tree.structure_version, var_tree.current.id, tuple(sorted(var_tree._forward.items())))
                if var_tree is not None
                else None
            )
            fast_key = (
                id(cur_board), cur_ver, id(hist_board), hist_ver,
                g.engine_loading, self.new_game_pending,
                g.game_started, g.game_over, g.clock_paused,
                g._review_live is not None,
                bool(getattr(g, "_ranked_game_active", False)),
                online_active,
                ranked_live,
                var_key,
            )
            if getattr(self, "_last_navigation_fast_key", None) == fast_key:
                return
            self._last_navigation_fast_key = fast_key
        cur_moves = g.position.moves
        hist_moves = g.history_position().moves
        current = len(cur_moves)
        end = len(hist_moves)
        setup_enabled = not (g.engine_loading or self.new_game_pending or online_active or ranked_live)
        allowed = not (g.game_started and not g.game_over and not g.clock_paused and current)
        if var_tree is not None:
            if cur_moves != var_tree.current.path_moves():
                var_tree.align_to_moves(cur_moves)
            first_enabled = allowed and var_tree.can_step_first()
            prev_enabled = allowed and var_tree.can_step_back()
            next_enabled = allowed and var_tree.can_step_forward()
            last_enabled = next_enabled
        else:
            diverged = g._review_live is not None and (
                len(cur_moves) > len(hist_moves) or hist_moves[:len(cur_moves)] != cur_moves
            )
            first_enabled = allowed and (current > 0 or diverged)
            prev_enabled = first_enabled
            next_enabled = allowed and (current < end or diverged)
            last_enabled = next_enabled
        nav_state = (setup_enabled, first_enabled, prev_enabled, next_enabled, last_enabled)
        if hasattr(self, "refresh_play_button"):
            self.refresh_play_button()
        if getattr(self, "_last_navigation_state", None) == nav_state:
            return
        self._last_navigation_state = nav_state
        self.setup_position_action.setEnabled(setup_enabled)
        self.move_navigation["<<"].setEnabled(first_enabled)
        self.move_navigation["<"].setEnabled(prev_enabled)
        self.move_navigation[">"].setEnabled(next_enabled)
        self.move_navigation[">>"].setEnabled(last_enabled)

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
        mpv_depths = getattr(self, "_stockfish_multipv_depths", None)
        if mpv_depths is None:
            mpv_depths = {}
            self._stockfish_multipv_depths = mpv_depths

        if has_multipv:
            if key in self._stockfish_multipv_keys and mpv_depths.get(key, -1) > depth_val:
                return False
        else:
            if key in self._stockfish_multipv_keys:
                return False
            existing = self._stockfish_scores.get(key)
            if existing is not None and existing[1] > depth_val:
                return False

        if len(self._stockfish_scores) >= 2000 and key not in self._stockfish_scores:
            protected = getattr(self, "_game_review_expected_keys", set())
            evicted = 0
            for old_key in list(self._stockfish_scores):
                if old_key in protected:
                    continue
                self._stockfish_scores.pop(old_key, None)
                self._stockfish_best_moves.pop(old_key, None)
                self._stockfish_second_scores.pop(old_key, None)
                self._stockfish_multipv_keys.discard(old_key)
                mpv_depths.pop(old_key, None)
                evicted += 1
                if evicted >= 500:
                    break

        self._stockfish_scores[key] = (score, depth_val)
        if has_multipv:
            self._stockfish_multipv_keys.add(key)
            mpv_depths[key] = depth_val
            if best_move is not None:
                self._stockfish_best_moves[key] = best_move
            else:
                self._stockfish_best_moves.pop(key, None)
            if second_best_score is not None:
                self._stockfish_second_scores[key] = second_best_score
            else:
                self._stockfish_second_scores.pop(key, None)
        elif best_move is not None:
            self._stockfish_best_moves[key] = best_move
        self._stockfish_scores_version += 1
        return True

    def request_game_evaluation(self, *, force_multipv: bool = False):
        if self.is_fair_play_locked():
            return
        history_board = self.game.history_board()
        root_fen, move_ucis = self._history_signature(history_board)
        signature = (root_fen, move_ucis)
        want_multipv = bool(
            self.game.game_over
            or force_multipv
            or getattr(self, "_manual_review_signature", None) == signature
        )
        if signature == self._game_review_signature and (
            not want_multipv or getattr(self, "_game_review_signature_multipv", False)
        ):
            return
        self._game_review_signature = signature
        self._game_review_signature_multipv = want_multipv
        self._game_review_require_multipv = want_multipv
        self._game_review_error = None
        is_hustler = bool(getattr(history_board, "hustler_mode", False))
        pos = ChessPosition(root_fen, hustler_mode=is_hustler)
        all_items = []
        items = []
        cached_pass1 = {}
        missing_any_score = False
        for index in range(len(history_board.move_stack) + 1):
            board = pos.legacy_board
            history = pos.history()
            key = (history.root_fen, history.moves)
            if not evaluate_position(board).result:
                all_items.append((key, history))
                needs_pass1 = (
                    key not in self._stockfish_scores
                    or (want_multipv and key not in self._stockfish_multipv_keys)
                )
                if needs_pass1:
                    items.append((key, history))
                    missing_any_score = True
                elif key in self._stockfish_multipv_keys:
                    score_val, depth_val = self._stockfish_scores[key]
                    best_mv = self._stockfish_best_moves.get(key)
                    sec_score = self._stockfish_second_scores.get(key)
                    cached_pass1[key] = EngineEvaluation(
                        history.final_fen,
                        score_val,
                        depth=depth_val,
                        pv=(best_mv,) if best_mv is not None else (),
                        second_best_score=sec_score,
                    )
            if index < len(history_board.move_stack):
                pos.apply(chess.owned_move(history_board.move_stack[index]))
        self._game_review_expected_keys = {key for key, _ in items}
        self._game_review_completed_keys = set()
        self._game_review_waiting_for_scores = bool(items and missing_any_score)
        if items or (want_multipv and all_items):
            self.game.game_review_evaluator.request_game(
                signature,
                items,
                reverse=True,
                deep_refine=want_multipv,
                all_items=all_items,
                cached_pass1=cached_pass1,
            )

    def refresh_position_evaluation(self):
        if self.is_fair_play_locked():
            reason = f"Engine evaluation is disabled during {self._fair_play_block_reason()}."
            self.static_evaluation.setText("")
            self.move_list_evaluation.setText("")
            self.static_evaluation.setToolTip(reason)
            self.move_list_evaluation.setToolTip(reason)
            if hasattr(self, "eval_bar"):
                self.eval_bar.set_evaluation("", reason, facing=self.game.board_facing)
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
        if self.is_fair_play_locked():
            return
        graph_visible = hasattr(self, "evaluation_graph") and self.evaluation_graph.isVisible()
        review_visible = hasattr(self, "review_panel") and self.review_panel.isVisible()
        history_board = self.game.history_board()
        manual_sig = getattr(self, "_manual_review_signature", None)
        has_hist_moves = bool(
            history_board.moves_tuple if hasattr(history_board, "moves_tuple") else history_board.move_stack
        )
        manual_review = False
        if manual_sig is not None:
            manual_review = (manual_sig == self._history_signature(history_board))
        if graph_visible or (self.game.game_over and has_hist_moves) or (review_visible and manual_review):
            self.request_game_evaluation()
        scores_updated = False
        for sig, key, info, error in self.game.game_review_evaluator.poll_all():
            if sig == self._game_review_signature:
                if not error and info is not None and info.score is not None:
                    best_move = info.pv[0] if info.pv else None
                    if not hasattr(self, "_game_review_completed_keys"):
                        self._game_review_completed_keys = set()
                    self._game_review_completed_keys.add(key)
                    if self._record_stockfish_score(
                        key, info.score, info.depth, best_move=best_move,
                        second_best_score=info.second_best_score, has_multipv=True,
                    ):
                        scores_updated = True
                elif error and self._game_review_error != error:
                    self._game_review_error = error
                    self._game_review_waiting_for_scores = False
                    scores_updated = True
        analysis_evaluator = getattr(self.game, "analysis_move_evaluator", None)
        if analysis_evaluator is not None:
            active_analysis_sig = getattr(self, "_analysis_move_eval_signature", None)
            for sig, key, info, error in analysis_evaluator.poll_all():
                if sig == active_analysis_sig and not error and info is not None and info.score is not None:
                    best_move = info.pv[0] if info.pv else None
                    if self._record_stockfish_score(
                        key, info.score, info.depth, best_move=best_move,
                        second_best_score=info.second_best_score, has_multipv=True,
                    ):
                        scores_updated = True
        expected = getattr(self, "_game_review_expected_keys", set())
        completed = getattr(self, "_game_review_completed_keys", set())
        if expected and expected.issubset(completed):
            self._game_review_waiting_for_scores = False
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
            if scores_updated and (self.game.game_over or manual_review):
                self.refresh_moves()
            else:
                self.refresh_position_evaluation()
                if scores_updated:
                    self.refresh_move_annotation()
        elif scores_updated:
            if self.game.game_over or manual_review:
                self.refresh_moves()
            else:
                self.refresh_position_evaluation()
                self.refresh_move_annotation()
        if scores_updated and graph_visible:
            self.evaluation_graph.refresh()
        if scores_updated and not (self.game.game_over or manual_review) and review_visible:
            self.refresh_game_review()

    @staticmethod
    def _terminal_engine_score(static_eval, is_mate, turn) -> EngineScore:
        if is_mate:
            return EngineScore(mate=-1 if turn == chess.WHITE else 1)
        if static_eval.centipawns is None and static_eval.result:
            lower = static_eval.result.lower()
            if "white wins" in lower:
                return EngineScore(mate=1)
            if "black wins" in lower:
                return EngineScore(mate=-1)
        return EngineScore(centipawns=0)

    def _ply_eval_score(self, pos, key, *, allow_static_fallback: bool):
        static_eval = evaluate_position(pos.legacy_board)
        if static_eval.result:
            return self._terminal_engine_score(static_eval, pos.is_checkmate(), pos.turn)
        cached = self._stockfish_scores.get(key)
        if cached is not None:
            return cached[0]
        if allow_static_fallback:
            return EngineScore(centipawns=static_eval.centipawns or 0)
        return None

    def _build_static_move_rows(self, root_fen, move_stack, annotate):
        move_ucis = tuple(move.uci() for move in move_stack)
        is_hustler = bool(getattr(self.game.history_board(), "hustler_mode", False))
        cache_key = (root_fen, move_ucis, bool(annotate), is_hustler)
        cached = getattr(self, "_move_list_static_cache", None)
        if cached is not None and cached[0] == cache_key:
            return cached[1]
        pos = ChessPosition(root_fen, hustler_mode=is_hustler)
        is_standard_root = False
        book_prefixes = frozenset()
        if annotate:
            is_standard_root = (root_fen.split()[:4] == chess.STARTING_FEN.split()[:4])
            if is_standard_root:
                book_prefixes = openings.opening_prefixes(str(APP_DIR / "books" / "sources"))
        books_root = APP_DIR / "books"
        starts_black = bool(move_stack) and pos.legacy_board.turn == chess.BLACK
        rows = []
        phase_inputs = []
        san_history = []
        in_book = is_standard_root
        seen_positions = {" ".join(pos.fen().split()[:4])} if annotate else set()
        prev_move = None
        prev_was_capture = False
        prev_hanging_by_color = {chess.WHITE: frozenset(), chess.BLACK: frozenset()}
        row = -1
        for ply, move in enumerate(move_stack, 1):
            board = pos.legacy_board
            mover = board.turn
            if row < 0 or mover == chess.WHITE:
                row += 1
            column = 1 if mover == chess.WHITE else 2
            fullmove_number = board.fullmove_number
            owned_mv = chess.owned_move(move)
            board_before_fen = board.fen()
            san_text = notation.san(board_before_fen, owned_mv, hustler_mode=is_hustler)
            entry = {
                "ply": ply,
                "row": row,
                "column": column,
                "fullmove_number": fullmove_number,
                "mover": mover,
                "owned_mv": owned_mv,
                "san_text": san_text,
                "board_before_fen": board_before_fen,
            }
            if annotate:
                before_key = (root_fen, pos.moves)
                before_eval = evaluate_position(board)
                before_is_mate = bool(before_eval.result and pos.is_checkmate())
                board_before = pos.copy().legacy_board
                legal_move_count = board_before.legal_moves.count()
                is_recapture = prev_was_capture and prev_move is not None and owned_mv.to_square == prev_move.to_square
                san_history.append(san_text)
                if in_book:
                    is_book = openings.is_book_move(
                        board_before,
                        owned_mv,
                        books_root,
                        san_history=san_history,
                        prefixes=book_prefixes,
                        ply=ply,
                    )
                    if not is_book:
                        in_book = False
                else:
                    is_book = False
                details = pos.move_details(owned_mv)
                pos.apply(owned_mv)
                after_key = (root_fen, pos.moves)
                after_eval = evaluate_position(pos.legacy_board)
                after_is_mate = bool(after_eval.result and pos.is_checkmate())
                after_is_stalemate = bool(after_eval.result and pos.is_stalemate())
                gives_check = bool(pos.is_check())
                after_rep_key = " ".join(pos.fen().split()[:4])
                is_position_repeat = after_rep_key in seen_positions
                seen_positions.add(after_rep_key)
                mover_material_before = material_balance(board_before, mover)
                sacrificed = is_piece_sacrifice(
                    board_before,
                    pos.legacy_board,
                    owned_mv,
                    mover,
                    previously_hanging_squares=prev_hanging_by_color[mover],
                )
                prev_hanging_by_color[mover] = hanging_ally_squares(pos.legacy_board, mover)
                trivial_win_threshold = trivial_great_move_threshold(
                    board_before, pos.legacy_board, owned_mv, mover
                )
                is_simplified_endgame = is_simplified_drawn_endgame_material(board_before)
                is_tactical = details.capture or owned_mv.promotion is not None or gives_check
                prev_move = owned_mv
                prev_was_capture = details.capture
                phase_inputs.append((board_before, ply, is_book))
                entry.update(
                    before_key=before_key,
                    after_key=after_key,
                    before_eval=before_eval,
                    before_is_mate=before_is_mate,
                    before_turn=mover,
                    after_eval=after_eval,
                    after_is_mate=after_is_mate,
                    after_is_stalemate=after_is_stalemate,
                    after_turn=pos.turn,
                    gives_check=gives_check,
                    is_position_repeat=is_position_repeat,
                    legal_move_count=legal_move_count,
                    is_recapture=is_recapture,
                    is_book=is_book,
                    is_sacrifice=sacrificed,
                    mover_material_before=mover_material_before,
                    is_tactical=is_tactical,
                    trivial_win_threshold=trivial_win_threshold,
                    is_simplified_endgame=is_simplified_endgame,
                )
            else:
                pos.apply(owned_mv)
            rows.append(entry)
        if annotate and phase_inputs:
            phases = assign_game_phases(phase_inputs)
            for entry, phase_name in zip(rows, phases):
                entry["phase"] = phase_name
        result = (starts_black, rows)
        self._move_list_static_cache = (cache_key, result)
        self._move_list_best_san_cache = {}
        return result

    def _cached_eval_score(self, key, static_eval, is_mate, turn, *, allow_static_fallback: bool):
        if static_eval.result:
            return self._terminal_engine_score(static_eval, is_mate, turn)
        cached = self._stockfish_scores.get(key)
        if cached is not None:
            return cached[0]
        if allow_static_fallback:
            return EngineScore(centipawns=static_eval.centipawns or 0)
        return None

    @staticmethod
    def _classify_static_entry(
        entry,
        before_score,
        after_score,
        best_move,
        second_best_score,
        prev_draw_check_by_color,
        *,
        opponent_errored: bool = False,
        prev_before_score=None,
    ):
        mover = entry["mover"]
        is_draw_check = bool(
            entry.get("gives_check")
            and abs(score_to_mover_cp(before_score, mover)) <= 30
            and abs(score_to_mover_cp(after_score, mover)) <= 30
        )
        is_repetition_move = bool(
            entry.get("is_position_repeat")
            or (is_draw_check and prev_draw_check_by_color[mover])
        )
        prev_draw_check_by_color[mover] = is_draw_check
        thresh = entry.get("trivial_win_threshold")
        is_drawn_endgame_hold = is_drawn_endgame_holding_move(
            None,
            prev_before_score=prev_before_score,
            before_score=before_score,
            after_score=after_score,
            is_simplified_endgame=bool(entry.get("is_simplified_endgame")),
        )
        is_trivial = bool(
            (thresh is not None and score_to_win_chance(before_score, mover) >= thresh)
            or is_drawn_endgame_hold
        )
        classification = classify_move(
            before_score,
            after_score,
            mover_is_white=mover,
            ply=entry["ply"],
            played_move=entry["owned_mv"],
            best_move=best_move,
            second_best_score=second_best_score,
            legal_move_count=entry["legal_move_count"],
            is_book=entry["is_book"],
            is_recapture=entry["is_recapture"],
            is_sacrifice=entry["is_sacrifice"],
            is_tactical=entry["is_tactical"],
            is_trivial_move=is_trivial,
            is_repetition_move=is_repetition_move,
            is_stalemate=entry.get("after_is_stalemate", False),
            opponent_errored=opponent_errored,
            mover_material_before=entry.get("mover_material_before"),
        )
        confirmed_best = (best_move is not None and entry["owned_mv"] == best_move)
        reviewed = ReviewedMove(
            ply=entry["ply"],
            mover_is_white=mover,
            before_score=before_score,
            after_score=after_score,
            classification=classification,
            confirmed_best=confirmed_best,
            is_book=entry["is_book"],
            legal_move_count=entry["legal_move_count"],
            phase=entry.get("phase", "middlegame"),
            second_best_score=second_best_score,
            is_recapture=entry["is_recapture"],
            is_trivial_move=(is_trivial or is_repetition_move),
        )
        return classification, confirmed_best, reviewed

    @staticmethod
    def _collect_variation_node_ids(var_root) -> list[int]:
        ids = []
        stack = [var_root]
        while stack:
            node = stack.pop()
            ids.append(node.id)
            stack.extend(node.children)
        return ids

    @classmethod
    def _format_variation_html(cls, var_root, active_node_id, palette) -> str:
        muted = palette["muted"]
        text_color = palette["text"]
        accent_bg = palette["accent"]
        accent_fg = palette["accent_text"]

        def _render_link(node) -> str:
            san = html.escape(node.san)
            if node.id == active_node_id:
                style = (
                    f"background-color: {accent_bg}; color: {accent_fg}; "
                    "font-weight: 700; text-decoration: none; padding: 0px 2px;"
                )
            else:
                style = f"color: {text_color}; text-decoration: none;"
            return f'<a href="var:{node.id}" style="{style}">{san}</a>'

        def _render_line(start_node) -> str:
            parts = []
            node = start_node
            siblings = []
            need_move_num = True
            while node is not None:
                if node.mover:
                    prefix = f'<span style="color: {muted};">{node.fullmove_number}.</span> '
                elif need_move_num:
                    prefix = f'<span style="color: {muted};">{node.fullmove_number}...</span> '
                else:
                    prefix = ""
                parts.append(prefix + _render_link(node))
                need_move_num = False
                if siblings:
                    for sub in siblings:
                        parts.append(
                            f'<span style="color: {muted};">(</span>'
                            f'{_render_line(sub)}'
                            f'<span style="color: {muted};">)</span>'
                        )
                    need_move_num = True
                if node.children:
                    siblings = node.children[1:]
                    node = node.children[0]
                else:
                    siblings = []
                    node = None
            return " ".join(parts)

        return f'<span style="color: {muted};">↳</span> {_render_line(var_root)}'

    def _reflow_variation_rows(self):
        var_rows = getattr(self, "_move_list_variation_rows", None)
        if not var_rows:
            return
        avail_w = max(200, self.moves.viewport().width() - 6)
        for table_row, (label, _var_root) in var_rows.items():
            h = max(22, label.heightForWidth(avail_w) + 6)
            self.moves.setRowHeight(table_row, h)

    def _apply_active_move_highlight(self, active_ply, palette, *, active_var_node_id=None):
        prev_ply = getattr(self, "_move_list_active_ply", None)
        ply_coords = getattr(self, "_move_list_ply_coords", {})
        best_arrows = getattr(self, "_move_list_best_arrows", {})
        prev_row = None
        if prev_ply is not None and prev_ply in ply_coords:
            prev_row, prev_col = ply_coords[prev_ply]
            prev_item = self.moves.item(prev_row, prev_col)
            if prev_item is not None:
                f = prev_item.font()
                f.setBold(False)
                prev_item.setFont(f)
            prev_num = self.moves.item(prev_row, 0)
            if prev_num is not None:
                nf = prev_num.font()
                nf.setBold(False)
                prev_num.setFont(nf)
                prev_num.setForeground(QColor(palette["muted"]))
        current = None
        if active_ply is not None and active_ply in ply_coords:
            row, col = ply_coords[active_ply]
            item = self.moves.item(row, col)
            if item is not None:
                f = item.font()
                f.setBold(True)
                item.setFont(f)
                current = item
            num_item = self.moves.item(row, 0)
            if num_item is not None:
                nf = num_item.font()
                nf.setBold(True)
                num_item.setFont(nf)
                num_item.setForeground(QColor("#ffffff"))
        self._move_list_active_ply = active_ply

        prev_var_id = getattr(self, "_move_list_active_var_node_id", None)
        var_rows = getattr(self, "_move_list_variation_rows", {})
        node_to_row = getattr(self, "_move_list_var_node_to_row", {})
        prev_var_row = node_to_row.get(prev_var_id) if prev_var_id is not None else None
        new_var_row = node_to_row.get(active_var_node_id) if active_var_node_id is not None else None
        for r in ({prev_var_row, new_var_row} - {None}):
            entry = var_rows.get(r)
            if entry is not None:
                label, var_root = entry
                label.setText(self._format_variation_html(var_root, active_var_node_id, palette))
        self._move_list_active_var_node_id = active_var_node_id

        active_best_arrow = best_arrows.get(active_ply) if active_ply is not None else None
        if getattr(self.game, "best_move_arrow", None) != active_best_arrow:
            self.game.best_move_arrow = active_best_arrow
            if hasattr(self, "board_widget"):
                self.board_widget.update()
        self.refresh_move_annotation()
        if current is not None:
            self.moves.scrollToItem(current)
        elif new_var_row is not None:
            label, _ = var_rows[new_var_row]
            self.moves.scrollTo(self.moves.model().index(new_var_row, 0))
            label.ensurePolished()

    @staticmethod
    def _board_badge_classification(
        classification,
        *,
        confirmed_best: bool,
        is_book: bool,
        legal_move_count: int | None,
    ):
        if classification is not None:
            return classification
        if is_book:
            return BOOK
        if confirmed_best and (legal_move_count is None or legal_move_count > 1):
            return BEST
        return None

    def _build_analysis_move_entry(self, root_fen: str, moves: tuple, is_hustler: bool):
        cache = getattr(self, "_analysis_move_static_cache", None)
        if cache is None:
            cache = {}
            self._analysis_move_static_cache = cache
        cache_key = (root_fen, moves, bool(is_hustler))
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        pos = ChessPosition(root_fen, hustler_mode=is_hustler)
        is_standard_root = (root_fen.split()[:4] == chess.STARTING_FEN.split()[:4])
        book_prefixes = (
            openings.opening_prefixes(str(APP_DIR / "books" / "sources"))
            if is_standard_root
            else frozenset()
        )
        books_root = APP_DIR / "books"
        san_history = []
        in_book = is_standard_root
        seen_positions = {" ".join(pos.fen().split()[:4])}
        prev_move = None
        prev_was_capture = False
        prev_hanging_by_color = {chess.WHITE: frozenset(), chess.BLACK: frozenset()}
        prev_entry = None
        entry = None
        start_prev_idx = max(0, len(moves) - 2)

        for ply, move in enumerate(moves, 1):
            board = pos.legacy_board
            mover = board.turn
            owned_mv = chess.owned_move(move)
            board_before_fen = board.fen()
            san_text = notation.san(board_before_fen, owned_mv, hustler_mode=is_hustler)
            san_history.append(san_text)
            need_full = (ply - 1) >= start_prev_idx

            if in_book:
                is_book = openings.is_book_move(
                    board,
                    owned_mv,
                    books_root,
                    san_history=san_history,
                    prefixes=book_prefixes,
                    ply=ply,
                )
                if not is_book:
                    in_book = False
            else:
                is_book = False

            details = pos.move_details(owned_mv)
            if need_full:
                before_history = pos.history()
                before_key = (root_fen, pos.moves)
                before_eval = evaluate_position(board)
                before_is_mate = bool(before_eval.result and pos.is_checkmate())
                board_before = pos.copy().legacy_board
                legal_move_count = board_before.legal_moves.count()
                is_recapture = prev_was_capture and prev_move is not None and owned_mv.to_square == prev_move.to_square
                mover_material_before = material_balance(board_before, mover)
                pos.apply(owned_mv)
                after_history = pos.history()
                after_key = (root_fen, pos.moves)
                after_eval = evaluate_position(pos.legacy_board)
                after_is_mate = bool(after_eval.result and pos.is_checkmate())
                after_is_stalemate = bool(after_eval.result and pos.is_stalemate())
                gives_check = bool(pos.is_check())
                after_rep_key = " ".join(pos.fen().split()[:4])
                is_position_repeat = after_rep_key in seen_positions
                seen_positions.add(after_rep_key)
                sacrificed = is_piece_sacrifice(
                    board_before,
                    pos.legacy_board,
                    owned_mv,
                    mover,
                    previously_hanging_squares=prev_hanging_by_color[mover],
                )
                prev_hanging_by_color[mover] = hanging_ally_squares(pos.legacy_board, mover)
                trivial_win_threshold = trivial_great_move_threshold(
                    board_before, pos.legacy_board, owned_mv, mover
                )
                is_simplified_endgame = is_simplified_drawn_endgame_material(board_before)
                is_tactical = details.capture or owned_mv.promotion is not None or gives_check
                prev_entry = entry
                entry = {
                    "ply": ply,
                    "mover": mover,
                    "owned_mv": owned_mv,
                    "san_text": san_text,
                    "board_before_fen": board_before_fen,
                    "before_key": before_key,
                    "after_key": after_key,
                    "before_history": before_history,
                    "after_history": after_history,
                    "before_eval": before_eval,
                    "before_is_mate": before_is_mate,
                    "before_turn": mover,
                    "after_eval": after_eval,
                    "after_is_mate": after_is_mate,
                    "after_is_stalemate": after_is_stalemate,
                    "after_turn": pos.turn,
                    "gives_check": gives_check,
                    "is_position_repeat": is_position_repeat,
                    "legal_move_count": legal_move_count,
                    "is_recapture": is_recapture,
                    "is_book": is_book,
                    "is_sacrifice": sacrificed,
                    "mover_material_before": mover_material_before,
                    "is_tactical": is_tactical,
                    "trivial_win_threshold": trivial_win_threshold,
                    "is_simplified_endgame": is_simplified_endgame,
                }
            else:
                board_before = pos.copy().legacy_board
                pos.apply(owned_mv)
                after_rep_key = " ".join(pos.fen().split()[:4])
                seen_positions.add(after_rep_key)
                if (ply - 1) == start_prev_idx - 1:
                    prev_hanging_by_color[mover] = hanging_ally_squares(pos.legacy_board, mover)
            prev_move = owned_mv
            prev_was_capture = details.capture

        result = (entry, prev_entry)
        if len(cache) >= 256:
            for old_key in list(cache)[:64]:
                cache.pop(old_key, None)
        cache[cache_key] = result
        return result

    def _annotate_board_last_move(self, board):
        pos = ChessPosition.from_board(board)
        history = pos.history()
        moves = history.moves
        if not moves:
            return None, ()
        is_hustler = bool(getattr(board, "hustler_mode", False))
        entry, prev_entry = self._build_analysis_move_entry(history.root_fen, moves, is_hustler)
        if entry is None:
            return None, ()

        before_key = entry["before_key"]
        after_key = entry["after_key"]
        before_terminal = bool(entry["before_eval"].result)
        after_terminal = bool(entry["after_eval"].result)
        before_missing_score = (not before_terminal) and (before_key not in self._stockfish_scores)
        before_missing_mpv = (not before_terminal) and (before_key not in self._stockfish_multipv_keys)
        after_missing_score = (not after_terminal) and (after_key not in self._stockfish_scores)

        missing_items = []
        if before_missing_score:
            missing_items.append((before_key, entry["before_history"]))
        if after_missing_score:
            missing_items.append((after_key, entry["after_history"]))
        if not before_missing_score and before_missing_mpv:
            missing_items.append((before_key, entry["before_history"]))

        before_score = self._cached_eval_score(
            before_key, entry["before_eval"], entry["before_is_mate"],
            entry["before_turn"], allow_static_fallback=False,
        )
        after_score = self._cached_eval_score(
            after_key, entry["after_eval"], entry["after_is_mate"],
            entry["after_turn"], allow_static_fallback=False,
        )
        if before_score is None or after_score is None:
            return None, tuple(missing_items)

        prev_before_score = None
        opponent_errored = False
        if prev_entry is not None:
            prev_before_score = self._cached_eval_score(
                prev_entry["before_key"], prev_entry["before_eval"],
                prev_entry["before_is_mate"], prev_entry["before_turn"],
                allow_static_fallback=False,
            )
            if prev_before_score is not None:
                prev_cls, _, _ = self._classify_static_entry(
                    prev_entry,
                    prev_before_score,
                    before_score,
                    self._stockfish_best_moves.get(prev_entry["before_key"]),
                    self._stockfish_second_scores.get(prev_entry["before_key"]),
                    {chess.WHITE: False, chess.BLACK: False},
                )
                opponent_errored = prev_cls in (MISTAKE, BLUNDER)

        best_move = self._stockfish_best_moves.get(before_key)
        second_best_score = self._stockfish_second_scores.get(before_key)
        classification, confirmed_best, _ = self._classify_static_entry(
            entry, before_score, after_score, best_move, second_best_score,
            {chess.WHITE: False, chess.BLACK: False},
            opponent_errored=opponent_errored,
            prev_before_score=prev_before_score,
        )
        badge_cls = self._board_badge_classification(
            classification,
            confirmed_best=confirmed_best,
            is_book=bool(entry.get("is_book")),
            legal_move_count=entry.get("legal_move_count"),
        )
        if badge_cls is None:
            return None, tuple(missing_items)
        return (entry["owned_mv"].to_square, badge_cls, board.fen()), tuple(missing_items)

    def refresh_move_annotation(self):
        def _set(val):
            if getattr(self.game, "move_annotation", None) != val:
                self.game.move_annotation = val
                if hasattr(self, "board_widget"):
                    self.board_widget.update()

        if self.is_fair_play_locked() or getattr(self, "puzzle_session", None) is not None:
            _set(None)
            return

        evaluator = getattr(self.game, "analysis_move_evaluator", None)
        vp = getattr(self.game, "variation_preview", None)
        if vp is not None:
            exp = vp.get("experiment")
            exp_idx = vp.get("experiment_index", 0)
            if exp and exp_idx > 0:
                annotation, missing = self._annotate_board_last_move(exp[exp_idx])
                _set(annotation)
                if missing and evaluator is not None:
                    sig = tuple(k for k, _ in missing)
                    self._analysis_move_eval_signature = sig
                    evaluator.request(sig, missing)
            else:
                _set(None)
            return

        hist_board = self.game.history_board()
        root_fen, move_ucis = self._history_signature(hist_board)
        cur_moves = self.game.position.moves
        hist_moves = self.game.history_position().moves
        has_vars = self.game.has_analysis_variations()
        var_tree = self.game.analysis_variations() if has_vars else None
        if var_tree is not None and cur_moves != var_tree.current.path_moves():
            var_tree.align_to_moves(cur_moves)
        diverged = self.game._review_live is not None and (
            len(cur_moves) > len(hist_moves) or hist_moves[:len(cur_moves)] != cur_moves
        )
        if var_tree is not None and not var_tree.current.is_mainline:
            active_ply = None
            active_var_node_id = var_tree.current.id
        else:
            active_ply = None if diverged else len(cur_moves)
            active_var_node_id = None
        manual_review = bool(
            move_ucis
            and getattr(self, "_manual_review_signature", None) == (root_fen, move_ucis)
        )

        if active_var_node_id is not None or diverged:
            annotation, missing = self._annotate_board_last_move(self.game.board)
            _set(annotation)
            if missing and evaluator is not None:
                sig = tuple(k for k, _ in missing)
                self._analysis_move_eval_signature = sig
                evaluator.request(sig, missing)
        elif active_ply is not None and active_ply > 0 and (self.game.game_over or manual_review):
            item = getattr(self, "_move_list_annotations", {}).get(active_ply)
            _set((item[0], item[1], self.game.board.fen()) if item is not None else None)
        elif (
            active_ply is not None
            and active_ply > 0
            and self.game.analysis_enabled
            and not (self.game.game_started and not self.game.clock_paused)
        ):
            annotation, missing = self._annotate_board_last_move(self.game.board)
            _set(annotation)
            if missing and evaluator is not None:
                sig = tuple(k for k, _ in missing)
                self._analysis_move_eval_signature = sig
                evaluator.request(sig, missing)
        else:
            _set(None)

    def refresh_moves(self):
        self.refresh_position_evaluation()
        self.refresh_navigation()
        if hasattr(self, "white_clock") and hasattr(self, "black_clock"):
            self.white_clock.refresh(self.game)
            self.black_clock.refresh(self.game)
        history = self.game.history_board()
        root_fen, move_ucis = self._history_signature(history)
        cur_moves = self.game.position.moves
        hist_moves = self.game.history_position().moves
        has_vars = self.game.has_analysis_variations()
        var_tree = self.game.analysis_variations() if has_vars else None
        if var_tree is not None and cur_moves != var_tree.current.path_moves():
            var_tree.align_to_moves(cur_moves)
        diverged = self.game._review_live is not None and (
            len(cur_moves) > len(hist_moves) or hist_moves[:len(cur_moves)] != cur_moves
        )
        if var_tree is not None and not var_tree.current.is_mainline:
            active_ply = None
            active_var_node_id = var_tree.current.id
        else:
            active_ply = None if diverged else len(cur_moves)
            active_var_node_id = None
        var_struct_version = var_tree.structure_version if var_tree is not None else 0
        palette = THEMES.get(self.interface_theme, THEMES["Blue"])
        fair_play_locked = self.is_fair_play_locked()
        manual_review = bool(
            move_ucis
            and getattr(self, "_manual_review_signature", None) == (root_fen, move_ucis)
        )
        annotate = bool((self.game.game_over or manual_review) and not fair_play_locked)
        fallback = bool(self._game_review_error)
        is_hustler = bool(getattr(history, "hustler_mode", False))
        rendered_key = (
            root_fen,
            move_ucis,
            annotate,
            fallback,
            self._stockfish_scores_version,
            self.interface_theme,
            is_hustler,
            var_struct_version,
        )
        if getattr(self, "_move_list_rendered_key", None) == rendered_key:
            if (
                getattr(self, "_move_list_active_ply", object()) != active_ply
                or getattr(self, "_move_list_active_var_node_id", object()) != active_var_node_id
            ):
                self._apply_active_move_highlight(
                    active_ply, palette, active_var_node_id=active_var_node_id
                )
            else:
                self.refresh_move_annotation()
            return

        starts_black, static_rows = self._build_static_move_rows(root_fen, hist_moves, annotate)
        logical_rows = ((len(hist_moves) + (2 if starts_black else 1)) // 2) if hist_moves else 0
        vars_by_anchor = var_tree.variations_by_anchor_ply() if var_tree is not None else {}

        logical_row_plies: list[list[int]] = [[] for _ in range(logical_rows)]
        for entry in static_rows:
            logical_row_plies[entry["row"]].append(entry["ply"])

        logical_to_table_row: dict[int, int] = {}
        scheduled_var_rows: list[tuple[int, object]] = []
        cursor_row = 0
        if logical_rows == 0:
            for var_root in vars_by_anchor.get(0, ()):
                scheduled_var_rows.append((cursor_row, var_root))
                cursor_row += 1
        else:
            for lrow in range(logical_rows):
                logical_to_table_row[lrow] = cursor_row
                cursor_row += 1
                anchors = [p - 1 for p in logical_row_plies[lrow]]
                if lrow == logical_rows - 1:
                    anchors.append(len(hist_moves))
                for anchor_ply in anchors:
                    for var_root in vars_by_anchor.get(anchor_ply, ()):
                        scheduled_var_rows.append((cursor_row, var_root))
                        cursor_row += 1
        needed_rows = cursor_row
        new_var_row_indices = tuple(r for r, _ in scheduled_var_rows)
        prev_var_rows = getattr(self, "_move_list_variation_rows", {})
        prev_var_row_indices = tuple(sorted(prev_var_rows.keys()))
        layout_changed = prev_var_row_indices != new_var_row_indices

        self.moves.setUpdatesEnabled(False)
        try:
            if layout_changed or (prev_var_rows and not scheduled_var_rows):
                self.moves.clearSpans()
                for old_r, (old_label, _) in prev_var_rows.items():
                    self.moves.removeCellWidget(old_r, 0)
                    old_label.deleteLater()
                    if old_r < self.moves.rowCount():
                        self.moves.setRowHeight(old_r, 24)
            row_count_changed = self.moves.rowCount() != needed_rows
            if row_count_changed:
                self.moves.setRowCount(needed_rows)
            if layout_changed:
                for lrow, trow in logical_to_table_row.items():
                    self.moves.setRowHeight(trow, 24)
            cell_cache = getattr(self, "_move_list_cell_cache", None)
            prev_base_key = getattr(self, "_move_list_cell_base_key", None)
            base_key = (root_fen, move_ucis, self.interface_theme, is_hustler)
            if cell_cache is None or row_count_changed or layout_changed or prev_base_key != base_key:
                cell_cache = {}
                self._move_list_cell_cache = cell_cache
                self._move_list_cell_base_key = base_key
            best_san_cache = getattr(self, "_move_list_best_san_cache", None)
            if best_san_cache is None:
                best_san_cache = {}
                self._move_list_best_san_cache = best_san_cache
            ply_coords = {}
            best_arrows = {}
            move_annotations = {}
            reviewed_moves = []
            prev_draw_check_by_color = {chess.WHITE: False, chess.BLACK: False}
            prev_classification = None
            prev_before_score = None
            seen_rows = set()
            last_mainline_row = -1
            last_column = None
            prev_active_ply = getattr(self, "_move_list_active_ply", None)
            for entry in static_rows:
                ply = entry["ply"]
                row = logical_to_table_row[entry["row"]]
                column = entry["column"]
                ply_coords[ply] = (row, column)
                last_mainline_row = row
                last_column = column
                if row not in seen_rows:
                    seen_rows.add(row)
                    num_key = (entry["fullmove_number"], palette["muted"])
                    num_item = self.moves.item(row, 0)
                    if num_item is None or cell_cache.get((row, 0)) != num_key or prev_active_ply is not None:
                        if num_item is None:
                            num_item = QTableWidgetItem()
                            self.moves.setItem(row, 0, num_item)
                        num_item.setText(str(entry["fullmove_number"]))
                        num_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                        num_item.setData(Qt.ItemDataRole.BackgroundRole, None)
                        num_item.setForeground(QColor(palette["muted"]))
                        num_font = num_item.font()
                        if num_font.bold():
                            num_font.setBold(False)
                            num_item.setFont(num_font)
                        cell_cache[(row, 0)] = num_key
                san_text = entry["san_text"]
                owned_mv = entry["owned_mv"]
                classification = None
                confirmed_best = False
                best_san = ""
                best_move_candidate = None
                if annotate:
                    before_key = entry["before_key"]
                    before_score = self._cached_eval_score(
                        before_key, entry["before_eval"], entry["before_is_mate"],
                        entry["before_turn"], allow_static_fallback=fallback,
                    )
                    after_score = self._cached_eval_score(
                        entry["after_key"], entry["after_eval"], entry["after_is_mate"],
                        entry["after_turn"], allow_static_fallback=fallback,
                    )
                    best_move = self._stockfish_best_moves.get(before_key)
                    second_best_score = self._stockfish_second_scores.get(before_key)
                    if best_move is not None and best_move != owned_mv:
                        san_cache_key = (ply, best_move)
                        if san_cache_key in best_san_cache:
                            best_san, best_move_candidate = best_san_cache[san_cache_key]
                        else:
                            pos_before = ChessPosition(entry["board_before_fen"], hustler_mode=is_hustler)
                            if pos_before.is_legal(best_move):
                                best_san = notation.san(entry["board_before_fen"], best_move, hustler_mode=is_hustler)
                                best_move_candidate = (best_move.from_square, best_move.to_square)
                            best_san_cache[san_cache_key] = (best_san, best_move_candidate)
                    if before_score is not None and after_score is not None:
                        classification, confirmed_best, reviewed = self._classify_static_entry(
                            entry, before_score, after_score, best_move, second_best_score,
                            prev_draw_check_by_color,
                            opponent_errored=(prev_classification in (MISTAKE, BLUNDER)),
                            prev_before_score=prev_before_score,
                        )
                        prev_classification = classification
                        prev_before_score = before_score
                        reviewed_moves.append(reviewed)
                        badge_cls = self._board_badge_classification(
                            classification,
                            confirmed_best=confirmed_best,
                            is_book=bool(entry.get("is_book")),
                            legal_move_count=entry.get("legal_move_count"),
                        )
                        if badge_cls is not None:
                            move_annotations[ply] = (owned_mv.to_square, badge_cls)
                    else:
                        prev_classification = None
                        prev_before_score = None
                else:
                    prev_classification = None
                    prev_before_score = None
                label_text = f"{san_text} {classification.symbol}" if classification is not None else san_text
                color_key = classification.color if classification is not None else None
                if classification is not None:
                    alt_tip_score = (
                        second_best_score
                        if confirmed_best or classification not in (GREAT, BRILLIANT)
                        else before_score
                    )
                    tip = explain_move_classification(
                        classification,
                        before_score=before_score,
                        after_score=after_score,
                        second_best_score=alt_tip_score,
                        mover_is_white=entry["mover"],
                        best_san=best_san,
                        is_book=entry["is_book"],
                        is_sacrifice=entry["is_sacrifice"],
                    )
                    if classification.symbol not in ("!", "!!") and best_move_candidate is not None:
                        best_arrows[ply] = best_move_candidate
                else:
                    tip = (
                        explain_move_classification(
                            None,
                            is_book=bool(entry.get("is_book")),
                            is_best=bool(
                                confirmed_best
                                and not entry.get("is_book")
                                and entry.get("legal_move_count", 0) > 1
                            ),
                        )
                        if annotate
                        else ""
                    )
                cell_state = (label_text, color_key, tip, ply)
                item = self.moves.item(row, column)
                if item is None or cell_cache.get((row, column)) != cell_state or ply == prev_active_ply:
                    if item is None:
                        item = QTableWidgetItem()
                        self.moves.setItem(row, column, item)
                    item.setText(label_text)
                    item.setData(Qt.ItemDataRole.UserRole, ply)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if color_key is not None:
                        item.setForeground(QColor(color_key))
                    else:
                        item.setData(Qt.ItemDataRole.ForegroundRole, None)
                    item.setToolTip(tip)
                    font = item.font()
                    if font.bold():
                        font.setBold(False)
                        item.setFont(font)
                    cell_cache[(row, column)] = cell_state
            if starts_black and logical_rows:
                first_mainline_row = logical_to_table_row[0]
                if self.moves.item(first_mainline_row, 1) is not None:
                    self.moves.takeItem(first_mainline_row, 1)
            if logical_rows and last_column == 1 and self.moves.item(last_mainline_row, 2) is not None:
                self.moves.takeItem(last_mainline_row, 2)

            new_var_row_widgets = {}
            new_var_node_to_row = {}
            avail_w = max(200, self.moves.viewport().width() - 6)
            for var_table_row, var_root in scheduled_var_rows:
                for col in (0, 1, 2):
                    if self.moves.item(var_table_row, col) is not None:
                        self.moves.takeItem(var_table_row, col)
                self.moves.setSpan(var_table_row, 0, 1, 3)
                label = QLabel()
                label.setObjectName("moveVariationRow")
                label.setTextFormat(Qt.TextFormat.RichText)
                label.setWordWrap(True)
                label.setOpenExternalLinks(False)
                label.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
                label.setStyleSheet(
                    f"background: {palette['alternate']}; "
                    f"border-left: 2px solid {palette['accent']}; "
                    "padding: 2px 6px 2px 10px; font-size: 11px;"
                )
                label.setText(self._format_variation_html(var_root, active_var_node_id, palette))
                label.linkActivated.connect(self._on_variation_link_clicked)
                self.moves.setCellWidget(var_table_row, 0, label)
                h = max(22, label.heightForWidth(avail_w) + 6)
                self.moves.setRowHeight(var_table_row, h)
                new_var_row_widgets[var_table_row] = (label, var_root)
                for nid in self._collect_variation_node_ids(var_root):
                    new_var_node_to_row[nid] = var_table_row

            self._move_list_variation_rows = new_var_row_widgets
            self._move_list_var_node_to_row = new_var_node_to_row
            self._move_list_rendered_key = rendered_key
            self._move_list_ply_coords = ply_coords
            self._move_list_best_arrows = best_arrows
            self._move_list_annotations = move_annotations
            self._move_list_active_ply = None
            self._move_list_active_var_node_id = None
            self._game_summary = compute_game_summary(reviewed_moves) if annotate else None
            review_complete = (
                self._game_summary is not None
                and len(reviewed_moves) == len(static_rows)
                and self._review_progress_for_signature((root_fen, move_ucis)) is None
            )
            if (
                self.game.game_over
                and review_complete
                and hasattr(self, "game_history")
                and getattr(self, "_last_saved_external_id", None)
            ):
                w_sum = self._game_summary.white
                b_sum = self._game_summary.black
                self.game_history.update_accuracy(
                    self._last_saved_external_id,
                    w_sum.accuracy if w_sum.evaluated_moves else None,
                    b_sum.accuracy if b_sum.evaluated_moves else None,
                )
            self._apply_active_move_highlight(
                active_ply, palette, active_var_node_id=active_var_node_id
            )
            self.refresh_game_review(_sync_moves=False)
        finally:
            self.moves.setUpdatesEnabled(True)

    def _compute_manual_review_summary(self, root_fen, move_stack, fallback):
        _, static_rows = self._build_static_move_rows(root_fen, move_stack, True)
        reviewed_moves = []
        prev_draw_check_by_color = {chess.WHITE: False, chess.BLACK: False}
        prev_classification = None
        prev_before_score = None
        for entry in static_rows:
            before_key = entry["before_key"]
            before_score = self._cached_eval_score(
                before_key, entry["before_eval"], entry["before_is_mate"],
                entry["before_turn"], allow_static_fallback=fallback,
            )
            after_score = self._cached_eval_score(
                entry["after_key"], entry["after_eval"], entry["after_is_mate"],
                entry["after_turn"], allow_static_fallback=fallback,
            )
            if before_score is None or after_score is None:
                prev_classification = None
                prev_before_score = None
                continue
            best_move = self._stockfish_best_moves.get(before_key)
            second_best_score = self._stockfish_second_scores.get(before_key)
            classification, _, reviewed = self._classify_static_entry(
                entry, before_score, after_score, best_move, second_best_score,
                prev_draw_check_by_color,
                opponent_errored=(prev_classification in (MISTAKE, BLUNDER)),
                prev_before_score=prev_before_score,
            )
            prev_classification = classification
            prev_before_score = before_score
            reviewed_moves.append(reviewed)
        return compute_game_summary(reviewed_moves)

    def _review_progress_for_signature(self, signature) -> tuple[int, int] | None:
        if signature != self._game_review_signature or self._game_review_error:
            return None
        expected = getattr(self, "_game_review_expected_keys", set())
        if not expected:
            self._game_review_waiting_for_scores = False
            return None
        require_multipv = bool(getattr(self, "_game_review_require_multipv", False))
        missing = {
            k for k in expected
            if k not in self._stockfish_scores
            or (require_multipv and k not in self._stockfish_multipv_keys)
        }
        if not missing:
            self._game_review_waiting_for_scores = False
            return None
        if not getattr(self, "_game_review_waiting_for_scores", False):
            return None
        done = len(expected) - len(missing)
        return (done, len(expected))

    def refresh_game_review(self, *, _sync_moves: bool = True):
        if not hasattr(self, "review_panel"):
            return
        fair_play_locked = self.is_fair_play_locked()
        history = self.game.history_board()
        moves = history.moves_tuple if hasattr(history, "moves_tuple") else history.move_stack
        has_moves = bool(moves)
        if fair_play_locked:
            self.review_panel.set_summary(None, evaluating=False, has_moves=has_moves, online_active=True)
            return
        current_sig = self._history_signature(history)
        progress = self._review_progress_for_signature(current_sig)
        manual_review = has_moves and getattr(self, "_manual_review_signature", None) == current_sig
        if self.game.game_over or manual_review:
            rendered = getattr(self, "_move_list_rendered_key", None)
            moves_in_sync = (
                rendered is not None
                and rendered[0] == current_sig[0]
                and rendered[1] == current_sig[1]
                and rendered[2] is True
                and rendered[3] == bool(self._game_review_error)
                and rendered[4] == self._stockfish_scores_version
            )
            if _sync_moves and not moves_in_sync and hasattr(self, "moves"):
                self.refresh_moves()
                return
            summary = getattr(self, "_game_summary", None)
            self.review_panel.set_summary(
                summary,
                evaluating=(summary is None and has_moves) or (progress is not None),
                has_moves=has_moves,
                online_active=False,
                progress=progress,
            )
            return
        self.review_panel.set_summary(None, evaluating=False, has_moves=has_moves, online_active=False)

    def trigger_engine_analysis(self, checked):
        if self.is_fair_play_locked():
            self.analysis_action.setChecked(False)
            self.analysis_button.setChecked(False)
            self.game.result_text = f"Engine analysis is disabled during {self._fair_play_block_reason()}."
            return
        if hasattr(self, "engine_panel") and not self.engine_panel.isVisible():
            self.toggle_analysis(True, open_window=True)
            return
        self.toggle_analysis(bool(checked), open_window=bool(checked))

    def toggle_analysis(self, enabled, *, open_window=True):
        if enabled and self.is_fair_play_locked():
            self.analysis_action.setChecked(False)
            self.analysis_button.setChecked(False)
            self.game.result_text = f"Engine analysis is disabled during {self._fair_play_block_reason()}."
            return
        self.game.analysis_enabled = enabled
        self.game._pending_one_shot_analysis = False
        self.game.analysis_revision += 1
        self.game._analysis_completed_key = None
        if enabled and hasattr(self, "engine_panel"):
            self.engine_panel.clear_follow_state()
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
        self.refresh_move_annotation()

    def open_engine_analysis(self, *, exit_focus=True):
        if self.is_fair_play_locked():
            self.engine_toggle.setChecked(False)
            self.game.result_text = f"Engine analysis is disabled during {self._fair_play_block_reason()}."
            return
        if hasattr(self, "sidebar_action") and not self.sidebar_action.isChecked():
            self.sidebar_action.setChecked(True)
            self.apply_visibility()
        if exit_focus and hasattr(self, "focus_action") and self.focus_action.isChecked():
            self.focus_action.setChecked(False)
            self.apply_visibility()
        self.engine_toggle.blockSignals(True)
        self.engine_toggle.setChecked(True)
        self.engine_toggle.blockSignals(False)
        if hasattr(self, "sidebar_tabs"):
            self.sidebar_tabs.setCurrentWidget(self.engine_panel)
        else:
            self.engine_panel.show()
            self.engine_panel.raise_()
            self.engine_panel.activateWindow()

    def set_analysis_window_visible(self, visible):
        if visible and self.is_fair_play_locked():
            self.engine_toggle.setChecked(False)
            self.game.result_text = f"Engine analysis is disabled during {self._fair_play_block_reason()}."
            return
        if visible:
            self.open_engine_analysis(exit_focus=False)
        else:
            self.engine_panel.close()

    def sync_engine_output(self):
        """Playing-engine searches do not populate the Stockfish analysis panel."""
        if hasattr(self, "engine_panel") and self.engine_panel.isVisible():
            self.engine_panel.refresh_preview()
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
            second_best_score = info.second_best_score
            if second_best_score is None and len(evaluations) >= 2:
                try:
                    ranked = GameReviewEvaluator._rank_valid(evaluations, source)
                    if ranked.score == info.score:
                        second_best_score = ranked.second_best_score
                except Exception:
                    pass
            has_mpv = second_best_score is not None
            updated = self._record_stockfish_score(
                (history.root_fen, history.moves),
                score,
                info.depth,
                best_move=best_move,
                second_best_score=second_best_score,
                has_multipv=has_mpv,
            )
            self._position_engine_score = (token, score_text)
            manual_review = (
                getattr(self, "_manual_review_signature", None)
                == self._history_signature(self.game.history_board())
            )
            if updated and (self.game.game_over or manual_review):
                self.refresh_moves()
            else:
                self.refresh_position_evaluation()
                if updated:
                    self.refresh_move_annotation()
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
