"""Display-only PV navigation with sandboxed board experimentation."""
import time

from otb_chess.chess_backend import values as chess
from otb_chess.chess_backend.position import ChessPosition
from otb_chess_core import Move


class VariationPreview:
    variation_preview = None
    _analysis_context_epoch = 0

    def _variations_dialog_active(self):
        owner = getattr(self, "owner", None)
        dlg = getattr(owner, "move_variations_dialog", None)
        if dlg is None or not dlg.isVisible():
            return False
        if getattr(self, "online_session", None) is not None and self.online_session.active:
            return False
        if getattr(owner, "puzzle_session", None) is not None:
            return False
        return True

    def analysis_position_token(self):
        board = self.board
        board_ver = getattr(board, "_version", None)
        hist_board = self.history_board()
        if board_ver is not None:
            fast_key = (id(board), board_ver, id(hist_board), self.game_started, self.game_over)
            if fast_key == getattr(self, "_analysis_token_fast_key", None):
                return self._analysis_token_cached
        else:
            fast_key = None
        position = (id(board), self.position.history(),
                    id(hist_board), self.game_started, self.game_over)
        if position != getattr(self, '_analysis_position', None):
            self._analysis_position = position
            self._analysis_revision = getattr(self, '_analysis_revision', 0) + 1
        token = position + (self._analysis_revision,)
        if fast_key is not None:
            self._analysis_token_fast_key = fast_key
            self._analysis_token_cached = token
        return token

    def begin_variation(self, source, moves, token, number=1, *, allow_followed_anchor=False):
        self.validate_variation()
        if allow_followed_anchor:
            hustler = bool(getattr(self, 'effective_hustler_mode', lambda: False)())
            try:
                positions = [
                    position.legacy_board
                    for position in ChessPosition(source, hustler_mode=hustler).variation_positions(moves)
                ]
            except ValueError:
                return False
            bound_token = self.analysis_position_token()
        else:
            if token != self.analysis_position_token() or source != self.board.fen():
                return False
            try:
                positions = [position.legacy_board for position in self.position.variation_positions(moves)]
            except ValueError:
                return False
            bound_token = token
        if len(positions) == 1:
            return False
        if self.variation_preview is None:
            clocks = {key: getattr(self, key) for key in
                      ('white_time', 'black_time', 'active_clock_color', 'clock_paused')}
        else:
            clocks = self.variation_preview['clocks']
        self.variation_preview = dict(token=bound_token, clocks=clocks, positions=positions,
                                      index=0, number=number,
                                      experiment=None, experiment_index=0)
        self.clock_paused = True
        self.selected = self.drag_piece = self.drag_world = None
        self.was_drag = False
        self.move_animation = None
        return True

    @property
    def preview_board(self):
        state = self.variation_preview
        if state is not None:
            exp = state.get('experiment')
            if exp:
                return exp[state['experiment_index']]
            return state['positions'][state['index']]
        return None

    @property
    def preview_description(self):
        state = self.variation_preview
        if not state:
            return ''
        exp = state.get('experiment')
        if exp and state['experiment_index'] > 0:
            n = state['experiment_index']
            prefix = f"Variation Preview · Variation {state['number']}" if state['number'] else "Variation Preview"
            return f"{prefix} — Exploring (+{n} move{'s' if n != 1 else ''})"
        return (f"Variation Preview · Variation {state['number']} — Move "
                f"{state['index']}/{len(state['positions'])-1}")

    def clear_variation_experiment(self):
        state = self.variation_preview
        if state is not None:
            if state['number'] == 0:
                self.end_variation(resume=False)
                return
            state['experiment'] = None
            state['experiment_index'] = 0
        self.selected = self.drag_piece = self.drag_world = None
        self.was_drag = False

    def step_variation(self, delta):
        self.validate_variation()
        state = self.variation_preview
        if state is not None:
            exp = state.get('experiment')
            if exp:
                target = state['experiment_index'] + delta
                if target <= 0:
                    if state['number'] == 0:
                        self.end_variation(resume=False)
                        self.selected = self.drag_piece = self.drag_world = None
                        self.was_drag = False
                        return
                    state['experiment'] = None
                    state['experiment_index'] = 0
                    if target < 0:
                        state['index'] = max(0, min(len(state['positions']) - 1, state['index'] + target))
                else:
                    state['experiment_index'] = min(len(exp) - 1, target)
            else:
                state['index'] = max(0, min(len(state['positions'])-1, state['index']+delta))
            self.selected = self.drag_piece = self.drag_world = None
            self.was_drag = False

    def end_variation(self, resume=True):
        state = self.variation_preview
        if state is None:
            return
        self.variation_preview = None
        # Never restore any board or old clocks over a replacement game.
        if state['token'] == self.analysis_position_token():
            for key, value in state['clocks'].items():
                setattr(self, key, value)
        elif state['token'][0] == id(self.board):
            # External mutation of this board: release only our temporary pause.
            self.clock_paused = state['clocks']['clock_paused']
        self.last_clock_tick = time.perf_counter()
        if resume:
            self.maybe_request_engine_move()

    def validate_variation(self):
        if self.variation_preview is not None and self.variation_preview['token'] != self.analysis_position_token():
            self.end_variation(resume=False)

    def human_can_move(self):
        if self.variation_preview is not None or self._variations_dialog_active():
            return True
        return super().human_can_move()

    def try_move(self, fr, to, is_engine=False, promotion=None, is_remote=False, silent_illegal=False):
        sandbox_dialog = (self.variation_preview is None and not is_engine
                          and not is_remote and self._variations_dialog_active())
        if self.variation_preview is not None or sandbox_dialog:
            if is_engine or is_remote or fr is None or to is None or fr == to:
                return False
            self.validate_variation()
            state = self.variation_preview
            if state is None and not sandbox_dialog:
                return False
            base = ChessPosition.from_board(self.display_board, copy=True)
            p = base.piece_at(fr)
            if not p or p.color != base.turn:
                return False
            if p.piece_type == chess.PAWN and chess.square_rank(to) in (0, 7):
                choices = base.promotion_choices(fr, to)
                if not choices:
                    if not silent_illegal:
                        self.play_game_sound(self.sound_illegal)
                    return False
                if promotion is None:
                    token = state['token'] if state is not None else self.analysis_position_token()
                    promotion = self.choose_promotion(p.color, to)
                    if state is not None:
                        if self.variation_preview is not state or self.analysis_position_token() != token:
                            return False
                    elif self.variation_preview is not None or not self._variations_dialog_active() or self.analysis_position_token() != token:
                        return False
                if promotion not in choices:
                    return False
            try:
                mv = Move(fr, to, promotion=promotion)
            except ValueError:
                if not silent_illegal:
                    self.play_game_sound(self.sound_illegal)
                return False
            if not base.is_legal(mv):
                if not silent_illegal:
                    self.play_game_sound(self.sound_illegal)
                return False
            details = base.move_details(mv)
            capture, castle = details.capture, details.castling
            base.apply(mv)
            next_board = base.legacy_board
            if state is None:
                token = self.analysis_position_token()
                clocks = {key: getattr(self, key) for key in
                          ('white_time', 'black_time', 'active_clock_color', 'clock_paused')}
                origin = self.board.copy()
                self.variation_preview = dict(
                    token=token, clocks=clocks, positions=[origin],
                    index=0, number=0,
                    experiment=[origin.copy(), next_board], experiment_index=1,
                )
                self.clock_paused = True
            else:
                exp = state.get('experiment')
                if exp is None:
                    state['experiment'] = [state['positions'][state['index']].copy(), next_board]
                    state['experiment_index'] = 1
                else:
                    state['experiment'] = exp[:state['experiment_index'] + 1] + [next_board]
                    state['experiment_index'] += 1
            self.selected = self.drag_piece = self.drag_world = None
            self.was_drag = False
            self.move_animation = None
            if base.termination() is not None:
                self.play_game_sound(self.sound_game_end)
            else:
                hustler = bool(getattr(self, "effective_hustler_mode", lambda: False)())
                sound = (self.sound_promote if promotion else self.sound_castle if castle
                         else self.sound_check if (not hustler and base.is_check())
                         else self.sound_capture if capture else self.sound_move)
                self.play_game_sound(sound)
            return True
        moved = super().try_move(fr, to, is_engine=is_engine, promotion=promotion,
                                 is_remote=is_remote, silent_illegal=silent_illegal)
        if moved:
            self.analysis_position_token()
        return moved

    def legal_targets(self):
        if self.variation_preview is not None or self._variations_dialog_active():
            if self.selected is None:
                return set()
            return {mv.to_square for mv in self.display_board.legal_moves if mv.from_square == self.selected}
        return super().legal_targets()

    def update_clock(self):
        self.validate_variation()
        if self.variation_preview is None:
            super().update_clock()

    def apply_pending_engine_move(self):
        if self.variation_preview is None:
            super().apply_pending_engine_move()

    def maybe_request_engine_move(self):
        if self.variation_preview is None:
            super().maybe_request_engine_move()

    def hit_clock(self):
        if self.variation_preview is None:
            super().hit_clock()

    def stop_clock(self):
        if self.variation_preview is None:
            super().stop_clock()

    def clocks_editable(self):
        return self.variation_preview is None and super().clocks_editable()

    def reset_clock(self):
        self.end_variation(resume=False)
        return super().reset_clock()

    def set_engine_enabled(self, enabled):
        self.end_variation(resume=False)
        return super().set_engine_enabled(enabled)

    def offer_draw(self):
        self.end_variation(resume=False)
        return super().offer_draw()

    def load_document(self, *args, **kwargs):
        self._analysis_context_epoch = getattr(self, '_analysis_context_epoch', 0) + 1
        self.end_variation(resume=False)
        return super().load_document(*args, **kwargs)

    def start_game(self, *args, **kwargs):
        self._analysis_context_epoch = getattr(self, '_analysis_context_epoch', 0) + 1
        self.end_variation(resume=False)
        return super().start_game(*args, **kwargs)

    def continue_from_position(self, *args, **kwargs):
        self._analysis_context_epoch = getattr(self, '_analysis_context_epoch', 0) + 1
        self.end_variation(resume=False)
        return super().continue_from_position(*args, **kwargs)

    def reset_board(self):
        self._analysis_context_epoch = getattr(self, '_analysis_context_epoch', 0) + 1
        self.end_variation(resume=False)
        return super().reset_board()

    def takeback(self):
        self.end_variation(resume=False)
        return super().takeback()

    def resign(self, *args, **kwargs):
        self.end_variation(resume=False)
        return super().resign(*args, **kwargs)


    def navigate_to_ply(self, ply):
        self.end_variation(resume=False)
        return super().navigate_to_ply(ply)

    def navigate_variation_step(self, step):
        self.end_variation(resume=False)
        return super().navigate_variation_step(step)

    def navigate_to_variation_node(self, node_id):
        self.end_variation(resume=False)
        return super().navigate_to_variation_node(node_id)

    def return_to_live(self):
        self.end_variation(resume=False)
        return super().return_to_live()
