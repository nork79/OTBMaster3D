# Copyright (C) 2026 nork79
# SPDX-License-Identifier: LicenseRef-OTBMaster3D-Proprietary
"""Frameless square startup splash screen with loading progress (Design 2)."""

import time

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget

from otb_chess.version import __version__


STARTUP_STEPS = (
    (18, "Loading themes & settings…"),
    (42, "Loading 3D boards & piece sets…"),
    (68, "Preparing opening books…"),
    (88, "Initializing Stockfish engine…"),
    (100, "Ready"),
)


def _knight_path(rect: QRectF) -> QPainterPath:
    """Return a sharp geometric right-facing chess knight scaled inside *rect*."""
    sx = rect.width() / 100.0
    sy = rect.height() / 100.0
    ox, oy = rect.left(), rect.top()

    def pt(x: float, y: float) -> QPointF:
        return QPointF(ox + x * sx, oy + y * sy)

    path = QPainterPath()
    # Base plinth
    path.moveTo(pt(18, 92))
    path.lineTo(pt(82, 92))
    path.lineTo(pt(82, 85))
    path.cubicTo(pt(80, 80), pt(74, 78), pt(68, 76))
    path.lineTo(pt(66, 71))
    path.lineTo(pt(72, 71))
    path.cubicTo(pt(72, 66), pt(67, 63), pt(60, 62))
    # Chest curving up into jaw
    path.cubicTo(pt(58, 53), pt(60, 46), pt(65, 42))
    # Underside of muzzle & nostril
    path.cubicTo(pt(71, 43), pt(77, 45), pt(81, 44))
    path.cubicTo(pt(84, 43), pt(85, 39), pt(83, 35))
    # Forehead sweeping up to pointed ear
    path.cubicTo(pt(79, 28), pt(71, 21), pt(62, 16))
    path.lineTo(pt(59, 6))
    path.lineTo(pt(50, 14))
    # Back of head & sweeping mane down left side
    path.cubicTo(pt(36, 17), pt(25, 29), pt(23, 45))
    path.cubicTo(pt(22, 53), pt(26, 58), pt(34, 62))
    path.cubicTo(pt(29, 64), pt(26, 67), pt(26, 71))
    path.lineTo(pt(32, 71))
    path.lineTo(pt(30, 76))
    path.cubicTo(pt(24, 78), pt(18, 81), pt(18, 85))
    path.closeSubpath()
    return path


class SplashScreen(QWidget):
    """Frameless rounded square splash card shown briefly at application launch."""

    SIZE = 400
    RADIUS = 18

    def __init__(self, version: str = __version__):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.SplashScreen
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(self.SIZE, self.SIZE)
        self._version = str(version)
        self._progress = 0
        self._status = "Starting…"
        self._shown_at = 0.0
        self._center_on_screen()

    def _center_on_screen(self):
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(
                geo.left() + (geo.width() - self.width()) // 2,
                geo.top() + (geo.height() - self.height()) // 2,
            )

    @property
    def progress(self) -> int:
        return self._progress

    @property
    def status_text(self) -> str:
        return self._status

    def showEvent(self, event):
        if self._shown_at <= 0.0:
            self._shown_at = time.monotonic()
        super().showEvent(event)

    def set_progress(self, percent: int, message: str):
        self._progress = max(0, min(100, int(percent)))
        self._status = str(message)
        self.repaint()
        app = QApplication.instance()
        if app is not None:
            app.processEvents()

    def advance_to(self, target_percent: int, message: str, *, duration_ms: int = 650):
        """Smoothly animate progress from the current value to *target_percent*."""
        start = self._progress
        target = max(start, min(100, int(target_percent)))
        if duration_ms <= 0 or target == start:
            self.set_progress(target, message)
            return
        app = QApplication.instance()
        started = time.monotonic()
        duration_s = duration_ms / 1000.0
        while True:
            elapsed = time.monotonic() - started
            ratio = min(1.0, elapsed / duration_s)
            current = int(round(start + (target - start) * ratio))
            self._progress = current
            self._status = str(message)
            self.repaint()
            if app is not None:
                app.processEvents()
            if ratio >= 1.0:
                break
            time.sleep(0.02)

    def finish(self, window, *, min_duration_ms: int = 3200):
        """Smoothly complete the bar to 100%, hold briefly, then reveal *window*."""
        self.advance_to(100, "Ready", duration_ms=320)
        elapsed_ms = (time.monotonic() - self._shown_at) * 1000.0 if self._shown_at > 0 else float(min_duration_ms)
        remaining_ms = max(250.0, float(min_duration_ms) - elapsed_ms)
        deadline = time.monotonic() + remaining_ms / 1000.0
        app = QApplication.instance()
        while time.monotonic() < deadline:
            if app is not None:
                app.processEvents()
            time.sleep(0.02)
        window.show()
        window.raise_()
        window.activateWindow()
        self.close()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        clip = QPainterPath()
        clip.addRoundedRect(rect, self.RADIUS, self.RADIUS)
        painter.save()
        painter.setClipPath(clip)

        # Base deep midnight-slate vertical gradient
        bg = QLinearGradient(0, 0, 0, self.height())
        bg.setColorAt(0.0, QColor("#171c26"))
        bg.setColorAt(1.0, QColor("#10141c"))
        painter.fillRect(rect, bg)

        # Faint chessboard square grid fading toward the card edges
        grid_size = 50.0
        for row in range(int(self.height() / grid_size) + 1):
            for col in range(int(self.width() / grid_size) + 1):
                if (row + col) % 2 == 0:
                    cx = (col + 0.5) * grid_size - self.width() * 0.5
                    cy = (row + 0.5) * grid_size - self.height() * 0.42
                    dist = (cx * cx + cy * cy) ** 0.5
                    alpha = max(0.0, 1.0 - dist / 245.0) * 18.0
                    if alpha > 0.5:
                        painter.fillRect(
                            QRectF(col * grid_size, row * grid_size, grid_size, grid_size),
                            QColor(232, 234, 240, int(alpha)),
                        )

        # Soft warm amber radial glow behind the center emblem
        glow_center = QPointF(self.width() * 0.5, 134.0)
        glow = QRadialGradient(glow_center, 118.0)
        glow.setColorAt(0.0, QColor(213, 148, 74, 88))
        glow.setColorAt(0.45, QColor(213, 148, 74, 30))
        glow.setColorAt(1.0, QColor(213, 148, 74, 0))
        painter.fillRect(rect, glow)

        # Outer rounded-square golden crest border
        crest_size = 96.0
        crest_rect = QRectF(
            (self.width() - crest_size) * 0.5,
            84.0,
            crest_size,
            crest_size,
        )
        crest_grad = QLinearGradient(crest_rect.topLeft(), crest_rect.bottomRight())
        crest_grad.setColorAt(0.0, QColor("#f0b86f"))
        crest_grad.setColorAt(0.55, QColor("#d5944a"))
        crest_grad.setColorAt(1.0, QColor("#a96b27"))

        painter.setBrush(QColor(17, 23, 32, 190))
        painter.setPen(QPen(crest_grad, 4.0))
        painter.drawRoundedRect(crest_rect, 22.0, 22.0)

        # Knight silhouette inside the crest
        knight_box = crest_rect.adjusted(10.0, 8.0, -10.0, -4.0)
        knight_grad = QLinearGradient(knight_box.topLeft(), knight_box.bottomRight())
        knight_grad.setColorAt(0.0, QColor("#f2c27f"))
        knight_grad.setColorAt(0.5, QColor("#d8984e"))
        knight_grad.setColorAt(1.0, QColor("#b3732c"))
        knight_path = _knight_path(knight_box)
        painter.setPen(QPen(QColor(255, 224, 175, 110), 1.0))
        painter.setBrush(knight_grad)
        painter.drawPath(knight_path)

        # Subtle carved mane grooves and eye detail
        painter.setPen(QPen(QColor(23, 28, 38, 175), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for dy, curve_x in ((22.0, 28.0), (34.0, 26.0), (46.0, 30.0)):
            mane = QPainterPath()
            mane.moveTo(knight_box.left() + knight_box.width() * 0.44, knight_box.top() + knight_box.height() * (dy / 100.0))
            mane.quadTo(
                knight_box.left() + knight_box.width() * (curve_x / 100.0),
                knight_box.top() + knight_box.height() * ((dy + 7.0) / 100.0),
                knight_box.left() + knight_box.width() * ((curve_x + 5.0) / 100.0),
                knight_box.top() + knight_box.height() * ((dy + 13.0) / 100.0),
            )
            painter.drawPath(mane)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#171c26"))
        painter.drawEllipse(
            QPointF(
                knight_box.left() + knight_box.width() * 0.64,
                knight_box.top() + knight_box.height() * 0.27,
            ),
            2.4,
            2.4,
        )

        # Title wordmark
        title_font = QFont("Segoe UI", 26, QFont.Weight.Bold)
        painter.setFont(title_font)
        painter.setPen(QColor("#e8eaf0"))
        painter.drawText(
            QRectF(24.0, 204.0, self.width() - 48.0, 44.0),
            Qt.AlignmentFlag.AlignCenter,
            "OTBMaster3D",
        )

        # Wide-tracked version subtitle
        sub_font = QFont("Segoe UI", 9, QFont.Weight.Medium)
        sub_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.2)
        painter.setFont(sub_font)
        painter.setPen(QColor("#a3afc1"))
        painter.drawText(
            QRectF(24.0, 248.0, self.width() - 48.0, 24.0),
            Qt.AlignmentFlag.AlignCenter,
            f"VERSION {self._version.upper()}",
        )

        # Status text (left) and percentage (right)
        margin_x = 34.0
        bar_y = 336.0
        bar_w = self.width() - 2.0 * margin_x
        bar_h = 6.0

        status_font = QFont("Segoe UI", 10)
        painter.setFont(status_font)
        painter.setPen(QColor("#a3afc1"))
        painter.drawText(
            QRectF(margin_x, bar_y - 28.0, bar_w - 52.0, 24.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._status,
        )
        painter.setPen(QColor("#cbd5e1"))
        painter.drawText(
            QRectF(margin_x + bar_w - 48.0, bar_y - 28.0, 48.0, 24.0),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"{self._progress}%",
        )

        # Progress bar track
        track_rect = QRectF(margin_x, bar_y, bar_w, bar_h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#111720"))
        painter.drawRoundedRect(track_rect, 3.0, 3.0)

        # Amber progress fill
        if self._progress > 0:
            fill_w = max(bar_h, bar_w * (self._progress / 100.0))
            fill_rect = QRectF(margin_x, bar_y, fill_w, bar_h)
            fill_grad = QLinearGradient(fill_rect.left(), 0, fill_rect.right(), 0)
            fill_grad.setColorAt(0.0, QColor("#d5944a"))
            fill_grad.setColorAt(1.0, QColor("#f0b86f"))
            painter.setBrush(fill_grad)
            painter.drawRoundedRect(fill_rect, 3.0, 3.0)

        painter.restore()

        # Subtle crisp outer border
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#303a49"), 1.25))
        painter.drawRoundedRect(rect, self.RADIUS, self.RADIUS)
        painter.end()
