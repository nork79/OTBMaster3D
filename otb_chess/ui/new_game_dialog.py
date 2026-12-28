"""Stylish New Game popup with Engine and Lichess tabs."""

from pathlib import Path
import random
import threading

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QSlider, QSpinBox,
    QTabWidget, QVBoxLayout, QWidget,
)

from otb_chess.services import personalities, settings
from otb_chess.services.engine import is_trusted_engine_path
from otb_chess.services.lichess import (
    LICHESS_CHALLENGE_PRESETS,
    LICHESS_SEEK_PRESETS,
    LichessAccount,
    LichessChallengeOptions,
    format_bot_summary,
)
from otb_chess.services.settings import TIME_CONTROLS
from otb_chess.ui.interface_themes import THEMES


_DEFAULT_RANGES = {
    "stockfish": (1320, 3190),
    "fairy-stockfish": (500, 2850),
    "rodent": (800, 2800),
}


class ThemedCheckBox(QCheckBox):
    """Custom-painted checkbox ensuring a crisp high-contrast tick across all Qt styles and themes."""

    _BOX_SIZE = 16.0
    _LABEL_GAP = 9.0

    def __init__(self, text: str = "", palette: dict[str, str] | None = None, parent=None):
        super().__init__(text, parent)
        self._palette = dict(palette or THEMES["Blue"])
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_palette(self, palette: dict[str, str]):
        self._palette = dict(palette)
        self.update()

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        width = int(self._BOX_SIZE + self._LABEL_GAP + fm.horizontalAdvance(self.text()) + 6)
        height = max(22, fm.height() + 4)
        return QSize(width, height)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event):
        p = self._palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        checked = self.isChecked()
        enabled = self.isEnabled()
        hovered = self.underMouse()

        y = (self.height() - self._BOX_SIZE) / 2.0
        box = QRectF(1.5, y, self._BOX_SIZE - 1.0, self._BOX_SIZE - 1.0)

        if not enabled:
            fill = QColor(p["alternate"])
            border = QColor(p["divider"])
            tick_color = QColor(p["disabled"])
            text_color = QColor(p["disabled"])
        elif checked:
            fill = QColor(p["accent"])
            border = QColor(p["accent_hover"] if hovered else p["accent"])
            tick_color = QColor(p["accent_text"])
            text_color = QColor(p["text"])
        else:
            fill = QColor(p["input"])
            border = QColor(p["accent"] if hovered else p["border"])
            tick_color = QColor(p["accent_text"])
            text_color = QColor(p["text"])

        if self.hasFocus() and enabled:
            painter.setPen(QPen(QColor(p["accent_hover"]), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(box.adjusted(-1.5, -1.5, 1.5, 1.5), 4.0, 4.0)

        painter.setBrush(fill)
        painter.setPen(QPen(border, 1.5))
        painter.drawRoundedRect(box, 3.0, 3.0)

        if checked:
            tick_pen = QPen(
                tick_color,
                2.2,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            painter.setPen(tick_pen)
            bx, by, bw, bh = box.x(), box.y(), box.width(), box.height()
            painter.drawLine(
                QPointF(bx + bw * 0.22, by + bh * 0.52),
                QPointF(bx + bw * 0.43, by + bh * 0.74),
            )
            painter.drawLine(
                QPointF(bx + bw * 0.43, by + bh * 0.74),
                QPointF(bx + bw * 0.80, by + bh * 0.28),
            )

        painter.setFont(self.font())
        painter.setPen(text_color)
        text_rect = QRectF(
            box.right() + self._LABEL_GAP,
            0.0,
            max(0.0, self.width() - box.right() - self._LABEL_GAP),
            float(self.height()),
        )
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            self.text(),
        )
        painter.end()


class EloSpinBox(QSpinBox):
    """SpinBox whose maximum value (max_elo + 1) represents Full strength."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full_label = "Full strength"

    def textFromValue(self, value: int) -> str:
        if value >= self.maximum():
            return self._full_label
        return f"{value} Elo"

    def valueFromText(self, text: str) -> int:
        cleaned = (text or "").strip()
        if cleaned.lower() == self._full_label.lower():
            return self.maximum()
        digits = "".join(ch for ch in cleaned if ch.isdigit())
        return int(digits) if digits else self.minimum()

    def validate(self, text: str, pos: int):
        from PySide6.QtGui import QValidator
        if (text or "").strip().lower() == self._full_label.lower():
            return (QValidator.State.Acceptable, text, pos)
        return super().validate(text, pos)


def _engine_family_from_path(path_text: str) -> str:
    name = Path(path_text).name.lower() if path_text else ""
    if name.startswith("fairy-stockfish"):
        return "fairy-stockfish"
    if name.startswith("rodent"):
        return "rodent"
    if name.startswith("stockfish"):
        return "stockfish"
    return ""


def _friendly_engine_name(path: Path) -> str:
    low = path.name.lower()
    if low.startswith("fairy-stockfish"):
        return "Fairy-Stockfish 14"
    if low.startswith("rodent"):
        return "Rodent IV (Personalities)"
    if low.startswith("stockfish"):
        return "Stockfish 19"
    return path.stem


_FRIENDLY_BOOK_NAMES = {
    "lichess-all": "Lichess — All Openings",
    "lichess-e4": "Lichess — 1.e4 Repertoire",
    "lichess-d4": "Lichess — 1.d4 Repertoire",
    "lichess-unorthodox": "Lichess — Unorthodox & Weird",
    "lichess-gambits": "Lichess — Wild Gambits",
    "daring": "Daring — Sharp & Speculative",
    "variety": "Variety — High-Branching",
    "picochess-fun": "PicoChess — Fun & Offbeat",
    "picochess-flank": "PicoChess — Flank Openings",
    "picochess-varied": "PicoChess — Varied",
    "picochess-larsen": "PicoChess — Larsen (Offbeat)",
    "gambiteer": "Gambiteer — Wild Gambits",
}


def _friendly_book_name(path: Path) -> str:
    return _FRIENDLY_BOOK_NAMES.get(
        path.stem.lower(),
        path.stem.replace("-", " ").replace("_", " ").title(),
    )


def discover_available_books(book_dir: Path | None = None) -> list[tuple[str, str]]:
    """Return [(display_label, path_str), ...] for non-empty Polyglot .bin opening books."""
    root = Path(book_dir) if book_dir is not None else settings.BOOK_DIR
    if not root.is_dir():
        return []
    found: list[tuple[str, str]] = []
    for book_path in sorted(root.glob("*.bin"), key=lambda p: p.name.lower()):
        try:
            if book_path.is_file() and book_path.stat().st_size > 0:
                found.append((_friendly_book_name(book_path), str(book_path)))
        except OSError:
            continue
    return found


def discover_available_engines(engine_dir: Path | None = None) -> list[tuple[str, str]]:
    """Return [(display_label, resolved_path_str), ...] for bundled/installed UCI engines."""
    root = Path(engine_dir) if engine_dir is not None else settings.ENGINE_DIR
    if not root.is_dir():
        return []
    found: list[tuple[str, str]] = []
    for exe in sorted(root.rglob("*.exe")):
        if exe.name.lower().startswith(("stockfish", "fairy-stockfish", "rodent")):
            found.append((_friendly_engine_name(exe), str(exe)))
    return found


class NewGameDialog(QDialog):
    """Unified New Game dialog with Engine and Lichess tabs."""

    lichess_operation_finished = Signal(bool, str, str)
    lichess_bots_loaded = Signal(bool, object, str)
    lichess_bot_assets_loaded = Signal(str, object, object)

    def __init__(self, owner, initial_tab: str = "engine"):
        super().__init__(owner)
        self.owner = owner
        self.game = owner.game
        self.client = getattr(owner, "lichess", None)
        self._busy = False
        self._loading_bots = False
        self._bots_loaded_once = False
        self._online_bots: list[LichessAccount] = []
        self._bot_by_username: dict[str, LichessAccount] = {}
        self._bot_assets_cache: dict[str, dict[str, bytes]] = {}
        self._selected_bot: LichessAccount | None = None
        self._pending_challenge_id = ""
        self.started_game_id = ""
        self.engine_launch_config: dict | None = None

        self.setObjectName("newGameDialog")
        self.setWindowTitle("New Game")
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setSizeGripEnabled(True)
        self.setMinimumWidth(840)
        self.setMinimumHeight(600)
        self.resize(880, 680)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Header
        header_box = QVBoxLayout()
        header_box.setSpacing(2)
        title = QLabel("New Game")
        title.setObjectName("ngTitle")
        subtitle = QLabel("Configure a local engine match or challenge an opponent on Lichess.")
        subtitle.setObjectName("ngSubtitle")
        subtitle.setWordWrap(True)
        header_box.addWidget(title)
        header_box.addWidget(subtitle)
        root.addLayout(header_box)

        # Main 2-tab container
        self.tabs = QTabWidget()
        self.tabs.setObjectName("newGameTabs")
        self.engine_tab = self._build_engine_tab()
        self.lichess_tab = self._build_lichess_tab()
        self.tabs.addTab(self.engine_tab, "Engine")
        self.tabs.addTab(self.lichess_tab, "Lichess")
        root.addWidget(self.tabs, 1)

        # Footer summary + buttons
        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("ngSummary")
        self.summary_label.setWordWrap(True)
        footer.addWidget(self.summary_label, 1)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("ngCancelButton")
        self.cancel_button.clicked.connect(self.reject)

        self.primary_button = QPushButton("Start Game")
        self.primary_button.setObjectName("primary")
        self.primary_button.setDefault(True)
        self.primary_button.clicked.connect(self._on_primary_clicked)

        footer.addWidget(self.cancel_button)
        footer.addWidget(self.primary_button)
        root.addLayout(footer)

        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.lichess_operation_finished.connect(self._on_lichess_operation_finished)
        self.lichess_bots_loaded.connect(self._on_lichess_bots_loaded)
        self.lichess_bot_assets_loaded.connect(self._on_lichess_bot_assets_loaded)

        self._apply_theme_styles()
        self._sync_engine_ui()
        self._refresh_lichess_auth_state()
        if str(initial_tab).lower() == "lichess":
            self.tabs.setCurrentIndex(1)
        self._on_tab_changed(self.tabs.currentIndex())

    # ------------------------------------------------------------------
    # Theme styling
    # ------------------------------------------------------------------
    def _theme_palette(self) -> dict[str, str]:
        theme_name = getattr(self.owner, "interface_theme", "Blue")
        return THEMES.get(theme_name, THEMES["Blue"])

    def _apply_theme_styles(self):
        p = self._theme_palette()
        if hasattr(self, "ranked_checkbox") and hasattr(self.ranked_checkbox, "set_palette"):
            self.ranked_checkbox.set_palette(p)
        if hasattr(self, "lichess_rated_checkbox") and hasattr(self.lichess_rated_checkbox, "set_palette"):
            self.lichess_rated_checkbox.set_palette(p)
        self.setStyleSheet(f"""
            QDialog#newGameDialog {{
                background: {p['window']};
                color: {p['text']};
            }}
            QLabel#ngTitle {{
                font-size: 18px;
                font-weight: 700;
                color: {p['text']};
            }}
            QLabel#ngSubtitle {{
                font-size: 12px;
                color: {p['muted']};
            }}
            QTabWidget#newGameTabs::pane {{
                background: {p['chrome']};
                border: 1px solid {p['border']};
                border-radius: 10px;
                top: -1px;
            }}
            QTabWidget#newGameTabs QTabBar::tab {{
                background: {p['alternate']};
                color: {p['muted']};
                border: 1px solid {p['border']};
                border-bottom: none;
                border-top-left-radius: 8px;
                border-top-right-radius: 8px;
                padding: 8px 22px;
                margin-right: 4px;
                font-weight: 600;
                font-size: 13px;
            }}
            QTabWidget#newGameTabs QTabBar::tab:selected {{
                background: {p['chrome']};
                color: {p['accent']};
                border-bottom: 2px solid {p['accent']};
            }}
            QTabWidget#newGameTabs QTabBar::tab:hover:!selected {{
                background: {p['hover']};
                color: {p['text']};
            }}
            QScrollArea#ngScrollArea, QWidget#ngScrollContent {{
                background: transparent;
                border: none;
            }}
            QFrame#ngCard, QFrame#ngPersonalityCard, QFrame#ngClockCard, QFrame#ngRankedCard, QFrame#ngLichessCard {{
                background: {p['sidebar']};
                border: 1px solid {p['divider']};
                border-radius: 8px;
            }}
            QFrame#ngPersonalityCard {{
                border: 1px solid {p['accent']};
            }}
            QLabel#ngSectionHeader {{
                font-size: 11px;
                font-weight: 700;
                color: {p['accent']};
                letter-spacing: 0.6px;
            }}
            QLabel#ngSummary {{
                font-size: 12px;
                color: {p['muted']};
                font-weight: 600;
            }}
            QCheckBox#ngRankedCheckbox {{
                font-size: 13px;
                font-weight: 700;
                color: {p['text']};
                spacing: 8px;
            }}
            QPushButton#primary {{
                background: {p['accent']};
                color: {p['accent_text']};
                border: 1px solid {p['accent']};
                border-radius: 6px;
                padding: 8px 20px;
                font-weight: 700;
                font-size: 13px;
            }}
            QPushButton#primary:hover {{
                background: {p['accent_hover']};
                border-color: {p['accent_hover']};
            }}
            QPushButton#primary:disabled {{
                background: {p['button']};
                color: {p['disabled']};
                border-color: {p['divider']};
            }}
        """)

    # ------------------------------------------------------------------
    # Engine tab
    # ------------------------------------------------------------------
    def _make_card(self, object_name: str, title_text: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName(object_name)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)
        header = QLabel(title_text)
        header.setObjectName("ngSectionHeader")
        layout.addWidget(header)
        return card, layout

    def _build_engine_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setObjectName("ngScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget()
        container.setObjectName("ngScrollContent")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        # Card 1: Opponent & Strength
        opp_card, opp_layout = self._make_card("ngCard", "OPPONENT & STRENGTH")
        opp_form = QFormLayout()
        opp_form.setSpacing(8)

        self.engine_combo = QComboBox()
        self.engine_combo.setObjectName("ngEngineCombo")
        engines = discover_available_engines(self.owner._engine_dir())
        for label, path in engines:
            self.engine_combo.addItem(label, path)
        current_path = self.game.engine_var.get() or self.game.engine_manager.path
        if current_path:
            idx = self.engine_combo.findData(current_path)
            if idx < 0:
                self.engine_combo.addItem(Path(current_path).stem, current_path)
                idx = self.engine_combo.count() - 1
            self.engine_combo.setCurrentIndex(idx)

        self.side_combo = QComboBox()
        self.side_combo.setObjectName("ngEngineSideCombo")
        self.side_combo.addItem("Black", "Black")
        self.side_combo.addItem("White", "White")
        self.side_combo.addItem("Random", "Random")
        self.side_combo.addItem("None (Pass & Play)", "None")
        saved_side = self.game.cfg.get("engine_new_game_side")
        current_side = saved_side if saved_side in ("Black", "White", "Random", "None") else self.game.engine_side_var.get()
        side_idx = self.side_combo.findData(current_side)
        if side_idx >= 0:
            self.side_combo.setCurrentIndex(side_idx)

        self._current_elo_range = (500, 3190)
        raw_ratings = self.game.cfg.get("engine_new_game_ratings")
        self._per_engine_ratings: dict[str, int | None] = dict(raw_ratings) if isinstance(raw_ratings, dict) else {}
        self._active_engine_key: str = ""

        rating_row = QHBoxLayout()
        rating_row.setSpacing(10)
        self.rating_slider = QSlider(Qt.Orientation.Horizontal)
        self.rating_slider.setObjectName("ngRatingSlider")
        self.rating_spin = EloSpinBox()
        self.rating_spin.setObjectName("ngRatingSpin")
        self.rating_spin.setKeyboardTracking(False)
        initial_elo = self.game.cfg.get("engine_elo")
        if initial_elo is None:
            initial_elo = 3191
        self.rating_slider.setRange(500, 3191)
        self.rating_spin.setRange(500, 3191)
        self.rating_spin.setValue(int(initial_elo))
        self.rating_slider.setValue(int(initial_elo))
        rating_row.addWidget(self.rating_slider, 1)
        rating_row.addWidget(self.rating_spin)

        self.strength_hint = QLabel("")
        self.strength_hint.setObjectName("hint")
        self.strength_hint.setWordWrap(True)

        self.opening_book_row = QWidget()
        ob_layout = QHBoxLayout(self.opening_book_row)
        ob_layout.setContentsMargins(0, 0, 0, 0)
        ob_layout.setSpacing(6)
        self.opening_book_combo = QComboBox()
        self.opening_book_combo.setObjectName("ngOpeningBookCombo")
        current_book = str(self.game.book_var.get() or self.game.cfg.get("book_path", "") or "").strip()
        self._populate_book_combo(self.opening_book_combo, current_book, include_none=True)
        self.opening_book_browse = QPushButton("Browse…")
        self.opening_book_browse.setObjectName("ngOpeningBookBrowse")
        self.opening_book_browse.clicked.connect(self._browse_opening_book)
        ob_layout.addWidget(self.opening_book_combo, 1)
        ob_layout.addWidget(self.opening_book_browse)

        opp_form.addRow("Engine", self.engine_combo)
        opp_form.addRow("Engine Side", self.side_combo)
        opp_form.addRow("Target Rating", rating_row)
        opp_form.addRow("Opening Book", self.opening_book_row)
        self.opp_form = opp_form
        opp_layout.addLayout(opp_form)
        opp_layout.addWidget(self.strength_hint)
        layout.addWidget(opp_card)

        # Card 2: Rodent IV Personality (shown only when Rodent is selected)
        self.personality_card, p_layout = self._make_card("ngPersonalityCard", "RODENT IV PERSONALITY")
        p_form = QFormLayout()
        p_form.setSpacing(8)

        self.personality_combo = QComboBox()
        self.personality_combo.setObjectName("ngPersonalityCombo")
        for key, (label, _) in personalities.PERSONALITIES.items():
            self.personality_combo.addItem(label, key)
        p_idx = self.personality_combo.findData(self.game.cfg.get("engine_personality", "tal"))
        if p_idx >= 0:
            self.personality_combo.setCurrentIndex(p_idx)

        self.personality_desc = QLabel("")
        self.personality_desc.setObjectName("hint")
        self.personality_desc.setWordWrap(True)

        self.book_mode_combo = QComboBox()
        self.book_mode_combo.setObjectName("ngBookModeCombo")
        for key, label in personalities.BOOK_MODES.items():
            self.book_mode_combo.addItem(label, key)
        b_idx = self.book_mode_combo.findData(self.game.cfg.get("engine_book_mode", "personality"))
        if b_idx >= 0:
            self.book_mode_combo.setCurrentIndex(b_idx)

        self.custom_book_row = QWidget()
        cb_layout = QHBoxLayout(self.custom_book_row)
        cb_layout.setContentsMargins(0, 0, 0, 0)
        cb_layout.setSpacing(6)
        self.rodent_book_combo = QComboBox()
        self.rodent_book_combo.setObjectName("ngRodentBookCombo")
        self._populate_book_combo(self.rodent_book_combo, current_book, include_none=False)
        self.custom_book_edit = QLineEdit(str(self.rodent_book_combo.currentData() or current_book))
        self.custom_book_edit.setObjectName("ngCustomBookEdit")
        self.custom_book_edit.setPlaceholderText("Select .bin opening book…")
        self.custom_book_edit.setVisible(False)
        self.custom_book_browse = QPushButton("Browse…")
        self.custom_book_browse.clicked.connect(self._browse_custom_book)
        cb_layout.addWidget(self.rodent_book_combo, 1)
        cb_layout.addWidget(self.custom_book_browse)

        p_form.addRow("Personality", self.personality_combo)
        p_form.addRow("", self.personality_desc)
        p_form.addRow("Opening Book", self.book_mode_combo)
        p_form.addRow("Book File", self.custom_book_row)
        self.personality_form = p_form
        p_layout.addLayout(p_form)
        layout.addWidget(self.personality_card)

        # Card 3: Time Control
        clock_card, clock_layout = self._make_card("ngClockCard", "TIME CONTROL")
        clock_form = QFormLayout()
        clock_form.setSpacing(8)

        self.time_control_combo = QComboBox()
        self.time_control_combo.setObjectName("ngTimeControlCombo")
        self.time_control_combo.addItems(list(TIME_CONTROLS) + ["Custom"])
        self.time_control_combo.setCurrentText(self.game.time_control_var.get())

        self.custom_initial_spin = QDoubleSpinBox()
        self.custom_initial_spin.setObjectName("ngCustomInitialSpin")
        self.custom_initial_spin.setRange(0.1, 86400)
        self.custom_initial_spin.setSuffix(" sec")
        self.custom_initial_spin.setValue(float(self.game.custom_initial_var.get()))

        self.custom_increment_spin = QDoubleSpinBox()
        self.custom_increment_spin.setObjectName("ngCustomIncrementSpin")
        self.custom_increment_spin.setRange(0, 3600)
        self.custom_increment_spin.setSuffix(" sec")
        self.custom_increment_spin.setValue(float(self.game.custom_increment_var.get()))

        self.clock_mode_combo = QComboBox()
        self.clock_mode_combo.setObjectName("ngClockModeCombo")
        self.clock_mode_combo.addItem("Online (automatic clock)", "Online")
        self.clock_mode_combo.addItem("OTB (manual clock press)", "OTB")
        cm_idx = self.clock_mode_combo.findData(self.game.clock_mode_var.get())
        if cm_idx >= 0:
            self.clock_mode_combo.setCurrentIndex(cm_idx)

        clock_form.addRow("Preset", self.time_control_combo)
        clock_form.addRow("Initial Time", self.custom_initial_spin)
        clock_form.addRow("Increment", self.custom_increment_spin)
        clock_form.addRow("Clock Mode", self.clock_mode_combo)
        self.clock_form = clock_form
        clock_layout.addLayout(clock_form)
        layout.addWidget(clock_card)

        # Card 4: Ranked / Unranked
        ranked_card = QFrame()
        ranked_card.setObjectName("ngRankedCard")
        ranked_layout = QVBoxLayout(ranked_card)
        ranked_layout.setContentsMargins(14, 10, 14, 10)
        ranked_layout.setSpacing(4)

        self.ranked_checkbox = ThemedCheckBox(
            "Rated Game (counts toward Local Elo)", palette=self._theme_palette()
        )
        self.ranked_checkbox.setObjectName("ngRankedCheckbox")
        has_initial_engine = bool(str(self.engine_combo.currentData() or "").strip())
        self.ranked_checkbox.setChecked(
            bool(self.game.cfg.get("ranked_play", False))
            and has_initial_engine
            and self.side_combo.currentData() != "None"
        )

        self.ranked_hint = QLabel(
            "Unchecked = Unrated (casual). Rated Play enforces fair play: disables engine analysis, "
            "takebacks, and Hustler Mode during the game."
        )
        self.ranked_hint.setObjectName("hint")
        self.ranked_hint.setWordWrap(True)

        ranked_layout.addWidget(self.ranked_checkbox)
        ranked_layout.addWidget(self.ranked_hint)
        layout.addWidget(ranked_card)
        layout.addStretch()

        # Connect signals
        self.engine_combo.currentIndexChanged.connect(self._sync_engine_ui)
        self.side_combo.currentIndexChanged.connect(self._on_side_changed)
        self.rating_slider.valueChanged.connect(self.rating_spin.setValue)
        self.rating_spin.valueChanged.connect(self.rating_slider.setValue)
        self.rating_spin.valueChanged.connect(self._on_rating_changed)
        self.personality_combo.currentIndexChanged.connect(self._sync_engine_ui)
        self.book_mode_combo.currentIndexChanged.connect(self._sync_engine_ui)
        self.opening_book_combo.currentIndexChanged.connect(self._update_summary)
        self.rodent_book_combo.currentIndexChanged.connect(self._on_rodent_book_changed)
        self.time_control_combo.currentTextChanged.connect(self._sync_clock_visibility)
        self.ranked_checkbox.toggled.connect(self._on_ranked_toggled)

        scroll.setWidget(container)
        return scroll

    def _populate_book_combo(self, combo: QComboBox, current_path: str, *, include_none: bool):
        combo.blockSignals(True)
        combo.clear()
        if include_none:
            combo.addItem("No opening book", "")
        books = discover_available_books(self.owner._book_dir())
        for label, path in books:
            combo.addItem(label, path)
        target = (current_path or "").strip()
        if target:
            self._select_or_add_book(combo, target)
        elif combo.count() > 0:
            combo.setCurrentIndex(0)
        combo.blockSignals(False)

    @staticmethod
    def _select_or_add_book(combo: QComboBox, path: str):
        cleaned = (path or "").strip()
        if not cleaned:
            idx = combo.findData("")
            if idx >= 0:
                combo.setCurrentIndex(idx)
            return
        try:
            target_resolved = Path(cleaned).resolve()
        except OSError:
            target_resolved = None
        for idx in range(combo.count()):
            data = str(combo.itemData(idx) or "").strip()
            if not data:
                continue
            if data == cleaned:
                combo.setCurrentIndex(idx)
                return
            if target_resolved is not None:
                try:
                    if Path(data).resolve() == target_resolved:
                        combo.setCurrentIndex(idx)
                        return
                except OSError:
                    continue
        combo.addItem(f"Custom: {Path(cleaned).name}", cleaned)
        combo.setCurrentIndex(combo.count() - 1)

    def _browse_opening_book(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose Opening Book",
            str(self.owner._book_dir()),
            "Polyglot books (*.bin);;All files (*)",
        )
        if path:
            self._select_or_add_book(self.opening_book_combo, path)
            self._update_summary()

    def _on_rodent_book_changed(self):
        self.custom_book_edit.setText(str(self.rodent_book_combo.currentData() or "").strip())
        self._update_summary()

    def _browse_custom_book(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose Opening Book",
            str(self.owner._book_dir()),
            "Polyglot books (*.bin);;All files (*)",
        )
        if path:
            self._select_or_add_book(self.rodent_book_combo, path)
            self.custom_book_edit.setText(path)
            self._update_summary()

    def _on_side_changed(self):
        if self.side_combo.currentData() == "None" and self.ranked_checkbox.isChecked():
            self.ranked_checkbox.setChecked(False)
        self._sync_engine_ui()

    def _on_ranked_toggled(self, checked: bool):
        if checked and not str(self.engine_combo.currentData() or "").strip():
            self.ranked_checkbox.blockSignals(True)
            self.ranked_checkbox.setChecked(False)
            self.ranked_checkbox.blockSignals(False)
            self._update_summary()
            return
        if checked and self.side_combo.currentData() == "None":
            idx = self.side_combo.findData("Black")
            if idx >= 0:
                self.side_combo.setCurrentIndex(idx)
        self._update_summary()

    def _sync_clock_visibility(self):
        preset = self.time_control_combo.currentText()
        is_custom = preset == "Custom"
        is_infinite = preset == "Infinite (clocks disabled)"
        self.clock_form.setRowVisible(self.custom_initial_spin, is_custom)
        self.clock_form.setRowVisible(self.custom_increment_spin, is_custom)
        self.clock_form.setRowVisible(self.clock_mode_combo, not is_infinite)
        self._update_summary()

    def _is_full_strength(self) -> bool:
        return self.rating_spin.value() > self._current_elo_range[1]

    def _engine_key_for_path(self, path: str) -> str:
        return _engine_family_from_path(path) or path

    def _on_rating_changed(self):
        if self._active_engine_key:
            self._per_engine_ratings[self._active_engine_key] = (
                None if self._is_full_strength() else int(self.rating_spin.value())
            )
        self._update_strength_hint()
        self._update_summary()

    def _update_strength_hint(self):
        path = str(self.engine_combo.currentData() or "")
        has_engine = self.side_combo.currentData() != "None" and bool(path)
        limits = self._current_elo_range
        if not has_engine:
            self.strength_hint.setText("Pass & Play mode: both White and Black are played locally.")
        elif self._is_full_strength():
            self.strength_hint.setText(
                f"{self.engine_combo.currentText()} will play at full strength (slide left to limit Elo: {limits[0]}–{limits[1]})."
            )
        else:
            self.strength_hint.setText(
                f"Supported Elo range for {self.engine_combo.currentText()}: {limits[0]}–{limits[1]} (slide all the way right for Full strength)."
            )

    def _sync_engine_ui(self):
        path = str(self.engine_combo.currentData() or "")
        family = _engine_family_from_path(path)
        new_key = self._engine_key_for_path(path)
        is_rodent = family == "rodent"
        has_engine = self.side_combo.currentData() != "None" and bool(path)

        # Save previous engine's slider value before switching ranges
        if self._active_engine_key and self._active_engine_key != new_key:
            self._per_engine_ratings[self._active_engine_key] = (
                None if self._is_full_strength() else int(self.rating_spin.value())
            )

        # Personality card only for Rodent IV; general opening book row only for non-Rodent
        self.opp_form.setRowVisible(self.opening_book_row, not is_rodent)
        self.opening_book_combo.setEnabled(has_engine and not is_rodent)
        self.opening_book_browse.setEnabled(has_engine and not is_rodent)
        self.personality_card.setVisible(is_rodent and has_engine)
        if is_rodent:
            pkey = self.personality_combo.currentData()
            desc = personalities.PERSONALITIES.get(pkey, ("", ""))[1]
            self.personality_desc.setText(f"{desc} Historical names are style inspirations.")
            show_custom_book = self.book_mode_combo.currentData() == "custom"
            self.personality_form.setRowVisible(self.custom_book_row, show_custom_book)

        # Strength limits: max_elo + 1 represents Full strength
        loaded = self.game.engine_manager.engine
        limits = None
        if loaded is not None and path == self.game.engine_manager.path:
            limits = loaded.strength_range()
        if limits is None:
            limits = _DEFAULT_RANGES.get(family, (500, 3190))

        self._current_elo_range = limits
        slider_max = limits[1] + 1

        if new_key in self._per_engine_ratings:
            saved_elo = self._per_engine_ratings[new_key]
        else:
            saved_elo = self.game.cfg.get("engine_elo")

        target_val = slider_max if saved_elo is None else max(limits[0], min(limits[1], int(saved_elo)))
        self._active_engine_key = new_key

        self.rating_slider.blockSignals(True)
        self.rating_spin.blockSignals(True)
        self.rating_slider.setRange(limits[0], slider_max)
        self.rating_spin.setRange(limits[0], slider_max)
        self.rating_slider.setValue(target_val)
        self.rating_spin.setValue(target_val)
        self.rating_slider.blockSignals(False)
        self.rating_spin.blockSignals(False)

        has_available_engine = bool(path)
        self.engine_combo.setEnabled(self.side_combo.currentData() != "None")
        self.rating_slider.setEnabled(has_engine)
        self.rating_spin.setEnabled(has_engine)
        self.ranked_checkbox.setEnabled(has_available_engine)
        if not has_available_engine and self.ranked_checkbox.isChecked():
            self.ranked_checkbox.setChecked(False)

        self._update_strength_hint()
        self._sync_clock_visibility()

    # ------------------------------------------------------------------
    # Lichess tab
    # ------------------------------------------------------------------
    def _build_lichess_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setObjectName("ngScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget()
        container.setObjectName("ngScrollContent")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        # Signed-out prompt card
        self.lichess_login_card, login_layout = self._make_card("ngLichessCard", "LICHESS ACCOUNT")
        login_info = QLabel(
            "Sign in with your Lichess account (OAuth2 or Personal Access Token) to challenge players, "
            "play online bots, or use Quick Pairing."
        )
        login_info.setWordWrap(True)
        self.lichess_signin_button = QPushButton("Sign in to Lichess…")
        self.lichess_signin_button.setObjectName("primary")
        self.lichess_signin_button.clicked.connect(self._open_lichess_login)
        login_layout.addWidget(login_info)
        login_layout.addWidget(self.lichess_signin_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.lichess_login_card)

        # Signed-in challenge card
        self.lichess_play_card, play_layout = self._make_card("ngLichessCard", "ONLINE MATCHMAKING")

        acct_row = QHBoxLayout()
        self.lichess_account_label = QLabel("")
        self.lichess_account_label.setObjectName("ngLichessAccountLabel")
        self.lichess_account_label.setWordWrap(True)
        self.lichess_account_btn = QPushButton("Account…")
        self.lichess_account_btn.clicked.connect(self._open_lichess_login)
        acct_row.addWidget(self.lichess_account_label, 1)
        acct_row.addWidget(self.lichess_account_btn)
        play_layout.addLayout(acct_row)

        self.lichess_form = QFormLayout()
        self.lichess_form.setSpacing(8)

        self.lichess_mode_combo = QComboBox()
        self.lichess_mode_combo.setObjectName("ngLichessModeCombo")
        self.lichess_mode_combo.addItem("Challenge a Player / Bot", "player")
        self.lichess_mode_combo.addItem("Quick Pairing (Lobby Seek)", "seek")
        saved_mode = self.game.cfg.get("lichess_challenge_mode", "player")
        if saved_mode in ("player", "seek"):
            self.lichess_mode_combo.setCurrentIndex(self.lichess_mode_combo.findData(saved_mode))

        self.lichess_bot_row = QWidget()
        bot_row_layout = QHBoxLayout(self.lichess_bot_row)
        bot_row_layout.setContentsMargins(0, 0, 0, 0)
        bot_row_layout.setSpacing(6)
        self.lichess_bot_combo = QComboBox()
        self.lichess_bot_combo.setObjectName("ngLichessBotCombo")
        self.lichess_bot_combo.addItem("Select an online bot…", "")
        self.lichess_refresh_bots_btn = QPushButton("Refresh")
        self.lichess_refresh_bots_btn.clicked.connect(self.refresh_online_bots)
        bot_row_layout.addWidget(self.lichess_bot_combo, 1)
        bot_row_layout.addWidget(self.lichess_refresh_bots_btn)

        self.lichess_opponent_edit = QLineEdit(self.game.cfg.get("lichess_opponent", ""))
        self.lichess_opponent_edit.setObjectName("ngLichessOpponentEdit")
        self.lichess_opponent_edit.setPlaceholderText("Lichess username (or pick an online bot above)")

        self.lichess_preset_combo = QComboBox()
        self.lichess_preset_combo.setObjectName("ngLichessPresetCombo")

        self.lichess_minutes_spin = QSpinBox()
        self.lichess_minutes_spin.setRange(1, 180)
        self.lichess_minutes_spin.setSuffix(" min")
        self.lichess_minutes_spin.setValue(int(self.game.cfg.get("lichess_custom_minutes", 10)))

        self.lichess_increment_spin = QSpinBox()
        self.lichess_increment_spin.setRange(0, 180)
        self.lichess_increment_spin.setSuffix(" sec")
        self.lichess_increment_spin.setValue(int(self.game.cfg.get("lichess_custom_increment", 0)))

        self.lichess_color_combo = QComboBox()
        self.lichess_color_combo.setObjectName("ngLichessColorCombo")
        self.lichess_color_combo.addItem("Random", "random")
        self.lichess_color_combo.addItem("White", "white")
        self.lichess_color_combo.addItem("Black", "black")
        saved_color = self.game.cfg.get("lichess_color", "random")
        c_idx = self.lichess_color_combo.findData(saved_color)
        if c_idx >= 0:
            self.lichess_color_combo.setCurrentIndex(c_idx)

        self.lichess_rated_checkbox = ThemedCheckBox(
            "Rated Game (affects Lichess rating)", palette=self._theme_palette()
        )
        self.lichess_rated_checkbox.setObjectName("ngLichessRatedCheckbox")
        self.lichess_rated_checkbox.setChecked(bool(self.game.cfg.get("lichess_rated", False)))

        self.lichess_form.addRow("Mode", self.lichess_mode_combo)
        self.lichess_form.addRow("Online Bots", self.lichess_bot_row)
        self.lichess_form.addRow("Opponent", self.lichess_opponent_edit)
        self.lichess_form.addRow("Time Control", self.lichess_preset_combo)
        self.lichess_form.addRow("Initial Time", self.lichess_minutes_spin)
        self.lichess_form.addRow("Increment", self.lichess_increment_spin)
        self.lichess_form.addRow("Your Side", self.lichess_color_combo)
        self.lichess_form.addRow("Game Type", self.lichess_rated_checkbox)
        play_layout.addLayout(self.lichess_form)

        self.lichess_rule_note = QLabel("")
        self.lichess_rule_note.setObjectName("hint")
        self.lichess_rule_note.setWordWrap(True)
        play_layout.addWidget(self.lichess_rule_note)

        self.lichess_status_label = QLabel("")
        self.lichess_status_label.setObjectName("ngLichessStatus")
        self.lichess_status_label.setWordWrap(True)
        play_layout.addWidget(self.lichess_status_label)
        play_layout.addStretch(1)

        from otb_chess.ui.lichess_dialog import LichessBotDetailsPane

        self.lichess_bot_details_pane = LichessBotDetailsPane(palette=self._theme_palette())
        play_row = QHBoxLayout()
        play_row.setSpacing(12)
        play_row.addWidget(self.lichess_play_card, 3)
        play_row.addWidget(self.lichess_bot_details_pane, 2)
        layout.addLayout(play_row, 1)

        self.lichess_mode_combo.currentIndexChanged.connect(self._update_lichess_mode_fields)
        self.lichess_bot_combo.currentIndexChanged.connect(self._on_lichess_bot_selected)
        self.lichess_opponent_edit.textEdited.connect(self._on_lichess_opponent_text_edited)
        self.lichess_preset_combo.currentTextChanged.connect(self._update_lichess_custom_clock)
        self.lichess_color_combo.currentIndexChanged.connect(self._update_summary)
        self.lichess_rated_checkbox.toggled.connect(self._update_summary)

        self._populate_lichess_presets(self.game.cfg.get("lichess_time_control", "Rapid 10+0"))
        self._update_lichess_mode_fields()

        scroll.setWidget(container)
        return scroll

    def _is_lichess_signed_in(self) -> bool:
        return bool(self.client and (self.client.is_authenticated or self.client.token))

    def _open_lichess_login(self):
        self.owner.open_lichess_login()
        self._refresh_lichess_auth_state()

    def _refresh_lichess_auth_state(self):
        signed_in = self._is_lichess_signed_in()
        self.lichess_login_card.setVisible(not signed_in)
        self.lichess_play_card.setVisible(signed_in)
        self.lichess_bot_details_pane.setVisible(
            signed_in and self.lichess_mode_combo.currentData() == "player"
        )
        if signed_in:
            if self.client.is_authenticated and self.client.account is not None:
                self.lichess_account_label.setText(f"Signed in as {self.client.account.display_name}")
            else:
                self.lichess_account_label.setText("Access token configured")
            if self.tabs.currentIndex() == 1 and self.lichess_mode_combo.currentData() == "player" and not self._bots_loaded_once:
                self.refresh_online_bots()
        self._on_tab_changed(self.tabs.currentIndex())

    def _populate_lichess_presets(self, preferred: str):
        mode = self.lichess_mode_combo.currentData()
        presets = LICHESS_SEEK_PRESETS if mode == "seek" else LICHESS_CHALLENGE_PRESETS
        current = preferred or self.lichess_preset_combo.currentText() or "Rapid 10+0"
        self.lichess_preset_combo.blockSignals(True)
        self.lichess_preset_combo.clear()
        self.lichess_preset_combo.addItems([*presets, "Custom"])
        self.lichess_preset_combo.setCurrentText(current if (current in presets or current == "Custom") else "Rapid 10+0")
        self.lichess_preset_combo.blockSignals(False)
        self._update_lichess_custom_clock()

    def _update_lichess_custom_clock(self):
        is_custom = self.lichess_preset_combo.currentText() == "Custom"
        self.lichess_form.setRowVisible(self.lichess_minutes_spin, is_custom)
        self.lichess_form.setRowVisible(self.lichess_increment_spin, is_custom)
        self._update_summary()

    def _update_lichess_mode_fields(self):
        mode = self.lichess_mode_combo.currentData()
        self._populate_lichess_presets(self.lichess_preset_combo.currentText())
        self.lichess_minutes_spin.setRange(8 if mode == "seek" else 3, 180)
        is_player = mode == "player"
        self.lichess_form.setRowVisible(self.lichess_bot_row, is_player)
        self.lichess_form.setRowVisible(self.lichess_opponent_edit, is_player)
        self.lichess_bot_details_pane.setVisible(self._is_lichess_signed_in() and is_player)
        self.lichess_rule_note.setText(
            "Challenge a Lichess user or online bot (Blitz, Rapid, or Classical)."
            if is_player
            else "Quick Pairing (Lobby Seek) accepts Rapid and Classical time controls (10+0 or slower)."
        )
        if self.tabs.currentIndex() == 1:
            self._on_tab_changed(1)

    def _render_lichess_bot_pane(self, bot: LichessAccount | None, assets: dict[str, bytes] | None = None):
        self._selected_bot = bot
        resolved_assets = assets if assets is not None else (
            self._bot_assets_cache.get(bot.username.lower(), {}) if bot is not None else None
        )
        self.lichess_bot_details_pane.render_bot(
            bot,
            resolved_assets,
            server_url=getattr(self.client, "server_url", "") or "",
        )

    def _request_lichess_bot_assets(self, bot: LichessAccount):
        key = bot.username.lower()
        if key in self._bot_assets_cache:
            self._render_lichess_bot_pane(bot, self._bot_assets_cache[key])
            return

        def worker():
            try:
                enriched_bot, assets = self.client.fetch_bot_details_and_assets(bot)
                try:
                    self.lichess_bot_assets_loaded.emit(bot.username, enriched_bot, assets)
                except RuntimeError:
                    pass
            except Exception:
                try:
                    self.lichess_bot_assets_loaded.emit(bot.username, bot, {})
                except RuntimeError:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    def _on_lichess_bot_assets_loaded(self, username: str, enriched_bot, assets):
        key = (username or "").strip().lower()
        if isinstance(assets, dict):
            self._bot_assets_cache[key] = assets
        if isinstance(enriched_bot, LichessAccount):
            self._bot_by_username[key] = enriched_bot
        if self._selected_bot is not None and self._selected_bot.username.lower() == key:
            target_bot = self._bot_by_username.get(key, self._selected_bot)
            self._render_lichess_bot_pane(target_bot, self._bot_assets_cache.get(key, {}))
            if not self._bot_assets_cache.get(key):
                self.lichess_bot_details_pane.asset_status_label.setText("Lichess Bot Emblem")

    def _on_lichess_bot_selected(self, _index: int = 0):
        username = str(self.lichess_bot_combo.currentData() or "").strip()
        if username:
            self.lichess_opponent_edit.setText(username)
            bot = self._bot_by_username.get(username.lower())
            self.lichess_bot_details_pane.setVisible(
                self._is_lichess_signed_in() and self.lichess_mode_combo.currentData() == "player"
            )
            self._render_lichess_bot_pane(bot)
            if bot is not None:
                self._request_lichess_bot_assets(bot)
        else:
            self._render_lichess_bot_pane(None)

    def _on_lichess_opponent_text_edited(self, text: str):
        typed = (text or "").strip().lower()
        self.lichess_bot_combo.blockSignals(True)
        matched_index = 0
        if typed:
            for idx in range(1, self.lichess_bot_combo.count()):
                data = str(self.lichess_bot_combo.itemData(idx) or "").strip().lower()
                if data == typed:
                    matched_index = idx
                    break
        self.lichess_bot_combo.setCurrentIndex(matched_index)
        self.lichess_bot_combo.blockSignals(False)
        bot = self._bot_by_username.get(typed) if matched_index > 0 else None
        self._render_lichess_bot_pane(bot)
        if bot is not None:
            self._request_lichess_bot_assets(bot)

    def set_online_bots(self, bots: list[LichessAccount]):
        """Populate the online bots dropdown sorted by average rating ascending."""
        def sort_key(bot: LichessAccount):
            ratings = [
                rating for rating in bot.perfs.values()
                if isinstance(rating, (int, float)) and not isinstance(rating, bool)
            ]
            average_rating = sum(ratings) / len(ratings) if ratings else float("inf")
            return average_rating, bot.username.casefold()

        self._online_bots = sorted(bots or [], key=sort_key)
        self._bot_by_username = {b.username.lower(): b for b in self._online_bots}
        self._bots_loaded_once = True
        current_target = self.lichess_opponent_edit.text().strip().lower()
        self.lichess_bot_combo.blockSignals(True)
        self.lichess_bot_combo.clear()
        placeholder = (
            f"Select an online bot ({len(self._online_bots)} online)…"
            if self._online_bots
            else "No online bots available"
        )
        self.lichess_bot_combo.addItem(placeholder, "")
        selected_idx = 0
        for idx, bot in enumerate(self._online_bots, start=1):
            self.lichess_bot_combo.addItem(format_bot_summary(bot), bot.username)
            if current_target and bot.username.lower() == current_target:
                selected_idx = idx
        self.lichess_bot_combo.setCurrentIndex(selected_idx)
        self.lichess_bot_combo.blockSignals(False)
        if selected_idx > 0:
            bot = self._online_bots[selected_idx - 1]
            self._render_lichess_bot_pane(bot)
            self._request_lichess_bot_assets(bot)
        else:
            self._render_lichess_bot_pane(None)

    def refresh_online_bots(self):
        if self._loading_bots or not self._is_lichess_signed_in():
            return
        self._loading_bots = True
        self._bots_loaded_once = True
        self.lichess_refresh_bots_btn.setEnabled(False)
        self.lichess_bot_combo.blockSignals(True)
        if self.lichess_bot_combo.count() == 0:
            self.lichess_bot_combo.addItem("Loading online bots…", "")
        else:
            self.lichess_bot_combo.setItemText(0, "Loading online bots…")
        self.lichess_bot_combo.blockSignals(False)

        def worker():
            try:
                bots = self.client.fetch_online_bots()
                try:
                    self.lichess_bots_loaded.emit(True, bots, "")
                except RuntimeError:
                    pass
            except Exception as exc:
                try:
                    self.lichess_bots_loaded.emit(False, [], str(exc))
                except RuntimeError:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    def _on_lichess_bots_loaded(self, ok: bool, bots, error_message: str):
        self._loading_bots = False
        self.lichess_refresh_bots_btn.setEnabled(not self._busy)
        if ok:
            self.set_online_bots(bots)
        else:
            self.lichess_bot_combo.blockSignals(True)
            self.lichess_bot_combo.clear()
            self.lichess_bot_combo.addItem("Select an online bot (click Refresh)…", "")
            self.lichess_bot_combo.blockSignals(False)
            if error_message and not self._busy:
                self.lichess_status_label.setText(error_message)

    # ------------------------------------------------------------------
    # Tab / Summary / Submission
    # ------------------------------------------------------------------
    def _on_tab_changed(self, index: int):
        if not hasattr(self, "primary_button"):
            return
        if index == 0:
            self.primary_button.setText("Start Game")
            self.primary_button.setEnabled(True)
        else:
            signed_in = self._is_lichess_signed_in()
            self.primary_button.setEnabled(signed_in and not self._busy)
            if signed_in:
                mode = self.lichess_mode_combo.currentData()
                self.primary_button.setText("Send Challenge" if mode == "player" else "Find Opponent (Seek)")
                if mode == "player" and not self._bots_loaded_once:
                    self.refresh_online_bots()
            else:
                self.primary_button.setText("Start Lichess Game")
        self._update_summary()

    def _update_summary(self):
        if not hasattr(self, "summary_label"):
            return
        if self.tabs.currentIndex() == 0:
            side = self.side_combo.currentData()
            if side == "None":
                opp_part = "Pass & Play"
            else:
                eng_name = self.engine_combo.currentText() or "Engine"
                is_rodent = _engine_family_from_path(str(self.engine_combo.currentData() or "")) == "rodent"
                book_part = ""
                if is_rodent:
                    pkey = self.personality_combo.currentData()
                    pname = personalities.PERSONALITIES.get(pkey, ("Rodent", ""))[0].split("—")[0].strip()
                    eng_name = f"Rodent IV ({pname})"
                    if self.book_mode_combo.currentData() == "custom" and str(self.rodent_book_combo.currentData() or "").strip():
                        book_part = f" · Book: {self.rodent_book_combo.currentText()}"
                else:
                    if str(self.opening_book_combo.currentData() or "").strip():
                        book_part = f" · Book: {self.opening_book_combo.currentText()}"
                strength = "Full" if self._is_full_strength() else f"{self.rating_spin.value()} Elo"
                opp_part = f"{eng_name} · {strength} · Engine: {side}{book_part}"
            tc_part = self.time_control_combo.currentText()
            ranked_part = "Rated" if self.ranked_checkbox.isChecked() else "Unrated"
            self.summary_label.setText(f"{opp_part}  ·  {tc_part}  ·  {ranked_part}")
        else:
            if not self._is_lichess_signed_in():
                self.summary_label.setText("Sign in to Lichess to start an online game.")
            else:
                preset = self.lichess_preset_combo.currentText()
                side = self.lichess_color_combo.currentText()
                rated = "Rated" if self.lichess_rated_checkbox.isChecked() else "Casual"
                self.summary_label.setText(f"Lichess  ·  {preset}  ·  Side: {side}  ·  {rated}")

    def _on_primary_clicked(self):
        if self.tabs.currentIndex() == 0:
            self._accept_engine_game()
        else:
            self._start_lichess_game()

    def _accept_engine_game(self):
        g = self.game
        if (g.engine_manager.thinking or g.engine_loading
                or g.engine_load_result is not None or getattr(self.owner, "bookmark_pending", None) is not None):
            QMessageBox.information(self, "Engine busy", "Wait for the current engine operation to finish.")
            return

        side_choice = self.side_combo.currentData()
        engine_path = str(self.engine_combo.currentData() or "").strip()
        is_rodent = _engine_family_from_path(engine_path) == "rodent"
        selected_opening_book = ""
        rodent_custom_book = str(self.rodent_book_combo.currentData() or self.custom_book_edit.text()).strip()
        if side_choice != "None":
            if not engine_path:
                QMessageBox.warning(self, "Engine required", "Select an available engine or choose Pass & Play.")
                return
            trusted, reason = is_trusted_engine_path(engine_path)
            if not trusted:
                QMessageBox.warning(self, "Engine unavailable", reason)
                return
            if is_rodent:
                try:
                    personalities.profile_settings(
                        self.personality_combo.currentData(),
                        self.book_mode_combo.currentData(),
                        rodent_custom_book,
                    )
                except ValueError as exc:
                    QMessageBox.warning(self, "Rodent IV unavailable", str(exc))
                    return
                if self.book_mode_combo.currentData() == "custom":
                    selected_opening_book = rodent_custom_book
            else:
                selected_opening_book = str(self.opening_book_combo.currentData() or "").strip()
                if selected_opening_book and not Path(selected_opening_book).is_file():
                    QMessageBox.warning(
                        self,
                        "Opening book unavailable",
                        f"File not found: {selected_opening_book}",
                    )
                    return

        resolved_side = (
            random.choice(["White", "Black"]) if side_choice == "Random" else side_choice
        )
        is_full = self._is_full_strength()
        if self._active_engine_key:
            self._per_engine_ratings[self._active_engine_key] = None if is_full else self.rating_spin.value()
        self.engine_launch_config = {
            "engine_path": engine_path,
            "engine_family": _engine_family_from_path(engine_path),
            "engine_side": resolved_side,
            "engine_side_choice": side_choice,
            "strength_mode": "full" if is_full else "elo",
            "elo": None if is_full else self.rating_spin.value(),
            "rating": self._current_elo_range[1] if is_full else self.rating_spin.value(),
            "per_engine_ratings": dict(self._per_engine_ratings),
            "personality": self.personality_combo.currentData(),
            "book_mode": self.book_mode_combo.currentData(),
            "custom_book": rodent_custom_book,
            "opening_book": selected_opening_book,
            "time_control": self.time_control_combo.currentText(),
            "custom_initial": float(self.custom_initial_spin.value()),
            "custom_increment": float(self.custom_increment_spin.value()),
            "clock_mode": self.clock_mode_combo.currentData(),
            "ranked": bool(self.ranked_checkbox.isChecked()) and resolved_side != "None" and bool(engine_path),
        }
        self.accept()

    def _current_lichess_options(self) -> LichessChallengeOptions:
        opponent = self.lichess_opponent_edit.text().strip() or str(self.lichess_bot_combo.currentData() or "").strip()
        return LichessChallengeOptions(
            mode=self.lichess_mode_combo.currentData(),
            preset=self.lichess_preset_combo.currentText(),
            custom_minutes=self.lichess_minutes_spin.value(),
            custom_increment=self.lichess_increment_spin.value(),
            color=self.lichess_color_combo.currentData(),
            rated=bool(self.lichess_rated_checkbox.isChecked()),
            opponent_username=opponent,
        )

    def _set_lichess_busy(self, busy: bool, status_text: str = ""):
        self._busy = busy
        for w in (
            self.lichess_mode_combo, self.lichess_bot_combo, self.lichess_refresh_bots_btn,
            self.lichess_opponent_edit, self.lichess_preset_combo,
            self.lichess_minutes_spin, self.lichess_increment_spin,
            self.lichess_color_combo, self.lichess_rated_checkbox,
            self.primary_button,
        ):
            w.setEnabled(not busy)
        self.tabs.tabBar().setEnabled(not busy)
        self.cancel_button.setText("Cancel" if busy else "Close")
        if status_text:
            self.lichess_status_label.setText(status_text)

    def _start_lichess_game(self):
        if not self._is_lichess_signed_in():
            self._open_lichess_login()
            return
        try:
            options = self._current_lichess_options()
            options.to_challenge_payload()
        except ValueError as exc:
            QMessageBox.warning(self, "Lichess Challenge", str(exc))
            return

        self.game.cfg.update(
            lichess_challenge_mode=options.mode,
            lichess_time_control=options.preset,
            lichess_custom_minutes=options.custom_minutes,
            lichess_custom_increment=options.custom_increment,
            lichess_color=options.color,
            lichess_rated=options.rated,
            lichess_opponent=options.opponent_username,
        )
        self.game.persist()
        self._pending_challenge_id = ""
        self._set_lichess_busy(
            True,
            f"Challenging {options.opponent_username} ({options.preset})…"
            if options.mode == "player"
            else f"Searching Lichess lobby for {options.preset} opponent…",
        )

        def worker():
            try:
                if options.mode == "seek":
                    game_id = self.client.start_seek(options)
                    if not game_id:
                        self.lichess_operation_finished.emit(False, "", "Lobby seek cancelled.")
                        return
                    self.lichess_operation_finished.emit(
                        True, game_id, f"Matched on Lichess ({options.preset}, ID: {game_id})."
                    )
                    return

                result = self.client.create_challenge(options)
                cid = result.get("challenge_id", "")
                self._pending_challenge_id = cid
                for event in self.client.iter_incoming_events():
                    etype = event.get("type")
                    if etype == "gameStart":
                        game_obj = event.get("game") or {}
                        gid = str(game_obj.get("gameId") or game_obj.get("id") or "").strip()
                        if not cid or gid == cid:
                            self._pending_challenge_id = ""
                            self.lichess_operation_finished.emit(
                                True, gid, f"Challenge accepted by {options.opponent_username} (ID: {gid})."
                            )
                            return
                    elif etype in ("challengeDeclined", "challengeCanceled"):
                        obj = event.get("challenge") or {}
                        if not cid or str(obj.get("id") or "") == cid:
                            self._pending_challenge_id = ""
                            msg = (
                                f"Challenge to {options.opponent_username} was declined."
                                if etype == "challengeDeclined"
                                else "Challenge cancelled."
                            )
                            self.lichess_operation_finished.emit(False, "", msg)
                            return
                self.lichess_operation_finished.emit(False, "", "Challenge cancelled.")
            except Exception as exc:
                self._pending_challenge_id = ""
                self.lichess_operation_finished.emit(False, "", str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_lichess_operation_finished(self, ok: bool, game_id: str, message: str):
        self._set_lichess_busy(False, message)
        if ok and game_id:
            self.started_game_id = game_id
            self.owner.on_lichess_game_matched(game_id, self._current_lichess_options(), message)
            self.accept()

    def reject(self):
        if self._busy:
            cid = self._pending_challenge_id
            self._pending_challenge_id = ""
            if self.client is not None:
                self.client.cancel_seek()
                self.client.stop_event_stream()
                if cid:
                    threading.Thread(
                        target=lambda: self.client.cancel_challenge(cid),
                        daemon=True,
                    ).start()
            self._set_lichess_busy(False, "Cancelled.")
            return
        super().reject()
