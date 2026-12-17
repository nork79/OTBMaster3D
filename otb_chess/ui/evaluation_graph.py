"""A lightweight, clickable Stockfish evaluation history chart."""
import math

from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QVBoxLayout, QLabel, QWidget

from otb_chess.core.evaluation import evaluate_position
from otb_chess.chess_backend import rules as chess
from otb_chess.chess_backend import notation
from otb_chess.chess_backend.position import ChessPosition


def _format_score(score):
    if score.mate is not None:
        return f"Mate {score.mate:+d}"
    return f"{score.centipawns / 100:+.2f}"


def _score_pawns(score):
    if score.centipawns is not None:
        return score.centipawns / 100
    return math.inf if score.mate > 0 else -math.inf


def _parse_bar_evaluation(text: str) -> tuple[float, str]:
    clean = (text or "").strip()
    if not clean or clean == "—":
        return 0.5, ""
    if clean.startswith("Mate "):
        try:
            mate = int(clean.removeprefix("Mate ").strip())
        except ValueError:
            return 0.5, clean
        return (1.0 if mate > 0 else 0.0), f"M{abs(mate)}"
    lower = clean.lower()
    if "white wins" in lower or clean.endswith("1-0"):
        return 1.0, "1-0"
    if "black wins" in lower or clean.endswith("0-1"):
        return 0.0, "0-1"
    if "draw" in lower or "stalemate" in lower or clean.endswith("1/2-1/2"):
        return 0.5, "½-½"
    try:
        pawns = float(clean)
    except ValueError:
        return 0.5, clean
    ratio = 1.0 / (1.0 + math.exp(-0.4 * pawns))
    return max(0.03, min(0.97, ratio)), clean


class EvaluationBar(QWidget):
    """Modern vertical evaluation bar with rounded track and unclipped floating score pill."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evaluationBar")
        self.setFixedWidth(44)
        self.setMinimumHeight(180)
        self.score_text = ""
        self.badge_text = ""
        self.white_ratio = 0.5
        self.facing = "white"
        self.setAccessibleName("Vertical position evaluation bar")
        self.setToolTip("Stockfish searches each new position for two seconds. Positive values favour White.")

    def set_facing(self, facing: str):
        normalized = "black" if facing == "black" else "white"
        if normalized != self.facing:
            self.facing = normalized
            self.update()

    def set_evaluation(self, text: str, tooltip: str = "", *, facing: str | None = None):
        clean_text = (text or "").strip()
        ratio, badge = _parse_bar_evaluation(clean_text)
        changed = (
            clean_text != self.score_text
            or badge != self.badge_text
            or abs(ratio - self.white_ratio) > 1e-6
        )
        self.score_text = clean_text
        self.badge_text = badge
        self.white_ratio = ratio
        if facing is not None:
            norm_facing = "black" if facing == "black" else "white"
            if norm_facing != self.facing:
                self.facing = norm_facing
                changed = True
        if tooltip and tooltip != self.toolTip():
            self.setToolTip(tooltip)
        if changed:
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        margin_y = 8.0
        track_w = 14.0
        track_x = (self.width() - track_w) / 2.0
        track_h = max(24.0, self.height() - 2.0 * margin_y)
        track = QRectF(track_x, margin_y, track_w, track_h)
        radius = track_w / 2.0

        white_color = QColor("#edeae5")
        black_color = QColor("#232730")
        border_color = QColor("#414b5b")

        clip_path = QPainterPath()
        clip_path.addRoundedRect(track, radius, radius)

        painter.save()
        painter.setClipPath(clip_path)
        if self.facing == "white":
            split_y = track.top() + track.height() * (1.0 - self.white_ratio)
            painter.fillRect(QRectF(track.left(), track.top(), track.width(), split_y - track.top()), black_color)
            painter.fillRect(QRectF(track.left(), split_y, track.width(), track.bottom() - split_y), white_color)
        else:
            split_y = track.top() + track.height() * self.white_ratio
            painter.fillRect(QRectF(track.left(), track.top(), track.width(), split_y - track.top()), white_color)
            painter.fillRect(QRectF(track.left(), split_y, track.width(), track.bottom() - split_y), black_color)

        # Center 0.00 reference tick
        mid_y = track.center().y()
        painter.setPen(QPen(QColor(213, 148, 74, 190), 1.4))
        painter.drawLine(QPointF(track.left(), mid_y), QPointF(track.right(), mid_y))
        painter.restore()

        painter.setPen(QPen(border_color, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(clip_path)

        if self.badge_text:
            pill_w = max(32.0, self.width() - 4.0)
            pill_h = 20.0
            pill_x = (self.width() - pill_w) / 2.0
            pill_y = max(track.top() + 2.0, min(track.bottom() - pill_h - 2.0, split_y - pill_h / 2.0))
            pill_rect = QRectF(pill_x, pill_y, pill_w, pill_h)

            white_advantage = self.white_ratio >= 0.5
            pill_bg = QColor("#f3f1ed") if white_advantage else QColor("#232730")
            pill_fg = QColor("#171b22") if white_advantage else QColor("#f3f1ed")
            pill_border = QColor("#b8b2a6") if white_advantage else QColor("#596578")

            pill_path = QPainterPath()
            pill_path.addRoundedRect(pill_rect, 6.0, 6.0)
            painter.fillPath(pill_path, pill_bg)
            painter.setPen(QPen(pill_border, 1.0))
            painter.drawPath(pill_path)

            font = QFont(self.font())
            font.setBold(True)
            pt = 7.5
            font.setPointSizeF(pt)
            painter.setFont(font)
            while pt > 5.5 and painter.fontMetrics().horizontalAdvance(self.badge_text) > pill_w - 6.0:
                pt -= 0.5
                font.setPointSizeF(pt)
                painter.setFont(font)
            painter.setPen(pill_fg)
            painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, self.badge_text)


class EvaluationChart(QWidget):
    selected = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values = []
        self.current = 0
        self.setMinimumSize(220, 160)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName('Stockfish evaluation by move; click to review a position')

    def plot_rect(self):
        return QRectF(36, 14, max(1, self.width() - 48), max(1, self.height() - 42))

    def point(self, index, value, limit):
        rect = self.plot_rect()
        return QPointF(rect.left() + rect.width() * index / max(1, len(self.values) - 1),
                       rect.center().y() - rect.height() * 0.5 * value / limit)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.values:
            rect = self.plot_rect()
            fraction = max(0, min(1, (event.position().x() - rect.left()) / rect.width()))
            self.selected.emit(round(fraction * (len(self.values) - 1)))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.plot_rect()
        ink = self.palette().text().color()
        grid = QColor(ink)
        grid.setAlpha(45)
        axis_font = QFont(self.font())
        axis_font.setPointSizeF(8.0)
        painter.setFont(axis_font)
        finite = [abs(value) for value in self.values if math.isfinite(value)]
        limit = max(1, math.ceil(max(finite, default=0)))
        for value in (-limit, 0, limit):
            y = self.point(0, value, limit).y()
            pen = QPen(QColor(213, 148, 74, 120) if value == 0 else grid, 1.0)
            if value == 0:
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            painter.setPen(ink)
            painter.drawText(QRectF(0, y - 9, 30, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f'{value:+.0f}')
        painter.drawText(QRectF(rect.left(), rect.bottom() + 6, 60, 18), 'Start')
        painter.drawText(QRectF(rect.right() - 90, rect.bottom() + 6, 90, 18),
                         Qt.AlignmentFlag.AlignRight, f'{max(0, len(self.values) - 1)} plies')
        if not self.values:
            return
        points = [self.point(i, max(-limit, min(limit, v)), limit) for i, v in enumerate(self.values)]
        zero_y = rect.center().y()
        curve = QPainterPath()
        curve.moveTo(points[0])
        for point in points[1:]:
            curve.lineTo(point)

        # Subtle area fill relative to the 0.00 midline
        area = QPainterPath(curve)
        area.lineTo(QPointF(points[-1].x(), zero_y))
        area.lineTo(QPointF(points[0].x(), zero_y))
        area.closeSubpath()
        painter.save()
        painter.setClipRect(QRectF(rect.left(), rect.top(), rect.width(), zero_y - rect.top()))
        painter.fillPath(area, QColor(232, 234, 240, 58))
        painter.restore()
        painter.save()
        painter.setClipRect(QRectF(rect.left(), zero_y, rect.width(), rect.bottom() - zero_y))
        painter.fillPath(area, QColor(17, 23, 32, 110))
        painter.restore()

        painter.setPen(QPen(QColor('#e5a65c'), 2.0))
        painter.drawPath(curve)
        point = points[min(self.current, len(points) - 1)]
        painter.setPen(QPen(QColor('#e5a65c'), 1.1, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(point.x(), rect.top()), QPointF(point.x(), rect.bottom()))
        painter.setBrush(QColor('#e5a65c'))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(point, 4.0, 4.0)


class EvaluationGraph(QWidget):
    """Docked Evaluation Graph tab panel (clickable move-by-move Stockfish advantage chart)."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setObjectName('evaluationGraphPanel')
        self.signature = None
        self._scores_version = -1
        self._static_entries = []
        self._last_display_state = None
        self.labels = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        subtitle = QLabel('Stockfish evaluation · pawns (+ favours White)')
        subtitle.setObjectName('hint')
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)
        self.chart = EvaluationChart(self)
        layout.addWidget(self.chart, 1)
        self.position_label = QLabel()
        self.position_label.setWordWrap(True)
        layout.addWidget(self.position_label)
        tip = QLabel('Click anywhere on the graph to jump to that move.')
        tip.setObjectName('hint')
        tip.setWordWrap(True)
        layout.addWidget(tip)
        self.chart.selected.connect(self.select_ply)
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.refresh)
        self.refresh()

    def close(self):
        self.timer.stop()
        tabs = getattr(self.owner, 'sidebar_tabs', None)
        if tabs is not None and tabs.currentWidget() is self:
            tabs.setCurrentIndex(0)
        return super().close()

    def showEvent(self, event):
        self.refresh()
        self.timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def refresh(self):
        history = self.owner.game.history_board()
        is_hustler = bool(getattr(history, "hustler_mode", False))
        hist_ver = getattr(history, "_version", None)
        if hist_ver is not None and getattr(self, "_sig_cache_key", None) == (id(history), hist_ver, is_hustler):
            signature = self._sig_cache_value
        else:
            root_fen = history.root_fen() if hasattr(history, "root_fen") else history.root().fen()
            moves = history.moves_tuple if hasattr(history, "moves_tuple") else history.move_stack
            signature = (root_fen, tuple(move.uci() for move in moves), is_hustler)
            if hist_ver is not None:
                self._sig_cache_key = (id(history), hist_ver, is_hustler)
                self._sig_cache_value = signature
        scores_cache = getattr(self.owner, "_stockfish_scores", {})
        scores_version = getattr(self.owner, "_stockfish_scores_version", 0)
        if signature != self.signature:
            root_fen = signature[0]
            moves = history.moves_tuple if hasattr(history, "moves_tuple") else history.move_stack
            pos = ChessPosition(root_fen, hustler_mode=is_hustler)
            static_entries = []
            move_label = 'Starting position'
            for index in range(len(moves) + 1):
                board = pos.legacy_board
                static_eval = evaluate_position(board)
                key = (root_fen, pos.moves)
                static_entries.append((key, move_label, static_eval, board.turn))
                if index < len(moves):
                    move = moves[index]
                    move_label = f'{board.fullmove_number}{"." if board.turn == chess.WHITE else "..."} {notation.san(board.fen(), chess.owned_move(move), hustler_mode=is_hustler)}'
                    pos.apply(chess.owned_move(move))
            self._static_entries = static_entries
            self.signature = signature
            self._scores_version = -1
        if scores_version != self._scores_version:
            values, labels = [], []
            has_uncached = False
            for key, move_label, static_eval, board_turn in self._static_entries:
                cached = scores_cache.get(key)
                if static_eval.result:
                    values.append(
                        static_eval.centipawns / 100
                        if static_eval.centipawns is not None
                        else (-math.inf if board_turn == chess.WHITE else math.inf)
                    )
                    score_text = static_eval.text
                elif cached is not None:
                    score = cached[0]
                    values.append(_score_pawns(score))
                    score_text = _format_score(score)
                else:
                    has_uncached = True
                    values.append(static_eval.centipawns / 100)
                    score_text = static_eval.text
                labels.append(f'{move_label}  ·  {score_text}')
            self.chart.values, self.labels = values, labels
            self._scores_version = scores_version
            if has_uncached:
                request_fn = getattr(self.owner, "request_game_evaluation", None)
                if callable(request_fn):
                    request_fn()
        hist_moves = self.owner.game.history_position().moves
        cur_moves = self.owner.game.position.moves
        common = 0
        while common < len(cur_moves) and common < len(hist_moves) and cur_moves[common] == hist_moves[common]:
            common += 1
        current_ply = min(common, max(0, len(self.labels) - 1))
        display_state = (signature, scores_version, current_ply)
        if display_state == self._last_display_state:
            return
        self._last_display_state = display_state
        self.chart.current = current_ply
        self.position_label.setText(self.labels[current_ply])
        self.chart.update()

    def select_ply(self, ply):
        game = self.owner.game
        # Refresh first in case the game changed since the last timer event.
        self.refresh()
        if not 0 <= ply < len(self.chart.values):
            return
        if game.game_started and not game.game_over and not game.clock_paused:
            game.update_clock()
            game.stop_clock()
        if game.navigate_to_ply(ply):
            game.move_animation = None
            self.owner.refresh_moves()
            self.owner.board_widget.update()
        self.refresh()
