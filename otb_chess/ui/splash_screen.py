# Copyright (C) 2026 nork79
# SPDX-License-Identifier: LicenseRef-OTBMaster3D-Proprietary
"""Frameless square startup splash screen with loading progress (Design 2)."""

import math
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
    """Return an angular, spiky-maned aggressive punk chess knight scaled inside *rect*."""
    sx = rect.width() / 100.0
    sy = rect.height() / 100.0
    ox, oy = rect.left(), rect.top()

    def pt(x: float, y: float) -> QPointF:
        return QPointF(ox + x * sx, oy + y * sy)

    path = QPainterPath()
    # Chiseled angular base plinth
    path.moveTo(pt(16, 93))
    path.lineTo(pt(84, 93))
    path.lineTo(pt(80, 84))
    path.lineTo(pt(70, 79))
    path.lineTo(pt(67, 72))
    path.lineTo(pt(74, 72))
    path.lineTo(pt(69, 64))
    # Muscular angular chest up to snarling jaw
    path.lineTo(pt(60, 61))
    path.lineTo(pt(58, 49))
    path.lineTo(pt(66, 43))
    # Open snarling lower jaw -> fang/snarl notch -> aggressive muzzle
    path.lineTo(pt(77, 46))
    path.lineTo(pt(84, 43))
    path.lineTo(pt(75, 40))
    path.lineTo(pt(87, 37))
    path.lineTo(pt(89, 31))
    #Sharp angular snout & flared brow ridge
    path.lineTo(pt(79, 24))
    path.lineTo(pt(70, 17))
    # Pinned-back razor ears
    path.lineTo(pt(64, 5))
    path.lineTo(pt(56, 13))
    path.lineTo(pt(51, 5))
    path.lineTo(pt(46, 14))
    # 5-spike punk mohawk sweeping down the neck
    path.lineTo(pt(33, 6))
    path.lineTo(pt(37, 17))
    path.lineTo(pt(22, 14))
    path.lineTo(pt(30, 25))
    path.lineTo(pt(14, 26))
    path.lineTo(pt(25, 35))
    path.lineTo(pt(12, 40))
    path.lineTo(pt(24, 47))
    path.lineTo(pt(15, 55))
    path.lineTo(pt(30, 61))
    # Left plinth step
    path.lineTo(pt(25, 72))
    path.lineTo(pt(32, 72))
    path.lineTo(pt(29, 79))
    path.lineTo(pt(20, 84))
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
                    dist = math.hypot(cx, cy)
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

        # Punk Knight silhouette inside the crest
        knight_box = crest_rect.adjusted(8.0, 6.0, -8.0, -4.0)
        sx = knight_box.width() / 100.0
        sy = knight_box.height() / 100.0
        ox, oy = knight_box.left(), knight_box.top()

        def kpt(x: float, y: float) -> QPointF:
            return QPointF(ox + x * sx, oy + y * sy)

        knight_grad = QLinearGradient(knight_box.topLeft(), knight_box.bottomRight())
        knight_grad.setColorAt(0.0, QColor("#f5c77e"))
        knight_grad.setColorAt(0.5, QColor("#d89444"))
        knight_grad.setColorAt(1.0, QColor("#9f5c1d"))
        knight_path = _knight_path(knight_box)
        painter.setPen(QPen(QColor(255, 224, 175, 130), 1.1))
        painter.setBrush(knight_grad)
        painter.drawPath(knight_path)

        # Crimson-amber punk mohawk tip accents
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#e53935"))
        for tip_pts in (
            (kpt(33, 6), kpt(37, 17), kpt(33, 15)),
            (kpt(22, 14), kpt(30, 25), kpt(25, 22)),
            (kpt(14, 26), kpt(25, 35), kpt(19, 32)),
            (kpt(12, 40), kpt(24, 47), kpt(18, 44)),
        ):
            tip_poly = QPainterPath()
            tip_poly.moveTo(tip_pts[0])
            tip_poly.lineTo(tip_pts[1])
            tip_poly.lineTo(tip_pts[2])
            tip_poly.closeSubpath()
            painter.drawPath(tip_poly)

        # Sharp angled brow scowl & intense bright-white punk eye (no demonic red)
        brow_socket = QPainterPath()
        brow_socket.moveTo(kpt(55, 21))
        brow_socket.lineTo(kpt(70, 26))
        brow_socket.lineTo(kpt(65, 31))
        brow_socket.lineTo(kpt(56, 27))
        brow_socket.closeSubpath()
        painter.setBrush(QColor("#141821"))
        painter.drawPath(brow_socket)

        eye_slit = QPainterPath()
        eye_slit.moveTo(kpt(59, 24.5))
        eye_slit.lineTo(kpt(67.5, 27))
        eye_slit.lineTo(kpt(64, 29))
        eye_slit.closeSubpath()
        painter.setBrush(QColor("#f5c77e"))
        painter.drawPath(eye_slit)

        # Flared nostril & bared teeth inside snarl
        nostril = QPainterPath()
        nostril.moveTo(kpt(80, 32))
        nostril.lineTo(kpt(85, 31))
        nostril.lineTo(kpt(83, 35))
        nostril.closeSubpath()
        painter.setBrush(QColor("#141821"))
        painter.drawPath(nostril)

        painter.setBrush(QColor("#f5f7fa"))
        for fx in (76.0, 80.5):
            fang = QPainterPath()
            fang.moveTo(kpt(fx, 40.5))
            fang.lineTo(kpt(fx + 2.5, 40.5))
            fang.lineTo(kpt(fx + 1.2, 43.2))
            fang.closeSubpath()
            painter.drawPath(fang)

        # Sharp cheekbone slash
        painter.setPen(QPen(QColor("#171c26"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(kpt(50, 34), kpt(60, 38))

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
