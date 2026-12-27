# Copyright (C) 2026 nork79
# SPDX-License-Identifier: LicenseRef-OTBMaster3D-Proprietary
"""Docked Game Review panel showing Option B accuracy rings, pure game rating, and key moments."""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from otb_chess.core.game_summary import GameSummary
from otb_chess.core.move_classification import (
    BEST,
    BLUNDER,
    BOOK,
    BRILLIANT,
    GREAT,
    INACCURACY,
    MISS,
    MISTAKE,
)
from otb_chess.ui.desktop_widgets import install_no_etch_style
from otb_chess.ui.interface_themes import THEMES


def _contrast_text_color(hex_color: str) -> str:
    color = QColor(hex_color)
    luminance = (0.2126 * color.redF()) + (0.7152 * color.greenF()) + (0.0722 * color.blueF())
    return "#161a20" if luminance > 0.52 else "#ffffff"


class AccuracyRing(QWidget):
    """Circular accuracy percentage ring painted with the active theme palette."""

    def __init__(self, owner, is_white: bool, parent=None):
        super().__init__(parent)
        self.owner = owner
        self.is_white = bool(is_white)
        self._accuracy: float | None = None
        self.setFixedSize(72, 72)

    def set_accuracy(self, accuracy: float | None):
        self._accuracy = None if accuracy is None else max(0.0, min(100.0, float(accuracy)))
        self.update()

    def paintEvent(self, _event):
        palette = THEMES.get(getattr(self.owner, "interface_theme", "Blue"), THEMES["Blue"])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        pen_w = 5.5
        margin = pen_w / 2.0 + 3.0
        ring_rect = QRectF(margin, margin, self.width() - 2.0 * margin, self.height() - 2.0 * margin)

        # Recessed track
        track_pen = QPen(QColor(palette["divider"]), pen_w)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(ring_rect)

        # Progress arc starting at 12 o'clock clockwise
        if self._accuracy is not None and self._accuracy > 0.0:
            arc_color = palette["accent"] if self.is_white else palette["muted"]
            arc_pen = QPen(QColor(arc_color), pen_w)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(arc_pen)
            span_angle = int(round(-360.0 * 16.0 * (self._accuracy / 100.0)))
            painter.drawArc(ring_rect, 90 * 16, span_angle)

        # Center percentage readout
        label = "—" if self._accuracy is None else f"{self._accuracy:.1f}%"
        font = QFont("Segoe UI", 10, QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor(palette["text"]))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, label)
        painter.end()


class _DualPhaseBar(QWidget):
    """Dual horizontal bars comparing White and Black accuracy in a single game phase."""

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner
        self._white: float | None = None
        self._black: float | None = None
        self.setFixedHeight(10)
        self.setMinimumWidth(68)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_values(self, white_acc: float | None, black_acc: float | None):
        self._white = white_acc
        self._black = black_acc
        self.update()

    def paintEvent(self, _event):
        palette = THEMES.get(getattr(self.owner, "interface_theme", "Blue"), THEMES["Blue"])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        gap = 3.0
        half_w = max(12.0, (w - gap) / 2.0)
        bar_h = 4.0
        y = (h - bar_h) / 2.0

        track_color = QColor(palette["input"])
        white_fill = QColor(palette["accent"])
        black_fill = QColor(palette["muted"])

        # Left half: White grows left -> right
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_color)
        painter.drawRoundedRect(QRectF(0.0, y, half_w, bar_h), 2.0, 2.0)
        if self._white is not None and self._white > 0.0:
            fw = max(bar_h, half_w * max(0.0, min(1.0, self._white / 100.0)))
            painter.setBrush(white_fill)
            painter.drawRoundedRect(QRectF(0.0, y, fw, bar_h), 2.0, 2.0)

        # Right half: Black grows left -> right
        right_x = half_w + gap
        painter.setBrush(track_color)
        painter.drawRoundedRect(QRectF(right_x, y, half_w, bar_h), 2.0, 2.0)
        if self._black is not None and self._black > 0.0:
            fw = max(bar_h, half_w * max(0.0, min(1.0, self._black / 100.0)))
            painter.setBrush(black_fill)
            painter.drawRoundedRect(QRectF(right_x, y, fw, bar_h), 2.0, 2.0)

        painter.end()


class PhaseAccuracyRow(QWidget):
    """Single row displaying Opening / Middlegame / Endgame accuracy for both sides."""

    def __init__(self, label_text: str, owner, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 1, 0, 1)
        layout.setSpacing(6)

        self.name_label = QLabel(label_text)
        self.name_label.setObjectName("hint")
        self.name_label.setFixedWidth(68)

        self.white_label = QLabel("—")
        self.white_label.setFixedWidth(34)
        self.white_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.white_label.setStyleSheet("font-size: 11px; font-weight: 600;")

        self.bars = _DualPhaseBar(owner, self)

        self.black_label = QLabel("—")
        self.black_label.setObjectName("hint")
        self.black_label.setFixedWidth(34)
        self.black_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.black_label.setStyleSheet("font-size: 11px; font-weight: 600;")

        layout.addWidget(self.name_label)
        layout.addWidget(self.white_label)
        layout.addWidget(self.bars, 1)
        layout.addWidget(self.black_label)

    def set_values(self, white_acc: float | None, black_acc: float | None):
        self.white_label.setText("—" if white_acc is None else f"{white_acc:.0f}%")
        self.black_label.setText("—" if black_acc is None else f"{black_acc:.0f}%")
        self.bars.set_values(white_acc, black_acc)


class GameReviewPanel(QWidget):
    """Docked Game Review report inside the right sidebar (Option B)."""

    _QUALITY_ROWS = (
        (BRILLIANT, "brilliant"),
        (GREAT, "great"),
        (BEST, "best"),
        (BOOK, "book"),
        (INACCURACY, "inaccuracies"),
        (MISTAKE, "mistakes"),
        (MISS, "misses"),
        (BLUNDER, "blunders"),
    )

    def __init__(self, owner):
        super().__init__(owner)
        install_no_etch_style()
        self.owner = owner
        self.setObjectName("gameReviewPanel")
        self._summary: GameSummary | None = None
        self._key_moment_cursor = 0
        self._symbol_cursors: dict[str, int] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.stack = QStackedWidget(self)
        root.addWidget(self.stack, 1)

        # Page 0: empty / loading prompt
        empty_page = QWidget()
        empty_layout = QVBoxLayout(empty_page)
        empty_layout.setContentsMargins(14, 18, 14, 14)
        empty_layout.setSpacing(10)
        empty_title = QLabel("Game Review")
        empty_title.setObjectName("section")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty_title)
        self.empty_status = QLabel(
            "Finish a game (or click Review Current Game) to compute Accuracy %, "
            "pure performance Game Rating, and key moments."
        )
        self.empty_status.setObjectName("hint")
        self.empty_status.setWordWrap(True)
        self.empty_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_status)
        self.progress_bar = QProgressBar(empty_page)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        empty_layout.addWidget(self.progress_bar)
        self.review_now_button = QPushButton("Review Current Game")
        self.review_now_button.setObjectName("primary")
        self.review_now_button.setFixedHeight(32)
        self.review_now_button.clicked.connect(lambda *_: self.owner.start_manual_game_review())
        empty_layout.addWidget(self.review_now_button)
        empty_layout.addStretch(1)
        self.stack.addWidget(empty_page)

        # Page 1: full scrollable Game Review report
        report_page = QWidget()
        report_outer = QVBoxLayout(report_page)
        report_outer.setContentsMargins(6, 6, 6, 6)
        report_outer.setSpacing(6)

        self.live_progress_widget = QWidget(report_page)
        live_progress_layout = QVBoxLayout(self.live_progress_widget)
        live_progress_layout.setContentsMargins(2, 0, 2, 2)
        live_progress_layout.setSpacing(3)
        self.live_progress_label = QLabel("Analysing with Stockfish…")
        self.live_progress_label.setObjectName("hint")
        self.live_progress_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        live_progress_layout.addWidget(self.live_progress_label)
        self.live_progress_bar = QProgressBar(self.live_progress_widget)
        self.live_progress_bar.setTextVisible(False)
        self.live_progress_bar.setFixedHeight(6)
        self.live_progress_bar.setRange(0, 100)
        self.live_progress_bar.setValue(0)
        live_progress_layout.addWidget(self.live_progress_bar)
        self.live_progress_widget.setVisible(False)
        report_outer.addWidget(self.live_progress_widget)

        scroll = QScrollArea(report_page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        report_outer.addWidget(scroll, 1)

        body = QWidget()
        body.setObjectName("reviewBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(4, 2, 4, 4)
        body_layout.setSpacing(8)
        scroll.setWidget(body)

        # Top card: White ring + Rating vs Black ring + Rating
        top_card = QFrame()
        top_card.setObjectName("reviewSummaryCard")
        top_card_layout = QVBoxLayout(top_card)
        top_card_layout.setContentsMargins(8, 8, 8, 8)
        top_card_layout.setSpacing(6)

        hdr = QLabel("Game Review")
        hdr.setObjectName("section")
        hdr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top_card_layout.addWidget(hdr)

        rings_row = QHBoxLayout()
        rings_row.setContentsMargins(0, 0, 0, 0)
        rings_row.setSpacing(6)

        # White column
        w_col = QVBoxLayout()
        w_col.setSpacing(4)
        w_tag = QLabel("WHITE")
        w_tag.setObjectName("section")
        w_tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.white_ring = AccuracyRing(owner, is_white=True)
        self.white_rating_label = QLabel("—")
        self.white_rating_label.setObjectName("reviewRatingWhite")
        self.white_rating_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.white_rating_label.setToolTip("Pure performance rating from move accuracy and centipawn loss (independent of player Elo).")
        w_col.addWidget(w_tag, 0, Qt.AlignmentFlag.AlignCenter)
        w_col.addWidget(self.white_ring, 0, Qt.AlignmentFlag.AlignCenter)
        w_col.addWidget(self.white_rating_label, 0, Qt.AlignmentFlag.AlignCenter)

        vs_label = QLabel("vs")
        vs_label.setObjectName("hint")
        vs_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Black column
        b_col = QVBoxLayout()
        b_col.setSpacing(4)
        b_tag = QLabel("BLACK")
        b_tag.setObjectName("section")
        b_tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.black_ring = AccuracyRing(owner, is_white=False)
        self.black_rating_label = QLabel("—")
        self.black_rating_label.setObjectName("reviewRatingBlack")
        self.black_rating_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.black_rating_label.setToolTip("Pure performance rating from move accuracy and centipawn loss (independent of player Elo).")
        b_col.addWidget(b_tag, 0, Qt.AlignmentFlag.AlignCenter)
        b_col.addWidget(self.black_ring, 0, Qt.AlignmentFlag.AlignCenter)
        b_col.addWidget(self.black_rating_label, 0, Qt.AlignmentFlag.AlignCenter)

        rings_row.addLayout(w_col, 1)
        rings_row.addWidget(vs_label, 0)
        rings_row.addLayout(b_col, 1)
        top_card_layout.addLayout(rings_row)
        body_layout.addWidget(top_card)

        # Phase accuracy breakdown
        phase_hdr = QLabel("Phase Accuracy")
        phase_hdr.setObjectName("section")
        phase_hdr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body_layout.addWidget(phase_hdr)

        phase_box = QVBoxLayout()
        phase_box.setContentsMargins(2, 0, 2, 0)
        phase_box.setSpacing(3)
        self.opening_row = PhaseAccuracyRow("Opening", owner)
        self.middlegame_row = PhaseAccuracyRow("Middlegame", owner)
        self.endgame_row = PhaseAccuracyRow("Endgame", owner)
        for row_widget in (self.opening_row, self.middlegame_row, self.endgame_row):
            phase_box.addWidget(row_widget)
        body_layout.addLayout(phase_box)

        # Move quality rows (clickable to jump to instances of that classification)
        self.quality_rows: dict[str, tuple[QPushButton, QLabel, QLabel]] = {}
        quality_box = QVBoxLayout()
        quality_box.setContentsMargins(0, 2, 0, 2)
        quality_box.setSpacing(2)
        for cls, attr in self._QUALITY_ROWS:
            row_btn = QPushButton()
            row_btn.setObjectName("reviewRowButton")
            row_btn.setFixedHeight(24)
            row_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            row_btn.setToolTip(f"Click to jump to a {cls.label.lower()} move")
            row_layout = QHBoxLayout(row_btn)
            row_layout.setContentsMargins(6, 1, 6, 1)
            row_layout.setSpacing(6)

            w_count = QLabel("0")
            w_count.setFixedWidth(28)
            w_count.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            w_count.setStyleSheet("font-size: 12px; font-weight: 700;")

            badge_group = QWidget()
            badge_group.setFixedWidth(112)
            badge_layout = QHBoxLayout(badge_group)
            badge_layout.setContentsMargins(0, 0, 0, 0)
            badge_layout.setSpacing(7)

            pill = QLabel(cls.symbol)
            pill.setFixedSize(26, 18)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            fg = _contrast_text_color(cls.color)
            pill.setStyleSheet(
                f"background: {cls.color}; color: {fg}; border-radius: 9px; "
                "font-size: 10px; font-weight: 800; padding: 0px;"
            )

            name_lbl = QLabel(cls.label)
            name_lbl.setStyleSheet("font-size: 12px; font-weight: 600;")

            badge_layout.addWidget(pill)
            badge_layout.addWidget(name_lbl, 1)

            b_count = QLabel("0")
            b_count.setFixedWidth(28)
            b_count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            b_count.setStyleSheet("font-size: 12px; font-weight: 700;")

            row_layout.addWidget(w_count)
            row_layout.addStretch(1)
            row_layout.addWidget(badge_group)
            row_layout.addStretch(1)
            row_layout.addWidget(b_count)

            symbol = cls.symbol
            row_btn.clicked.connect(lambda *_, s=symbol: self._jump_to_symbol(s))
            quality_box.addWidget(row_btn)
            self.quality_rows[attr] = (row_btn, w_count, b_count)
        body_layout.addLayout(quality_box)

        self.acpl_label = QLabel("Avg centipawn loss: — vs —")
        self.acpl_label.setObjectName("hint")
        self.acpl_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.acpl_label.setToolTip(
            "Unweighted average centipawn loss across all moves (evaluations clamped to ±10.00)."
        )
        body_layout.addWidget(self.acpl_label)
        body_layout.addStretch(1)

        self.next_moment_button = QPushButton("Next key moment →")
        self.next_moment_button.setObjectName("reviewActionButton")
        self.next_moment_button.setFixedHeight(32)
        self.next_moment_button.clicked.connect(lambda *_: self.next_key_moment())
        report_outer.addWidget(self.next_moment_button)

        self.stack.addWidget(report_page)
        self.set_summary(None, evaluating=False, has_moves=False, online_active=False)

    def sizeHint(self):
        return QSize(280, 420)

    def close(self):
        tabs = getattr(self.owner, "sidebar_tabs", None)
        if tabs is not None and tabs.currentWidget() is self:
            tabs.setCurrentIndex(0)
        return super().close()

    def refresh_theme(self):
        self.white_ring.update()
        self.black_ring.update()
        for row_widget in (self.opening_row, self.middlegame_row, self.endgame_row):
            row_widget.bars.update()

    def set_summary(
        self,
        summary: GameSummary | None,
        *,
        evaluating: bool = False,
        has_moves: bool = False,
        online_active: bool = False,
        progress: tuple[int, int] | None = None,
    ):
        state_key = (id(summary), bool(evaluating), bool(has_moves), bool(online_active), progress)
        if getattr(self, "_last_render_state", None) == state_key:
            return
        self._last_render_state = state_key
        self._summary = summary
        if summary is None:
            self._key_moment_cursor = 0
            self._symbol_cursors.clear()
            self.live_progress_widget.setVisible(False)
            if online_active:
                self.empty_status.setText("Game Review is disabled during live Lichess games.")
                self.progress_bar.setVisible(False)
                self.review_now_button.setVisible(False)
            elif evaluating:
                if progress is not None and progress[1] > 0:
                    done, total = int(progress[0]), int(progress[1])
                    self.progress_bar.setRange(0, total)
                    self.progress_bar.setValue(min(done, total))
                    self.progress_bar.setVisible(True)
                    self.empty_status.setText(
                        f"Analysing game with Stockfish ({done}/{total} positions)… "
                        "Accuracy and Game Rating will appear shortly."
                    )
                else:
                    self.progress_bar.setVisible(False)
                    self.empty_status.setText(
                        "Analysing game with Stockfish… Accuracy and Game Rating will appear shortly."
                    )
                self.review_now_button.setVisible(False)
            elif has_moves:
                self.progress_bar.setVisible(False)
                self.empty_status.setText(
                    "Click below to run a Stockfish review of the current moves without ending the game."
                )
                self.review_now_button.setVisible(True)
            else:
                self.progress_bar.setVisible(False)
                self.empty_status.setText(
                    "Play or open a game to see Accuracy %, Estimated Game Rating, and key moments."
                )
                self.review_now_button.setVisible(False)
            self.stack.setCurrentIndex(0)
            return

        self.progress_bar.setVisible(False)
        if progress is not None and progress[1] > 0 and progress[0] < progress[1]:
            done, total = int(progress[0]), int(progress[1])
            self.live_progress_bar.setRange(0, total)
            self.live_progress_bar.setValue(min(done, total))
            self.live_progress_label.setText(f"Analysing with Stockfish… ({done}/{total})")
            self.live_progress_widget.setVisible(True)
        else:
            self.live_progress_widget.setVisible(False)
        self.stack.setCurrentIndex(1)
        w, b = summary.white, summary.black
        self.white_ring.set_accuracy(w.accuracy if w.evaluated_moves else None)
        self.black_ring.set_accuracy(b.accuracy if b.evaluated_moves else None)
        self.white_rating_label.setText(str(w.estimated_rating) if w.estimated_rating else "—")
        self.black_rating_label.setText(str(b.estimated_rating) if b.estimated_rating else "—")

        self.opening_row.set_values(w.opening_accuracy, b.opening_accuracy)
        self.middlegame_row.set_values(w.middlegame_accuracy, b.middlegame_accuracy)
        self.endgame_row.set_values(w.endgame_accuracy, b.endgame_accuracy)

        for cls, attr in self._QUALITY_ROWS:
            btn, w_lbl, b_lbl = self.quality_rows[attr]
            wc = getattr(w, attr)
            bc = getattr(b, attr)
            w_lbl.setText(str(wc))
            b_lbl.setText(str(bc))
            btn.setEnabled((wc + bc) > 0)

        w_acpl = f"{w.acpl:.0f} cp" if w.evaluated_moves else "—"
        b_acpl = f"{b.acpl:.0f} cp" if b.evaluated_moves else "—"
        self.acpl_label.setText(f"Avg centipawn loss: {w_acpl} vs {b_acpl}")

        has_moments = bool(summary.key_moments)
        self.next_moment_button.setEnabled(has_moments)
        self.next_moment_button.setText(
            f"Next key moment ({len(summary.key_moments)}) →" if has_moments else "No key moments found"
        )

    def _jump_to_symbol(self, symbol: str):
        if self._summary is None:
            return
        plies = sorted(
            set(self._summary.white.plies_by_symbol.get(symbol, ()))
            | set(self._summary.black.plies_by_symbol.get(symbol, ()))
        )
        if not plies:
            return
        idx = self._symbol_cursors.get(symbol, 0) % len(plies)
        self._symbol_cursors[symbol] = (idx + 1) % len(plies)
        self.owner.jump_to_review_ply(plies[idx])

    def next_key_moment(self):
        if self._summary is None or not self._summary.key_moments:
            return
        moments = self._summary.key_moments
        ply = moments[self._key_moment_cursor % len(moments)]
        self._key_moment_cursor = (self._key_moment_cursor + 1) % len(moments)
        self.owner.jump_to_review_ply(ply)
