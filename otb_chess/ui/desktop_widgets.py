"""Core desktop widgets, stylesheet, and GL board adapter for OTBMaster3D."""

import math
import threading
import time

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLayout, QMessageBox, QProxyStyle, QPushButton, QSizePolicy, QStyle,
    QTabBar, QTabWidget, QVBoxLayout,
)

from otb_chess.chess_backend import rules as chess
from otb_chess.core.game import Chess3D
from otb_chess.graphics.gl_primitives import setup_gl
from otb_chess.services.position_evaluation import AnalysisMoveEvaluator, GameReviewEvaluator, PositionEvaluator
from otb_chess.services.settings import ENGINE_DIR, TIME_CONTROLS, TimeControl, time_control_name
from otb_chess.ui.chess_symbols import clock_engine_display, clock_engine_label, flag_icon, promotion_icon
from otb_chess.ui.variation_preview import VariationPreview


STYLE = """
QMainWindow, QDialog { background: #171b22; color: #e8eaf0; }
QWidget { font-family: 'Segoe UI'; font-size: 13px; color: #e8eaf0; }
QMenuBar { background: #1e242e; border-bottom: 1px solid #303a49; padding: 4px 10px; }
QMenuBar::item { padding: 6px 11px; border-radius: 5px; color: #e8eaf0; }
QMenuBar::item:selected, QMenu::item:selected { background: #384354; }
QMenu { background: #242c38; border: 1px solid #414b5b; padding: 6px; }
QMenu::item { padding: 7px 26px; }
QMenu::separator { height: 1px; background: #414b5b; margin: 5px; }
QLabel#brandMark { background: transparent; padding: 0px 8px 0px 4px; }
QWidget#headerControls { background: transparent; }
QFrame#modeToggleTrack { background: #111720; border: 1px solid #364152; border-radius: 6px; }
QPushButton#modeToggleBtn { background: transparent; border: none; border-radius: 4px;
    padding: 3px 8px; font-size: 11px; font-weight: 700; color: #a3afc1; }
QPushButton#modeToggleBtn:hover:!checked { color: #e8eaf0; background: #252e3a; }
QPushButton#modeToggleBtn:checked { background: #d5944a; color: #161a20; }
QPushButton#headerIconBtn { background: #252e3a; border: 1px solid #364152; border-radius: 6px;
    padding: 0px; font-size: 13px; color: #e8eaf0; }
QPushButton#headerIconBtn:hover { background: #39475b; border: 1px solid #414b5b; }
QPushButton#headerIconBtn:checked { background: #333127; border: 1px solid #d5944a; color: #e5a65c; }
QPushButton#headerIconBtn[unread="true"] { background: rgb(29, 54, 44); border: 1px solid rgb(67, 160, 71); color: rgb(129, 230, 168); }
QPushButton#headerIconBtn[unread="true"]:hover { background: rgb(37, 70, 56); border: 1px solid rgb(102, 187, 106); color: rgb(200, 247, 214); }
QPushButton#lichessStatusPill { background: #252e3a; border: 1px solid #364152; border-radius: 12px;
    padding: 2px 10px; font-size: 11px; font-weight: 600; color: #a3afc1; }
QPushButton#lichessStatusPill:hover { background: #39475b; border: 1px solid #414b5b; color: #e8eaf0; }
QPushButton#lichessStatusPill[connected="true"] { background: rgb(29, 54, 44); border: 1px solid rgb(67, 160, 71); color: rgb(129, 230, 168); }
QPushButton#lichessStatusPill[connected="true"]:hover { background: rgb(37, 70, 56); border: 1px solid rgb(102, 187, 106); color: rgb(200, 247, 214); }
QPushButton#lichessStatusPill[live="true"] { background: rgb(33, 77, 51); border: 1px solid rgb(102, 187, 106); color: rgb(185, 246, 202); }
QFrame#localEloHud { background: #1b212b; border: 1px solid #364152; border-radius: 8px; }
QFrame#localEloHud[source="lichess"] { border: 1px solid #80bfab; }
QLabel#localEloSource { color: #80bfab; font-size: 10px; font-weight: 700; }
QLabel#localEloTitle { color: #a3afc1; font-size: 12px; font-weight: 600; }
QLabel#localEloValue { font-family: 'Consolas'; font-size: 13px; font-weight: 700; color: #e8eaf0; }
QLabel#localEloDelta { font-family: 'Consolas'; font-size: 11px; font-weight: 700; color: #a3afc1; }
QLabel#localEloDelta[trend="up"] { color: rgb(129, 230, 168); }
QLabel#localEloDelta[trend="down"] { color: rgb(235, 118, 110); }
QLabel#localEloDelta[trend="flat"] { color: #a3afc1; }
QWidget#sidebar { background: #1b212b; }
QLabel#section, QLabel#moveListEvaluation, QLabel#materialBalance { color: #a3afc1; font-size: 11px; font-weight: 600; }
QLabel#hint, QLabel#gameStatus { color: #a3afc1; font-size: 12px; }
QPushButton, QToolButton { background: #2b3543; border: 1px solid #3b4759;
    border-radius: 6px; padding: 8px 12px; }
QPushButton:hover, QToolButton:hover { background: #39475b; }
QPushButton:disabled { color: #748095; }
QPushButton#humanGameAction { background: #2b3543; border: 1px solid #3b4759;
    border-radius: 7px; padding: 3px; font-size: 13px; }
QPushButton#humanGameAction:hover { background: #39475b; }
QPushButton#moveNavigation { background: #2b3543; border: 1px solid #3b4759;
    border-radius: 6px; padding: 2px 6px; font-size: 12px; font-weight: 600; }
QPushButton#moveNavigation:hover { background: #39475b; }
QPushButton#moveNavigation:disabled { color: #748095; background: #202834; border: 1px solid #303a49; }
QPushButton#primary { background: #d5944a; color: #161a20; border: none; border-radius: 8px;
    padding: 9px 14px; font-size: 13px; font-weight: 700; }
QPushButton#primary:hover { background: #e5a65c; }
QFrame#clockHousing { background: #202834; border: 1px solid #303a49; border-radius: 12px; }
QPushButton#clock { background: #111720; border: 1px solid #364152; border-radius: 8px; padding: 0px; }
QPushButton#clock:hover { background: #171b22; border: 1px solid #414b5b; }
QPushButton#clock[active="true"] { background: #333127; border: 2px solid #e5a65c; }
QPushButton#clock[waiting="true"] { background: #252e3a; border: 2px solid #80bfab; }
QLabel#clockDigits { font-family: 'Consolas'; font-size: 27px; font-weight: 700; color: #a3afc1; }
QLabel#clockDigits[active="true"] { color: #e8eaf0; }
QLabel#clockName { color: #a3afc1; font-size: 10px; font-weight: 600; }
QLabel#clockName[active="true"] { color: #e8eaf0; }
QLabel#clockDetail { color: #d5944a; font-size: 9px; font-weight: 600; }
QLabel#clockDetail[active="true"] { color: #e5a65c; }
QLabel#clockState { color: #748095; font-size: 9px; font-weight: 600; }
QLabel#clockState[active="true"] { color: #e5a65c; }
QLabel#clockSwatchWhite { background: #e8eaf0; border: 1px solid #414b5b; border-radius: 2px; }
QLabel#clockSwatchBlack { background: #161a20; border: 1px solid #414b5b; border-radius: 2px; }
QLabel#openingName { color: #e8eaf0; font-size: 12px; font-weight: 600; }
QTabWidget#analysisTabs::pane { background: #111720; border: 1px solid #303a49; border-radius: 8px; top: -1px; }
QTabWidget#analysisTabs QTabBar::tab { background: #202834; color: #a3afc1; border: 1px solid #303a49;
    border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px;
    padding: 5px 4px; margin-right: 0px; font-size: 11px; font-weight: 600; }
QTabWidget#analysisTabs QTabBar::tab:last { margin-right: 0px; }
QTabWidget#analysisTabs QTabBar::tab:selected { background: #111720; color: #e8eaf0;
    border-bottom: 2px solid #d5944a; }
QTabWidget#analysisTabs QTabBar::tab:hover:!selected { background: #2b3543; color: #e8eaf0; }
QTabWidget#analysisTabs QTabBar::tab:disabled { color: #748095; background: #1b212b; }
QWidget#gameReviewPanel { background: #111720; }
QWidget#gameReviewPanel QScrollArea, QWidget#reviewBody { background: transparent; border: none; }
QFrame#reviewSummaryCard { background: #1b212b; border: 1px solid #303a49; border-radius: 10px; }
QLabel#reviewRatingWhite { background: #d5944a; color: #161a20; border-radius: 10px;
    padding: 2px 10px; font-size: 11px; font-weight: 700; }
QLabel#reviewRatingBlack { background: #2b3543; color: #e8eaf0; border: 1px solid #3b4759;
    border-radius: 10px; padding: 2px 10px; font-size: 11px; font-weight: 700; }
QPushButton#reviewRowButton { background: transparent; border: none; border-radius: 6px; padding: 3px 6px; }
QPushButton#reviewRowButton:hover { background: #202834; }
QPushButton#reviewRowButton:disabled { color: #748095; }
QPushButton#reviewActionButton { background: #2b3543; border: 1px solid #3b4759; border-radius: 7px;
    padding: 7px 10px; font-size: 12px; font-weight: 600; color: #e8eaf0; }
QPushButton#reviewActionButton:hover { background: #39475b; }
QPushButton#reviewActionButton:disabled { color: #748095; background: #202834; border: 1px solid #303a49; }
QFrame#historySourceTrack { background: #111720; border: 1px solid #303a49; border-radius: 8px; }
QPushButton#historySourceTab { background: transparent; border: none; border-radius: 6px;
    padding: 4px 12px; font-size: 12px; font-weight: 600; color: #a3afc1; }
QPushButton#historySourceTab:hover:!checked { background: #252e3a; color: #e8eaf0; }
QPushButton#historySourceTab:checked { background: #d5944a; color: #161a20; font-weight: 700; }
QLabel#historyPillLichess { background: #252e3a; color: #80bfab; border: 1px solid #80bfab;
    border-radius: 9px; font-size: 11px; font-weight: 700; padding: 0px 8px; }
QLabel#historyPillEngine { background: #333127; color: #e5a65c; border: 1px solid #d5944a;
    border-radius: 9px; font-size: 11px; font-weight: 700; padding: 0px 8px; }
QLabel#historyPillPgn, QLabel#historyPillLocal { background: #2b3543; color: #e8eaf0;
    border: 1px solid #414b5b; border-radius: 9px; font-size: 11px; font-weight: 700; padding: 0px 8px; }
QPushButton#historyDeleteButton { background: #333127; color: #e5a65c; border: 1px solid #d5944a;
    border-radius: 6px; padding: 7px 12px; font-weight: 600; }
QPushButton#historyDeleteButton:hover { background: #39475b; color: #e8eaf0; }
QPushButton#historyDeleteButton:disabled { background: #202834; color: #748095; border: 1px solid #303a49; }
QPushButton#analysisSettingsToggle { background: #2b3543; border: 1px solid #3b4759;
    border-radius: 6px; padding: 3px 8px; font-size: 11px; font-weight: 600; }
QPushButton#analysisSettingsToggle:checked { background: #333127; border: 1px solid #d5944a; color: #e5a65c; }
QPushButton#toggleEngineAnalysis { background: #d5944a; color: #161a20; border: none;
    border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 700; }
QPushButton#toggleEngineAnalysis:hover { background: #e5a65c; }
QPushButton#toggleEngineAnalysis:disabled { background: #202834; color: #748095; }
QTableWidget { background: #111720; alternate-background-color: #202834;
    border: none; selection-background-color: #364253; gridline-color: #303a49; }
QTreeWidget { background: #1b212b; border: none; selection-background-color: #364253; }
QTreeWidget::item { padding: 4px 0px; }
QTreeWidget::item:selected { background: #364253; color: #e8eaf0; }
QTableWidget::item { padding: 3px 5px; }
QTableWidget#moveList::item { padding: 2px 2px; }
QHeaderView::section { background: #1b212b; color: #a3afc1; border: none;
    padding: 6px 4px; font-size: 11px; font-weight: 600; }
QSplitter::handle { background: #303a49; width: 4px; }
QStatusBar { background: #1e242e; color: #a3afc1; }
QComboBox, QLineEdit, QDoubleSpinBox, QSpinBox, QPlainTextEdit, QTextEdit, QTextBrowser {
    background: #111720; border: 1px solid #414b5b; border-radius: 4px; padding: 7px; }
QSpinBox, QDoubleSpinBox, QSpinBox#analysisOption, QDoubleSpinBox#analysisOption, QSpinBox#engineRating, QDoubleSpinBox#engineMinThinkingTime { padding-right: 60px; }
QComboBox QAbstractItemView { background: #242c38; selection-background-color: #414b5b; }
QScrollBar:vertical { background: #1b212b; width: 10px; }
QScrollBar::handle:vertical { background: #4a5668; min-height: 24px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QTableWidget#moveList QScrollBar:vertical, QTableWidget#gameHistoryTable QScrollBar:vertical, QWidget#engineAnalysisDialog QScrollBar:vertical, QWidget#gameReviewPanel QScrollBar:vertical, QDialog#moveVariationsDialog QScrollBar:vertical { background: #111720; width: 10px; }
QTableWidget#moveList QScrollBar::handle:vertical, QTableWidget#gameHistoryTable QScrollBar::handle:vertical, QWidget#engineAnalysisDialog QScrollBar::handle:vertical, QWidget#gameReviewPanel QScrollBar::handle:vertical, QDialog#moveVariationsDialog QScrollBar::handle:vertical { background: #e8eaf0; min-height: 24px; border-radius: 4px; }
QTableWidget#moveList QScrollBar::add-page:vertical, QTableWidget#moveList QScrollBar::sub-page:vertical,
QTableWidget#gameHistoryTable QScrollBar::add-page:vertical, QTableWidget#gameHistoryTable QScrollBar::sub-page:vertical,
QWidget#engineAnalysisDialog QScrollBar::add-page:vertical, QWidget#engineAnalysisDialog QScrollBar::sub-page:vertical,
QWidget#gameReviewPanel QScrollBar::add-page:vertical, QWidget#gameReviewPanel QScrollBar::sub-page:vertical,
QDialog#moveVariationsDialog QScrollBar::add-page:vertical, QDialog#moveVariationsDialog QScrollBar::sub-page:vertical { background: #111720; }
QTableWidget#moveList QScrollBar::add-line:vertical, QTableWidget#moveList QScrollBar::sub-line:vertical,
QTableWidget#gameHistoryTable QScrollBar::add-line:vertical, QTableWidget#gameHistoryTable QScrollBar::sub-line:vertical,
QWidget#engineAnalysisDialog QScrollBar::add-line:vertical, QWidget#engineAnalysisDialog QScrollBar::sub-line:vertical,
QWidget#gameReviewPanel QScrollBar::add-line:vertical, QWidget#gameReviewPanel QScrollBar::sub-line:vertical,
QDialog#moveVariationsDialog QScrollBar::add-line:vertical, QDialog#moveVariationsDialog QScrollBar::sub-line:vertical { height: 0px; }
QWidget#engineAnalysisDialog QScrollBar:horizontal, QDialog#moveVariationsDialog QScrollBar:horizontal { background: #111720; height: 10px; }
QWidget#engineAnalysisDialog QScrollBar::handle:horizontal, QDialog#moveVariationsDialog QScrollBar::handle:horizontal { background: #e8eaf0; min-width: 24px; border-radius: 4px; }
QWidget#engineAnalysisDialog QScrollBar::add-page:horizontal, QWidget#engineAnalysisDialog QScrollBar::sub-page:horizontal,
QDialog#moveVariationsDialog QScrollBar::add-page:horizontal, QDialog#moveVariationsDialog QScrollBar::sub-page:horizontal { background: #111720; }
QWidget#engineAnalysisDialog QScrollBar::add-line:horizontal, QWidget#engineAnalysisDialog QScrollBar::sub-line:horizontal,
QDialog#moveVariationsDialog QScrollBar::add-line:horizontal, QDialog#moveVariationsDialog QScrollBar::sub-line:horizontal { width: 0px; }
"""


class Value:
    """UI-independent setting cell used by the existing game controller."""

    def __init__(self, value=None):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class DesktopGame(VariationPreview, Chess3D):
    """Desktop Qt binding around the 3D/2D chess controller and background engines."""

    def __init__(self, widget, position_evaluator_cls=None):
        super().__init__(render_widget=widget)
        self.owner = widget.owner
        for name, value in {
            "time_control": self.cfg["time_control"], "engine_side": self.cfg["engine_side"],
            "engine": self.cfg["engine_path"], "book": self.cfg["book_path"],
            "clock_mode": self.clock_mode, "clock_binding": self.clock_binding,
            "custom_initial": self.cfg["custom_initial"],
            "custom_increment": self.cfg["custom_increment"], "board_mode": self.board_mode,
            "piece_description": "", "background": "",
        }.items():
            setattr(self, name + "_var", Value(value))
        self.engine_output = None
        self.engine_output_once = False
        self._pending_one_shot_analysis = False
        self.engine_loading = False
        self.engine_load_result = None
        self.analysis_engine = None
        self.analysis_lock = threading.Lock()
        self.analysis_revision = 0
        self.analysis_busy = False
        self.analysis_enabled = bool(self.cfg.get("analysis_enabled", False))
        self.analysis_stamp = 0
        self._analysis_completed_key = None
        self._analysis_last_used_at = 0.0
        self._move_variations_seq = 0
        self._move_variations_busy = False
        self._move_variations_result = None
        self.closed = False
        self.position_evaluator = (position_evaluator_cls or PositionEvaluator)()
        self.game_review_evaluator = GameReviewEvaluator()
        self.analysis_move_evaluator = AnalysisMoveEvaluator()

    def choose_promotion(self, color, square):
        dialog = QDialog(self.owner)
        dialog.setObjectName("promotionDialog")
        dialog.setWindowTitle("Pawn promotion")
        layout = QVBoxLayout(dialog)
        name = chr(ord('a') + chess.square_file(square)) + str(chess.square_rank(square) + 1)
        layout.addWidget(QLabel(f"Promote {'White' if color else 'Black'}'s pawn on {name} to:"))
        row = QHBoxLayout()
        selected = None

        def choose(piece_type):
            nonlocal selected
            selected = piece_type
            dialog.accept()

        for label, piece_type in (("Queen", chess.QUEEN), ("Rook", chess.ROOK),
                                  ("Bishop", chess.BISHOP), ("Knight", chess.KNIGHT)):
            button = QPushButton()
            button.setIcon(promotion_icon(self, piece_type, color))
            button.setIconSize(QSize(64, 64))
            button.setFixedSize(82, 82)
            button.setAccessibleName(label)
            button.setObjectName("promote" + label)
            button.setDefault(piece_type == chess.QUEEN)
            button.clicked.connect(lambda *_, p=piece_type: choose(p))
            row.addWidget(button)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        self.drag_piece = self.drag_world = None
        self.was_drag = False
        return selected if dialog.exec() == QDialog.DialogCode.Accepted else None

    def try_move(self, fr, to, is_engine=False, promotion=None, is_remote=False, silent_illegal=False):
        moved = super().try_move(fr, to, is_engine, promotion=promotion, is_remote=is_remote, silent_illegal=silent_illegal)
        if moved:
            self.hint_squares = ()
            if not is_engine and not is_remote and self.online_session is not None and self.online_session.active:
                self.owner.submit_lichess_move(self.last_local_uci_move)
            elif not is_engine and not is_remote and getattr(self.owner, "puzzle_session", None) is not None:
                self.owner.on_puzzle_move(self.last_local_uci_move)
            if self.game_over and hasattr(self.owner, "maybe_record_local_elo"):
                self.owner.maybe_record_local_elo()
            self.owner.sync_engine_output()
            self.owner.session.save(self, force=True)
        return moved

    def refresh_move_list(self):
        if hasattr(self.owner, "moves"):
            self.owner.refresh_moves()

    def selected_time_control(self):
        name = time_control_name(self.time_control_var.get())
        if name != "Custom":
            return TIME_CONTROLS.get(name, TIME_CONTROLS["Bullet 2+1"])
        initial, increment = float(self.custom_initial_var.get()), float(self.custom_increment_var.get())
        if not math.isfinite(initial) or not math.isfinite(increment) or initial <= 0 or increment < 0:
            QMessageBox.warning(self.owner, "Time control", "Enter a positive duration and a nonnegative increment.")
            return None
        return TimeControl("Custom", initial, increment)

    def choose_set(self, key):
        try:
            self.make_context_current()
            self.piece_renderer.prepare(self.piece_sets[key])
        except Exception as exc:
            QMessageBox.warning(self.owner, "Piece set", str(exc))
            self.owner.set_actions[self.piece_set].setChecked(True)
            return
        self.piece_set = key
        self.persist()

    def request_analysis(self, *, force_once=False):
        if (self.closed or (not self.analysis_enabled and not force_once) or self.analysis_busy
                or (self.online_session is not None and self.online_session.active)
                or (hasattr(self.owner, "is_fair_play_locked") and self.owner.is_fair_play_locked())
                or self.owner.new_game_pending or self.owner.pending_difficulty is not None):
            return
        board = self.position.history()
        token = self.analysis_position_token()
        revision = self.analysis_revision
        completed_key = (token, revision)
        if completed_key == self._analysis_completed_key:
            return
        options = dict(self.cfg.get("analysis_options", {}))
        engine_dir = self.owner._engine_dir() if hasattr(self.owner, "_engine_dir") else ENGINE_DIR
        self.analysis_busy = True
        self.analysis_stamp = time.perf_counter()

        def worker():
            try:
                with self.analysis_lock:
                    if self.closed or (not self.analysis_enabled and not force_once) or revision != self.analysis_revision:
                        return
                    if self.analysis_engine is None:
                        from otb_chess.chess_backend import uci
                        path = next(iter(sorted(engine_dir.rglob("stockfish*.exe"))), None)
                        if path is None:
                            raise RuntimeError("Stockfish is unavailable in the engines folder.")
                        self.analysis_engine = uci.Engine.open(str(path))
                    if self.closed or (not self.analysis_enabled and not force_once) or revision != self.analysis_revision:
                        return
                    info = self.analysis_engine.analyse_variations(board, **options)
                    if (not self.closed and (self.analysis_enabled or force_once) and revision == self.analysis_revision
                            and token == self.analysis_position_token()):
                        self.engine_output_token = token
                        self.engine_output_once = bool(force_once)
                        self.engine_output = (board.final_fen, info, None)
                        self._analysis_completed_key = completed_key
            except Exception as exc:
                if not self.closed and revision == self.analysis_revision and token == self.analysis_position_token():
                    self.engine_output_token = token
                    self.engine_output_once = bool(force_once)
                    self.engine_output = (board.final_fen, None, str(exc))
                    self._analysis_completed_key = completed_key
            finally:
                self.analysis_busy = False
                self._analysis_last_used_at = time.monotonic()

        threading.Thread(target=worker, daemon=True).start()

    def request_move_variations(self):
        if (self.closed or (self.online_session is not None and self.online_session.active)
                or (hasattr(self.owner, "is_fair_play_locked") and self.owner.is_fair_play_locked())
                or self.owner.new_game_pending or self.owner.pending_difficulty is not None):
            return
        self._move_variations_seq += 1
        seq = self._move_variations_seq
        self._move_variations_result = None
        self._move_variations_busy = True
        if self.analysis_engine is not None:
            self.analysis_engine.stop_search()
        board = self.position.history()
        token = self.analysis_position_token()
        options = dict(self.cfg.get("analysis_options", {}))
        options["multipv"] = max(3, int(options.get("multipv", 3)))
        engine_dir = self.owner._engine_dir() if hasattr(self.owner, "_engine_dir") else ENGINE_DIR

        def worker():
            try:
                with self.analysis_lock:
                    if self.closed or seq != self._move_variations_seq:
                        return
                    if self.analysis_engine is None:
                        from otb_chess.chess_backend import uci
                        path = next(iter(sorted(engine_dir.rglob("stockfish*.exe"))), None)
                        if path is None:
                            raise RuntimeError("Stockfish is unavailable in the engines folder.")
                        self.analysis_engine = uci.Engine.open(str(path))
                    if self.closed or seq != self._move_variations_seq:
                        return
                    info = self.analysis_engine.analyse_variations(board, **options)
                    if not self.closed and seq == self._move_variations_seq:
                        self._move_variations_result = (seq, board.final_fen, token, info, None)
            except Exception as exc:
                if not self.closed and seq == self._move_variations_seq:
                    self._move_variations_result = (seq, board.final_fen, token, None, str(exc))
            finally:
                self._analysis_last_used_at = time.monotonic()
                if seq == self._move_variations_seq:
                    self._move_variations_busy = False

        threading.Thread(target=worker, daemon=True).start()

    def release_analysis_engine(self, *, async_close: bool = True):
        target = self.analysis_engine
        if target is None:
            return
        try:
            target.stop_search()
        except Exception:
            pass

        def _close():
            with self.analysis_lock:
                if self.analysis_engine is target and not self.analysis_busy and not self._move_variations_busy:
                    self.analysis_engine = None
                    try:
                        target.quit()
                    except Exception:
                        pass

        if async_close:
            threading.Thread(target=_close, daemon=True).start()
        else:
            _close()

    def load_engine_path(self, path):
        if getattr(self.owner, "bookmark_pending", None) is not None:
            return
        # Analysis has its own process and lock; it can continue during opponent changes.
        if self.engine_loading or self.engine_manager.thinking:
            self.result_text = "Wait for the current engine search to finish."
            return
        self.engine_loading = True
        self.engine_output = None
        self.result_text = "Loading engine…"

        def worker():
            if path:
                result = self.engine_manager.load(path)
            else:
                self.engine_manager.unload()
                result = (True, "Engine unloaded")
            self.engine_load_result = (path, result)
            self.engine_loading = False

        threading.Thread(target=worker, daemon=True).start()


class BoardWidget(QOpenGLWidget):
    """OpenGL widget hosting the 2D/3D board canvas and pointer interactions."""

    def __init__(self, owner, position_evaluator_cls=None):
        super().__init__(owner)
        self.owner = owner
        self.ready = False
        self.cleaned = False
        self.setMinimumSize(320, 280)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.game = DesktopGame(self, position_evaluator_cls=position_evaluator_cls)

    def initializeGL(self):
        g = self.game
        setup_gl(max(1, self.width()), max(1, self.height()))
        try:
            g.piece_renderer.prepare(g.piece_sets[g.piece_set])
        except Exception as exc:
            g.piece_set = "club"
            g.piece_renderer.prepare(g.piece_sets["club"])
            g.result_text = f"Using Classic Club: {exc}"
        if g.background_image_path:
            if not g.load_background_image(g.background_image_path, show_error=False):
                g.background_image_path = ""
                g.result_text = "Saved background image was not available"
        self.ready = True

    def resizeGL(self, width, height):
        ratio = self.devicePixelRatioF()
        self.game.width, self.game.height = max(1, round(width * ratio)), max(1, round(height * ratio))
        setup_gl(self.game.width, self.game.height)

    def paintGL(self):
        if self.ready:
            self.game.draw()

    def wheelEvent(self, event):
        g = self.game
        dy = event.angleDelta().y() / 120
        if g.board_mode == "2D":
            g.two_d_scale = max(.4, min(2.5, g.two_d_scale * math.exp(-max(-10, min(10, dy)) * .1)))
        else:
            g.distance = max(7, min(22, g.distance - dy * .7))
        g.mark_camera_dirty()
        self.update()
        event.accept()

    def mousePressEvent(self, event):
        g = self.game
        if event.button() == Qt.MouseButton.RightButton and (g.selected is not None or g.premove is not None):
            g.cancel_selection()
            self.update()
            event.accept()
            return
        if not self.ready:
            return
        self.setFocus()
        self.makeCurrent()
        pos = (event.position().x(), event.position().y())
        bindings = {
            Qt.MouseButton.RightButton: "Right Mouse",
            Qt.MouseButton.MiddleButton: "Middle Mouse",
            Qt.MouseButton.BackButton: "Mouse Button 4",
            Qt.MouseButton.ForwardButton: "Mouse Button 5",
        }
        if g.clock_mode == "OTB" and bindings.get(event.button()) == g.clock_binding:
            g.hit_clock()
        elif event.button() == Qt.MouseButton.RightButton:
            if getattr(g, "fix_orientation", False):
                g.start_arrow_drag(pos)
            else:
                g.right_drag = True
                g.last_mouse = pos
        elif event.button() == Qt.MouseButton.LeftButton and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            if not getattr(g, "fix_orientation", False):
                g.right_drag = True
                g.last_mouse = pos
        elif event.button() == Qt.MouseButton.LeftButton:
            g.left_press(pos)
        self.update()

    def mouseMoveEvent(self, event):
        if not self.ready:
            return
        g = self.game
        dragging_arrow = getattr(g, "arrow_drag", None) is not None
        orbiting = bool(g.right_drag)
        left_down = bool(event.buttons() & Qt.MouseButton.LeftButton)
        has_selection = g.selected is not None
        if not (dragging_arrow or orbiting or left_down or has_selection):
            return
        pos = (event.position().x(), event.position().y())
        needs_update = False
        if orbiting:
            if g.board_mode == "3D" and not getattr(g, "fix_orientation", False):
                dx = pos[0] - g.last_mouse[0]
                dy = pos[1] - g.last_mouse[1]
                if dx or dy:
                    g.yaw += dx * .009
                    g.pitch = max(math.radians(14), min(math.radians(72), g.pitch + dy * .007))
                    g.mark_camera_dirty()
                    needs_update = True
            g.last_mouse = pos
        elif dragging_arrow:
            self.makeCurrent()
            prev_drag = g.arrow_drag
            g.update_arrow_drag(pos)
            g.hover_square = g.arrow_drag[1] if g.arrow_drag else None
            needs_update = (g.arrow_drag != prev_drag)
        elif left_down:
            self.makeCurrent()
            g.hover_square = g.square_at_mouse(pos)
            g.left_motion(pos)
            needs_update = True
        else:
            self.makeCurrent()
            prev_hover = getattr(g, "hover_square", None)
            new_hover = g.square_at_mouse(pos)
            g.hover_square = new_hover
            needs_update = (new_hover != prev_hover)
        if needs_update:
            self.update()

    def leaveEvent(self, event):
        prev_hover = getattr(self.game, "hover_square", None)
        self.game.hover_square = None
        if prev_hover is not None and self.game.selected is not None:
            self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if not self.ready:
            return
        self.makeCurrent()
        g = self.game
        if event.button() == Qt.MouseButton.RightButton and getattr(g, "arrow_drag", None) is not None:
            g.finish_arrow_drag((event.position().x(), event.position().y()))
        elif g.right_drag:
            g.right_drag = False
            g.mark_camera_dirty()
        elif event.button() == Qt.MouseButton.LeftButton:
            g.left_release((event.position().x(), event.position().y()))
        self.update()

    def cleanup(self):
        if self.cleaned or not self.ready:
            return
        self.makeCurrent()
        self.game.delete_background_texture()
        self.game.board_surface_renderer.close()
        self.game.piece_renderer.close()
        self.game.flat_piece_renderer.close()
        self.game.annotation_badge_renderer.close()
        self.doneCurrent()
        self.cleaned = True


class LocalEloHud(QFrame):
    """Non-clickable top-left HUD card showing volatile local Elo by time control."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from otb_chess.services.local_elo import CATEGORY_LABELS, DEFAULT_LOCAL_ELO, ELO_CATEGORIES

        self.setObjectName("localEloHud")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        grid = QGridLayout(self)
        grid.setContentsMargins(10, 7, 12, 7)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        grid.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

        self.source_label = QLabel("")
        self.source_label.setObjectName("localEloSource")
        self.source_label.setTextFormat(Qt.TextFormat.PlainText)
        self.source_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.source_label.hide()
        grid.addWidget(self.source_label, 0, 0, 1, 3)

        self.title_labels = {}
        self.value_labels = {}
        self.delta_labels = {}

        for row, cat in enumerate(ELO_CATEGORIES):
            title = QLabel(f"{CATEGORY_LABELS[cat]}:")
            title.setObjectName("localEloTitle")
            title.setTextFormat(Qt.TextFormat.PlainText)
            title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

            value = QLabel(str(DEFAULT_LOCAL_ELO))
            value.setObjectName("localEloValue")
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            delta = QLabel("")
            delta.setObjectName("localEloDelta")
            delta.setTextFormat(Qt.TextFormat.PlainText)
            delta.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            delta.hide()

            grid.addWidget(title, row + 1, 0)
            grid.addWidget(value, row + 1, 1)
            grid.addWidget(delta, row + 1, 2)

            self.title_labels[cat] = title
            self.value_labels[cat] = value
            self.delta_labels[cat] = delta

        self.source_mode = "local"
        self._last_elo_state = None
        self.adjustSize()
        self.move(12, 10)

    def refresh(self, game, lichess=None):
        from otb_chess.services.local_elo import (
            ELO_CATEGORIES,
            is_lichess_hud_active,
            resolve_lichess_hud_ratings,
            sanitize_local_elo_deltas,
            sanitize_local_elo_ratings,
        )

        if is_lichess_hud_active(game):
            mode = "lichess"
            ratings_raw, deltas = resolve_lichess_hud_ratings(game, lichess=lichess)
            display_values = {
                cat: (str(ratings_raw[cat]) if ratings_raw[cat] is not None else "—")
                for cat in ELO_CATEGORIES
            }
        else:
            mode = "local"
            cfg = getattr(game, "cfg", None)
            cfg = cfg if isinstance(cfg, dict) else {}
            ratings = sanitize_local_elo_ratings(cfg.get("local_elo_ratings"))
            deltas = sanitize_local_elo_deltas(cfg.get("local_elo_deltas"))
            display_values = {cat: str(ratings[cat]) for cat in ELO_CATEGORIES}

        state = (
            mode,
            tuple((cat, display_values[cat]) for cat in ELO_CATEGORIES),
            tuple((cat, deltas[cat]) for cat in ELO_CATEGORIES),
        )
        if state == self._last_elo_state:
            return
        self._last_elo_state = state
        self.source_mode = mode

        if self.property("source") != mode:
            self.setProperty("source", mode)
            self.style().unpolish(self)
            self.style().polish(self)

        if mode == "lichess":
            self.source_label.setText("Lichess Elo")
            self.source_label.show()
        else:
            self.source_label.setText("")
            self.source_label.hide()

        for cat in ELO_CATEGORIES:
            self.value_labels[cat].setText(display_values[cat])
            delta_label = self.delta_labels[cat]
            last_delta = deltas[cat]
            if last_delta is None:
                delta_label.setText("")
                delta_label.hide()
                trend = "flat"
            else:
                if last_delta > 0:
                    delta_label.setText(f"+{last_delta}")
                    trend = "up"
                elif last_delta < 0:
                    delta_label.setText(str(last_delta))
                    trend = "down"
                else:
                    delta_label.setText("±0")
                    trend = "flat"
                delta_label.show()
            if delta_label.property("trend") != trend:
                delta_label.setProperty("trend", trend)
                delta_label.style().unpolish(delta_label)
                delta_label.style().polish(delta_label)

        label_prefix = "Lichess Elo" if mode == "lichess" else "Local Elo"
        self.setAccessibleName(
            f"{label_prefix} — " + ", ".join(f"{cat.title()} {display_values[cat]}" for cat in ELO_CATEGORIES)
        )
        self.adjustSize()
        self.move(12, 10)


class ClockCard(QPushButton):
    """DGT-style square recessed digital chess clock face inside the right-panel clock housing."""

    def __init__(self, name, color, owner):
        super().__init__()
        self.setObjectName("clock")
        self.setFixedHeight(92)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.color = color
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 5, 9, 4)
        layout.setSpacing(1)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(5)
        self.swatch = QLabel("")
        self.swatch.setObjectName("clockSwatchWhite" if color == chess.WHITE else "clockSwatchBlack")
        self.swatch.setFixedSize(10, 10)
        self.name = QLabel("")
        self.name.hide()
        self.engine_label = QLabel("")
        self.engine_label.setObjectName("clockName")
        self.engine_label.setTextFormat(Qt.TextFormat.PlainText)
        self.engine_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top_row.addWidget(self.swatch)
        top_row.addWidget(self.engine_label, 1)
        layout.addLayout(top_row)

        self.detail_label = QLabel("")
        self.detail_label.setObjectName("clockDetail")
        self.detail_label.setTextFormat(Qt.TextFormat.PlainText)
        self.detail_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.detail_label.setFixedHeight(12)
        layout.addWidget(self.detail_label)

        mid_row = QHBoxLayout()
        mid_row.setContentsMargins(0, 0, 0, 0)
        mid_row.setSpacing(4)
        self.digits = QLabel("0:00")
        self.digits.setObjectName("clockDigits")
        self.digits.setTextFormat(Qt.TextFormat.PlainText)
        self.digits.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.fallen_flag = QLabel()
        self.fallen_flag.setObjectName("fallenFlag")
        self.fallen_flag.setPixmap(flag_icon().pixmap(20, 20))
        self.fallen_flag.setAccessibleName("Time expired")
        self.fallen_flag.setToolTip("Time expired")
        self.fallen_flag.hide()
        mid_row.addStretch()
        mid_row.addWidget(self.digits)
        mid_row.addWidget(self.fallen_flag)
        mid_row.addStretch()
        layout.addLayout(mid_row, 1)

        self.state = QLabel("")
        self.state.setObjectName("clockState")
        self.state.setTextFormat(Qt.TextFormat.PlainText)
        self.state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.state)

        for widget in (self.swatch, self.name, self.engine_label, self.detail_label, self.state, self.digits, self.fallen_flag):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.clicked.connect(lambda *_: owner.edit_clock(color) if owner.game.clocks_editable() else owner.hit_clock(color))
        self.setToolTip("In OTB mode, click the running clock after making your move.")

    def refresh(self, game):
        remaining = game.displayed_clock_time(self.color)
        digits_text = '∞' if game.clocks_disabled else game.fmt_clock(remaining)
        primary, detail, label = clock_engine_display(game, self.color)
        display_label = primary.upper() if primary else (game.cfg.get("player_name") or "PLAYER").strip().upper()
        display_detail = detail.upper() if detail else ""
        background = self.palette().color(self.backgroundRole())
        flag_visible = not game.clocks_disabled and game.game_over and remaining <= 0
        active = not game.clocks_disabled and game.game_started and not game.game_over and game.active_clock_color == self.color
        waiting = active and game.awaiting_clock_press
        editable = game.clocks_editable()
        first_move = game.clocks_waiting_for_first_move()
        highlight_digits = active or (not game.game_started and not game.game_over and self.color == game.board.turn)
        state_key = (
            digits_text,
            label,
            display_label,
            display_detail,
            active,
            waiting,
            editable,
            first_move,
            highlight_digits,
            game.clocks_disabled,
            flag_visible,
            self.engine_label.width(),
            self.detail_label.width(),
            background.name(),
        )
        if getattr(self, "_last_clock_state", None) == state_key:
            return
        self._last_clock_state = state_key
        self.digits.setText(digits_text)
        self.engine_label.setToolTip(label)
        elide_w = max(40, self.engine_label.width())
        self.engine_label.setText(
            self.engine_label.fontMetrics().elidedText(display_label, Qt.TextElideMode.ElideRight, elide_w)
        )
        self.detail_label.setToolTip(label)
        detail_elide_w = max(40, self.detail_label.width())
        self.detail_label.setText(
            self.detail_label.fontMetrics().elidedText(display_detail, Qt.TextElideMode.ElideRight, detail_elide_w)
        )
        if getattr(self, "_flag_background", None) != background.name():
            self._flag_background = background.name()
            self.fallen_flag.setPixmap(flag_icon(background).pixmap(20, 20))
        self.fallen_flag.setVisible(flag_visible)
        state_text = "CLICK TO EDIT" if editable else "WAITING FOR MOVE" if first_move else "PRESS CLOCK" if waiting else "RUNNING" if active else ""
        if game.clocks_disabled:
            state_text = 'CLOCKS DISABLED'
        self.state.setText(state_text)
        self.setToolTip("Click to adjust this clock before the first move or while paused." if editable else "In OTB mode, click the running clock after making your move.")
        self.setCursor(Qt.CursorShape.PointingHandCursor if editable else Qt.CursorShape.ArrowCursor)
        if self.property("active") != active or self.property("waiting") != waiting:
            self.setProperty("active", active)
            self.setProperty("waiting", waiting)
            self.style().unpolish(self)
            self.style().polish(self)
        if self.digits.property("active") != highlight_digits:
            for sub in (self.digits, self.engine_label, self.detail_label, self.state):
                sub.setProperty("active", highlight_digits)
                sub.style().unpolish(sub)
                sub.style().polish(sub)


class FullWidthTabBar(QTabBar):
    """Equal-width tab bar dividing the full container width across all tabs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setUsesScrollButtons(False)
        self.setExpanding(True)
        self.setDrawBase(False)

    def tabSizeHint(self, index):
        base = super().tabSizeHint(index)
        count = max(1, self.count())
        parent = self.parentWidget()
        total_w = max(0, (parent.width() if parent is not None else self.width()) - 2)
        if total_w <= 0:
            return base
        per_tab = max(48, total_w // count)
        if index == count - 1:
            per_tab = max(per_tab, total_w - per_tab * (count - 1))
        return QSize(per_tab, base.height())


class FullWidthTabWidget(QTabWidget):
    """Tab widget using FullWidthTabBar so tabs stretch evenly edge-to-edge."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTabBar(FullWidthTabBar(self))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.tabBar().updateGeometry()


class NoEtchProxyStyle(QProxyStyle):
    """Disable legacy Windows etched-text doubling on disabled widgets."""

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.StyleHint.SH_EtchDisabledText:
            return 0
        return super().styleHint(hint, option, widget, returnData)


def install_no_etch_style(app=None):
    """Wrap the active Qt style when it etches disabled text (legacy Windows style)."""
    app = app or QApplication.instance()
    if app is None:
        return
    current = app.style()
    if current is None or current.styleHint(QStyle.StyleHint.SH_EtchDisabledText) == 0:
        return
    base_name = current.objectName()
    proxy = NoEtchProxyStyle(base_name) if base_name else NoEtchProxyStyle()
    app._otb_no_etch_style = proxy
    app.setStyle(proxy)


def configure_graphics():
    fmt = QSurfaceFormat()
    fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    fmt.setVersion(2, 1)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CompatibilityProfile)
    fmt.setDepthBufferSize(24)
    fmt.setSamples(4)
    QSurfaceFormat.setDefaultFormat(fmt)
