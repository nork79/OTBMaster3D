"""Non-modal presentation of engine results; no engine lifecycle ownership."""
from PySide6.QtCore import Qt, Signal, QByteArray, QPoint
from PySide6.QtGui import QShortcut, QKeySequence, QTextCursor, QColor
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QPlainTextEdit,
    QTextEdit, QFormLayout, QSpinBox, QDoubleSpinBox, QSplitter, QStackedWidget, QWidget,
)
from otb_chess.chess_backend.position import ChessPosition


class VariationText(QPlainTextEdit):
    selected_move = Signal(int, int)
    move_spans = ()
    click_spans = ()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            position = self.cursorForPosition(event.position().toPoint()).position()
            for line, spans in enumerate(self.click_spans or self.move_spans):
                for ply, (start, end) in enumerate(spans, 1):
                    if start <= position < end:
                        self.selected_move.emit(line, ply)
                        return


class EngineAnalysisWindow(QWidget):
    """Docked Engine Analysis tab panel with inline settings toggle and variation preview."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setObjectName('engineAnalysisDialog')
        self.lines = []
        self.best_lines = []
        self.candidates = {}
        self.candidate_position = None
        self.anchor_state = None
        self._following_active = False
        self._following_moves = ()
        self._returned_to_anchor = False
        self._deviation_reload_pending = False

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(6)

        self.header_row = QHBoxLayout()
        self.header_row.setContentsMargins(0, 0, 0, 0)
        self.header_row.setSpacing(6)
        self.settings_button = QPushButton('⚙')
        self.settings_button.setObjectName('analysisSettingsToggle')
        self.settings_button.setCheckable(True)
        self.settings_button.setFixedHeight(28)
        self.settings_button.setToolTip('Configure Stockfish analysis options (lines, depth, time, threads, hash).')
        self.settings_button.clicked.connect(lambda *_: self.set_settings_open(self.settings_button.isChecked()))
        root_layout.addLayout(self.header_row)

        self.mode_stack = QStackedWidget()
        root_layout.addWidget(self.mode_stack, 1)

        self.analysis_page = QWidget()
        self.content_layout = QVBoxLayout(self.analysis_page)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(6)
        self.mode_stack.addWidget(self.analysis_page)

        self.settings_page = QWidget()
        self.settings_layout = QVBoxLayout(self.settings_page)
        self.settings_layout.setContentsMargins(2, 4, 2, 2)
        self.settings_layout.setSpacing(6)
        self.mode_stack.addWidget(self.settings_page)

        self.line_view = VariationText()
        self.line_view.setMinimumHeight(90)
        self.line_view.setReadOnly(True)
        self.line_view.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        self.line_view.setPlaceholderText('Engine variations will appear here. Click a move to preview.')
        self.line_view.selected_move.connect(self.select_move)
        self.best_view = VariationText()
        self.best_view.setMinimumHeight(90)
        self.best_view.setReadOnly(True)
        self.best_view.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        self.best_view.setPlaceholderText('Best three moves found for this position.')
        self.best_view.selected_move.connect(lambda index, ply: self.select_move(index, ply, best=True))
        self.selected_variation = None
        self.context = QLabel('Click a variation move to preview its position on the board.')
        self.context.setObjectName('hint')
        self.context.setWordWrap(True)
        self.previous = QPushButton('◀')
        self.previous.setObjectName('moveNavigation')
        self.previous.setFixedHeight(26)
        self.previous.setToolTip('Previous variation move')
        self.next = QPushButton('▶')
        self.next.setObjectName('moveNavigation')
        self.next.setFixedHeight(26)
        self.next.setToolTip('Next variation move')
        self.return_button = QPushButton('Return')
        self.return_button.setObjectName('moveNavigation')
        self.return_button.setFixedHeight(26)
        self.return_button.setToolTip('Return to current board position')
        self.previous.clicked.connect(lambda *_: self.step(-1))
        self.next.clicked.connect(lambda *_: self.step(1))
        self.return_button.clicked.connect(lambda *_: self.return_to_current())
        self.navigation = QHBoxLayout()
        self.navigation.setSpacing(4)
        self.navigation.addWidget(self.previous, 1)
        self.navigation.addWidget(self.next, 1)
        self.navigation.addWidget(self.return_button, 2)
        for key, callback in (('Left', lambda: self.step(-1)), ('Right', lambda: self.step(1)),
                              ('Escape', self.return_to_current)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)

    @staticmethod
    def isModal():
        return False

    def set_settings_open(self, open_settings: bool):
        is_open = bool(open_settings)
        self.settings_button.blockSignals(True)
        self.settings_button.setChecked(is_open)
        self.settings_button.blockSignals(False)
        self.mode_stack.setCurrentIndex(1 if is_open else 0)

    def _update_settings_badge(self):
        opts = self.owner.game.cfg.get('analysis_options', {})
        pv = opts.get('multipv', 3)
        depth = opts.get('depth', 20)
        secs = opts.get('seconds', 1.0)
        self.settings_button.setText(f'⚙ {pv}PV · D{depth} · {secs:g}s')

    def finish_layout(self):
        self.analysis_splitter = QSplitter(Qt.Orientation.Vertical)
        for title, view in (('Best three moves', self.best_view), ('Live analysis', self.line_view)):
            pane = QWidget()
            layout = QVBoxLayout(pane)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(3)
            lbl = QLabel(title)
            lbl.setObjectName('section')
            layout.addWidget(lbl)
            layout.addWidget(view)
            self.analysis_splitter.addWidget(pane)
        self.analysis_splitter.setChildrenCollapsible(False)
        self.analysis_splitter.setSizes([140, 140])
        self.analysis_splitter.setStretchFactor(0, 1)
        self.analysis_splitter.setStretchFactor(1, 1)
        self.content_layout.addWidget(self.analysis_splitter, 1)
        self.content_layout.addWidget(self.context)
        self.content_layout.addLayout(self.navigation)

        title = QLabel('Analysis Engine Settings')
        title.setObjectName('section')
        self.settings_layout.addWidget(title)
        form = QFormLayout()
        form.setSpacing(6)
        self.options = {}
        saved = self.owner.game.cfg.get('analysis_options', {})
        for key, label, tip, low, high, default in (
                ('multipv', 'Lines', 'Number of variation lines (MultiPV)', 1, 20, 3),
                ('depth', 'Max depth', 'Maximum search depth (0 = unlimited)', 0, 99, 20),
                ('seconds', 'Time (s)', 'Maximum search time in seconds', .1, 60, 1),
                ('threads', 'Threads', 'CPU threads used by Stockfish', 1, 64, 1),
                ('hash_mb', 'Hash (MB)', 'Hash table memory in megabytes', 16, 4096, 64)):
            control = QDoubleSpinBox() if key == 'seconds' else QSpinBox()
            # Reserve space for Windows' side-by-side arrows in the themed stylesheet.
            control.setObjectName('analysisOption')
            control.setRange(low, high)
            control.setValue(saved.get(key, default))
            control.setToolTip(tip)
            control.setKeyboardTracking(False)
            control.valueChanged.connect(self.change_options)
            self.options[key] = control
            lbl = QLabel(label)
            lbl.setToolTip(tip)
            form.addRow(lbl, control)
        self.settings_layout.addLayout(form)
        note = QLabel('Search stops at the time or depth limit, whichever comes first.')
        note.setObjectName('hint')
        note.setWordWrap(True)
        self.settings_layout.addWidget(note)
        done_btn = QPushButton('Back to Analysis')
        done_btn.setObjectName('primary')
        done_btn.clicked.connect(lambda *_: self.set_settings_open(False))
        self.settings_layout.addWidget(done_btn)
        self.settings_layout.addStretch(1)
        self._update_settings_badge()
        self.refresh_preview()

    @staticmethod
    def _move_key(move):
        return (move.from_square, move.to_square, move.promotion)

    @classmethod
    def _matching_line_indices(cls, lines, followed_keys):
        k = len(followed_keys)
        return [
            idx for idx, (_, moves, _) in enumerate(lines)
            if len(moves) >= k
            and tuple(cls._move_key(m) for m in moves[:k]) == followed_keys
        ]

    def clear_follow_state(self, *, clear_views=False):
        self.anchor_state = None
        self._following_active = False
        self._following_moves = ()
        self._returned_to_anchor = False
        self._deviation_reload_pending = False
        if clear_views:
            self.candidates.clear()
            self.candidate_position = None
            self.best_lines = []
            self.best_view.clear()
            self.lines = []
            self.line_view.clear()

    def is_following_variation(self) -> bool:
        return bool(self._following_active and self._following_moves)

    def is_preserving_variations(self) -> bool:
        return bool(self._following_active or self._returned_to_anchor)

    def consume_deviation_reload(self) -> bool:
        pending = bool(self._deviation_reload_pending)
        self._deviation_reload_pending = False
        return pending

    def sync_board_follow(self) -> str:
        anchor = self.anchor_state
        if anchor is None or not (self.lines or self.best_lines):
            self._following_active = False
            self._following_moves = ()
            self._returned_to_anchor = False
            return 'none'
        g = self.owner.game
        fair_play_locked = hasattr(self.owner, 'is_fair_play_locked') and self.owner.is_fair_play_locked()
        online_active = g.online_session is not None and g.online_session.active
        if not self.isVisible() or fair_play_locked or online_active:
            self.clear_follow_state()
            return 'none'
        same_context = (
            g.game_started == anchor['game_started']
            and g.game_over == anchor['game_over']
            and getattr(g, '_analysis_context_epoch', 0) == anchor['context_epoch']
        )
        cur_history = g.position.history()
        anchor_history = anchor['history']
        anchor_len = len(anchor_history.moves)
        if (
            same_context
            and cur_history.root_fen == anchor_history.root_fen
            and len(cur_history.moves) >= anchor_len
            and tuple(self._move_key(m) for m in cur_history.moves[:anchor_len])
            == tuple(self._move_key(m) for m in anchor_history.moves)
        ):
            followed = cur_history.moves[anchor_len:]
            if followed:
                followed_keys = tuple(self._move_key(m) for m in followed)
                if (
                    self._matching_line_indices(self.lines, followed_keys)
                    or self._matching_line_indices(self.best_lines, followed_keys)
                ):
                    self._following_active = True
                    self._following_moves = followed
                    self._returned_to_anchor = False
                    if g.analysis_busy and g.analysis_engine is not None:
                        g.analysis_engine.stop_search()
                    return 'following'
            else:
                if self._following_active:
                    self._following_active = False
                    self._following_moves = ()
                    self._returned_to_anchor = True
                    return 'returned_to_anchor'
                if self._returned_to_anchor:
                    return 'returned_to_anchor'
                return 'none'
        was_following = self._following_active or self._returned_to_anchor
        self.clear_follow_state(clear_views=True)
        if was_following and same_context:
            self._deviation_reload_pending = True
            return 'deviated'
        return 'none'

    def change_options(self):
        game = self.owner.game
        game.cfg['analysis_options'] = {key: control.value() for key, control in self.options.items()}
        game.analysis_revision += 1
        game._analysis_completed_key = None
        game.engine_output = None
        game.analysis_stamp = 0
        self.clear_follow_state(clear_views=True)
        if game.analysis_engine is not None:
            game.analysis_engine.stop_search()
        self._update_settings_badge()
        game.persist()

    def present(self, source, evaluations, token, prefix=''):
        self.lines = self.render_lines(self.line_view, source, evaluations, token)
        if token is not None and token == self.owner.game.analysis_position_token():
            position_key = (source, token)
            if position_key != self.candidate_position:
                self.candidates.clear()
                self.candidate_position = position_key
            position = ChessPosition(source)
            for info in evaluations:
                if (info.source_fen != source or not info.pv or info.score is None
                        or (info.score.mate is None and info.score.centipawns is None)):
                    continue
                if len(position.variation_positions(info.pv[:1], truncate=True)) < 2:
                    continue
                # Retain each move's best score, even when deeper analysis revises it down.
                move = info.pv[0]
                key = (move.from_square, move.to_square, move.promotion)
                previous = self.candidates.get(key)
                if previous is None or (
                        self.rank_score(info, position.turn), info.depth or 0) > (
                        self.rank_score(previous, position.turn), previous.depth or 0):
                    self.candidates[key] = info
            best = sorted(self.candidates.values(),
                          key=lambda info: self.rank_score(info, position.turn), reverse=True)[:3]
            self.best_lines = self.render_lines(self.best_view, source, best, token)
            if self.lines or self.best_lines:
                g = self.owner.game
                self.anchor_state = {
                    'token': token,
                    'source': source,
                    'history': g.position.history(),
                    'game_started': g.game_started,
                    'game_over': g.game_over,
                    'context_epoch': getattr(g, '_analysis_context_epoch', 0),
                }
                self._following_active = False
                self._following_moves = ()
                self._returned_to_anchor = False
                self._deviation_reload_pending = False
        self.refresh_preview()

    @staticmethod
    def rank_score(info, white_to_move):
        score = info.score
        side = 1 if white_to_move else -1
        if score.mate is not None:
            mate = side * score.mate
            return (2, -mate) if mate > 0 else (0, -mate)
        return (1, side * score.centipawns)

    def render_lines(self, view, source, evaluations, token, separator='\n'):
        lines, texts, all_spans, all_click_spans = [], [], [], []
        offset = 0
        for info in evaluations:
            if info.source_fen != source:
                continue
            position = ChessPosition(source)
            moves, san = [], []
            positions = position.variation_positions(info.pv, truncate=True)
            for position, move in zip(positions[:-1], info.pv):
                if position.turn:
                    san.append(f'{position.fullmove_number}.')
                elif not san:
                    san.append(f'{position.fullmove_number}...')
                san.append(position.san(move))
                moves.append(move)
            score = info.score
            value = ('—' if score is None else f'Mate {score.mate:+d}' if score.mate is not None
                     else f'{score.centipawns / 100:+.2f}' if score.centipawns is not None else '—')
            text = f"{value}   Depth {info.depth if info.depth is not None else '-'}   "
            spans, click_spans = [], []
            pending_prefix = None
            for word in san:
                start = offset + len(text)
                text += word + ' '
                end = offset + len(text) - 1
                if word.endswith('.'):
                    pending_prefix = start
                else:
                    spans.append((start, end))
                    click_spans.append((pending_prefix if pending_prefix is not None else start, end))
                    pending_prefix = None
            text = text.rstrip()
            texts.append(text)
            all_spans.append(spans)
            all_click_spans.append(click_spans)
            offset += len(text) + len(separator)
            lines.append((source, tuple(moves), token))
        view.setPlainText(separator.join(texts))
        view.move_spans = all_spans
        view.click_spans = all_click_spans
        return lines

    def select_move(self, index, ply, best=False):
        if self.select_line(index, best=best):
            self.owner.toggle_analysis(False)
            self.owner.game.step_variation(ply)
            self.refresh_preview()

    def select_line(self, index, best=False):
        lines = self.best_lines if best else self.lines
        if 0 <= index < len(lines):
            source, moves, token = lines[index]
            allow_anchor = bool(
                self.is_preserving_variations()
                and self.anchor_state is not None
                and token == self.anchor_state['token']
            )
            if not self.owner.game.begin_variation(
                source, moves, token, index + 1, allow_followed_anchor=allow_anchor
            ):
                self.context.setText('This variation is stale or unavailable. Wait for current analysis.')
                return False
            self.selected_variation = lines[index]
            self.refresh_preview()
            return True
        return False

    def step(self, delta):
        self.owner.game.step_variation(delta)
        self.refresh_preview()

    def return_to_current(self):
        self.owner.game.end_variation()
        self.refresh_preview()

    def refresh_preview(self):
        g = self.owner.game
        g.validate_variation()
        follow_status = self.sync_board_follow()
        if follow_status == 'none':
            if self.candidate_position is not None and self.candidate_position[1] != g.analysis_position_token():
                self.candidates.clear()
                self.candidate_position = None
                self.best_lines = []
                self.best_view.clear()
            if any(token is not None and token != g.analysis_position_token() for _, _, token in self.lines):
                self.lines = []
                self.line_view.clear()
        state = g.variation_preview
        followed_keys = tuple(self._move_key(m) for m in self._following_moves) if self._following_moves else ()
        k = len(followed_keys)
        for view, lines in ((self.line_view, self.lines), (self.best_view, self.best_lines)):
            selections = []
            if state is not None and self.selected_variation in lines:
                line = lines.index(self.selected_variation)
                ply = state['index']
                if 0 < ply <= len(view.move_spans[line]):
                    start, end = view.move_spans[line][ply-1]
                    selection = QTextEdit.ExtraSelection()
                    selection.cursor = QTextCursor(view.document())
                    selection.cursor.setPosition(start)
                    selection.cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                    selection.format.setBackground(QColor('#d5944a'))
                    selection.format.setForeground(QColor('#161a20'))
                    selections.append(selection)
            elif state is None and followed_keys:
                for line in self._matching_line_indices(lines, followed_keys):
                    for ply_idx in range(min(k, len(view.move_spans[line]))):
                        start, end = view.move_spans[line][ply_idx]
                        selection = QTextEdit.ExtraSelection()
                        selection.cursor = QTextCursor(view.document())
                        selection.cursor.setPosition(start)
                        selection.cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                        if ply_idx == k - 1:
                            selection.format.setBackground(QColor('#d5944a'))
                            selection.format.setForeground(QColor('#161a20'))
                        else:
                            selection.format.setBackground(QColor(213, 148, 74, 90))
                        selections.append(selection)
            view.setExtraSelections(selections)
        if g.preview_description:
            context_text = g.preview_description
        elif self._following_moves:
            match_lens = [
                len(self.lines[i][1]) for i in self._matching_line_indices(self.lines, followed_keys)
            ] + [
                len(self.best_lines[i][1]) for i in self._matching_line_indices(self.best_lines, followed_keys)
            ]
            max_len = max(match_lens, default=k)
            context_text = (
                f'Following variation on board — Move {k}/{max_len} '
                '(deviate to reload analysis)'
            )
        else:
            context_text = 'Click a variation move to preview its position on the board.'
        self.context.setText(context_text)
        exp = state.get('experiment') if state is not None else None
        can_prev = state is not None and (
            (state['experiment_index'] > 0 or state['index'] > 0) if exp else state['index'] > 0
        )
        can_next = state is not None and (
            state['experiment_index'] < len(exp) - 1 if exp else state['index'] < len(state['positions']) - 1
        )
        self.previous.setEnabled(can_prev)
        self.next.setEnabled(can_next)
        self.return_button.setEnabled(state is not None)
        if hasattr(self.owner, 'preview_status'):
            self.owner.preview_status.setText(g.preview_description)
            self.owner.preview_status.setVisible(state is not None)
        self.owner.board_widget.update()

    def remember_geometry(self):
        self.owner.game.cfg['engine_analysis_geometry'] = bytes(self.saveGeometry().toHex()).decode('ascii')

    def _on_panel_closed(self):
        import time as _time
        self.clear_follow_state()
        self.return_to_current()
        self.remember_geometry()
        game = self.owner.game
        variations_dlg = getattr(self.owner, 'move_variations_dialog', None)
        if not game.analysis_enabled and (variations_dlg is None or not variations_dlg.isVisible()):
            game.release_analysis_engine(async_close=True)
        else:
            if game.analysis_engine is not None:
                game.analysis_engine.stop_search()
            game._analysis_last_used_at = _time.monotonic()
        self.owner.engine_toggle.blockSignals(True)
        self.owner.engine_toggle.setChecked(False)
        self.owner.engine_toggle.blockSignals(False)
        game.persist()

    def close(self):
        self._on_panel_closed()
        tabs = getattr(self.owner, 'sidebar_tabs', None)
        if tabs is not None and tabs.currentWidget() is self:
            tabs.setCurrentIndex(0)
        return True

    def closeEvent(self, event):
        self._on_panel_closed()
        event.accept()


class MoveVariationsDialog(QDialog):
    """Non-modal popup showing engine moves and interactive variations for a clicked move."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setObjectName('moveVariationsDialog')
        self.setWindowTitle('Move Variations')
        self.setModal(False)
        self.resize(540, 380)
        self.setMinimumSize(360, 240)
        self.ply = 0
        self.move_label = ''
        self.mode = 'before'
        self.lines = []
        self.selected_variation = None

        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        self.title_label = QLabel('Selected move')
        self.title_label.setStyleSheet('font-weight: 600; font-size: 14px;')
        header.addWidget(self.title_label, 1)
        self.before_button = QPushButton('Before move (alternatives)')
        self.after_button = QPushButton('After move (continuations)')
        for btn, mode in ((self.before_button, 'before'), (self.after_button, 'after')):
            btn.setCheckable(True)
            btn.clicked.connect(lambda *_, m=mode: self.set_mode(m))
            header.addWidget(btn)
        layout.addLayout(header)

        self.status_label = QLabel('Select a move to analyse variations.')
        self.status_label.setObjectName('hint')
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.variation_view = VariationText()
        self.variation_view.setMinimumHeight(140)
        self.variation_view.setReadOnly(True)
        self.variation_view.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        self.variation_view.setPlaceholderText(
            'Stockfish best moves and variations will appear here. Click any move to preview and navigate.'
        )
        self.variation_view.selected_move.connect(self.select_move)
        layout.addWidget(self.variation_view, 1)

        self.context = QLabel('Click a variation move or use the controls below to step through variations.')
        self.context.setWordWrap(True)
        layout.addWidget(self.context)

        nav = QHBoxLayout()
        self.first_btn = QPushButton('<<')
        self.prev_btn = QPushButton('<')
        self.next_btn = QPushButton('>')
        self.last_btn = QPushButton('>>')
        self.return_btn = QPushButton('Return to Move')
        for btn in (self.first_btn, self.prev_btn, self.next_btn, self.last_btn):
            btn.setFixedWidth(44)
        self.first_btn.clicked.connect(lambda: self.jump_edge(start=True))
        self.prev_btn.clicked.connect(lambda: self.step(-1))
        self.next_btn.clicked.connect(lambda: self.step(1))
        self.last_btn.clicked.connect(lambda: self.jump_edge(start=False))
        self.return_btn.clicked.connect(self.return_to_current)
        for btn in (self.first_btn, self.prev_btn, self.next_btn, self.last_btn):
            nav.addWidget(btn)
        nav.addStretch()
        nav.addWidget(self.return_btn)
        layout.addLayout(nav)

        for key, callback in (('Left', lambda: self.step(-1)), ('Right', lambda: self.step(1)),
                              ('Home', lambda: self.jump_edge(start=True)),
                              ('End', lambda: self.jump_edge(start=False)),
                              ('Escape', self.return_to_current)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(callback)
        self.refresh_preview()

    def open_for_move(self, ply, move_label, mode='before'):
        self.ply = ply
        self.move_label = move_label
        self.mode = 'before' if (mode == 'before' and ply > 0) else 'after'
        self.lines = []
        self.selected_variation = None
        self.variation_view.clear()
        self.before_button.setEnabled(ply > 0)
        self.before_button.blockSignals(True)
        self.after_button.blockSignals(True)
        self.before_button.setChecked(self.mode == 'before')
        self.after_button.setChecked(self.mode == 'after')
        self.before_button.blockSignals(False)
        self.after_button.blockSignals(False)
        heading = f"Alternatives to {move_label}" if self.mode == 'before' else f"Continuations after {move_label}"
        self.title_label.setText(heading)
        self.status_label.setText('Analysing top engine moves and variations…')
        self.refresh_preview()

    def position_to_right(self):
        if self.owner is None:
            return
        owner_geo = self.owner.frameGeometry()
        dlg_w = max(self.width(), self.minimumWidth())
        dlg_h = max(self.height(), self.minimumHeight())
        board_widget = getattr(self.owner, 'board_widget', None)
        if board_widget is not None:
            board_right = board_widget.mapToGlobal(QPoint(board_widget.width(), 0)).x()
        else:
            board_right = owner_geo.left() + owner_geo.width() // 2
        target_x = owner_geo.right() + 8
        target_y = owner_geo.top() + 40
        screen = self.owner.screen()
        if screen is not None:
            avail = screen.availableGeometry()
            if target_x + dlg_w > avail.right():
                target_x = max(board_right + 8, avail.right() - dlg_w - 8)
            target_x = max(avail.left(), min(target_x, avail.right() - dlg_w))
            target_y = max(avail.top(), min(target_y, avail.bottom() - dlg_h))
        self.move(target_x, target_y)

    def set_mode(self, mode):
        if mode == 'before' and self.ply <= 0:
            mode = 'after'
        target_ply = max(0, self.ply - 1) if mode == 'before' else self.ply
        g = self.owner.game
        g.end_variation(resume=False)
        if not g.navigate_to_ply(target_ply):
            self.before_button.setChecked(self.mode == 'before')
            self.after_button.setChecked(self.mode == 'after')
            return
        self.open_for_move(self.ply, self.move_label, mode=mode)
        self.owner.refresh_position_evaluation()
        self.owner.refresh_navigation()
        self.owner.board_widget.update()
        self.owner.game.request_move_variations()

    def present(self, source, evaluations, token, error=None):
        g = self.owner.game
        if error:
            self.lines = []
            self.variation_view.clear()
            self.status_label.setText(error)
            self.refresh_preview()
            return
        if token is not None and token != g.analysis_position_token():
            return
        position = ChessPosition(source)
        sorted_evals = sorted(
            [info for info in (evaluations or ())
             if info.source_fen == source and info.pv and info.score is not None
             and (info.score.mate is not None or info.score.centipawns is not None)],
            key=lambda info: EngineAnalysisWindow.rank_score(info, position.turn),
            reverse=True,
        )
        self.lines = self.owner.engine_panel.render_lines(self.variation_view, source, sorted_evals, token, separator='\n\n')
        depth = max((info.depth or 0 for info in sorted_evals), default=0)
        if sorted_evals:
            self.status_label.setText(f"Top {len(sorted_evals)} variations · Depth {depth or '—'}")
        else:
            self.status_label.setText('No legal variations found for this position.')
        self.refresh_preview()

    def select_move(self, index, ply):
        if self.select_line(index):
            self.owner.game.step_variation(ply)
            self.refresh_preview()

    def select_line(self, index):
        if 0 <= index < len(self.lines):
            source, moves, token = self.lines[index]
            if not self.owner.game.begin_variation(source, moves, token, index + 1):
                self.context.setText('This variation is no longer current. Re-open or refresh the move.')
                return False
            self.selected_variation = self.lines[index]
            self.refresh_preview()
            return True
        return False

    def step(self, delta):
        g = self.owner.game
        if g.variation_preview is None and delta > 0 and self.lines:
            if not self.select_line(0):
                return
        g.step_variation(delta)
        self.refresh_preview()

    def jump_edge(self, start=True):
        g = self.owner.game
        if g.variation_preview is None:
            if start or not self.lines or not self.select_line(0):
                return
        state = g.variation_preview
        if state is None:
            return
        exp = state.get('experiment')
        if exp:
            if start:
                g.clear_variation_experiment()
                if g.variation_preview is not None:
                    g.step_variation(-state['index'])
            else:
                g.step_variation(len(exp) - 1 - state['experiment_index'])
        else:
            delta = -state['index'] if start else (len(state['positions']) - 1 - state['index'])
            g.step_variation(delta)
        self.refresh_preview()

    def return_to_current(self):
        self.owner.game.end_variation()
        self.refresh_preview()

    def refresh_preview(self):
        g = self.owner.game
        g.validate_variation()
        if any(token is not None and token != g.analysis_position_token() for _, _, token in self.lines):
            self.lines = []
            self.selected_variation = None
            self.variation_view.clear()
        state = g.variation_preview
        selections = []
        if state is not None and self.selected_variation in self.lines:
            line = self.lines.index(self.selected_variation)
            ply = state['index']
            if 0 < ply <= len(self.variation_view.move_spans[line]):
                start, end = self.variation_view.move_spans[line][ply - 1]
                selection = QTextEdit.ExtraSelection()
                selection.cursor = QTextCursor(self.variation_view.document())
                selection.cursor.setPosition(start)
                selection.cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                selection.format.setBackground(QColor('#d5944a'))
                selection.format.setForeground(QColor('#161a20'))
                selections.append(selection)
        self.variation_view.setExtraSelections(selections)
        self.context.setText(
            g.preview_description or 'Click any variation move or press > to step through the top engine variation.'
        )
        can_start = bool(self.lines) and state is None
        exp = state.get('experiment') if state is not None else None
        can_prev = state is not None and (
            (state['experiment_index'] > 0 or state['index'] > 0) if exp else state['index'] > 0
        )
        can_next = can_start or (
            state is not None and (
                state['experiment_index'] < len(exp) - 1 if exp else state['index'] < len(state['positions']) - 1
            )
        )
        self.first_btn.setEnabled(can_prev)
        self.prev_btn.setEnabled(can_prev)
        self.next_btn.setEnabled(can_next)
        self.last_btn.setEnabled(can_next)
        self.return_btn.setEnabled(state is not None)
        if hasattr(self.owner, 'preview_status'):
            self.owner.preview_status.setText(g.preview_description)
            self.owner.preview_status.setVisible(state is not None)
        self.owner.board_widget.update()

    def closeEvent(self, event):
        self.return_to_current()
        if not self.owner.game.analysis_enabled:
            self.owner.game.release_analysis_engine(async_close=True)
        event.accept()

    def reject(self):
        if self.owner.game.variation_preview is not None:
            self.return_to_current()
        else:
            self.close()
