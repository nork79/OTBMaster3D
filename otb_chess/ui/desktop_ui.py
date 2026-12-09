"""Single-window desktop UI. Game logic and rendering live in dedicated modules."""

from otb_chess.chess_backend import notation
from otb_chess.chess_backend import rules as chess
from otb_chess.chess_backend.position import ChessPosition

import math
import sys
import threading
import time
from copy import deepcopy
from pathlib import Path
import queue

from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QKeySequence, QSurfaceFormat, QShortcut
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QToolButton, QSplitter, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QDialog, QFormLayout, QComboBox,
    QDoubleSpinBox, QSpinBox, QAbstractSpinBox, QDialogButtonBox, QFileDialog, QColorDialog,
    QMessageBox, QPlainTextEdit, QSlider, QSizePolicy, QStyle,
)

from otb_chess.core.game import Chess3D
from otb_chess.core.evaluation import evaluate_position
from otb_chess.core.move_classification import classify_move, is_piece_sacrifice
from otb_chess.engine_state import EngineScore
from otb_chess.services.settings import TIME_CONTROLS, TimeControl, ENGINE_DIR, BOOK_DIR, APP_DIR
from otb_chess.graphics.gl_primitives import setup_gl
from otb_chess.version import __version__
from otb_chess.ui.interface_themes import THEMES, themed_stylesheet
from otb_chess.ui.document_actions import DocumentActions
from otb_chess.graphics.board_types import BOARD_TYPES
from otb_chess.graphics.board_colors import BOARD_COLOR_THEMES
from otb_chess.ui.licenses_dialog import show_licenses, show_about
from otb_chess.ui.chess_symbols import promotion_icon, flag_icon, clock_engine_label, engine_icon, reset_icon
from otb_chess.ui.variation_preview import VariationPreview
from otb_chess.ui.engine_analysis import EngineAnalysisWindow, MoveVariationsDialog
from otb_chess.services.position_evaluation import GameReviewEvaluator, PositionEvaluator


STYLE = """
QMainWindow, QDialog { background: #171b22; color: #e8eaf0; }
QWidget { font-family: 'Segoe UI'; font-size: 13px; color: #e8eaf0; }
QMenuBar { background: #1e242e; padding: 5px 12px; }
QMenuBar::item { padding: 7px 14px; border-radius: 4px; }
QMenuBar::item:selected, QMenu::item:selected { background: #384354; }
QMenu { background: #242c38; border: 1px solid #414b5b; padding: 6px; }
QMenu::item { padding: 7px 26px; }
QMenu::separator { height: 1px; background: #414b5b; margin: 5px; }
QWidget#sidebar { background: #1b212b; }
QLabel#section, QLabel#moveListEvaluation, QLabel#materialBalance { color: #a3afc1; font-size: 11px; font-weight: 600; }
QLabel#hint, QLabel#gameStatus { color: #a3afc1; font-size: 12px; }
QPushButton, QToolButton { background: #2b3543; border: 1px solid #3b4759;
    border-radius: 6px; padding: 8px 12px; }
QPushButton:hover, QToolButton:hover { background: #39475b; }
QPushButton:disabled { color: #748095; }
QPushButton#humanGameAction { background: transparent; border: none;
    border-radius: 3px; padding: 2px; font-size: 12px; }
QPushButton#humanGameAction:hover { background: #39475b; }
QPushButton#moveNavigation { background: #2b3543; border: 1px solid #3b4759;
    border-radius: 4px; padding: 1px 4px; font-size: 12px; font-weight: 600; }
QPushButton#moveNavigation:hover { background: #39475b; }
QPushButton#moveNavigation:disabled { color: #748095; background: #202834; border: 1px solid #303a49; }
QPushButton#primary { background: #d5944a; color: #161a20; border: none; font-weight: 600; }
QPushButton#primary:hover { background: #e5a65c; }
QPushButton#clock { background: #252e3a; border: 2px solid #364152; padding: 8px; }
QPushButton#clock[active="true"] { background: #333127; border: 2px solid #e5a65c; }
QPushButton#clock[waiting="true"] { border: 2px solid #80bfab; }
QLabel#clockDigits { font-family: 'Consolas'; font-size: 26px; font-weight: 600; }
QTableWidget { background: #1b212b; alternate-background-color: #202834;
    border: none; selection-background-color: #364253; gridline-color: #303a49; }
QTreeWidget { background: #1b212b; border: none; selection-background-color: #364253; }
QTreeWidget::item { padding: 4px 0px; }
QTreeWidget::item:selected { background: #364253; color: #e8eaf0; }
QTableWidget::item { padding: 3px 5px; }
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
QTableWidget#moveList QScrollBar:vertical { background: #111720; width: 10px; }
QTableWidget#moveList QScrollBar::handle:vertical { background: #e8eaf0; min-height: 24px; border-radius: 4px; }
QTableWidget#moveList QScrollBar::add-page:vertical, QTableWidget#moveList QScrollBar::sub-page:vertical { background: #111720; }
QTableWidget#moveList QScrollBar::add-line:vertical, QTableWidget#moveList QScrollBar::sub-line:vertical { height: 0px; }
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
    def __init__(self, widget):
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
        self.engine_loading = False
        self.engine_load_result = None
        self.analysis_engine = None
        self.analysis_lock = threading.Lock()
        self.analysis_revision = 0
        self.analysis_busy = False
        self.analysis_enabled = bool(self.cfg.get("analysis_enabled", False))
        self.analysis_stamp = 0
        self._move_variations_seq = 0
        self._move_variations_result = None
        self.closed = False
        self.position_evaluator = PositionEvaluator()
        self.game_review_evaluator = GameReviewEvaluator()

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
            button.clicked.connect(lambda _, p=piece_type: choose(p))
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
            self.owner.sync_engine_output()
            self.owner.session.save(self,force=True)
        return moved

    def refresh_move_list(self):
        if hasattr(self.owner, "moves"):
            self.owner.refresh_moves()

    def selected_time_control(self):
        name = self.time_control_var.get()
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

    def request_analysis(self):
        if (self.closed or not self.analysis_enabled or self.analysis_busy
                or (self.online_session is not None and self.online_session.active)
                or self.owner.new_game_pending or self.owner.pending_difficulty is not None):
            return
        board = self.position.history()
        token = self.analysis_position_token()
        revision = self.analysis_revision
        options = dict(self.cfg.get("analysis_options", {}))
        self.analysis_busy = True
        self.analysis_stamp = time.perf_counter()

        def worker():
            try:
                with self.analysis_lock:
                    if self.closed or not self.analysis_enabled or revision != self.analysis_revision:
                        return
                    if self.analysis_engine is None:
                        from otb_chess.chess_backend import uci
                        path = next(iter(sorted(ENGINE_DIR.rglob("stockfish*.exe"))), None)
                        if path is None:
                            raise RuntimeError("Stockfish is unavailable in the engines folder.")
                        self.analysis_engine = uci.Engine.open(str(path))
                    if self.closed or not self.analysis_enabled or revision != self.analysis_revision:
                        return
                    info = self.analysis_engine.analyse_variations(board, **options)
                    if (not self.closed and self.analysis_enabled and revision == self.analysis_revision
                            and token == self.analysis_position_token()):
                        self.engine_output_token = token
                        self.engine_output = (board.final_fen, info, None)
            except Exception as exc:
                if not self.closed and revision == self.analysis_revision and token == self.analysis_position_token():
                    self.engine_output_token = token
                    self.engine_output = (board.final_fen, None, str(exc))
            finally:
                self.analysis_busy = False

        threading.Thread(target=worker, daemon=True).start()

    def request_move_variations(self):
        if (self.closed or (self.online_session is not None and self.online_session.active)
                or self.owner.new_game_pending or self.owner.pending_difficulty is not None):
            return
        self._move_variations_seq += 1
        seq = self._move_variations_seq
        self._move_variations_result = None
        if self.analysis_engine is not None:
            self.analysis_engine.stop_search()
        board = self.position.history()
        token = self.analysis_position_token()
        options = dict(self.cfg.get("analysis_options", {}))
        options["multipv"] = max(3, int(options.get("multipv", 3)))

        def worker():
            try:
                with self.analysis_lock:
                    if self.closed or seq != self._move_variations_seq:
                        return
                    if self.analysis_engine is None:
                        from otb_chess.chess_backend import uci
                        path = next(iter(sorted(ENGINE_DIR.rglob("stockfish*.exe"))), None)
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

        threading.Thread(target=worker, daemon=True).start()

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
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.ready = False
        self.cleaned = False
        self.setMinimumSize(320, 280)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.game = DesktopGame(self)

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
        self.game.width, self.game.height = max(1, round(width*ratio)), max(1, round(height*ratio))
        setup_gl(self.game.width, self.game.height)

    def paintGL(self):
        if self.ready:
            self.game.draw()

    def wheelEvent(self, event):
        g = self.game
        dy = event.angleDelta().y()/120
        if g.board_mode == "2D":
            g.two_d_scale = max(.4, min(2.5, g.two_d_scale*math.exp(-max(-10,min(10,dy))*.1)))
        else:
            g.distance = max(7, min(22, g.distance-dy*.7))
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
        bindings = {Qt.MouseButton.RightButton: "Right Mouse", Qt.MouseButton.MiddleButton: "Middle Mouse", Qt.MouseButton.BackButton: "Mouse Button 4",
                    Qt.MouseButton.ForwardButton: "Mouse Button 5"}
        if g.clock_mode == "OTB" and bindings.get(event.button()) == g.clock_binding:
            g.hit_clock()
        elif event.button() == Qt.MouseButton.RightButton or (
                event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            if not getattr(g, "fix_orientation", False):
                g.right_drag = True
                g.last_mouse = pos
        elif event.button() == Qt.MouseButton.LeftButton:
            g.left_press(pos)
        self.update()

    def mouseMoveEvent(self, event):
        if not self.ready:
            return
        self.makeCurrent()
        g = self.game
        pos = (event.position().x(), event.position().y())
        g.hover_square = g.square_at_mouse(pos)
        if g.right_drag:
            if g.board_mode == "3D" and not getattr(g, "fix_orientation", False):
                g.yaw += (pos[0]-g.last_mouse[0])*.009
                g.pitch = max(math.radians(14),min(math.radians(72),g.pitch+(pos[1]-g.last_mouse[1])*.007))
                g.mark_camera_dirty()
            g.last_mouse = pos
        elif event.buttons() & Qt.MouseButton.LeftButton:
            g.left_motion(pos)
        self.update()

    def leaveEvent(self, event):
        self.game.hover_square = None
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if not self.ready:
            return
        self.makeCurrent()
        g = self.game
        if g.right_drag:
            g.right_drag = False
            g.mark_camera_dirty()
        elif event.button() == Qt.MouseButton.LeftButton:
            g.left_release((event.position().x(),event.position().y()))
        self.update()

    def cleanup(self):
        if self.cleaned or not self.ready:
            return
        self.makeCurrent()
        self.game.delete_background_texture()
        self.game.board_surface_renderer.close()
        self.game.piece_renderer.close()
        self.game.flat_piece_renderer.close()
        self.doneCurrent()
        self.cleaned = True


class ClockCard(QPushButton):
    def __init__(self, name, color, owner):
        super().__init__()
        self.setObjectName("clock")
        self.setMinimumHeight(76)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.color = color
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(2)
        row = QHBoxLayout()
        self.name = QLabel(name.upper())
        self.name.setObjectName("section")
        self.engine_label = QLabel("")
        self.engine_label.setObjectName("hint")
        self.engine_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.state = QLabel("")
        self.state.setObjectName("hint")
        row.addWidget(self.name)
        row.addWidget(self.engine_label, 1)
        layout.addLayout(row)
        self.digits = QLabel("0:00")
        self.digits.setObjectName("clockDigits")
        time_row = QHBoxLayout()
        time_row.addWidget(self.digits)
        self.fallen_flag = QLabel()
        self.fallen_flag.setObjectName("fallenFlag")
        self.fallen_flag.setPixmap(flag_icon().pixmap(22, 22))
        self.fallen_flag.setAccessibleName("Time expired")
        self.fallen_flag.setToolTip("Time expired")
        self.fallen_flag.hide()
        time_row.addWidget(self.fallen_flag)
        time_row.addStretch()
        layout.addLayout(time_row)
        layout.addWidget(self.state)
        for widget in (self.name,self.engine_label,self.state,self.digits,self.fallen_flag):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.clicked.connect(lambda: owner.edit_clock(color) if owner.game.clocks_editable() else owner.hit_clock(color))
        self.setToolTip("In OTB mode, click the running clock after making your move.")

    def refresh(self, game):
        remaining = game.displayed_clock_time(self.color)
        self.digits.setText('∞' if game.clocks_disabled else game.fmt_clock(remaining))
        label = clock_engine_label(game, self.color)
        self.engine_label.setToolTip(label)
        self.engine_label.setText(self.engine_label.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, self.engine_label.width()))
        background = self.palette().color(self.backgroundRole())
        if getattr(self, "_flag_background", None) != background.name():
            self._flag_background = background.name()
            self.fallen_flag.setPixmap(flag_icon(background).pixmap(22, 22))
        self.fallen_flag.setVisible(not game.clocks_disabled and game.game_over and remaining <= 0)
        active = not game.clocks_disabled and game.game_started and not game.game_over and game.active_clock_color == self.color
        waiting = active and game.awaiting_clock_press
        editable = game.clocks_editable()
        first_move = game.clocks_waiting_for_first_move()
        self.state.setText("CLICK TO EDIT" if editable else "WAITING FOR MOVE" if first_move else "PRESS CLOCK" if waiting else "RUNNING" if active else "")
        if game.clocks_disabled:
            self.state.setText('CLOCKS DISABLED')
        self.setToolTip("Click to adjust this clock before the first move or while paused." if editable else "In OTB mode, click the running clock after making your move.")
        self.setCursor(Qt.CursorShape.PointingHandCursor if editable else Qt.CursorShape.ArrowCursor)
        if self.property("active") != active or self.property("waiting") != waiting:
            self.setProperty("active",active)
            self.setProperty("waiting",waiting)
            self.style().unpolish(self)
            self.style().polish(self)


class MainWindow(DocumentActions, QMainWindow):
    def __init__(self, lichess_params=None):
        super().__init__()
        self.setWindowTitle(f"OTBMaster3D v{__version__}")
        self.setMinimumSize(760,560)
        self.setStyleSheet(STYLE)
        self.board_widget = BoardWidget(self)
        self.game = self.board_widget.game
        from otb_chess.services.session import SessionStore
        self.session = SessionStore()
        self.session.restore(self.game)
        cfg = self.game.cfg
        from otb_chess.services.lichess import LichessClient
        self.lichess = LichessClient(
            server_url=cfg.get("lichess_url"),
            client_id=cfg.get("lichess_client_id"),
        )
        self.lichess.restore_saved_session()
        self.lichess_verify_result = None
        self.lichess_verifying = False
        self._lichess_account_refreshing = False
        self._lichess_account_refresh_stamp = 0.0
        self.lichess_active_game_id = None
        self.lichess_chat_dialog = None
        self.lichess_events = queue.Queue()
        self._pre_lichess_state = None
        self._stockfish_scores = {}
        self._stockfish_best_moves = {}
        self._stockfish_second_scores = {}
        self._stockfish_multipv_keys = set()
        self._stockfish_scores_version = 0
        self._game_review_signature = None
        self._game_review_error = None
        self.move_variations_dialog = None
        self.interface_theme = cfg.get("interface_theme","Dark")
        if self.interface_theme not in THEMES:
            self.interface_theme = "Dark"
        self.setStyleSheet(themed_stylesheet(STYLE,self.interface_theme))
        size = cfg.get("window_size",[1280,840])
        self.resize(max(760,min(3840,int(size[0]))),max(560,min(2160,int(size[1]))))
        from otb_chess.ui.evaluation_graph import EvaluationBar
        self.eval_bar = EvaluationBar(self)
        self.board_pane = QWidget()
        board_pane_layout = QHBoxLayout(self.board_pane)
        board_pane_layout.setContentsMargins(0, 0, 0, 0)
        board_pane_layout.setSpacing(0)
        board_pane_layout.addWidget(self.board_widget, 1)
        board_pane_layout.addWidget(self.eval_bar, 0)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.board_pane)
        self.sidebar = QWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setMinimumWidth(250)
        self.sidebar.setMaximumWidth(520)
        self.splitter.addWidget(self.sidebar)
        self.splitter.setStretchFactor(0,1)
        self.splitter.setStretchFactor(1,0)
        self.sidebar_width = max(250,min(520,int(cfg.get("sidebar_width",300))))
        self.splitter.setSizes([self.width()-self.sidebar_width,self.sidebar_width])
        self.setCentralWidget(self.splitter)
        self.build_sidebar()
        self.build_menus()
        for key, callback in (('Left', lambda: self.engine_panel.step(-1)),
                              ('Right', lambda: self.engine_panel.step(1)),
                              ('Escape', self.engine_panel.return_to_current)):
            shortcut = QShortcut(QKeySequence(key), self.board_widget)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)
        self.new_game_pending = False
        self.refresh_moves()
        self.statusBar().setSizeGripEnabled(True)
        self.board_status = QLabel("")
        self.board_status.setObjectName("hint")
        self.statusBar().addPermanentWidget(self.board_status)
        self.focus_action.setChecked(bool(cfg.get("focus_mode",False)))
        self.sidebar_action.setChecked(bool(cfg.get("sidebar_visible",True)))
        self.engine_toggle.setChecked(bool(cfg.get("engine_panel_open",False)))
        self.apply_visibility()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)
        self.last_fen = None
        self.last_output = None
        self.last_search = None
        self.closing = False
        self.pending_difficulty = None
        self.refresh_difficulty_actions()
        self.bookmark_panel = None
        self.bookmark_pending = None
        self.last_selected_bookmark = None
        self.puzzle_panel = None
        self.puzzle_session = None
        self._puzzle_solution_seq = 0
        if lichess_params is not None:
            self.apply_lichess_login_parameters(lichess_params)
        elif self.lichess.token:
            QTimer.singleShot(0, lambda: self.refresh_lichess_account(silent=True))
        remembered = self.game.engine_var.get()
        if remembered and Path(remembered).is_file():
            QTimer.singleShot(0,lambda: self.game.load_engine_path(remembered))

    def build_sidebar(self):
        layout = QVBoxLayout(self.sidebar)
        layout.setContentsMargins(12,10,12,10)
        layout.setSpacing(6)
        self.preview_status = QLabel()
        self.preview_status.setWordWrap(True)
        self.preview_status.setStyleSheet('font-weight: bold; color: #d5944a;')
        self.preview_status.hide()
        clock_heading = QHBoxLayout()
        self.game_status = QLabel()
        self.game_status.setObjectName("gameStatus")
        self.game_status.setWordWrap(True)
        self.game_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        clock_heading.addWidget(self.game_status, 1)
        layout.addLayout(clock_heading)
        layout.addWidget(self.preview_status)
        self.black_clock = ClockCard("Black",chess.BLACK,self)
        self.white_clock = ClockCard("White",chess.WHITE,self)
        self.clocks_row = QWidget()
        clocks_layout = QHBoxLayout(self.clocks_row)
        clocks_layout.setContentsMargins(0, 0, 0, 0)
        clocks_layout.setSpacing(6)
        clocks_layout.addWidget(self.white_clock, 1)
        clocks_layout.addWidget(self.black_clock, 1)
        layout.addWidget(self.clocks_row)
        from otb_chess.ui.material import CapturedPieces
        self.captured_white = CapturedPieces()
        self.captured_black = CapturedPieces()
        self.captured_white.setToolTip("Black pieces captured by White")
        self.captured_black.setToolTip("White pieces captured by Black")
        self.material_balance = QLabel()
        self.material_balance.setObjectName("materialBalance")
        self.material_balance.setFixedWidth(self.material_balance.fontMetrics().horizontalAdvance('-999') + 4)
        self.material_balance.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.material_row = QHBoxLayout()
        self.material_row.setSpacing(4)
        self.material_row.addWidget(self.captured_white, 1)
        divider = QLabel("|")
        divider.setObjectName("hint")
        self.material_row.addWidget(divider)
        self.material_row.addWidget(self.captured_black, 1)
        self.material_row.addWidget(self.material_balance)
        material_container = QHBoxLayout()
        material_container.setSpacing(0)
        # Match the score's reserved width on the left so the divider is centered.
        material_container.addSpacing(self.material_balance.width() + self.material_row.spacing())
        material_container.addLayout(self.material_row, 1)
        layout.addLayout(material_container)
        self.material_balance.setToolTip(
            "White minus Black material: pawn 1, knight/bishop 3, rook 5, queen 9.\n"
            "Captured pieces are counted from recorded moves; promotions affect the balance.")
        self._material_position = None
        self.refresh_material()
        self.engine_enabled_button = QPushButton()
        self.engine_enabled_button.setObjectName("humanGameAction")
        self.engine_enabled_button.setFixedSize(28, 24)
        self.engine_enabled_button.setIconSize(QSize(22, 22))
        self.engine_enabled_button.setCheckable(True)
        self.engine_enabled_button.setChecked(self.game.engine_enabled)
        self.engine_enabled_button.toggled.connect(self.game.set_engine_enabled)
        self.refresh_engine_toggle()
        self.engine_enabled_button.toggled.connect(lambda _: self.refresh_engine_toggle())
        self.game_actions_row = QWidget()
        actions = QHBoxLayout(self.game_actions_row)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(3)
        self.clock_actions = {}
        for key, symbol in (("resign", "⚑"), ("draw", "="), ("takeback", "−"), ("switch_sides", "⇄")):
            button = QPushButton(symbol)
            button.setObjectName("humanGameAction")
            button.setFixedSize(28, 24)
            button.setStyleSheet("QPushButton#humanGameAction { font-size: 18px; } QToolTip { font-size: 12px; padding: 4px 6px; }")
            button.clicked.connect(lambda checked=False, action=key: self.invoke(self.human_game_action, action))
            self.clock_actions[key] = button
            actions.addWidget(button)
        self.reset_board_button = QPushButton()
        self.reset_board_button.setObjectName("humanGameAction")
        self.reset_board_button.setFixedSize(28, 24)
        self.reset_board_button.setIconSize(QSize(22, 22))
        self.reset_board_button.setIcon(reset_icon())
        self.reset_board_button.setToolTip(
            "Reset board to the latest saved/opened bookmark or setup position and reset both clocks.\n"
            "If unavailable, reset to the initial chess position. Clocks stay paused.")
        self.reset_board_button.setAccessibleName("Reset board and clocks")
        self.reset_board_button.clicked.connect(lambda: self.invoke(self.reset_board_and_clocks))
        actions.addWidget(self.reset_board_button)
        actions.addWidget(self.engine_enabled_button)
        actions.addStretch()
        layout.addWidget(self.game_actions_row)
        self.refresh_game_actions()
        self.clock_summary = QLabel("")
        self.clock_summary.setObjectName("hint")
        self.clock_summary.setWordWrap(True)
        layout.addWidget(self.clock_summary)
        self.play_button = QPushButton("Start game")
        self.play_button.setObjectName("primary")
        self.play_button.clicked.connect(self.play_pause)
        layout.insertWidget(layout.indexOf(self.clocks_row) + 1, self.play_button)
        self.moves_panel = QWidget()
        moves_layout = QVBoxLayout(self.moves_panel)
        moves_layout.setContentsMargins(0,4,0,0)
        moves_layout.setSpacing(4)
        navigation = QHBoxLayout()
        navigation.setSpacing(4)
        self.move_navigation = {}
        for symbol,description in (("<<","Go to the beginning of the game"),
                                   ("<","Move back"),(">","Move forward"),
                                   (">>","Go to the end of the game")):
            button = QPushButton(symbol)
            button.setObjectName("moveNavigation")
            button.setFixedSize(34,24)
            button.setToolTip(description + " (pause the clock first)")
            button.setAccessibleName(description)
            button.clicked.connect(lambda checked=False,step=symbol:self.navigate_history(step))
            navigation.addWidget(button)
            self.move_navigation[symbol] = button
        navigation.addStretch()
        moves_layout.addLayout(navigation)
        self.opening_name = QLabel("")
        self.opening_name.setObjectName("hint")
        self.opening_name.setWordWrap(True)
        self.opening_name.setToolTip("Opening detected from the displayed move history.")
        self._opening_position = None
        move_heading = QHBoxLayout()
        move_heading.addWidget(self.opening_name, 1)
        self.move_list_evaluation = QLabel()
        self.move_list_evaluation.setObjectName("moveListEvaluation")
        self.move_list_evaluation.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.move_list_evaluation.setWordWrap(True)
        move_heading.addWidget(self.move_list_evaluation)
        moves_layout.addLayout(move_heading)
        self.moves = QTableWidget(0,3)
        self.moves.setObjectName("moveList")
        self.moves.setHorizontalHeaderLabels(["#","WHITE","BLACK"])
        self.moves.verticalHeader().hide()
        self.moves.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.ResizeToContents)
        self.moves.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        self.moves.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch)
        self.moves.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.moves.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.moves.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.moves.cellClicked.connect(self.navigate_move)
        self.moves.cellDoubleClicked.connect(self.open_move_variations)
        self.moves.setToolTip("Click a move to review its position; double-click for best engine moves and variations.")
        self.moves.setAlternatingRowColors(True)
        self.moves.setShowGrid(False)
        self.moves.setMinimumHeight(90)
        self.moves.verticalHeader().setDefaultSectionSize(25)
        moves_layout.addWidget(self.moves,1)
        layout.addWidget(self.moves_panel,1)
        self.static_evaluation = QLabel()
        self.static_evaluation.setObjectName("staticEvaluation")
        self.static_evaluation.setWordWrap(True)
        self.static_evaluation.setToolTip(
            "Stockfish searches each new position for two seconds. Positive values favour White.")
        self.move_list_evaluation.setToolTip(self.static_evaluation.toolTip())
        self.engine_toggle = QAction("Engine Analysis", self)
        self.engine_toggle.setCheckable(True)
        self.engine_toggle.toggled.connect(self.set_analysis_window_visible)
        self.engine_panel = EngineAnalysisWindow(self)
        engine_layout = self.engine_panel.content_layout
        engine_layout.addWidget(self.static_evaluation)
        self.engine_name = QLabel("No engine loaded")
        self.engine_name.setObjectName("hint")
        self.engine_name.setWordWrap(True)
        engine_layout.addWidget(self.engine_name)
        self.analysis_button = QPushButton("Stop analysis" if self.game.analysis_enabled else "Start analysis")
        self.analysis_button.setObjectName("toggleEngineAnalysis")
        self.analysis_button.setCheckable(True)
        self.analysis_button.setChecked(self.game.analysis_enabled)
        self.analysis_button.setEnabled(True)
        self.analysis_button.setToolTip(
            "Start or stop automatic line calculation. The current short search may finish.\n"
            "Background position evaluation stays active; the engine still plays its turns.")
        self.analysis_button.clicked.connect(lambda enabled: self.invoke(self.toggle_analysis, enabled))
        engine_layout.addWidget(self.analysis_button)
        self.engine_metrics = QLabel("Enable analysis from the Engine menu.")
        self.engine_metrics.setWordWrap(True)
        engine_layout.addWidget(self.engine_metrics)
        self.engine_line = self.engine_panel.line_view
        self.engine_panel.finish_layout()
        self.focus_spacer = QWidget()
        layout.addWidget(self.focus_spacer,1)

    def action(self, menu, text, callback, shortcut=None, checkable=False, checked=False):
        action = QAction(text,self)
        action.setCheckable(checkable)
        if checkable:
            action.setChecked(checked)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(lambda checked=False: self.invoke(callback,checked) if checkable else self.invoke(callback))
        menu.addAction(action)
        return action

    def invoke(self, callback, *args):
        if self.board_widget.ready:
            self.board_widget.makeCurrent()
        callback(*args)
        self.session.save(self.game,force=True)
        self.board_widget.update()

    def build_menus(self):
        g = self.game
        game = self.menuBar().addMenu("Game")
        self.action(game,"New game…",self.new_game,"Ctrl+N")
        self.setup_position_action = self.action(game,"Setup Position…",self.setup_position)
        self.action(game,"Start / pause clock",self.play_pause,"Ctrl+P")
        self.action(game,"Press OTB clock",lambda: self.hit_clock(),"Space")
        game.addSeparator()
        self.action(game,"Take back",g.takeback,"U")
        self.switch_sides_action = self.action(game,"Switch sides",lambda: self.human_game_action("switch_sides"))
        self.action(game,"Go to starting position",lambda:g.navigate_to_ply(0))
        self.action(game,"Return to latest move",g.return_to_live)
        self.action(game,"Resign…",self.resign)
        self.action(game,"Offer draw",g.offer_draw)
        self.action(game,"Edit Game Details",self.edit_game_details)
        self.action(game,"Reset board…",self.reset_board)
        self.action(game,"Reset clock…",self.reset_clock)
        game.addSeparator()
        self.action(game,"Quit",self.close,"Ctrl+Q")
        self.build_file_menu()
        view = self.menuBar().addMenu("View")
        modes = QActionGroup(self)
        self.mode_actions = {}
        for mode in ("3D","2D"):
            act = self.action(view,f"{mode} board",lambda _,m=mode: self.set_mode(m),checkable=True,checked=g.board_mode==mode)
            modes.addAction(act)
            self.mode_actions[mode] = act
        pieces = view.addMenu("3D piece set")
        group = QActionGroup(self)
        self.set_actions = {}
        for key,spec in g.piece_sets.items():
            act = self.action(pieces,spec.name,lambda _,k=key: g.choose_set(k),checkable=True,checked=g.piece_set==key)
            group.addAction(act)
            self.set_actions[key] = act
        from otb_chess.graphics.board_2d import FLAT_SETS
        flat_pieces = view.addMenu("2D piece set")
        flat_group = QActionGroup(self)
        self.flat_set_actions = {}
        for key,name in FLAT_SETS.items():
            act = self.action(flat_pieces,name,lambda _,k=key:self.set_option("flat_piece_set",k),
                              checkable=True,checked=g.flat_piece_set==key)
            flat_group.addAction(act)
            self.flat_set_actions[key] = act
        from otb_chess.graphics.blindfold import BLINDFOLD_MODES
        blindfold_menu = view.addMenu("Blindfold Modes")
        blindfold_group = QActionGroup(self)
        self.blindfold_actions = {}
        for key, label in BLINDFOLD_MODES.items():
            if key in ("blindfold", "blindfold_pawns", "blindfold_major_minor"):
                blindfold_menu.addSeparator()
            act = self.action(
                blindfold_menu, label,
                lambda _, k=key: self.set_option("blindfold_mode", k),
                checkable=True, checked=g.blindfold_mode == key,
            )
            blindfold_group.addAction(act)
            self.blindfold_actions[key] = act
        blindfold_menu.addSeparator()
        self.remove_squares_action = self.action(
            blindfold_menu, "Remove Squares",
            lambda v: self.set_option("blindfold_remove_squares", v),
            checkable=True, checked=g.blindfold_remove_squares,
        )
        view.addSeparator()
        self.flip_board_action = self.action(view,"Flip board",g.flip_board,"Ctrl+F")
        self.action(view,"Reset view",g.reset_view,"Ctrl+R")
        self.fix_orientation_action = self.action(
            view, "Fix Orientation", self.toggle_fix_orientation,
            checkable=True, checked=g.fix_orientation,
        )
        self.action(view,"Coordinates",lambda v:self.set_option("show_coordinates",v),checkable=True,checked=g.show_coordinates)
        self.action(view,"Move indicator",lambda v:self.set_option("show_move_indicator",v),checkable=True,checked=g.show_move_indicator)
        self.energetic_overlay_action = self.action(
            view, "Energetic overlay", lambda v: self.set_option("show_energetic_overlay", v),
            checkable=True, checked=g.show_energetic_overlay)
        self.energetic_overlay_action.setToolTip(
            "Piece influence ignoring blockers: White yellow, Black green, both red.")
        view.addSeparator()
        self.eval_bar_action = self.action(
            view, "Show evaluation bar", self.toggle_evaluation_bar,
            checkable=True, checked=bool(g.cfg.get("show_evaluation_bar", True)))
        self.sidebar_action = self.action(view,"Show sidebar",lambda _:self.apply_visibility(),"Ctrl+B",True,True)
        self.focus_action = self.action(view,"Focus mode (board and clocks)",lambda _:self.apply_visibility(),"Ctrl+Shift+F",True)
        self.fullscreen_action = self.action(view,"Fullscreen",self.set_fullscreen,"F11",True)
        from otb_chess.ui.bookmark_panel import BookmarkMenu
        self.bookmarks_menu = BookmarkMenu(self)
        from otb_chess.ui.puzzle_panel import PuzzleMenu
        self.puzzles_menu = PuzzleMenu(self)
        engine = self.menuBar().addMenu("Engine")
        from otb_chess.services.difficulty import DIFFICULTIES
        difficulty = engine.addMenu("Difficulty")
        difficulty.setToolTipsVisible(True)
        difficulty_group = QActionGroup(self)
        self.difficulty_actions = {}
        for key,preset in DIFFICULTIES.items():
            action = self.action(difficulty,preset.label,lambda _,k=key:self.select_difficulty(k),
                                 checkable=True,checked=g.cfg.get("engine_difficulty")==key)
            action.setToolTip(preset.description)
            difficulty_group.addAction(action)
            self.difficulty_actions[key] = action
        self.custom_difficulty_action = self.action(difficulty,"Custom settings…",lambda _:self.engine_settings("custom"),
                                                    checkable=True,checked=g.cfg.get("engine_difficulty","custom")=="custom")
        difficulty_group.addAction(self.custom_difficulty_action)
        self.personality_difficulty_action = self.action(
            difficulty, "Personality opponents…", lambda _: self.engine_settings("personality"),
            checkable=True, checked=g.cfg.get("engine_difficulty") == "personality")
        difficulty_group.addAction(self.personality_difficulty_action)
        difficulty.aboutToShow.connect(self.refresh_difficulty_actions)
        self.action(engine,"Engine and opening book…",self.engine_settings)
        self.analysis_action = self.action(engine,"Engine Analysis",self.toggle_analysis,"Ctrl+A",True,
                                           checked=g.analysis_enabled)
        self.action(engine,"Open Evaluation Graph",self.open_evaluation_graph)
        self.static_evaluation_action = self.action(
            engine, "Always show position evaluation", self.toggle_static_evaluation,
            checkable=True, checked=bool(g.cfg.get("always_show_static_evaluation", False)))
        engine.addAction(self.eval_bar_action)
        settings = self.menuBar().addMenu("Settings")
        self.action(settings,"Time control and clock…",self.clock_settings)
        self.action(settings,"Piece movement speed…",self.movement_settings)
        interface = settings.addMenu("Interface theme")
        theme_group = QActionGroup(self)
        self.interface_theme_actions = {}
        for name in THEMES:
            action = self.action(interface,name,lambda _,n=name:self.set_interface_theme(n),
                                 checkable=True,checked=name == self.interface_theme)
            theme_group.addAction(action)
            self.interface_theme_actions[name] = action
        types = settings.addMenu("Board Type")
        type_group = QActionGroup(self)
        self.board_type_actions = {}
        for key,spec in BOARD_TYPES.items():
            action = self.action(types,spec.name,lambda _,k=key:self.set_board_type(k),
                                 checkable=True,checked=g.board_type==key)
            type_group.addAction(action)
            self.board_type_actions[key] = action
        themes = settings.addMenu("Board Color Theme")
        for name in BOARD_COLOR_THEMES:
            self.action(themes,name,lambda n=name:g.apply_preset(n))
        colors = settings.addMenu("Colours")
        for name,key in (("Light squares","light"),("Dark squares","dark"),("White pieces","white_piece"),
                         ("Black pieces","black_piece"),("Board frame","frame"),("Background","background")):
            self.action(colors,name+"…",lambda k=key:self.choose_color(k))
        self.action(colors,"Reset piece colours",self.reset_piece_colors)
        from otb_chess.graphics.backgrounds import BACKGROUNDS
        background = settings.addMenu("Background")
        background_group = QActionGroup(self)
        self.background_actions = {}
        for key,name in BACKGROUNDS.items():
            action = self.action(background,name,lambda _,k=key:self.set_background_style(k),
                                 checkable=True,checked=not g.background_image_path and g.background_style==key)
            background_group.addAction(action)
            self.background_actions[key] = action
        background.aboutToShow.connect(self.refresh_background_actions)
        background.addSeparator()
        self.action(background,"Choose solid colour…",lambda:self.choose_color("background"))
        self.action(background,"Choose image…",self.choose_background)
        self.action(background,"Remove background image",self.clear_background)
        from otb_chess.services.audio import SOUND_PROFILES
        sounds = settings.addMenu("Sound profile")
        sound_group = QActionGroup(self)
        self.sound_profile_actions = {}
        for key,label in [(None,"No sounds"),*SOUND_PROFILES.items()]:
            action = self.action(sounds,label,lambda _,k=key:self.set_sound_profile(k),
                                 checkable=True,checked=(g.sound_enabled and g.sound_profile==key)
                                 if key is not None else not g.sound_enabled)
            sound_group.addAction(action)
            self.sound_profile_actions[key] = action
        self.menuBar().addMenu(self.bookmarks_menu)
        from otb_chess.ui.lichess_dialog import LichessMenu
        self.lichess_menu = LichessMenu(self)
        self.menuBar().addMenu(self.lichess_menu)
        help_menu = self.menuBar().addMenu("Help")
        self.action(help_menu,"Open Source Licences",lambda:show_licenses(self))
        self.action(help_menu,"Controls",self.show_controls)
        self.action(help_menu,"About",lambda:show_about(self))

    def movement_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Piece movement speed")
        dialog.setMinimumWidth(360)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Slower ←    Movement speed    → Instant"))
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setInvertedAppearance(True)
        slider.setInvertedControls(True)
        slider.setRange(0,1500)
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
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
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
        self.setStyleSheet(themed_stylesheet(STYLE,self.interface_theme))
        self.interface_theme_actions[self.interface_theme].setChecked(True)
        self.game.cfg["interface_theme"] = self.interface_theme
        self.game.persist()
        if hasattr(self, "moves"):
            self.refresh_moves()

    def set_mode(self, mode):
        self.game.board_mode_var.set(mode)
        self.game.change_board_mode()

    def set_board_type(self, key):
        if key in BOARD_TYPES:
            self.game.board_type = key
            self.game.persist()
            self.board_widget.update()

    def set_option(self, name, value):
        setattr(self.game,name,value)
        self.game.persist()

    def toggle_fix_orientation(self, enabled):
        g = self.game
        g.fix_orientation = bool(enabled)
        if g.fix_orientation:
            g.right_drag = g.ctrl_left_rotate = g.board_pan_drag = False
        g.persist()

    def apply_visibility(self, *_):
        if not hasattr(self,"focus_action"):
            return
        focus = self.focus_action.isChecked()
        if self.sidebar.isVisible() and not self.sidebar_action.isChecked():
            self.sidebar_width = self.sidebar.width()
        self.sidebar.setVisible(self.sidebar_action.isChecked())
        self.moves_panel.setVisible(not focus)
        always_static = self.static_evaluation_action.isChecked()
        self.move_list_evaluation.setVisible(always_static)
        self.static_evaluation.setVisible(not always_static)
        online_active = self.game.online_session is not None and self.game.online_session.active
        if hasattr(self, "eval_bar") and hasattr(self, "eval_bar_action"):
            self.eval_bar.setVisible(self.eval_bar_action.isChecked() and not online_active)
        self.focus_spacer.setVisible(focus)

    def toggle_static_evaluation(self, enabled):
        self.game.cfg["always_show_static_evaluation"] = enabled
        self.apply_visibility()
        self.game.persist()

    def toggle_evaluation_bar(self, enabled):
        self.game.cfg["show_evaluation_bar"] = bool(enabled)
        self.apply_visibility()
        self.game.persist()

    def set_fullscreen(self, enabled):
        self.showFullScreen() if enabled else self.showNormal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.fullscreen_action.setChecked(False)
            self.showNormal()
        else:
            super().keyPressEvent(event)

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
        target = {"<<":0,"<":max(0,current-1),">":min(end,current+1),">>":end}[step]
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

    def refresh_navigation(self):
        g = self.game
        cur_moves = g.position.moves
        hist_moves = g.history_position().moves
        diverged = g._review_live is not None and (
            len(cur_moves) > len(hist_moves) or hist_moves[:len(cur_moves)] != cur_moves
        )
        current = len(cur_moves)
        end = len(hist_moves)
        self.setup_position_action.setEnabled(not (g.engine_loading or self.new_game_pending))
        allowed = not (g.game_started and not g.game_over and not g.clock_paused and current)
        for symbol in ("<<","<"):
            self.move_navigation[symbol].setEnabled(allowed and (current > 0 or diverged))
        for symbol in (">",">>"):
            self.move_navigation[symbol].setEnabled(allowed and (current < end or diverged))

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
        if token != getattr(self, "_position_evaluation_token", None):
            self._position_evaluation_token = token
            self._position_evaluation_error = None
            if cached_graph is None and not result:
                self.game.position_evaluator.request(history, token)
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
        if token != getattr(self, "_position_evaluation_token", None):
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
        for ply,move in enumerate(history.move_stack,1):
            board = pos.legacy_board
            mover = board.turn
            if row < 0 or mover == chess.WHITE:
                row += 1
                num_item = self.moves.item(row,0)
                if num_item is None:
                    num_item = QTableWidgetItem()
                    self.moves.setItem(row,0,num_item)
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
            item = self.moves.item(row,column)
            if item is None:
                item = QTableWidgetItem()
                self.moves.setItem(row,column,item)
            item.setText(label_text)
            item.setData(Qt.ItemDataRole.UserRole,ply)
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

    def hit_clock(self, color=None):
        g = self.game
        if g.clock_mode == "OTB" and (color is None or color == g.active_clock_color):
            g.hit_clock()

    def confirm(self, title, text):
        return QMessageBox.question(self,title,text) == QMessageBox.StandardButton.Yes

    def setup_position(self):
        g = self.game
        if g.engine_loading or self.new_game_pending:
            g.result_text = "Wait for the engine operation to finish before setting up a position."
            return
        from otb_chess.ui.position_setup import PositionSetup
        history = g.history_board()
        replacing_game = bool(history.move_stack or g.game_over)
        dialog = PositionSetup(self,history.root().fen(en_passant='fen'), flipped=g.board_facing == 'black')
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
                self.session.save(g,force=True)
                self.board_widget.update()
        finally:
            g.last_clock_tick = time.perf_counter()
            dialog.deleteLater()
            if timer_running:
                self.timer.start()

    def new_game(self, starting_fen=None):
        g = self.game
        if self.new_game_pending:
            return
        if g.online_session is not None and g.online_session.active:
            if not self.confirm("Active Lichess Game", "Leave the active Lichess game view and start a local game?"):
                return
            self.leave_lichess_game()
        elif g.board.move_stack and not self.confirm("New game","Start a new game? The current moves will be cleared."):
            return
        self.new_game_pending = True
        self.pending_start_fen = starting_fen
        self.start_pending_game()

    def start_pending_game(self):
        if not self.new_game_pending:
            return
        g = self.game
        if (g.engine_loading or g.engine_manager.thinking or g.analysis_busy
                or g.engine_load_result is not None):
            g.result_text = "Starting a new game when the engine is ready…"
            return
        self.new_game_pending = False
        self.leave_lichess_game()
        g.pending_engine_move = None
        g.pending_engine_position = None
        g.pending_engine_error = None
        g.engine_output = None
        g.last_engine_search = None
        g.move_animation = None
        g.cancel_selection()
        self.last_fen = self.last_output = self.last_search = None
        g.start_game(getattr(self,"pending_start_fen",None))
        self.pending_start_fen = None

    def play_pause(self):
        if not self.game.game_started or self.game.game_over:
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

    def refresh_game_actions(self):
        g = self.game
        online = g.online_session
        online_active = online is not None and online.active
        side = "White" if self.human_player_color() else "Black"
        draw_label = (
            f"Accept draw offer as {side}" if online_active and online.opponent_offered_draw
            else f"Offer draw as {side}"
        )
        takeback_label = (
            "Accept takeback request" if online_active and online.opponent_proposed_takeback
            else "Request takeback on Lichess" if online_active
            else "Take back one move"
        )
        resign_label = (
            f"Abort or resign Lichess game ({side})" if online_active and len(g.history_board().move_stack) < 2
            else f"Resign {side}"
        )
        for key, label in (("resign", resign_label), ("draw", draw_label),
                           ("takeback", takeback_label), ("switch_sides", "Switch sides and pause")):
            button = self.clock_actions[key]
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setEnabled(self.can_switch_sides() if key == "switch_sides"
                              else bool(g.history_board().move_stack) and (not online_active or not g.game_over) if key == "takeback"
                              else g.game_started and not g.game_over)

        if hasattr(self, "switch_sides_action"):
            self.switch_sides_action.setEnabled(self.can_switch_sides())
        if hasattr(self, "reset_board_button"):
            self.reset_board_button.setEnabled(not online_active)
        if hasattr(self, "engine_enabled_button"):
            self.engine_enabled_button.setEnabled(not online_active)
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
        elif g.position.is_check():
            status = 'Check'
        elif online_active:
            status = 'Lichess Live'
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
        return (g.engine_enabled and g.engine_side is not None and g.engine_manager.engine is not None
                and not g.game_over and not g.engine_loading
                and not getattr(self, "new_game_pending", False)
                and getattr(self, "bookmark_pending", None) is None)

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
        elif action == "takeback":
            g.takeback()
        elif action == "resign":
            g.resign(self.human_player_color())
        elif action == "draw":
            g.offer_draw()
        self.refresh_game_actions()


    def resign(self):
        g = self.game
        if g.online_session is not None and g.online_session.active:
            if self.confirm("Resign Lichess game", "Resign or abort the current Lichess game?"):
                self.lichess_game_action("resign", confirmed=True)
            return
        if self.game.game_started and self.confirm("Resign","Resign the current game?"):
            self.game.resign()

    def reset_board(self):
        if self.game.online_session is not None and self.game.online_session.active:
            self.game.result_text = "Cannot reset the board during an active Lichess game."
            return
        if self.game.engine_manager.thinking or self.game.engine_loading:
            self.game.result_text = "Wait for the current engine operation to finish."
            return
        if not self.game.board.move_stack or self.confirm("Reset board","Clear the current moves and reset the board?"):
            self.leave_lichess_game()
            self.game.pending_engine_move = None
            self.game.last_engine_search = None
            self.game.engine_output = None
            self.game.reset_board()

    def reset_clock(self):
        if self.confirm("Reset clock","Reset both clocks to the selected time control?"):
            self.game.reset_clock()

    def edit_clock(self, color):
        g = self.game
        if not g.clocks_editable():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Adjust {'White' if color else 'Black'} clock")
        form = QFormLayout(dialog)
        remaining = max(0,math.ceil(g.white_time if color else g.black_time))

        def time_field(label, maximum, value):
            field = QSpinBox()
            field.setRange(0,maximum)
            field.setValue(value)
            field.setAccessibleName(label)
            field.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            row = QHBoxLayout()
            row.addWidget(field,1)
            for text,step in (("−",-1),("+",1)):
                button = QPushButton(text)
                button.setFixedSize(40,36)
                button.setAutoDefault(False)
                button.setAutoRepeat(True)
                button.setAccessibleName(f"{'Increase' if step > 0 else 'Decrease'} {label.lower()}")
                button.clicked.connect(lambda checked=False,s=step: field.stepBy(s))
                row.addWidget(button)
            form.addRow(label,row)
            return field

        minutes = time_field("Minutes",1440,remaining // 60)
        seconds = time_field("Seconds",59,remaining % 60)
        form.addRow(QLabel("The game stays paused after saving." if g.clock_paused else "Clocks start after the first legal move."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted and g.clocks_editable():
            value = minutes.value()*60+seconds.value()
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
            if self.puzzle_panel is not None:
                self.puzzle_panel.hide()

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
        self.game.paused = True
        self.puzzle_session = PuzzleSession(puzzle)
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
        if hasattr(self, "puzzles_action"):
            self.puzzles_action.setChecked(False)
        self.board_widget.update()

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
        from otb_chess.ui.lichess_dialog import LichessHistoryDialog
        dialog = LichessHistoryDialog(self)
        dialog.exec()
        dialog.deleteLater()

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
            if not getattr(self.game, "ply_clocks", None) and getattr(summary, "ply_clocks", None):
                self.game.ply_clocks = list(summary.ply_clocks)
                self.game.clocks_disabled = False
                self.game.white_time, self.game.black_time = self.game.ply_clocks[-1]
            self.white_clock.refresh(self.game)
            self.black_clock.refresh(self.game)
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
        g.engine_manager.search_generation += 1
        if g.engine_manager.thinking:
            g.engine_manager.stop_search()
        g.pending_engine_move = g.pending_engine_position = g.pending_engine_error = None
        if g.analysis_enabled:
            g.analysis_enabled = False
            g.analysis_revision += 1
            if g.analysis_engine is not None:
                g.analysis_engine.stop_search()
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
        dialog.show_for_game(target.game_id, target.opponent_name, my_username=my_user)

    def close_lichess_chat(self):
        if self.lichess_chat_dialog is not None:
            self.lichess_chat_dialog.close()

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
        self._release_lichess_fair_play_lock()

    def _release_lichess_fair_play_lock(self):
        saved = self._pre_lichess_state
        self._pre_lichess_state = None
        self.analysis_action.setEnabled(True)
        self.analysis_button.setEnabled(True)
        self.analysis_button.setText("Stop analysis" if self.game.analysis_enabled else "Start analysis")
        if hasattr(self, "eval_bar_action"):
            self.eval_bar_action.setEnabled(True)
        self.apply_visibility()
        if saved is not None:
            self.game.engine_enabled = bool(saved.get("engine_enabled", True))
            if saved.get("analysis_enabled"):
                self.toggle_analysis(True, open_window=False)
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
                if hasattr(self, "lichess_menu"):
                    self.lichess_menu.refresh()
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
            elif kind in ("stream_error", "action_error"):
                self.game.result_text = str(payload)
                self.statusBar().showMessage(self.game.result_text)
            elif kind == "chat_failed":
                if self.lichess_chat_dialog is not None:
                    self.lichess_chat_dialog.set_error(str(payload))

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
            self._enforce_lichess_fair_play_lock()

            g.end_variation(resume=False)
            g.return_to_live()
            initial_fen = None if session.initial_fen in ("", "startpos") else session.initial_fen
            starting_position = ChessPosition(initial_fen) if initial_fen else ChessPosition()
            g.board = starting_position.legacy_board
            g._review_live = g._pgn_document = g._declared_result = None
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
            self.refresh_game_actions()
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
                           facing_override=self.game.board_facing)

    def open_bookmark(self, node, *, reset_clocks=False, facing_override=None):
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
        self.pending_difficulty = None
        self.bookmark_pending = {"node": deepcopy(node), "analysis": g.analysis_enabled,
                                 "stage": "waiting", "reset_clocks": reset_clocks,
                                 "facing_override": facing_override}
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
            restore_bookmark(g, restore_node)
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
            self.play_button.setText("Resume clock")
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

    def clock_settings(self):
        g = self.game
        dialog = QDialog(self)
        dialog.setWindowTitle("Time control and clock")
        dialog.setMinimumWidth(self.time_control_panel_width())
        form = QFormLayout(dialog)
        preset = QComboBox()
        preset.addItems(list(TIME_CONTROLS)+["Custom"])
        preset.setCurrentText(g.time_control_var.get())
        initial,increment = QDoubleSpinBox(),QDoubleSpinBox()
        initial.setRange(.1,86400)
        increment.setRange(0,3600)
        initial.setValue(float(g.custom_initial_var.get()))
        increment.setValue(float(g.custom_increment_var.get()))
        initial.setSuffix(" sec")
        increment.setSuffix(" sec")
        mode = QComboBox()
        mode.addItems(["Online","OTB"])
        mode.setCurrentText(g.clock_mode_var.get())
        binding = QComboBox()
        binding.addItems(["Spacebar","Right Mouse","Middle Mouse","Mouse Button 4","Mouse Button 5"])
        binding.setCurrentText(g.clock_binding_var.get())
        form.addRow("Time control",preset)
        form.addRow("Initial time",initial)
        form.addRow("Increment",increment)
        form.addRow("Clock mode",mode)
        form.addRow("Clock input",binding)
        def custom_visibility():
            form.setRowVisible(initial,preset.currentText()=="Custom")
            form.setRowVisible(increment,preset.currentText()=="Custom")
            form.setRowVisible(mode, preset.currentText() != 'Infinite (clocks disabled)')
            form.setRowVisible(binding, preset.currentText() != 'Infinite (clocks disabled)')
        preset.currentTextChanged.connect(custom_visibility)
        custom_visibility()
        note = QLabel("Saving resets both clocks to the selected time control and pauses them.\nResume the clock when ready to continue.\nOnline = automatic clock switching; OTB = press after moving.")
        note.setObjectName("hint")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            for cell,value in ((g.time_control_var,preset.currentText()),(g.custom_initial_var,initial.value()),
                               (g.custom_increment_var,increment.value()),(g.clock_mode_var,mode.currentText()),
                               (g.clock_binding_var,binding.currentText())):
                cell.set(value)
            g.end_variation(resume=False)
            g.return_to_live()
            tc = g.selected_time_control()
            g.white_time = g.black_time = tc.initial_seconds
            g.ply_clocks = [(float(g.white_time), float(g.black_time))]
            g.clocks_disabled = tc.name == 'Infinite (clocks disabled)'
            g.increment = tc.increment_seconds
            g.clock_mode = g.clock_mode_var.get()
            g.clock_binding = g.clock_binding_var.get()
            g.clock_paused = True
            g.active_clock_color = g.board.turn
            g.awaiting_clock_press = False
            g.awaiting_clock_color = None
            g.last_clock_tick = time.perf_counter()
            if not g.game_over:
                g.result_text = f"Clock settings changed - {tc.name}; clocks paused"
            g.persist()
            self.tick()

    def refresh_difficulty_actions(self):
        from otb_chess.services.difficulty import DIFFICULTIES, missing_files
        key = self.pending_difficulty or self.game.cfg.get("engine_difficulty","custom")
        for name,action in self.difficulty_actions.items():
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
            QMessageBox.warning(self,"Difficulty unavailable",", ".join(missing)+" is missing. Restore the bundled Stockfish engine or choose an installed engine in Custom settings.")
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
        g.cfg.update(engine_difficulty=key,engine_elo=preset.rating if preset.engine in ("stockfish", "fairy-stockfish") else None,
                     engine_rating=preset.rating or 1500,engine_style="Balanced")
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
        dialog = QDialog(self)
        dialog.setWindowTitle("Engine and opening book")
        dialog.setMinimumWidth(520)
        form = QFormLayout(dialog)
        from otb_chess.services.difficulty import DIFFICULTIES, missing_files
        presets = QComboBox()
        presets.setObjectName("engineDifficulty")
        presets.addItem("Custom settings", "custom")
        presets.addItem("Personality opponents · Rodent IV", "personality")
        for key,preset in DIFFICULTIES.items():
            if missing_files(key):
                continue
            presets.addItem(preset.label,key)
        presets.setCurrentIndex(max(0,presets.findData(initial_difficulty if initial_difficulty is not None
                                                      else g.cfg.get("engine_difficulty","custom"))))
        preset_note = QLabel("Choose a level to set the engine and strength automatically. Ratings are approximate practice levels.")
        preset_note.setWordWrap(True)
        form.addRow("Difficulty",presets)
        form.addRow(preset_note)
        engine = QComboBox()
        engine.setEditable(True)
        engine.addItems([""]+[str(p) for p in sorted(p for p in ENGINE_DIR.rglob("*.exe") if p.name.lower().startswith(("stockfish", "fairy-stockfish", "rodent")))])
        engine.setCurrentText(g.engine_var.get())
        book = QComboBox()
        book.setEditable(True)
        book.addItems([""] + [str(p) for p in sorted(BOOK_DIR.glob("*.bin"))])
        book.setCurrentText(g.book_var.get())
        side = QComboBox()
        side.addItems(["None","White","Black"])
        side.setCurrentText(g.engine_side_var.get())
        def browse(widget, folder, file_filter):
            path,_ = QFileDialog.getOpenFileName(dialog,"Choose file",str(folder),file_filter)
            if path:
                widget.setCurrentText(path) if isinstance(widget,QComboBox) else widget.setText(path)
        for label,widget,folder,file_filter in (("UCI engine",engine,ENGINE_DIR,"Executables (*.exe);;All files (*)"),
                                               ("Opening book",book,BOOK_DIR,"Polyglot books (*.bin);;All files (*)")):
            row = QHBoxLayout()
            row.addWidget(widget,1)
            button = QPushButton("Browse…")
            button.clicked.connect(lambda _,w=widget,f=folder,t=file_filter:browse(w,f,t))
            row.addWidget(button)
            form.addRow(label,row)
        form.addRow("Engine plays",side)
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
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        def preset_changed():
            preset = DIFFICULTIES.get(presets.currentData())
            rodent = presets.currentData() == "personality"
            strength.setItemText(0, f'Practice skill {preset.skill}/20' if preset and preset.skill is not None else 'Full strength')
            if preset:
                from otb_chess.services.difficulty import engine_path
                engine.setCurrentText(str(engine_path(presets.currentData()) or ""))
                book.setCurrentText("")
                rating.setRange(0,10000)
                rating.setValue(0 if preset.skill is not None else preset.rating or 1500)
                strength.setCurrentIndex(1 if preset.rating is not None else 0)
                style.setCurrentText("Balanced")
            for widget in (engine,book,strength,rating,style):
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
                preset_note.setText(preset.description+" Opening books are disabled for presets.")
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
                QMessageBox.information(dialog,"Engine busy","Wait for the current engine operation to finish.")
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
                    QMessageBox.warning(dialog,"Engine missing","This preset needs optional engine/model files. See engines/README.md, or choose an available Stockfish preset.")
                    return
                dialog.accept()
                return
            for path in (engine.currentText().strip(),book.currentText().strip()):
                if path and not Path(path).is_file():
                    QMessageBox.warning(dialog,"File not found",path)
                    return
            dialog.accept()
        buttons.accepted.connect(accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            previous_difficulty = g.cfg.get("engine_difficulty","custom")
            min_thinking.interpretText()
            g.cfg["engine_min_thinking_seconds"] = float(min_thinking.value())
            g.engine_side_var.set(side.currentText())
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
        dialog = QColorDialog(QColor.fromRgbF(*original),self)
        dialog.setWindowTitle("Choose colour")
        dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog,True)

        def preview(color):
            if color.isValid():
                g.preview_background_color = which == "background"
                g.set_color_value(which,(color.redF(),color.greenF(),color.blueF()))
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
                g.set_color_value(which,original_override if piece_color else original)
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
        for key,action in self.background_actions.items():
            action.setChecked(not self.game.background_image_path and self.game.background_style == key)

    def set_background_style(self, style):
        self.game.delete_background_texture()
        self.game.background_image_path = ""
        self.game.background_style = style
        self.game.persist()
        self.refresh_background_actions()
        self.board_widget.update()

    def choose_background(self):
        path,_ = QFileDialog.getOpenFileName(self,"Background image","","Images (*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff)")
        if path:
            self.board_widget.makeCurrent()
            if not self.game.load_background_image(path,show_error=False):
                QMessageBox.warning(self,"Background image","This image could not be loaded.")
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
            for event,path in ensure_sounds(profile).items():
                setattr(g,"sound_"+event,path)
            prepare_sounds(profile)
        for key,action in self.sound_profile_actions.items():
            action.setChecked(key == profile)
        g.persist()

    def toggle_analysis(self, enabled, *, open_window=True):
        if enabled and self.game.online_session is not None and self.game.online_session.active:
            self.analysis_action.setChecked(False)
            self.analysis_button.setChecked(False)
            self.game.result_text = "Engine analysis is disabled during live Lichess play."
            return
        self.game.analysis_enabled = enabled
        self.game.analysis_revision += 1
        if not enabled and self.game.analysis_engine is not None:
            self.game.analysis_engine.stop_search()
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

    def show_controls(self):
        QMessageBox.information(self,"Controls",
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

    def refresh_material(self):
        from otb_chess.ui.material import material_summary
        board = self.game.display_board
        position = ChessPosition.from_board(board).history()
        if position == self._material_position:
            return
        self._material_position = position
        captured, balance = material_summary(board)
        self.captured_white.setText(captured[chess.WHITE])
        self.captured_black.setText(captured[chess.BLACK])
        self.material_balance.setText(f"{balance:+d}" if balance else "0")

    def refresh_opening(self):
        from otb_chess.chess_backend.openings import detect_opening
        board = self.game.display_board
        position = ChessPosition.from_board(board).history()
        if position != self._opening_position:
            self._opening_position = position
            name = detect_opening(board, APP_DIR / "books" / "sources")
            self.opening_name.setText(name or "")

    def refresh_engine_toggle(self):
        enabled = self.game.engine_enabled
        color = self.engine_enabled_button.palette().buttonText().color()
        state = (enabled, color.name())
        if getattr(self, "_engine_icon_state", None) != state:
            self._engine_icon_state = state
            self.engine_enabled_button.setIcon(engine_icon(enabled, color))
        description = "Engine on: click to turn off" if enabled else "Engine off: click to turn on"
        self.engine_enabled_button.setToolTip(description)
        self.engine_enabled_button.setAccessibleName(description)

    def tick(self):
        if self.closing:
            return
        if self.bookmark_pending is not None:
            self.advance_bookmark_restore()
            return
        self.process_lichess_events()
        g = self.game
        online_active = g.online_session is not None and g.online_session.active
        self.engine_panel.refresh_preview()
        if self.move_variations_dialog is not None and self.move_variations_dialog.isVisible():
            self.move_variations_dialog.refresh_preview()
        g.update_clock()
        self.engine_enabled_button.blockSignals(True)
        self.engine_enabled_button.setChecked(g.engine_enabled)
        self.refresh_engine_toggle()
        self.engine_enabled_button.blockSignals(False)
        if (getattr(g, '_engine_resume_pending', False) and not g.engine_manager.thinking
                and not self.new_game_pending and self.pending_difficulty is None and not online_active):
            g._engine_resume_pending = False
            g.maybe_request_engine_move()
        if not self.new_game_pending and self.pending_difficulty is None and not online_active:
            g.apply_pending_engine_move()
        self.session.save(g)
        g.maybe_persist_camera()
        if g.engine_load_result is not None:
            path,(ok,message) = g.engine_load_result
            g.engine_load_result = None
            g.result_text = message
            g.engine_var.set(path if ok else "")
            if not path or not ok:
                g.engine_side = None
            g.persist()
            if ok and path and self.pending_difficulty is None and not self.new_game_pending and not online_active:
                g.maybe_request_engine_move()
        if self.lichess_verify_result is not None:
            ok, message = self.lichess_verify_result
            self.lichess_verify_result = None
            if ok and self.lichess.account is not None:
                g.cfg["lichess_username"] = self.lichess.account.username
                if not g.cfg.get("player_name"):
                    g.cfg["player_name"] = self.lichess.account.username
                g.persist()
            self.on_lichess_auth_changed(message)
        if self.pending_difficulty is not None:
            self.select_difficulty(self.pending_difficulty)
        self.start_pending_game()
        self.black_clock.refresh(g)
        self.white_clock.refresh(g)
        self.refresh_material()
        self.refresh_opening()
        self.refresh_game_actions()
        if online_active:
            self.play_button.setText("Online game active")
            self.play_button.setEnabled(False)
        else:
            self.play_button.setText("Starting game…" if self.new_game_pending else "Start game" if not g.game_started or g.game_over else "Resume clock" if g.clock_paused else "Pause clock")
            if g.clocks_disabled and g.game_started and not g.game_over and not self.new_game_pending:
                self.play_button.setText('Resume game' if g.clock_paused else 'Pause game')
            self.play_button.setEnabled(not self.new_game_pending and
                                        (not g.game_started or g.game_over or
                                         not (g.engine_loading or g.engine_manager.thinking)))
        self.refresh_navigation()
        if g.online_session is not None:
            self.clock_summary.setText(f"Lichess  ·  {g.online_session.white_name} vs {g.online_session.black_name}")
        elif g.clocks_disabled:
            self.clock_summary.setText('Infinite time · Clocks disabled')
        else:
            self.clock_summary.setText(f"{g.time_control_var.get()}  ·  {'Manual clock' if g.clock_mode == 'OTB' else 'Automatic clock'}")
        self.statusBar().showMessage(g.preview_description or self.session.error or g.result_text)
        self.board_status.setText(g.preview_description or f"{g.board_mode}  ·  {g.piece_sets[g.piece_set].name}")
        self.engine_name.setText("Stockfish - Full strength")
        self.analysis_button.setEnabled(not online_active)
        fen = g.board.fen()
        if fen != self.last_fen:
            self.refresh_moves()
            self.engine_line.clear()
            self.engine_metrics.setText("Engine analysis is disabled during live Lichess play." if online_active else "Analysing…" if g.analysis_enabled else "Enable analysis from the Engine menu.")
            self.last_fen = fen
        if g.analysis_enabled and not online_active and time.perf_counter()-g.analysis_stamp > .75:
            g.request_analysis()
        mv_result = g._move_variations_result
        if mv_result is not None:
            g._move_variations_result = None
            seq, source, token, mv_evals, mv_error = mv_result
            if seq == g._move_variations_seq and self.move_variations_dialog is not None:
                self.move_variations_dialog.present(source, mv_evals, token, error=mv_error)
        output = g.engine_output
        if output is not None and output is not self.last_output:
            self.last_output = output
            source,info,error = output
            if (source == fen and g.analysis_enabled and not online_active
                    and getattr(g, 'engine_output_token', g.analysis_position_token()) == g.analysis_position_token()):
                if error:
                    self.engine_metrics.setText(error)
                else:
                    self.show_engine_info(source,info)
        self.poll_position_evaluation()
        if hasattr(self, "eval_bar"):
            self.eval_bar.set_facing(g.board_facing)
        self.board_widget.update()

    def closeEvent(self, event):
        g = self.game
        if g.engine_loading or self.bookmark_pending is not None:
            g.result_text = "Finishing engine load before closing…"
            QTimer.singleShot(100,self.close)
            event.ignore()
            return
        self.closing = True
        self.timer.stop()
        self.lichess.cancel_oauth()
        self.lichess.cancel_seek()
        self.lichess.stop_event_stream()
        self.lichess.stop_game_stream()
        self.close_lichess_chat()
        g.end_variation(resume=False)
        self.engine_panel.remember_geometry()
        self.engine_panel.hide()
        if self.move_variations_dialog is not None:
            self.move_variations_dialog.close()
        g.closed = True
        g.position_evaluator.close()
        g.game_review_evaluator.close()
        g.update_clock()
        self.session.save(g,force=True)
        if self.sidebar.isVisible():
            self.sidebar_width = self.sidebar.width()
        if self.bookmark_panel is not None:
            self.bookmark_panel.remember_geometry()
        normal_size = self.normalGeometry().size() if self.isFullScreen() or self.isMaximized() else self.size()
        g.cfg.update(window_size=[normal_size.width(),normal_size.height()],sidebar_width=self.sidebar_width,
                     sidebar_visible=self.sidebar_action.isChecked(),focus_mode=self.focus_action.isChecked(),
                     show_evaluation_bar=self.eval_bar_action.isChecked(),
                     engine_panel_open=self.engine_toggle.isChecked())
        g.persist()
        if g.analysis_engine is not None:
            g.analysis_engine.stop_search()
        with g.analysis_lock:
            if g.analysis_engine is not None:
                g.analysis_engine.quit()
                g.analysis_engine = None
        g.engine_manager.unload()
        self.board_widget.cleanup()
        event.accept()


def configure_graphics():
    fmt = QSurfaceFormat()
    fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    fmt.setVersion(2,1)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CompatibilityProfile)
    fmt.setDepthBufferSize(24)
    fmt.setSamples(4)
    QSurfaceFormat.setDefaultFormat(fmt)


def run(argv=None):
    from otb_chess.services.lichess import parse_cli_login_args
    lichess_params, remaining = parse_cli_login_args(sys.argv[1:] if argv is None else argv)
    configure_graphics()
    app = QApplication.instance() or QApplication([sys.argv[0], *remaining])
    app.setApplicationName("OTBMaster3D")
    app.setWindowIcon(QIcon(str(APP_DIR / "assets" / "app-icon.ico")))
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OTBMaster3D.Desktop")
    window = MainWindow(lichess_params=lichess_params)
    window.show()
    sys.exit(app.exec())
