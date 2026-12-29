"""Settings dialogs, view options, engine/difficulty/clock configuration, and controls help mixin."""

import math
from pathlib import Path
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractSpinBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QSlider, QSpinBox, QVBoxLayout,
)

from otb_chess.chess_backend import rules as chess
from otb_chess.graphics.board_types import BOARD_TYPES
from otb_chess.services.settings import TIME_CONTROLS
from otb_chess.ui.desktop_widgets import STYLE
from otb_chess.ui.interface_themes import THEMES, themed_stylesheet


class SettingsActions:
    """MainWindow mixin handling settings dialogs, view options, themes, clocks, and engines."""

    def movement_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Piece movement speed")
        dialog.setMinimumWidth(360)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Slower ←    Movement speed    → Instant"))
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setInvertedAppearance(True)
        slider.setInvertedControls(True)
        slider.setRange(0, 1500)
        slider.setSingleStep(50)
        slider.setPageStep(250)
        slider.setValue(self.game.move_animation_ms)
        slider.setAccessibleName("Piece movement duration in milliseconds")
        layout.addWidget(slider)
        label = QLabel()

        def update_label(value):
            label.setText("Instant (default)" if value == 0 else f"{value/1000:.2f} seconds per move")

        slider.valueChanged.connect(update_label)
        update_label(slider.value())
        layout.addWidget(label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.game.move_animation_ms = slider.value()
            self.game.move_animation = None
            self.game.persist()
        dialog.deleteLater()

    def set_interface_theme(self, name):
        self.interface_theme = name if name in THEMES else "Dark"
        self.setStyleSheet(themed_stylesheet(STYLE, self.interface_theme))
        self.interface_theme_actions[self.interface_theme].setChecked(True)
        self.game.cfg["interface_theme"] = self.interface_theme
        self.game.persist()
        if hasattr(self, "moves"):
            self.refresh_moves()
        if hasattr(self, "review_panel"):
            self.review_panel.refresh_theme()
        if hasattr(self, "local_elo_hud"):
            self.local_elo_hud.adjustSize()

    def set_mode(self, mode):
        self.game.board_mode_var.set(mode)
        self.game.change_board_mode()
        if hasattr(self, "refresh_header_controls"):
            self.refresh_header_controls()

    def set_board_type(self, key):
        if key in BOARD_TYPES:
            self.game.board_type = key
            self.game.persist()
            self.board_widget.update()

    def set_option(self, name, value):
        setattr(self.game, name, value)
        self.game.persist()

    def toggle_fix_orientation(self, enabled):
        g = self.game
        g.fix_orientation = bool(enabled)
        if g.fix_orientation:
            g.right_drag = g.ctrl_left_rotate = g.board_pan_drag = False
        else:
            g.arrow_drag = None
        g.persist()
        if hasattr(self, "refresh_header_controls"):
            self.refresh_header_controls()

    def apply_visibility(self, *_):
        if not hasattr(self, "focus_action"):
            return
        focus = self.focus_action.isChecked()
        if self.sidebar.isVisible() and not self.sidebar_action.isChecked():
            self.sidebar_width = self.sidebar.width()
        self.sidebar.setVisible(self.sidebar_action.isChecked())
        if hasattr(self, "sidebar_tabs"):
            self.sidebar_tabs.setVisible(not focus)
        else:
            self.moves_panel.setVisible(not focus)
        always_static = self.static_evaluation_action.isChecked()
        self.move_list_evaluation.setVisible(always_static)
        self.static_evaluation.setVisible(not always_static)
        fair_play_locked = self.is_fair_play_locked() if hasattr(self, "is_fair_play_locked") else (
            self.game.online_session is not None and self.game.online_session.active
        )
        if hasattr(self, "eval_bar") and hasattr(self, "eval_bar_action"):
            self.eval_bar.setVisible(self.eval_bar_action.isChecked() and not fair_play_locked)
        if hasattr(self, "local_elo_hud") and hasattr(self, "local_elo_action"):
            show_hud = self.local_elo_action.isChecked()
            self.local_elo_hud.setVisible(show_hud)
            if show_hud:
                self.local_elo_hud.raise_()
        self.focus_spacer.setVisible(focus)
        if hasattr(self, "refresh_header_controls"):
            self.refresh_header_controls()

    def toggle_static_evaluation(self, enabled):
        self.game.cfg["always_show_static_evaluation"] = enabled
        self.apply_visibility()
        self.refresh_position_evaluation()
        self.game.persist()

    def toggle_evaluation_bar(self, enabled):
        self.game.cfg["show_evaluation_bar"] = bool(enabled)
        self.apply_visibility()
        self.refresh_position_evaluation()
        self.game.persist()

    def toggle_local_elo_hud(self, enabled):
        self.game.cfg["show_local_elo"] = bool(enabled)
        self.apply_visibility()
        self.game.persist()

    def set_fullscreen(self, enabled):
        self.showFullScreen() if enabled else self.showNormal()

    def edit_clock(self, color):
        g = self.game
        if not g.clocks_editable():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Adjust {'White' if color else 'Black'} clock")
        form = QFormLayout(dialog)
        remaining = max(0, math.ceil(g.white_time if color else g.black_time))

        def time_field(label, maximum, value):
            field = QSpinBox()
            field.setRange(0, maximum)
            field.setValue(value)
            field.setAccessibleName(label)
            field.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            row = QHBoxLayout()
            row.addWidget(field, 1)
            for text, step in (("−", -1), ("+", 1)):
                button = QPushButton(text)
                button.setFixedSize(40, 36)
                button.setAutoDefault(False)
                button.setAutoRepeat(True)
                button.setAccessibleName(f"{'Increase' if step > 0 else 'Decrease'} {label.lower()}")
                button.clicked.connect(lambda *_, s=step: field.stepBy(s))
                row.addWidget(button)
            form.addRow(label, row)
            return field

        minutes = time_field("Minutes", 1440, remaining // 60)
        seconds = time_field("Seconds", 59, remaining % 60)
        form.addRow(QLabel("The game stays paused after saving." if g.clock_paused else "Clocks start after the first legal move."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted and g.clocks_editable():
            value = minutes.value() * 60 + seconds.value()
            if color:
                g.white_time = value
            else:
                g.black_time = value
            g._record_ply_clock()
            self.white_clock.refresh(g)
            self.black_clock.refresh(g)
        dialog.deleteLater()

    @staticmethod
    def time_control_panel_width():
        return 410

    def clock_settings(self):
        g = self.game
        dialog = QDialog(self)
        dialog.setWindowTitle("Time control and clock")
        dialog.setMinimumWidth(self.time_control_panel_width())
        form = QFormLayout(dialog)
        preset = QComboBox()
        preset.addItems(list(TIME_CONTROLS) + ["Custom"])
        preset.setCurrentText(g.time_control_var.get())
        initial, increment = QDoubleSpinBox(), QDoubleSpinBox()
        initial.setRange(.1, 86400)
        increment.setRange(0, 3600)
        initial.setValue(float(g.custom_initial_var.get()))
        increment.setValue(float(g.custom_increment_var.get()))
        initial.setSuffix(" sec")
        increment.setSuffix(" sec")
        mode = QComboBox()
        mode.addItems(["Online", "OTB"])
        mode.setCurrentText(g.clock_mode_var.get())
        binding = QComboBox()
        binding.addItems(["Spacebar", "Right Mouse", "Middle Mouse", "Mouse Button 4", "Mouse Button 5"])
        binding.setCurrentText(g.clock_binding_var.get())
        form.addRow("Time control", preset)
        form.addRow("Initial time", initial)
        form.addRow("Increment", increment)
        form.addRow("Clock mode", mode)
        form.addRow("Clock input", binding)
        note = QLabel()
        note.setObjectName("hint")
        note.setWordWrap(True)
        form.addRow(note)

        def custom_visibility():
            untimed = preset.currentText() == "Untimed"
            form.setRowVisible(initial, preset.currentText() == "Custom")
            form.setRowVisible(increment, preset.currentText() == "Custom")
            form.setRowVisible(mode, not untimed)
            form.setRowVisible(binding, not untimed)
            note.setText(
                "Saving disables both clocks and pauses play. Resume when ready to continue."
                if untimed else
                "Saving resets and pauses both clocks. Resume when ready to continue.\n"
                "Online switches clocks automatically. In OTB mode, press the clock after moving."
            )

        preset.currentTextChanged.connect(custom_visibility)
        custom_visibility()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            for cell, value in ((g.time_control_var, preset.currentText()), (g.custom_initial_var, initial.value()),
                                (g.custom_increment_var, increment.value()), (g.clock_mode_var, mode.currentText()),
                                (g.clock_binding_var, binding.currentText())):
                cell.set(value)
            g.end_variation(resume=False)
            g.return_to_live()
            tc = g.selected_time_control()
            g.white_time = g.black_time = tc.initial_seconds
            g.ply_clocks = [(float(g.white_time), float(g.black_time))]
            g.clocks_disabled = tc.clocks_disabled
            g.increment = tc.increment_seconds
            g.clock_mode = g.clock_mode_var.get()
            g.clock_binding = g.clock_binding_var.get()
            g.clock_paused = True
            g.active_clock_color = g.board.turn
            g.awaiting_clock_press = False
            g.awaiting_clock_color = None
            g.last_clock_tick = time.perf_counter()
            if not g.game_over:
                g.result_text = "Untimed game paused" if tc.clocks_disabled else f"Clock settings changed - {tc.name}; clocks paused"
            g.persist()
            self.tick()

    def refresh_difficulty_actions(self):
        from otb_chess.services.difficulty import DIFFICULTIES, missing_files
        key = self.pending_difficulty or self.game.cfg.get("engine_difficulty", "custom")
        for name, action in self.difficulty_actions.items():
            action.setChecked(name == key)
            preset = DIFFICULTIES[name]
            unavailable = bool(missing_files(name))
            action.setVisible(not unavailable)
            action.setEnabled(not unavailable)
            action.setToolTip(preset.description)
        self.custom_difficulty_action.setChecked(key not in self.difficulty_actions and key != "personality")
        self.personality_difficulty_action.setChecked(key == "personality")

    def select_difficulty(self, key):
        from otb_chess.services.difficulty import DIFFICULTIES, missing_files, engine_path
        g = self.game
        if key not in DIFFICULTIES:
            QMessageBox.warning(self, 'Difficulty unavailable', 'This difficulty was removed. Choose an available practice level.')
            return
        missing = missing_files(key)
        if missing:
            QMessageBox.warning(self, "Difficulty unavailable", ", ".join(missing) + " is missing. Restore the bundled Stockfish engine or choose an installed engine in Custom settings.")
            self.refresh_difficulty_actions()
            return
        if g.engine_loading or g.engine_manager.thinking or g.engine_load_result is not None:
            self.pending_difficulty = key
            self.refresh_difficulty_actions()
            g.result_text = "Difficulty will change when the current engine operation finishes."
            return
        self.pending_difficulty = None
        preset = DIFFICULTIES[key]
        g.pending_engine_move = g.pending_engine_position = None
        g.pending_engine_error = g.engine_output = g.last_engine_search = None
        self.last_output = self.last_search = None
        g.cfg.update(engine_difficulty=key, engine_elo=preset.rating if preset.engine in ("stockfish", "fairy-stockfish") else None,
                     engine_rating=preset.rating or 1500, engine_style="Balanced")
        g.book_var.set("")
        g.book_path = ""
        if g.engine_side_var.get() == "None":
            g.engine_side_var.set("Black")
        g.engine_side = chess.WHITE if g.engine_side_var.get() == "White" else chess.BLACK
        path = str(engine_path(key))
        g.engine_var.set(path)
        g.persist()
        self.refresh_difficulty_actions()
        g.load_engine_path(path)

    def engine_settings(self, initial_difficulty=None):
        g = self.game
        engine_dir = self._engine_dir()
        book_dir = self._book_dir()
        dialog = QDialog(self)
        dialog.setWindowTitle("Engine and opening book")
        dialog.setMinimumWidth(520)
        form = QFormLayout(dialog)
        from otb_chess.services.difficulty import DIFFICULTIES, missing_files
        presets = QComboBox()
        presets.setObjectName("engineDifficulty")
        presets.addItem("Custom settings", "custom")
        presets.addItem("Personality opponents · Rodent IV", "personality")
        for key, preset in DIFFICULTIES.items():
            if missing_files(key):
                continue
            presets.addItem(preset.label, key)
        presets.setCurrentIndex(max(0, presets.findData(initial_difficulty if initial_difficulty is not None
                                                        else g.cfg.get("engine_difficulty", "custom"))))
        preset_note = QLabel("Choose a level to set the engine and strength automatically. Ratings are approximate practice levels.")
        preset_note.setWordWrap(True)
        form.addRow("Difficulty", presets)
        form.addRow(preset_note)
        engine = QComboBox()
        engine.setEditable(True)
        engine.addItems([""] + [str(p) for p in sorted(p for p in engine_dir.rglob("*.exe") if p.name.lower().startswith(("stockfish", "fairy-stockfish", "rodent")))])
        engine.setCurrentText(g.engine_var.get())
        book = QComboBox()
        book.setEditable(True)
        book.addItems([""] + [str(p) for p in sorted(book_dir.glob("*.bin"))])
        book.setCurrentText(g.book_var.get())
        side = QComboBox()
        side.addItems(["None", "White", "Black"])
        initial_side = g.engine_side_var.get()
        side.setCurrentText(initial_side)

        def browse(widget, folder, file_filter):
            path, _ = QFileDialog.getOpenFileName(dialog, "Choose file", str(folder), file_filter)
            if path:
                widget.setCurrentText(path) if isinstance(widget, QComboBox) else widget.setText(path)

        for label, widget, folder, file_filter in (("UCI engine", engine, engine_dir, "Executables (*.exe);;All files (*)"),
                                                   ("Opening book", book, book_dir, "Polyglot books (*.bin);;All files (*)")):
            row = QHBoxLayout()
            row.addWidget(widget, 1)
            button = QPushButton("Browse…")
            button.clicked.connect(lambda *_, w=widget, f=folder, t=file_filter: browse(w, f, t))
            row.addWidget(button)
            form.addRow(label, row)
        form.addRow("Engine plays", side)
        min_thinking = QDoubleSpinBox()
        min_thinking.setObjectName("engineMinThinkingTime")
        min_thinking.setRange(0.0, 300.0)
        min_thinking.setDecimals(1)
        min_thinking.setSingleStep(0.5)
        min_thinking.setSuffix(" sec")
        min_thinking.setValue(float(g.cfg.get("engine_min_thinking_seconds", 0.0) or 0.0))
        min_thinking.setKeyboardTracking(False)
        form.addRow("Minimum thinking time", min_thinking)
        from otb_chess.services import personalities
        personality = QComboBox()
        personality.setObjectName("enginePersonality")
        for key, (label, _) in personalities.PERSONALITIES.items():
            personality.addItem(label, key)
        personality.setCurrentIndex(max(0, personality.findData(g.cfg.get("engine_personality", "tal"))))
        personality_note = QLabel()
        personality_note.setWordWrap(True)

        def describe_personality():
            personality_note.setText(personalities.PERSONALITIES[personality.currentData()][1]
                                     + " Historical names are style inspirations.")

        personality.currentIndexChanged.connect(describe_personality)
        describe_personality()
        opening_mode = QComboBox()
        opening_mode.setObjectName("engineBookMode")
        for key, label in personalities.BOOK_MODES.items():
            opening_mode.addItem(label, key)
        opening_mode.setCurrentIndex(max(0, opening_mode.findData(g.cfg.get("engine_book_mode", "personality"))))
        form.addRow("Personality", personality)
        form.addRow(personality_note)
        form.addRow("Personality openings", opening_mode)
        strength = QComboBox()
        strength.setObjectName("engineStrength")
        strength.addItems(["Full strength", "Limit rating"])
        strength.setCurrentIndex(0 if g.cfg.get("engine_elo") is None else 1)
        if initial_difficulty == "personality" and g.cfg.get("engine_difficulty") != "personality":
            strength.setCurrentIndex(1)
        rating = QSpinBox()
        rating.setObjectName("engineRating")
        rating.setSpecialValueText("Not rated")
        rating.setRange(0, 10000)
        rating.setValue(g.cfg.get("engine_elo") if g.cfg.get("engine_elo") is not None
                        else g.cfg.get("engine_rating", 1500))
        rating.setKeyboardTracking(False)

        def update_rating_enabled():
            rating.setEnabled(strength.isEnabled() and strength.currentIndex() == 1)

        def update_limits():
            loaded = g.engine_manager.engine
            limits = loaded.strength_range() if loaded and engine.currentText() == g.engine_manager.path else None
            if presets.currentData() == "personality" and limits is None:
                limits = (800, 2800)  # Pinned Rodent IV; validated again when loading.
            strength.setEnabled(limits is not None)
            if limits:
                rating.setRange(*limits)
            update_rating_enabled()

        strength.currentIndexChanged.connect(update_rating_enabled)
        engine.currentTextChanged.connect(update_limits)
        update_limits()
        style = QComboBox()
        style.setObjectName("engineStyle")
        style.addItems(["Balanced", "Active", "Quiet"])
        style.setCurrentText(g.cfg.get("engine_style", "Balanced"))
        form.addRow("Strength", strength)
        form.addRow("Target rating", rating)
        form.addRow("Playing style", style)
        help_text = QLabel("Load an engine to see its supported rating range. Ratings are estimates.\n"
                           "Active favours checks/captures; Quiet favours quieter moves of similar value.\n"
                           "Styles need engine MultiPV support and can affect strength. Book moves bypass these controls.")
        help_text.setWordWrap(True)
        form.addRow(help_text)
        note = QLabel("Engine side and opening book apply to the next game.\nLeave the engine path empty to unload it.")
        note.setObjectName("hint")
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)

        def preset_changed():
            preset = DIFFICULTIES.get(presets.currentData())
            rodent = presets.currentData() == "personality"
            strength.setItemText(0, f'Practice skill {preset.skill}/20' if preset and preset.skill is not None else 'Full strength')
            if preset:
                from otb_chess.services.difficulty import engine_path
                engine.setCurrentText(str(engine_path(presets.currentData()) or ""))
                book.setCurrentText("")
                rating.setRange(0, 10000)
                rating.setValue(0 if preset.skill is not None else preset.rating or 1500)
                strength.setCurrentIndex(1 if preset.rating is not None else 0)
                style.setCurrentText("Balanced")
            for widget in (engine, book, strength, rating, style):
                widget.setEnabled(preset is None)
            for widget in (personality, personality_note, opening_mode):
                widget.setEnabled(rodent)
                widget.setVisible(rodent)
                label = form.labelForField(widget)
                if label is not None:
                    label.setVisible(rodent)
            style.setVisible(not rodent)
            form.labelForField(style).setVisible(not rodent)
            help_text.setVisible(not rodent)
            if rodent:
                engine.setCurrentText(str(personalities.engine_path()))
                engine.setEnabled(False)
                style.setCurrentText("Balanced")
                style.setEnabled(False)
                book.setEnabled(opening_mode.currentData() == "custom")
                update_limits()
                preset_note.setText("Choose a personality and target Elo independently. Ratings are approximate. "
                                    "Opening books can play above the chosen strength.")
                return
            if preset:
                preset_note.setText(preset.description + " Opening books are disabled for presets.")
            else:
                preset_note.setText("Custom engine settings. Ratings are estimates.")
                update_limits()

        presets.currentIndexChanged.connect(preset_changed)
        opening_mode.currentIndexChanged.connect(
            lambda: book.setEnabled(presets.currentData() == "custom" or
                                    (presets.currentData() == "personality" and opening_mode.currentData() == "custom")))
        preset_changed()

        def accept():
            if (g.engine_manager.thinking or g.engine_loading
                    or g.engine_load_result is not None or self.bookmark_pending is not None):
                QMessageBox.information(dialog, "Engine busy", "Wait for the current engine operation to finish.")
                return
            from otb_chess.services.difficulty import missing_files
            if presets.currentData() == "personality":
                try:
                    if not personalities.engine_path().is_file():
                        raise ValueError("Rodent IV is missing. Run tools/install_rodent.py first.")
                    personalities.profile_settings(personality.currentData(), opening_mode.currentData(), book.currentText().strip())
                except ValueError as exc:
                    QMessageBox.warning(dialog, "Opponent unavailable", str(exc))
                    return
                dialog.accept()
                return
            if presets.currentData() != "custom":
                if missing_files(presets.currentData()):
                    QMessageBox.warning(dialog, "Engine missing", "This preset needs optional engine/model files. See engines/README.md, or choose an available Stockfish preset.")
                    return
                dialog.accept()
                return
            engine_text = engine.currentText().strip()
            if engine_text:
                from otb_chess.services.engine import is_trusted_engine_path
                trusted, reason = is_trusted_engine_path(engine_text)
                if not trusted:
                    QMessageBox.warning(dialog, "Engine location not allowed", reason)
                    return
            book_text = book.currentText().strip()
            if book_text and not Path(book_text).is_file():
                QMessageBox.warning(dialog, "File not found", book_text)
                return
            dialog.accept()

        buttons.accepted.connect(accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            previous_difficulty = g.cfg.get("engine_difficulty", "custom")
            min_thinking.interpretText()
            g.cfg["engine_min_thinking_seconds"] = float(min_thinking.value())
            chosen_side = side.currentText()
            g.engine_side_var.set(chosen_side)
            if chosen_side != initial_side:
                g.cfg["engine_new_game_side"] = chosen_side
                g.cfg["engine_side"] = chosen_side
            if chosen_side == "None" or (presets.currentData() == "custom" and not engine.currentText().strip()):
                self.disable_ranked_play()
            g.persist()
            if presets.currentData() == "personality":
                rating.interpretText()
                self.pending_difficulty = None
                g.cfg.update(engine_difficulty="personality", engine_personality=personality.currentData(),
                             engine_book_mode=opening_mode.currentData(), engine_style="Balanced",
                             engine_rating=rating.value(), engine_elo=rating.value() if strength.currentIndex() else None)
                selected_book = book.currentText().strip() if opening_mode.currentData() == "custom" else ""
                g.cfg["book_path"] = selected_book
                g.book_var.set(selected_book)
                g.book_path = selected_book
                g.pending_engine_move = g.pending_engine_position = None
                g.pending_engine_error = g.last_engine_search = None
                g.engine_manager.search_generation += 1
                g.load_engine_path(str(personalities.engine_path()))
                self.refresh_difficulty_actions()
                dialog.deleteLater()
                return
            if presets.currentData() != "custom":
                self.select_difficulty(presets.currentData())
                dialog.deleteLater()
                return
            g.cfg["engine_difficulty"] = "custom"
            self.refresh_difficulty_actions()
            g.book_var.set(book.currentText().strip())
            g.cfg["book_path"] = g.book_var.get()
            if strength.isEnabled():
                rating.interpretText()
                g.cfg["engine_rating"] = rating.value()
                g.cfg["engine_elo"] = rating.value() if strength.currentIndex() else None
            g.cfg["engine_style"] = style.currentText()
            path = engine.currentText().strip()
            if (path != g.engine_manager.path or (path and g.engine_manager.engine is None)
                    or previous_difficulty != "custom"):
                g.load_engine_path(path)
            else:
                g.persist()
        self.refresh_difficulty_actions()

    def choose_color(self, which):
        g = self.game
        original = g.color_value(which)
        piece_color = which in ("white_piece", "black_piece")
        original_override = g.cfg.get(which + "_color") if piece_color else None
        dialog = QColorDialog(QColor.fromRgbF(*original), self)
        dialog.setWindowTitle("Choose colour")
        dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)

        def preview(color):
            if color.isValid():
                g.preview_background_color = which == "background"
                g.set_color_value(which, (color.redF(), color.greenF(), color.blueF()))
                self.board_widget.update()

        dialog.currentColorChanged.connect(preview)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                preview(dialog.currentColor())
                if which == "background":
                    self.board_widget.makeCurrent()
                    g.delete_background_texture()
                    g.background_image_path = ""
                    g.background_style = "solid"
            else:
                g.set_color_value(which, original_override if piece_color else original)
        finally:
            g.preview_background_color = False
            self.board_widget.update()
            g.persist()
            dialog.deleteLater()

    def reset_piece_colors(self):
        for side in ("white_piece", "black_piece"):
            self.game.set_color_value(side, None)
        self.game.persist()
        self.board_widget.update()

    def refresh_background_actions(self):
        for key, action in self.background_actions.items():
            action.setChecked(not self.game.background_image_path and self.game.background_style == key)

    def set_background_style(self, style):
        self.game.delete_background_texture()
        self.game.background_image_path = ""
        self.game.background_style = style
        self.game.persist()
        self.refresh_background_actions()
        self.board_widget.update()

    def choose_background(self):
        path, _ = QFileDialog.getOpenFileName(self, "Background image", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff)")
        if path:
            self.board_widget.makeCurrent()
            if not self.game.load_background_image(path, show_error=False):
                QMessageBox.warning(self, "Background image", "This image could not be loaded.")
            self.game.persist()

    def clear_background(self):
        self.game.delete_background_texture()
        self.game.background_image_path = ""
        self.game.persist()

    def set_sound_profile(self, profile):
        from otb_chess.services.audio import ensure_sounds, prepare_sounds, stop_sounds, SOUND_PROFILES
        g = self.game
        if profile is not None and profile not in SOUND_PROFILES:
            return
        g.sound_enabled = profile is not None
        stop_sounds()
        if profile is not None:
            g.sound_profile = profile
            for event, path in ensure_sounds(profile).items():
                setattr(g, "sound_" + event, path)
            prepare_sounds(profile)
        for key, action in self.sound_profile_actions.items():
            action.setChecked(key == profile)
        g.persist()
        if hasattr(self, "refresh_header_controls"):
            self.refresh_header_controls()

    def show_controls(self):
        QMessageBox.information(self, "Controls",
            "Move: click source and destination, or drag a piece.\n"
            "Cancel a selected piece: right-click.\n"
            "Zoom: wheel up / down. Pan: drag an empty area.\n"
            "Rotate 3D: right-drag or Ctrl + left-drag.\n"
            "When Right Mouse is the OTB binding, use Ctrl + left-drag to rotate.\n\n"
            "Ctrl+N: new game   Ctrl+P: start / pause clock\n"
            "Ctrl+F: flip   Ctrl+R: reset view   U: take back\n"
            "Space: press OTB clock   F11: fullscreen\n"
            "Ctrl+B: sidebar   Ctrl+Shift+F: Focus mode\n\n"
            "Analysis preview (board focused): Left / Right to step; Esc to return.\n"
            "Engine > Difficulty > Personality opponents: choose an opponent.\n"
            "Select Limit rating to edit Target rating; Full strength disables it.")
