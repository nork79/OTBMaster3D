"""Single-window desktop UI shell. Controllers, dialogs, widgets, and rendering live in dedicated modules."""

from pathlib import Path
import queue
import sys
import time

from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QMainWindow, QMessageBox, QPushButton, QSplitter, QTableWidget, QTabWidget,
    QVBoxLayout, QWidget,
)

from otb_chess.chess_backend import rules as chess
from otb_chess.graphics.board_colors import BOARD_COLOR_THEMES
from otb_chess.graphics.board_types import BOARD_TYPES
from otb_chess.services.position_evaluation import PositionEvaluator
from otb_chess.services.settings import APP_DIR, BOOK_DIR, ENGINE_DIR
from otb_chess.ui.analysis_controller import AnalysisController
from otb_chess.ui.chess_symbols import chat_icon, engine_icon, lock_icon, reset_icon
from otb_chess.ui.desktop_widgets import (
    BoardWidget, ClockCard, DesktopGame, FullWidthTabWidget, LocalEloHud,
    STYLE, Value, configure_graphics, install_no_etch_style,
)
from otb_chess.ui.document_actions import DocumentActions
from otb_chess.ui.engine_analysis import EngineAnalysisWindow
from otb_chess.ui.game_controller import GameActions
from otb_chess.ui.interface_themes import THEMES, themed_stylesheet
from otb_chess.ui.licenses_dialog import show_about, show_licenses
from otb_chess.ui.lichess_controller import LichessController
from otb_chess.ui.settings_dialogs import SettingsActions
from otb_chess.version import __version__


__all__ = [
    "APP_DIR",
    "BOOK_DIR",
    "BoardWidget",
    "ClockCard",
    "DesktopGame",
    "ENGINE_DIR",
    "LocalEloHud",
    "MainWindow",
    "PositionEvaluator",
    "QMessageBox",
    "STYLE",
    "Value",
    "configure_graphics",
    "run",
]


class MainWindow(
    LichessController,
    AnalysisController,
    SettingsActions,
    GameActions,
    DocumentActions,
    QMainWindow,
):
    """Main desktop application window composing sidebar, menus, and event loop."""

    @staticmethod
    def _engine_dir():
        return ENGINE_DIR

    @staticmethod
    def _book_dir():
        return BOOK_DIR

    def __init__(self, lichess_params=None):
        super().__init__()
        install_no_etch_style()
        self.setWindowTitle(f"OTBMaster3D v{__version__}")
        self.setMinimumSize(760, 560)
        self.setStyleSheet(STYLE)
        self.board_widget = BoardWidget(self, position_evaluator_cls=PositionEvaluator)
        self.game = self.board_widget.game
        from otb_chess.services.session import SessionStore
        self.session = SessionStore()
        self.session.restore(self.game)
        from otb_chess.services.game_history import GameHistoryStore
        self.game_history = GameHistoryStore()
        self._last_auto_saved_sig = None
        self._loaded_history_sig = None
        self._last_saved_external_id = None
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
        self._stockfish_multipv_depths = {}
        self._stockfish_scores_version = 0
        self._game_review_signature = None
        self._game_review_expected_keys = set()
        self._game_review_completed_keys = set()
        self._game_review_waiting_for_scores = False
        self._game_review_error = None
        self.move_variations_dialog = None
        self.interface_theme = cfg.get("interface_theme", "Dark")
        if self.interface_theme not in THEMES:
            self.interface_theme = "Dark"
        self.setStyleSheet(themed_stylesheet(STYLE, self.interface_theme))
        size = cfg.get("window_size", [1280, 840])
        self.resize(max(760, min(3840, int(size[0]))), max(560, min(2160, int(size[1]))))
        from otb_chess.ui.evaluation_graph import EvaluationBar
        self.eval_bar = EvaluationBar(self)
        self.board_pane = QWidget()
        board_pane_layout = QHBoxLayout(self.board_pane)
        board_pane_layout.setContentsMargins(0, 0, 0, 0)
        board_pane_layout.setSpacing(0)
        board_pane_layout.addWidget(self.board_widget, 1)
        board_pane_layout.addWidget(self.eval_bar, 0)
        self.local_elo_hud = LocalEloHud(self.board_pane)
        self.local_elo_hud.refresh(self.game)
        self.local_elo_hud.move(12, 10)
        self.local_elo_hud.raise_()
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.board_pane)
        self.sidebar = QWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setMinimumWidth(250)
        self.sidebar.setMaximumWidth(520)
        self.splitter.addWidget(self.sidebar)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.sidebar_width = max(250, min(520, int(cfg.get("sidebar_width", 300))))
        self.splitter.setSizes([self.width() - self.sidebar_width, self.sidebar_width])
        self.splitter.splitterMoved.connect(lambda *_: self._reflow_variation_rows())
        self.setCentralWidget(self.splitter)
        self.build_sidebar()
        self.build_menus()
        for key, callback in (
            ('Left', lambda: self.engine_panel.step(-1) if self.game.variation_preview is not None else self.navigate_history('<')),
            ('Right', lambda: self.engine_panel.step(1) if self.game.variation_preview is not None else self.navigate_history('>')),
            ('Home', lambda: self.navigate_history('<<') if self.game.variation_preview is None else None),
            ('End', lambda: self.navigate_history('>>') if self.game.variation_preview is None else None),
            ('Escape', self.engine_panel.return_to_current),
        ):
            shortcut = QShortcut(QKeySequence(key), self.board_widget)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)
        self.new_game_pending = False
        self.refresh_moves()
        self.statusBar().setSizeGripEnabled(True)
        self.board_status = QLabel("")
        self.board_status.setObjectName("hint")
        self.board_status.setTextFormat(Qt.TextFormat.PlainText)
        self.statusBar().addPermanentWidget(self.board_status)
        self.focus_action.setChecked(bool(cfg.get("focus_mode", False)))
        self.sidebar_action.setChecked(bool(cfg.get("sidebar_visible", True)))
        self.engine_toggle.setChecked(bool(cfg.get("engine_panel_open", False)))
        self._pre_ranked_state = None
        self._ranked_lock_applied = False
        self.apply_visibility()
        self._sync_ranked_fair_play_lock()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)
        self.last_fen = None
        self.last_output = None
        self.last_search = None
        self._last_board_render_state = None
        self._last_preview_tick_state = None
        self._last_status_message = None
        self._last_board_status = None
        self._last_clock_summary = None
        self._last_play_button_state = None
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
            QTimer.singleShot(0, lambda: self.game.load_engine_path(remembered))

    def build_sidebar(self):
        layout = QVBoxLayout(self.sidebar)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        self.preview_status = QLabel()
        self.preview_status.setTextFormat(Qt.TextFormat.PlainText)
        self.preview_status.setWordWrap(True)
        self.preview_status.setStyleSheet('font-weight: bold; color: #d5944a;')
        self.preview_status.hide()
        clock_heading = QHBoxLayout()
        clock_heading.setContentsMargins(0, 0, 0, 0)
        self.game_status = QLabel()
        self.game_status.setObjectName("gameStatus")
        self.game_status.setTextFormat(Qt.TextFormat.PlainText)
        self.game_status.setWordWrap(True)
        self.game_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        clock_heading.addWidget(self.game_status, 1)
        layout.addLayout(clock_heading)
        layout.addWidget(self.preview_status)
        self.black_clock = ClockCard("Black", chess.BLACK, self)
        self.white_clock = ClockCard("White", chess.WHITE, self)
        self.clocks_row = QFrame()
        self.clocks_row.setObjectName("clockHousing")
        clocks_layout = QHBoxLayout(self.clocks_row)
        clocks_layout.setContentsMargins(7, 7, 7, 7)
        clocks_layout.setSpacing(7)
        clocks_layout.addWidget(self.white_clock, 1)
        clocks_layout.addWidget(self.black_clock, 1)
        layout.addWidget(self.clocks_row)
        self.play_button = QPushButton("Start game")
        self.play_button.setObjectName("primary")
        self.play_button.clicked.connect(self.play_pause)
        layout.addWidget(self.play_button)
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
        self.engine_enabled_button.setFixedHeight(30)
        self.engine_enabled_button.setIconSize(QSize(20, 20))
        self.engine_enabled_button.setCheckable(True)
        self.engine_enabled_button.setChecked(self.game.engine_enabled)
        self.engine_enabled_button.toggled.connect(self.game.set_engine_enabled)
        self.refresh_engine_toggle()
        self.engine_enabled_button.toggled.connect(lambda *_: self.refresh_engine_toggle())
        self.game_actions_row = QWidget()
        actions = QHBoxLayout(self.game_actions_row)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(5)
        self.clock_actions = {}
        for key, symbol in (("resign", "⚑"), ("draw", "="), ("takeback", "−"), ("switch_sides", "⇄")):
            button = QPushButton(symbol)
            button.setObjectName("humanGameAction")
            button.setFixedHeight(30)
            button.setStyleSheet("QPushButton#humanGameAction { font-size: 16px; } QToolTip { font-size: 12px; padding: 4px 6px; }")
            button.clicked.connect(lambda *_, action=key: self.invoke(self.human_game_action, action))
            self.clock_actions[key] = button
            actions.addWidget(button, 1)
        self.reset_board_button = QPushButton()
        self.reset_board_button.setObjectName("humanGameAction")
        self.reset_board_button.setFixedHeight(30)
        self.reset_board_button.setIconSize(QSize(20, 20))
        self.reset_board_button.setIcon(reset_icon())
        self.reset_board_button.setToolTip(
            "Reset board to the latest saved/opened bookmark or setup position and reset both clocks.\n"
            "If unavailable, reset to the initial chess position. Clocks stay paused.")
        self.reset_board_button.setAccessibleName("Reset board and clocks")
        self.reset_board_button.clicked.connect(lambda: self.invoke(self.reset_board_and_clocks))
        actions.addWidget(self.reset_board_button, 1)
        actions.addWidget(self.engine_enabled_button, 1)
        layout.addWidget(self.game_actions_row)
        self.refresh_game_actions()
        self.clock_summary = QLabel("")
        self.clock_summary.setObjectName("hint")
        self.clock_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.clock_summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clock_summary.setWordWrap(True)
        layout.addWidget(self.clock_summary)
        self.moves_panel = QWidget()
        moves_layout = QVBoxLayout(self.moves_panel)
        moves_layout.setContentsMargins(6, 6, 6, 6)
        moves_layout.setSpacing(5)
        navigation = QHBoxLayout()
        navigation.setSpacing(5)
        self.move_navigation = {}
        for symbol, description in (("<<", "Go to the beginning of the game"),
                                    ("<", "Move back"), (">", "Move forward"),
                                    (">>", "Go to the end of the game")):
            button = QPushButton(symbol)
            button.setObjectName("moveNavigation")
            button.setFixedHeight(28)
            button.setToolTip(description + " (pause the clock first)")
            button.setAccessibleName(description)
            button.clicked.connect(lambda *_, step=symbol: self.navigate_history(step))
            navigation.addWidget(button, 1)
            self.move_navigation[symbol] = button
        moves_layout.addLayout(navigation)
        self.opening_name = QLabel("")
        self.opening_name.setObjectName("openingName")
        self.opening_name.setTextFormat(Qt.TextFormat.PlainText)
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
        self.moves = QTableWidget(0, 3)
        self.moves.setObjectName("moveList")
        self.moves.setHorizontalHeaderLabels(["#", "WHITE", "BLACK"])
        self.moves.verticalHeader().hide()
        self.moves.horizontalHeader().setMinimumSectionSize(24)
        self.moves.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.moves.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.moves.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.moves.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.moves.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.moves.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.moves.cellClicked.connect(self.navigate_move)
        self.moves.cellDoubleClicked.connect(self.open_move_variations)
        self.moves.setToolTip("Click a move to review its position; double-click for best engine moves and variations.")
        self.moves.setAlternatingRowColors(True)
        self.moves.setShowGrid(False)
        self.moves.setMinimumHeight(90)
        self.moves.verticalHeader().setDefaultSectionSize(24)
        moves_layout.addWidget(self.moves, 1)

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
        self.engine_name = QLabel("Stockfish - Full strength")
        self.engine_name.setObjectName("hint")
        self.engine_name.setTextFormat(Qt.TextFormat.PlainText)
        self.engine_name.setWordWrap(True)
        self.analysis_button = QPushButton("Stop analysis" if self.game.analysis_enabled else "Start analysis")
        self.analysis_button.setObjectName("toggleEngineAnalysis")
        self.analysis_button.setFixedHeight(28)
        self.analysis_button.setCheckable(True)
        self.analysis_button.setChecked(self.game.analysis_enabled)
        self.analysis_button.setEnabled(True)
        self.analysis_button.setToolTip(
            "Start or stop automatic line calculation. The current short search may finish.\n"
            "Background position evaluation stays active; the engine still plays its turns.")
        self.analysis_button.clicked.connect(lambda *_: self.invoke(self.toggle_analysis, self.analysis_button.isChecked()))
        self.engine_panel.header_row.addWidget(self.analysis_button, 1)
        self.engine_panel.header_row.addWidget(self.engine_panel.settings_button, 0)
        engine_layout = self.engine_panel.content_layout
        engine_meta_row = QHBoxLayout()
        engine_meta_row.setContentsMargins(0, 0, 0, 0)
        engine_meta_row.setSpacing(6)
        engine_meta_row.addWidget(self.engine_name, 1)
        engine_meta_row.addWidget(self.static_evaluation, 0)
        engine_layout.addLayout(engine_meta_row)
        self.engine_metrics = QLabel("Enable analysis from the Engine menu.")
        self.engine_metrics.setObjectName("hint")
        self.engine_metrics.setTextFormat(Qt.TextFormat.PlainText)
        self.engine_metrics.setWordWrap(True)
        engine_layout.addWidget(self.engine_metrics)
        self.engine_line = self.engine_panel.line_view
        self.engine_panel.finish_layout()

        from otb_chess.ui.evaluation_graph import EvaluationGraph
        self.evaluation_graph = EvaluationGraph(self)
        from otb_chess.ui.game_review_panel import GameReviewPanel
        self.review_panel = GameReviewPanel(self)

        self.sidebar_tabs = FullWidthTabWidget()
        self.sidebar_tabs.setObjectName("analysisTabs")
        self.sidebar_tabs.setDocumentMode(False)
        self.sidebar_tabs.addTab(self.moves_panel, "Moves")
        self.sidebar_tabs.addTab(self.engine_panel, "Engine")
        self.sidebar_tabs.addTab(self.evaluation_graph, "Graph")
        self.sidebar_tabs.addTab(self.review_panel, "Review")
        self.sidebar_tabs.currentChanged.connect(lambda *_: self._on_sidebar_tab_changed())
        layout.addWidget(self.sidebar_tabs, 1)

        self.focus_spacer = QWidget()
        layout.addWidget(self.focus_spacer, 1)

    def action(self, menu, text, callback, shortcut=None, checkable=False, checked=False):
        action = QAction(text, self)
        action.setCheckable(checkable)
        if checkable:
            action.setChecked(checked)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(lambda *_: self.invoke(callback, action.isChecked()) if checkable else self.invoke(callback))
        menu.addAction(action)
        return action

    def invoke(self, callback, *args):
        if self.board_widget.ready:
            self.board_widget.makeCurrent()
        callback(*args)
        self.session.save(self.game, force=True)
        self.board_widget.update()

    def build_menus(self):
        g = self.game
        self.build_file_menu()
        game = self.menuBar().addMenu("Game")
        self.new_game_action = self.action(game, "New game…", self.open_new_game_dialog, "Ctrl+N")
        self.setup_position_action = self.action(game, "Setup Position…", self.setup_position)
        self.ranked_play_action = self.action(
            game,
            "Rated Play",
            self.toggle_ranked_play,
            checkable=True,
            checked=g.ranked_play,
        )
        self.hustler_mode_action = self.action(
            game,
            "Hustler Mode (Experimental)",
            self.toggle_hustler_mode,
            checkable=True,
            checked=g.hustler_mode,
        )
        self.action(game, "Start / pause clock", self.play_pause, "Ctrl+P")
        self.action(game, "Press OTB clock", lambda: self.hit_clock(), "Space")
        self.action(game, "Time control and clock…", self.clock_settings)
        game.addSeparator()
        self.takeback_action = self.action(game, "Take back", g.takeback, "U")
        self.switch_sides_action = self.action(game, "Switch sides", lambda: self.human_game_action("switch_sides"))
        self.action(game, "Go to starting position", lambda: g.navigate_to_ply(0))
        self.action(game, "Return to latest move", g.return_to_live)
        self.action(game, "Resign…", self.resign)
        self.action(game, "Offer draw", g.offer_draw)
        self.action(game, "Edit Game Details", self.edit_game_details)
        self.reset_board_action = self.action(game, "Reset board…", self.reset_board)
        self.reset_clock_action = self.action(game, "Reset clock…", self.reset_clock)
        game.addSeparator()
        self.action(game, "Quit", self.close, "Ctrl+Q")
        view = self.menuBar().addMenu("View")
        modes = QActionGroup(self)
        self.mode_actions = {}
        for mode in ("3D", "2D"):
            act = self.action(view, f"{mode} board", lambda _, m=mode: self.set_mode(m), checkable=True, checked=g.board_mode == mode)
            modes.addAction(act)
            self.mode_actions[mode] = act
        pieces = view.addMenu("3D piece set")
        group = QActionGroup(self)
        self.set_actions = {}
        for key, spec in g.piece_sets.items():
            act = self.action(pieces, spec.name, lambda _, k=key: g.choose_set(k), checkable=True, checked=g.piece_set == key)
            group.addAction(act)
            self.set_actions[key] = act
        from otb_chess.graphics.board_2d import FLAT_SETS
        flat_pieces = view.addMenu("2D piece set")
        flat_group = QActionGroup(self)
        self.flat_set_actions = {}
        for key, name in FLAT_SETS.items():
            act = self.action(flat_pieces, name, lambda _, k=key: self.set_option("flat_piece_set", k),
                              checkable=True, checked=g.flat_piece_set == key)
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
        self.flip_board_action = self.action(view, "Flip board", g.flip_board, "Ctrl+F")
        self.action(view, "Reset view", g.reset_view, "Ctrl+R")
        self.fix_orientation_action = self.action(
            view, "Fix Orientation", self.toggle_fix_orientation,
            checkable=True, checked=g.fix_orientation,
        )
        self.action(view, "Coordinates", lambda v: self.set_option("show_coordinates", v), checkable=True, checked=g.show_coordinates)
        self.action(view, "Move indicator", lambda v: self.set_option("show_move_indicator", v), checkable=True, checked=g.show_move_indicator)
        self.energetic_overlay_action = self.action(
            view, "Energetic overlay", lambda v: self.set_option("show_energetic_overlay", v),
            checkable=True, checked=g.show_energetic_overlay)
        self.energetic_overlay_action.setToolTip(
            "Piece influence ignoring blockers: White yellow, Black green, both red.")
        view.addSeparator()
        self.eval_bar_action = self.action(
            view, "Show evaluation bar", self.toggle_evaluation_bar,
            checkable=True, checked=bool(g.cfg.get("show_evaluation_bar", True)))
        self.local_elo_action = self.action(
            view, "Show local Elo", self.toggle_local_elo_hud,
            checkable=True, checked=bool(g.cfg.get("show_local_elo", True)))
        self.sidebar_action = self.action(view, "Show sidebar", lambda _: self.apply_visibility(), "Ctrl+B", True, True)
        self.focus_action = self.action(view, "Focus mode (board and clocks)", lambda _: self.apply_visibility(), "Ctrl+Shift+F", True)
        self.fullscreen_action = self.action(view, "Fullscreen", self.set_fullscreen, "F11", True)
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
        for key, preset in DIFFICULTIES.items():
            action = self.action(difficulty, preset.label, lambda _, k=key: self.select_difficulty(k),
                                 checkable=True, checked=g.cfg.get("engine_difficulty") == key)
            action.setToolTip(preset.description)
            difficulty_group.addAction(action)
            self.difficulty_actions[key] = action
        self.custom_difficulty_action = self.action(difficulty, "Custom settings…", lambda _: self.engine_settings("custom"),
                                                    checkable=True, checked=g.cfg.get("engine_difficulty", "custom") == "custom")
        difficulty_group.addAction(self.custom_difficulty_action)
        self.personality_difficulty_action = self.action(
            difficulty, "Personality opponents…", lambda _: self.engine_settings("personality"),
            checkable=True, checked=g.cfg.get("engine_difficulty") == "personality")
        difficulty_group.addAction(self.personality_difficulty_action)
        difficulty.aboutToShow.connect(self.refresh_difficulty_actions)
        self.action(engine, "Engine and opening book…", self.engine_settings)
        self.analysis_action = self.action(engine, "Engine Analysis", self.trigger_engine_analysis, "Ctrl+A", True,
                                           checked=g.analysis_enabled)
        self.action(engine, "Open Evaluation Graph", self.open_evaluation_graph)
        self.action(engine, "Open Game Review", self.open_game_review)
        self.static_evaluation_action = self.action(
            engine, "Always show position evaluation", self.toggle_static_evaluation,
            checkable=True, checked=bool(g.cfg.get("always_show_static_evaluation", False)))
        engine.addAction(self.eval_bar_action)
        settings = self.menuBar().addMenu("Settings")
        self.settings_menu = settings
        self.action(settings, "Piece movement speed…", self.movement_settings)
        interface = settings.addMenu("Interface theme")
        theme_group = QActionGroup(self)
        self.interface_theme_actions = {}
        for name in THEMES:
            action = self.action(interface, name, lambda _, n=name: self.set_interface_theme(n),
                                 checkable=True, checked=name == self.interface_theme)
            theme_group.addAction(action)
            self.interface_theme_actions[name] = action
        types = settings.addMenu("Board Type")
        type_group = QActionGroup(self)
        self.board_type_actions = {}
        for key, spec in BOARD_TYPES.items():
            action = self.action(types, spec.name, lambda _, k=key: self.set_board_type(k),
                                 checkable=True, checked=g.board_type == key)
            type_group.addAction(action)
            self.board_type_actions[key] = action
        themes = settings.addMenu("Board Color Theme")
        for name in BOARD_COLOR_THEMES:
            self.action(themes, name, lambda n=name: g.apply_preset(n))
        colors = settings.addMenu("Colours")
        for name, key in (("Light squares", "light"), ("Dark squares", "dark"), ("White pieces", "white_piece"),
                          ("Black pieces", "black_piece"), ("Board frame", "frame"), ("Background", "background")):
            self.action(colors, name + "…", lambda k=key: self.choose_color(k))
        self.action(colors, "Reset piece colours", self.reset_piece_colors)
        from otb_chess.graphics.backgrounds import BACKGROUNDS
        background = settings.addMenu("Background")
        background_group = QActionGroup(self)
        self.background_actions = {}
        for key, name in BACKGROUNDS.items():
            action = self.action(background, name, lambda _, k=key: self.set_background_style(k),
                                 checkable=True, checked=not g.background_image_path and g.background_style == key)
            background_group.addAction(action)
            self.background_actions[key] = action
        background.aboutToShow.connect(self.refresh_background_actions)
        background.addSeparator()
        self.action(background, "Choose solid colour…", lambda: self.choose_color("background"))
        self.action(background, "Choose image…", self.choose_background)
        self.action(background, "Remove background image", self.clear_background)
        from otb_chess.services.audio import SOUND_PROFILES
        sounds = settings.addMenu("Sound profile")
        sound_group = QActionGroup(self)
        self.sound_profile_actions = {}
        for key, label in [(None, "No sounds"), *SOUND_PROFILES.items()]:
            action = self.action(sounds, label, lambda _, k=key: self.set_sound_profile(k),
                                 checkable=True, checked=(g.sound_enabled and g.sound_profile == key)
                                 if key is not None else not g.sound_enabled)
            sound_group.addAction(action)
            self.sound_profile_actions[key] = action
        self.menuBar().addMenu(self.bookmarks_menu)
        from otb_chess.ui.lichess_dialog import LichessMenu
        self.lichess_menu = LichessMenu(self)
        self.menuBar().addMenu(self.lichess_menu)
        help_menu = self.menuBar().addMenu("Help")
        self.action(help_menu, "Open Source Licences", lambda: show_licenses(self))
        self.action(help_menu, "Controls", self.show_controls)
        self.action(help_menu, "About", lambda: show_about(self))
        self.build_header_controls()

    def build_header_controls(self):
        menu_bar = self.menuBar()
        brand = QLabel()
        brand.setObjectName("brandMark")
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.setFixedSize(34, 26)
        icon_path = APP_DIR / "assets" / "app-icon.ico"
        if icon_path.is_file():
            brand.setPixmap(QIcon(str(icon_path)).pixmap(20, 20))
        brand.setToolTip(f"OTBMaster3D v{__version__}")
        menu_bar.setCornerWidget(brand, Qt.Corner.TopLeftCorner)

        controls = QWidget()
        controls.setObjectName("headerControls")
        row = QHBoxLayout(controls)
        row.setContentsMargins(6, 2, 10, 2)
        row.setSpacing(6)

        mode_track = QFrame()
        mode_track.setObjectName("modeToggleTrack")
        track_layout = QHBoxLayout(mode_track)
        track_layout.setContentsMargins(2, 2, 2, 2)
        track_layout.setSpacing(2)
        self.mode_2d_btn = QPushButton("2D")
        self.mode_2d_btn.setObjectName("modeToggleBtn")
        self.mode_2d_btn.setCheckable(True)
        self.mode_2d_btn.setFixedHeight(22)
        self.mode_2d_btn.setToolTip("Switch to 2D board")
        self.mode_2d_btn.clicked.connect(lambda *_: self.invoke(self.set_mode, "2D"))
        self.mode_3d_btn = QPushButton("3D")
        self.mode_3d_btn.setObjectName("modeToggleBtn")
        self.mode_3d_btn.setCheckable(True)
        self.mode_3d_btn.setFixedHeight(22)
        self.mode_3d_btn.setToolTip("Switch to 3D board")
        self.mode_3d_btn.clicked.connect(lambda *_: self.invoke(self.set_mode, "3D"))
        track_layout.addWidget(self.mode_2d_btn)
        track_layout.addWidget(self.mode_3d_btn)
        row.addWidget(mode_track)

        self.header_flip_btn = QPushButton("⇄")
        self.header_flip_btn.setObjectName("headerIconBtn")
        self.header_flip_btn.setFixedSize(26, 26)
        self.header_flip_btn.setToolTip("Flip board (Ctrl+F)")
        self.header_flip_btn.setAccessibleName("Flip board")
        self.header_flip_btn.clicked.connect(lambda *_: self.invoke(self.game.flip_board))
        row.addWidget(self.header_flip_btn)

        self.header_fix_orientation_btn = QPushButton()
        self.header_fix_orientation_btn.setObjectName("headerIconBtn")
        self.header_fix_orientation_btn.setCheckable(True)
        self.header_fix_orientation_btn.setFixedSize(26, 26)
        self.header_fix_orientation_btn.setIconSize(QSize(15, 15))
        self.header_fix_orientation_btn.setToolTip("Fix orientation — lock camera & enable right-drag yellow arrows")
        self.header_fix_orientation_btn.setAccessibleName("Fix orientation")
        self.header_fix_orientation_btn.clicked.connect(lambda *_: self.fix_orientation_action.trigger())
        row.addWidget(self.header_fix_orientation_btn)

        self.header_focus_btn = QPushButton("⊡")
        self.header_focus_btn.setObjectName("headerIconBtn")
        self.header_focus_btn.setCheckable(True)
        self.header_focus_btn.setFixedSize(26, 26)
        self.header_focus_btn.setToolTip("Focus mode — board and clocks (Ctrl+Shift+F)")
        self.header_focus_btn.setAccessibleName("Focus mode")
        self.header_focus_btn.clicked.connect(lambda *_: self.focus_action.trigger())
        row.addWidget(self.header_focus_btn)

        self.header_settings_btn = QPushButton("⚙")
        self.header_settings_btn.setObjectName("headerIconBtn")
        self.header_settings_btn.setFixedSize(26, 26)
        self.header_settings_btn.setToolTip("Settings")
        self.header_settings_btn.setAccessibleName("Settings")
        self.header_settings_btn.clicked.connect(lambda *_: self._open_header_menu(self.settings_menu, self.header_settings_btn))
        row.addWidget(self.header_settings_btn)

        self.header_lichess_btn = QPushButton("● Lichess")
        self.header_lichess_btn.setObjectName("lichessStatusPill")
        self.header_lichess_btn.setFixedHeight(26)
        self.header_lichess_btn.setAccessibleName("Lichess status")
        self.header_lichess_btn.clicked.connect(lambda *_: self._open_header_menu(self.lichess_menu, self.header_lichess_btn))
        row.addWidget(self.header_lichess_btn)

        self.header_chat_btn = QPushButton()
        self.header_chat_btn.setObjectName("headerIconBtn")
        self.header_chat_btn.setFixedSize(26, 26)
        self.header_chat_btn.setIconSize(QSize(16, 16))
        self.header_chat_btn.setToolTip("Restore Lichess chat")
        self.header_chat_btn.setAccessibleName("Restore Lichess chat")
        self.header_chat_btn.clicked.connect(lambda *_: self._restore_minimized_lichess_chat())
        self.header_chat_btn.hide()
        row.addWidget(self.header_chat_btn)

        self.header_controls = controls
        menu_bar.setCornerWidget(controls, Qt.Corner.TopRightCorner)
        self._header_lichess_state = None
        self._header_chat_state = None
        self.refresh_header_controls()

    def is_ranked_lock_active(self) -> bool:
        g = self.game
        online = g.online_session
        if online is not None and online.active:
            return False
        return bool(getattr(g, "ranked_play", False) and not g.game_over)

    def is_fair_play_locked(self) -> bool:
        online = self.game.online_session
        return bool(online is not None and online.active) or self.is_ranked_lock_active()

    def _fair_play_block_reason(self) -> str:
        online = self.game.online_session
        if online is not None and online.active:
            return "live Lichess play"
        return "Rated Play"

    def disable_ranked_play(self) -> bool:
        g = self.game
        action_checked = bool(
            hasattr(self, "ranked_play_action") and self.ranked_play_action.isChecked()
        )
        was_ranked = bool(
            getattr(g, "ranked_play", False)
            or getattr(g, "_ranked_game_active", False)
            or getattr(self, "_ranked_lock_applied", False)
            or action_checked
        )
        if not was_ranked:
            return False
        g.ranked_play = False
        g._ranked_game_active = False
        if isinstance(getattr(g, "cfg", None), dict):
            g.cfg["ranked_play"] = False
        if hasattr(self, "ranked_play_action"):
            self.ranked_play_action.blockSignals(True)
            self.ranked_play_action.setChecked(False)
            self.ranked_play_action.blockSignals(False)
        if hasattr(g, "sync_hustler_mode"):
            g.sync_hustler_mode()
        if hasattr(g, "persist"):
            g.persist()
        self._sync_ranked_fair_play_lock()
        self.refresh_game_actions()
        self.refresh_navigation()
        self.refresh_clock_summary()
        self.refresh_position_evaluation()
        return True

    def refresh_clock_summary(self):
        if not hasattr(self, "clock_summary"):
            return
        g = self.game
        online_active = g.online_session is not None and g.online_session.active
        if g.online_session is not None:
            clock_summary_text = f"Lichess  ·  {g.online_session.white_name} vs {g.online_session.black_name}"
        elif g.clocks_disabled:
            clock_summary_text = 'Infinite time · Clocks disabled'
        else:
            clock_summary_text = f"{g.time_control_var.get()}  ·  {'Manual clock' if g.clock_mode == 'OTB' else 'Automatic clock'}"
        if g.effective_hustler_mode():
            clock_summary_text += "  ·  Hustler Mode"
        elif getattr(g, "ranked_play", False) and not online_active:
            clock_summary_text += "  ·  Rated Play"
        if clock_summary_text != getattr(self, "_last_clock_summary", None):
            self._last_clock_summary = clock_summary_text
            self.clock_summary.setText(clock_summary_text)

    def toggle_ranked_play(self, checked):
        g = self.game
        online_active = g.online_session is not None and g.online_session.active
        if online_active:
            self.ranked_play_action.blockSignals(True)
            self.ranked_play_action.setChecked(bool(g.ranked_play))
            self.ranked_play_action.blockSignals(False)
            self.statusBar().showMessage("Rated Play cannot be changed during a live Lichess game.")
            return
        enabled = bool(checked)
        g.ranked_play = enabled
        g.cfg["ranked_play"] = enabled
        if enabled:
            if not g.engine_enabled:
                g.engine_enabled = True
                g.cfg["engine_enabled"] = True
            if g.engine_side_var.get() == "None" and g.engine_manager.engine is not None:
                g.engine_side_var.set("Black")
                g.engine_side = chess.BLACK
            if g.game_started and not g.game_over and g.history_board().move_stack:
                g._ranked_game_active = False
                g.result_text = "Rated Play enabled — applies to your next new game vs an engine."
                self.statusBar().showMessage(g.result_text)
        else:
            g._ranked_game_active = False
            if (
                g._pgn_document is not None
                and not getattr(g, "_pgn_user_edited", False)
                and not getattr(g, "_pgn_imported", False)
                and g.game_details().get("Event") == "Rated Game"
            ):
                g.set_game_details({**g.game_details(), "Event": "Casual Game"})
        g.sync_hustler_mode()
        g.persist()
        self._sync_ranked_fair_play_lock()
        self.refresh_game_actions()
        self.refresh_navigation()
        self.refresh_clock_summary()
        self.refresh_moves()
        self.refresh_position_evaluation()
        self.board_widget.update()

    def _sync_ranked_fair_play_lock(self):
        g = self.game
        online_active = g.online_session is not None and g.online_session.active
        if online_active:
            return
        ranked_on = bool(getattr(g, "ranked_play", False))
        if hasattr(self, "ranked_play_action") and self.ranked_play_action.isChecked() != ranked_on:
            self.ranked_play_action.blockSignals(True)
            self.ranked_play_action.setChecked(ranked_on)
            self.ranked_play_action.blockSignals(False)
        if hasattr(self, "hustler_mode_action"):
            self.hustler_mode_action.setEnabled(not ranked_on)
            self.hustler_mode_action.blockSignals(True)
            self.hustler_mode_action.setChecked(False if ranked_on else g.hustler_mode)
            self.hustler_mode_action.blockSignals(False)
        should_lock = self.is_ranked_lock_active()
        if should_lock == getattr(self, "_ranked_lock_applied", False):
            return
        if should_lock:
            if getattr(self, "_pre_ranked_state", None) is None:
                self._pre_ranked_state = {
                    "analysis_enabled": bool(g.analysis_enabled),
                    "engine_panel_open": bool(self.engine_toggle.isChecked()),
                }
            if g.analysis_enabled:
                g.analysis_enabled = False
                g.analysis_revision += 1
            g.release_analysis_engine(async_close=True)
            if self.move_variations_dialog is not None and self.move_variations_dialog.isVisible():
                self.move_variations_dialog.close()
            if self.engine_panel.isVisible():
                self.engine_panel.close()
            self.engine_toggle.setChecked(False)
            if hasattr(self, "evaluation_graph") and self.evaluation_graph.isVisible():
                self.evaluation_graph.close()
            self.analysis_action.setChecked(False)
            self.analysis_action.setEnabled(False)
            self.analysis_button.setChecked(False)
            self.analysis_button.setEnabled(False)
            self.analysis_button.setText("Disabled (Rated)")
            if hasattr(self, "eval_bar_action"):
                self.eval_bar_action.setEnabled(False)
            if hasattr(self, "static_evaluation_action"):
                self.static_evaluation_action.setEnabled(False)
            self.engine_metrics.setText("Engine analysis is disabled during Rated Play.")
            self.engine_line.clear()
            self._position_engine_score = None
            self._last_position_score = ""
            self.static_evaluation.setText("")
            self.move_list_evaluation.setText("")
            if hasattr(self, "eval_bar"):
                self.eval_bar.set_evaluation(
                    "",
                    "Engine evaluation is disabled during Rated Play.",
                    facing=g.board_facing,
                )
                self.eval_bar.setVisible(False)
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
            g.move_annotation = None
            if hasattr(g, "analysis_move_evaluator"):
                g.analysis_move_evaluator.clear()
            self._ranked_lock_applied = True
            if hasattr(self, "refresh_game_review"):
                self.refresh_game_review()
            self.apply_visibility()
        else:
            saved = getattr(self, "_pre_ranked_state", None)
            self._pre_ranked_state = None
            self._ranked_lock_applied = False
            self.analysis_action.setEnabled(True)
            self.analysis_button.setEnabled(True)
            self.analysis_button.setText("Stop analysis" if g.analysis_enabled else "Start analysis")
            if hasattr(self, "eval_bar_action"):
                self.eval_bar_action.setEnabled(True)
            if hasattr(self, "static_evaluation_action"):
                self.static_evaluation_action.setEnabled(True)
            if hasattr(self, "sidebar_tabs"):
                for idx in range(1, self.sidebar_tabs.count()):
                    self.sidebar_tabs.setTabEnabled(idx, True)
            self.apply_visibility()
            if saved is not None and saved.get("analysis_enabled") and not self.is_fair_play_locked():
                self.toggle_analysis(True, open_window=False)
            self.refresh_position_evaluation()
            if hasattr(self, "refresh_game_review"):
                self.refresh_game_review()

    def toggle_hustler_mode(self, checked):
        g = self.game
        if g.online_session is not None and g.online_session.active:
            self.hustler_mode_action.blockSignals(True)
            self.hustler_mode_action.setChecked(False)
            self.hustler_mode_action.blockSignals(False)
            self.statusBar().showMessage("Hustler Mode is disabled during live Lichess games.")
            return
        if getattr(g, "ranked_play", False):
            self.hustler_mode_action.blockSignals(True)
            self.hustler_mode_action.setChecked(False)
            self.hustler_mode_action.blockSignals(False)
            self.statusBar().showMessage("Hustler Mode is disabled during Rated Play.")
            return
        g.set_hustler_mode(bool(checked))
        self.last_fen = None
        self.refresh_game_actions()
        self.refresh_moves()
        if hasattr(self, "evaluation_graph"):
            self.evaluation_graph.refresh()
        self.board_widget.update()

    def _restore_minimized_lichess_chat(self):
        chat = getattr(self, "lichess_chat_dialog", None)
        if chat is not None:
            chat.restore_from_minimized()

    def _open_header_menu(self, menu, anchor):
        if menu is None or anchor is None:
            return
        pos = anchor.mapToGlobal(anchor.rect().bottomLeft())
        menu.exec(pos)

    def refresh_header_controls(self):
        if not hasattr(self, "mode_2d_btn"):
            return
        is_2d = self.game.board_mode == "2D"
        if self.mode_2d_btn.isChecked() != is_2d:
            self.mode_2d_btn.setChecked(is_2d)
        if self.mode_3d_btn.isChecked() == is_2d:
            self.mode_3d_btn.setChecked(not is_2d)
        if hasattr(self, "focus_action"):
            focus_checked = self.focus_action.isChecked()
            if self.header_focus_btn.isChecked() != focus_checked:
                self.header_focus_btn.setChecked(focus_checked)
        if hasattr(self, "header_fix_orientation_btn") and hasattr(self, "fix_orientation_action"):
            locked = self.fix_orientation_action.isChecked()
            if self.header_fix_orientation_btn.isChecked() != locked:
                self.header_fix_orientation_btn.setChecked(locked)
            palette = THEMES.get(self.interface_theme, THEMES["Blue"])
            icon_hex = palette["accent_hover"] if locked else palette["text"]
            lock_state = (locked, icon_hex)
            if getattr(self, "_header_lock_icon_state", None) != lock_state:
                self._header_lock_icon_state = lock_state
                self.header_fix_orientation_btn.setIcon(lock_icon(locked, QColor(icon_hex)))
        lichess = getattr(self, "lichess", None)
        account = getattr(lichess, "account", None) if lichess is not None else None
        username = (getattr(account, "username", "") or "").strip()
        connected = bool(username and getattr(lichess, "token", ""))
        session = getattr(self.game, "online_session", None)
        in_live_game = bool(session is not None and getattr(session, "active", False))
        state = (connected, in_live_game, username)
        if state != self._header_lichess_state:
            self._header_lichess_state = state
            self.header_lichess_btn.setProperty("connected", "true" if connected else "false")
            self.header_lichess_btn.setProperty("live", "true" if (connected and in_live_game) else "false")
            if connected and in_live_game:
                self.header_lichess_btn.setText(f"● Live · {username}")
                self.header_lichess_btn.setToolTip(f"Live Lichess game — signed in as {username}")
            elif connected:
                self.header_lichess_btn.setText(f"● {username}")
                self.header_lichess_btn.setToolTip(f"Connected to Lichess as {username}")
            else:
                self.header_lichess_btn.setText("○ Lichess")
                self.header_lichess_btn.setToolTip("Lichess (not signed in)")
            self.header_lichess_btn.style().unpolish(self.header_lichess_btn)
            self.header_lichess_btn.style().polish(self.header_lichess_btn)
            self.header_lichess_btn.update()
            self.header_controls.adjustSize()
            self.menuBar().adjustSize()
            self.menuBar().updateGeometry()
        if hasattr(self, "header_chat_btn"):
            chat = getattr(self, "lichess_chat_dialog", None)
            show_chat = bool(chat is not None and chat.is_collapsed and getattr(chat, "_game_id", ""))
            unread = int(getattr(chat, "_unread_count", 0)) if show_chat else 0
            opp = str(getattr(chat, "_opponent_name", "") or "Opponent") if show_chat else ""
            palette = THEMES.get(self.interface_theme, THEMES["Blue"])
            chat_icon_hex = "#81e6a8" if unread > 0 else palette["text"]
            chat_state = (show_chat, unread, opp, chat_icon_hex)
            if chat_state != getattr(self, "_header_chat_state", None):
                self._header_chat_state = chat_state
                self.header_chat_btn.setVisible(show_chat)
                self.header_chat_btn.setIcon(chat_icon(QColor(chat_icon_hex), unread))
                self.header_chat_btn.setProperty("unread", "true" if unread > 0 else "false")
                self.header_chat_btn.setToolTip(
                    f"Restore chat — {opp} ({unread} unread)" if unread > 0 else f"Restore chat — {opp}"
                )
                self.header_chat_btn.style().unpolish(self.header_chat_btn)
                self.header_chat_btn.style().polish(self.header_chat_btn)
                self.header_chat_btn.update()
                self.header_controls.adjustSize()
                self.menuBar().adjustSize()
                self.menuBar().updateGeometry()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.fullscreen_action.setChecked(False)
            self.showNormal()
        else:
            super().keyPressEvent(event)

    def _on_sidebar_tab_changed(self):
        if not hasattr(self, "sidebar_tabs"):
            return
        current = self.sidebar_tabs.currentWidget()
        online_active = self.game.online_session is not None and self.game.online_session.active
        fair_play_locked = self.is_fair_play_locked()
        chat_dlg = getattr(self, "lichess_chat_dialog", None)
        chat_content = getattr(chat_dlg, "content_widget", None) if chat_dlg is not None else None
        allowed = (self.moves_panel, chat_content) if online_active else (self.moves_panel,)
        if fair_play_locked and current not in allowed:
            self.sidebar_tabs.setCurrentWidget(self.moves_panel)
            return
        if chat_dlg is not None and current is chat_content:
            chat_dlg.clear_unread()
        is_engine = current is self.engine_panel
        is_graph = current is self.evaluation_graph
        self.engine_toggle.blockSignals(True)
        self.engine_toggle.setChecked(is_engine)
        self.engine_toggle.blockSignals(False)
        if is_graph:
            self.evaluation_graph.refresh()
            if not self.evaluation_graph.timer.isActive():
                self.evaluation_graph.timer.start()
        else:
            self.evaluation_graph.timer.stop()
        if is_engine:
            self.engine_panel.refresh_preview()
        if hasattr(self, "review_panel") and current is self.review_panel:
            self.refresh_game_review()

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

    def open_game_history(self, initial_tab="all"):
        from otb_chess.ui.game_history_dialog import GameHistoryDialog
        dialog = GameHistoryDialog(self, initial_tab=initial_tab)
        dialog.exec()
        dialog.deleteLater()

    def save_current_game_to_history(self):
        record = self.game_history.save_current_game(
            self.game, summary=getattr(self, "_game_summary", None)
        )
        if record is None:
            self.statusBar().showMessage("Play at least one move before saving to history.")
            return None
        self._last_saved_external_id = record.external_id
        msg = f"Saved to Game History: {record.side_label(True)} vs {record.side_label(False)}"
        self.game.result_text = msg
        self.statusBar().showMessage(msg)
        return record

    def maybe_record_local_elo(self):
        g = self.game
        if not g.game_over or getattr(g, "_local_elo_recorded", False):
            return None
        if not getattr(g, "_ranked_game_active", False):
            return None
        if g.online_session is not None or getattr(g, "_lichess_loaded_game", False):
            return None
        if getattr(self, "puzzle_session", None) is not None:
            return None
        manager = getattr(g, "engine_manager", None)
        if not (g.engine_enabled and g.engine_side is not None and manager is not None and manager.engine is not None):
            return None
        history_board = g.history_board()
        moves = history_board.moves_tuple if hasattr(history_board, "moves_tuple") else history_board.move_stack
        if len(moves) < 2:
            return None
        if history_board.root().fen().split()[:4] != chess.STARTING_FEN.split()[:4]:
            return None
        if self._history_signature(history_board) == getattr(self, "_loaded_history_sig", None):
            return None
        ending = g.history_position().termination()
        pgn_result = ending.result if ending is not None else getattr(g, "_declared_result", None)
        from otb_chess.services.local_elo import (
            apply_local_elo_to_config,
            calculate_local_elo_update,
            human_score_from_result,
            resolve_game_elo_category,
            resolve_opponent_elo,
        )
        human_color = not g.engine_side
        score = human_score_from_result(pgn_result, human_color)
        if score is None:
            return None
        category = resolve_game_elo_category(g)
        current_elo = g.local_elo_for(category)
        opponent_elo, opponent_label = resolve_opponent_elo(g)
        update = calculate_local_elo_update(
            current_elo, opponent_elo, score, opponent_label=opponent_label, category=category
        )
        apply_local_elo_to_config(g.cfg, update)
        g._local_elo_recorded = True
        g.persist()
        if hasattr(self, "local_elo_hud"):
            self.local_elo_hud.refresh(g)
            if self.local_elo_hud.isVisible():
                self.local_elo_hud.raise_()
        return update

    def maybe_auto_save_completed_game(self):
        g = self.game
        online_active = g.online_session is not None and g.online_session.active
        if not g.game_over or online_active:
            return
        history_board = g.history_board()
        moves = history_board.moves_tuple if hasattr(history_board, "moves_tuple") else history_board.move_stack
        if not moves:
            return
        declared = getattr(g, "_declared_result", None) or ""
        hist_ver = getattr(history_board, "_version", None)
        fast_key = (id(history_board), hist_ver, declared) if hist_ver is not None else None
        if fast_key is not None and fast_key == getattr(self, "_last_auto_save_checked_key", None):
            return
        root_fen, move_ucis = self._history_signature(history_board)
        loaded_sig = getattr(self, "_loaded_history_sig", None)
        if loaded_sig == (root_fen, move_ucis):
            self._last_auto_save_checked_key = fast_key
            return
        sig = (root_fen, move_ucis, declared)
        if sig == getattr(self, "_last_auto_saved_sig", None):
            self._last_auto_save_checked_key = fast_key
            return
        record = self.game_history.save_current_game(g, summary=getattr(self, "_game_summary", None))
        if record is not None:
            self._last_auto_saved_sig = sig
            self._last_saved_external_id = record.external_id
            self._last_auto_save_checked_key = fast_key

    def tick(self):
        if self.closing:
            return
        if self.bookmark_pending is not None:
            self.advance_bookmark_restore()
            return
        self.process_lichess_events()
        g = self.game
        online_active = g.online_session is not None and g.online_session.active
        if g.variation_preview is not None:
            g.validate_variation()
        vp = g.variation_preview
        variations_open = self.move_variations_dialog is not None and self.move_variations_dialog.isVisible()
        analysis_token = g.analysis_position_token()
        preview_key = (
            id(vp) if vp is not None else None,
            vp['index'] if vp is not None else None,
            vp.get('experiment_index') if vp is not None else None,
            analysis_token,
            g.preview_description,
            variations_open,
        )
        if preview_key != self._last_preview_tick_state:
            self._last_preview_tick_state = preview_key
            self.engine_panel.refresh_preview()
            if variations_open:
                self.move_variations_dialog.refresh_preview()
            self.refresh_move_annotation()
        g.update_clock()
        if self.engine_enabled_button.isChecked() != g.engine_enabled:
            self.engine_enabled_button.blockSignals(True)
            self.engine_enabled_button.setChecked(g.engine_enabled)
            self.engine_enabled_button.blockSignals(False)
        self.refresh_engine_toggle()
        if (getattr(g, '_engine_resume_pending', False) and not g.engine_manager.thinking
                and not self.new_game_pending and self.pending_difficulty is None and not online_active):
            g._engine_resume_pending = False
            g.maybe_request_engine_move()
        if not self.new_game_pending and self.pending_difficulty is None and not online_active:
            g.apply_pending_engine_move()
        self.session.save(g)
        g.maybe_persist_camera()
        if g.engine_load_result is not None:
            path, (ok, message) = g.engine_load_result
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
            play_text, play_enabled = "Online game active", False
        elif getattr(g, "_ranked_game_active", False) and g.game_started and not g.game_over:
            play_text, play_enabled = "Rated game active", False
        else:
            has_moves = bool(g.history_board().move_stack)
            play_text = ("Starting game…" if self.new_game_pending
                         else "Start game" if not g.game_started or g.game_over
                         else ("Resume clock" if has_moves else "Start clock") if g.clock_paused else "Pause clock")
            if g.clocks_disabled and g.game_started and not g.game_over and not self.new_game_pending:
                play_text = ("Resume game" if has_moves else "Start game") if g.clock_paused else "Pause game"
            play_enabled = (not self.new_game_pending and
                            (not g.game_started or g.game_over or
                             not (g.engine_loading or g.engine_manager.thinking)))
        play_state = (play_text, play_enabled)
        if play_state != self._last_play_button_state:
            self._last_play_button_state = play_state
            self.play_button.setText(play_text)
            self.play_button.setEnabled(play_enabled)
        self.refresh_navigation()
        self.refresh_clock_summary()
        status_msg = g.preview_description or self.session.error or g.result_text
        if status_msg != self._last_status_message:
            self._last_status_message = status_msg
            self.statusBar().showMessage(status_msg)
        board_status_text = g.preview_description or f"{g.board_mode}  ·  {g.piece_sets[g.piece_set].name}"
        if board_status_text != self._last_board_status:
            self._last_board_status = board_status_text
            self.board_status.setText(board_status_text)
        if self.engine_name.text() != "Stockfish - Full strength":
            self.engine_name.setText("Stockfish - Full strength")
        fair_play_locked = self.is_fair_play_locked()
        if self.analysis_button.isEnabled() == fair_play_locked:
            self.analysis_button.setEnabled(not fair_play_locked)
        fen = g.board.fen()
        if fen != self.last_fen:
            self.engine_panel.sync_board_follow()
            self.refresh_moves()
            anchor = self.engine_panel.anchor_state
            if (not self.engine_panel.is_preserving_variations()
                    and (anchor is None or anchor.get("token") != g.analysis_position_token())):
                self.engine_line.clear()
                if online_active:
                    self.engine_metrics.setText("Engine analysis is disabled during live Lichess play.")
                elif fair_play_locked:
                    self.engine_metrics.setText("Engine analysis is disabled during Rated Play.")
                else:
                    self.engine_metrics.setText("Analysing…" if g.analysis_enabled else "Enable analysis from the Engine menu.")
            self.last_fen = fen
        if self.engine_panel.consume_deviation_reload() and not fair_play_locked and not online_active:
            g.analysis_revision += 1
            g._analysis_completed_key = None
            g.engine_output = None
            g.analysis_stamp = 0
            if g.analysis_engine is not None:
                g.analysis_engine.stop_search()
            self.engine_metrics.setText("Analysing…")
            if not g.analysis_enabled:
                g._pending_one_shot_analysis = True
        analysis_token = g.analysis_position_token()
        analysis_key = (analysis_token, g.analysis_revision)
        if not self.engine_panel.is_preserving_variations():
            if (getattr(g, "_pending_one_shot_analysis", False)
                    and not fair_play_locked and not online_active):
                if not g.analysis_busy:
                    g._pending_one_shot_analysis = False
                    g.request_analysis(force_once=True)
            elif (g.analysis_enabled and not fair_play_locked
                    and g._analysis_completed_key != analysis_key
                    and time.perf_counter() - g.analysis_stamp > .75):
                g.request_analysis()
        if (g.analysis_engine is not None and not g.analysis_busy
                and not g._move_variations_busy and not variations_open
                and g._analysis_last_used_at > 0.0
                and (time.monotonic() - g._analysis_last_used_at) >= 20.0):
            g.release_analysis_engine(async_close=True)
        mv_result = g._move_variations_result
        if mv_result is not None:
            g._move_variations_result = None
            seq, source, token, mv_evals, mv_error = mv_result
            if seq == g._move_variations_seq and self.move_variations_dialog is not None:
                self.move_variations_dialog.present(source, mv_evals, token, error=mv_error)
        output = g.engine_output
        if output is not None and output is not self.last_output:
            self.last_output = output
            source, info, error = output
            output_once = bool(getattr(g, 'engine_output_once', False))
            g.engine_output_once = False
            if (source == fen and (g.analysis_enabled or output_once) and not fair_play_locked
                    and not online_active
                    and getattr(g, 'engine_output_token', analysis_token) == analysis_token):
                if error:
                    self.engine_metrics.setText(error)
                else:
                    self.show_engine_info(source, info)
        self.poll_position_evaluation()
        self.maybe_record_local_elo()
        self._sync_ranked_fair_play_lock()
        self.maybe_auto_save_completed_game()
        if hasattr(self, "local_elo_hud"):
            self.local_elo_hud.refresh(g)
        if hasattr(self, "eval_bar"):
            self.eval_bar.set_facing(g.board_facing)
        self.refresh_header_controls()
        display_board = g.display_board
        display_moves = (
            display_board.moves_tuple
            if hasattr(display_board, "moves_tuple")
            else getattr(display_board, "move_stack", ())
        )
        render_state = (
            fen,
            id(display_board),
            len(display_moves),
            display_moves[-1] if display_moves else None,
            g.selected,
            g.premove,
            g.hint_squares,
            g.best_move_arrow,
            getattr(g, "move_annotation", None),
            tuple(getattr(g, "user_arrows", ())),
            getattr(g, "arrow_drag", None),
            g.board_facing,
            g.board_mode,
            g.piece_set,
            g.flat_piece_set,
            g.board_type,
            g.blindfold_mode,
            g.blindfold_remove_squares,
            g.show_coordinates,
            g.show_move_indicator,
            g.show_energetic_overlay,
            g.effective_hustler_mode(),
            g.background_style,
            g.background_image_path,
            g.yaw,
            g.pitch,
            g.distance,
            g.two_d_scale,
            g.pan_x,
            g.pan_z,
            g.two_d_pan_x,
            g.two_d_pan_z,
            g.camera_dirty,
            self.last_fen != fen,
        )
        if g.move_animation is not None or render_state != self._last_board_render_state:
            self._last_board_render_state = render_state
            self.board_widget.update()
        if self.timer.isActive():
            active_clock = not g.clocks_disabled and g.game_started and not g.game_over and not g.clock_paused
            if g.move_animation is not None:
                target_ms = 16
            elif (active_clock or online_active or g.engine_loading
                  or g.engine_manager.thinking or g.analysis_busy or g._move_variations_busy):
                target_ms = 50
            else:
                target_ms = 120
            if self.timer.interval() != target_ms:
                self.timer.setInterval(target_ms)

    def closeEvent(self, event):
        g = self.game
        if g.engine_loading or self.bookmark_pending is not None:
            g.result_text = "Finishing engine load before closing…"
            QTimer.singleShot(100, self.close)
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
        g.clear_analysis_variations()
        self.engine_panel.remember_geometry()
        self.engine_panel.hide()
        if self.move_variations_dialog is not None:
            self.move_variations_dialog.close()
        g.closed = True
        g.position_evaluator.close()
        g.game_review_evaluator.close()
        if hasattr(g, "analysis_move_evaluator"):
            g.analysis_move_evaluator.close()
        g.update_clock()
        self.session.save(g, force=True)
        if self.sidebar.isVisible():
            self.sidebar_width = self.sidebar.width()
        if self.bookmark_panel is not None:
            self.bookmark_panel.remember_geometry()
        normal_size = self.normalGeometry().size() if self.isFullScreen() or self.isMaximized() else self.size()
        g.cfg.update(window_size=[normal_size.width(), normal_size.height()], sidebar_width=self.sidebar_width,
                     sidebar_visible=self.sidebar_action.isChecked(), focus_mode=self.focus_action.isChecked(),
                     show_evaluation_bar=self.eval_bar_action.isChecked(),
                     show_local_elo=self.local_elo_action.isChecked(),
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


def run(argv=None):
    from otb_chess.services.lichess import parse_cli_login_args
    from otb_chess.ui.splash_screen import SplashScreen
    lichess_params, remaining = parse_cli_login_args(sys.argv[1:] if argv is None else argv)
    configure_graphics()
    app = QApplication.instance() or QApplication([sys.argv[0], *remaining])
    install_no_etch_style(app)
    app.setApplicationName("OTBMaster3D")
    app.setWindowIcon(QIcon(str(APP_DIR / "assets" / "app-icon.ico")))
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OTBMaster3D.Desktop")
    splash = SplashScreen(version=__version__)
    splash.show()
    splash.advance_to(22, "Loading themes & settings…", duration_ms=650)
    splash.advance_to(48, "Loading 3D boards & piece sets…", duration_ms=700)
    window = MainWindow(lichess_params=lichess_params)
    splash.advance_to(74, "Preparing opening books…", duration_ms=700)
    splash.advance_to(94, "Initializing Stockfish engine…", duration_ms=700)
    splash.finish(window, min_duration_ms=3200)
    sys.exit(app.exec())
