"""Chess-piece and flag icons shared by compact desktop controls."""
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QIcon, QImage, QPixmap, QPainter, QColor, QPen, QPolygonF
from otb_chess.graphics.board_2d import flat_piece_image


def promotion_icon(game, piece_type, color):
    style = game.flat_piece_set if game.board_mode == "2D" else "textbook"
    spec = game.colored_piece_set()
    material = spec.white if color else spec.black
    tint = game.cfg.get("white_piece_color" if color else "black_piece_color") is not None
    image = flat_piece_image(style, piece_type, material, color, tint=tint)
    rgba = QImage(image.tobytes(), image.width, image.height, QImage.Format.Format_RGBA8888).copy()
    return QIcon(QPixmap.fromImage(rgba))


def flag_icon(background=None):
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor("black") if background is not None and QColor(background).lightness() >= 240 else QColor("white")
    painter.setPen(QPen(color, 4))
    painter.drawLine(19, 12, 19, 53)
    painter.setBrush(color)
    painter.drawPolygon(QPolygonF([QPointF(21, 14), QPointF(49, 14), QPointF(43, 24),
                                  QPointF(49, 34), QPointF(21, 34)]))
    painter.end()
    return QIcon(pixmap)


def reset_icon():
    """Two white circular arrows with small gaps between their heads and tails."""
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor('white'), 3, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawArc(10, 10, 28, 28, 0, 160 * 16)
    painter.drawArc(10, 10, 28, 28, 180 * 16, 160 * 16)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor('white'))
    painter.drawPolygon(QPolygonF([QPointF(38, 24), QPointF(32, 17), QPointF(44, 17)]))
    painter.drawPolygon(QPolygonF([QPointF(10, 24), QPointF(16, 31), QPointF(4, 31)]))
    painter.end()
    return QIcon(pixmap)


def engine_icon(enabled, color):
    """A microchip crossed out when the engine is off."""
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(color, 3))
    painter.drawRoundedRect(12, 12, 24, 24, 3, 3)
    painter.drawRect(19, 19, 10, 10)
    for offset in (17, 24, 31):
        painter.drawLine(offset, 6, offset, 12)
        painter.drawLine(offset, 36, offset, 42)
        painter.drawLine(6, offset, 12, offset)
        painter.drawLine(36, offset, 42, offset)
    if not enabled:
        painter.setPen(QPen(QColor('#e36d65'), 4))
        painter.drawLine(7, 7, 41, 41)
        painter.drawLine(41, 7, 7, 41)
    painter.end()
    return QIcon(pixmap)


def force_move_icon(color):
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    for x in (6, 25):
        painter.drawPolygon(QPolygonF([QPointF(x, 10), QPointF(x + 18, 24), QPointF(x, 38)]))
    painter.end()
    return QIcon(pixmap)


def lock_icon(locked, color):
    """Crisp monochrome padlock icon for Fix Orientation."""
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(color, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    # Shackle: closed when locked, slightly raised/open on right when unlocked
    if locked:
        painter.drawArc(10, 5, 12, 12, 0, 180 * 16)
        painter.drawLine(10, 11, 10, 15)
        painter.drawLine(22, 11, 22, 15)
    else:
        painter.drawArc(10, 4, 12, 12, 20 * 16, 160 * 16)
        painter.drawLine(10, 10, 10, 15)
    # Lock body
    painter.drawRoundedRect(7, 15, 18, 12, 3, 3)
    painter.setBrush(color)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(16, 21), 1.8, 1.8)
    painter.end()
    return QIcon(pixmap)


def chat_icon(color, unread_count=0):
    """Crisp speech-bubble header icon for restoring minimized Lichess chat."""
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(color, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    # Speech bubble body + bottom-left tail
    bubble = QPolygonF([
        QPointF(8, 7),
        QPointF(24, 7),
        QPointF(26, 9),
        QPointF(26, 20),
        QPointF(24, 22),
        QPointF(14, 22),
        QPointF(8, 26),
        QPointF(10, 22),
        QPointF(8, 22),
        QPointF(6, 20),
        QPointF(6, 9),
    ])
    painter.drawPolygon(bubble)
    painter.drawLine(QPointF(10.5, 12.5), QPointF(21.5, 12.5))
    painter.drawLine(QPointF(10.5, 16.5), QPointF(17.5, 16.5))
    if unread_count > 0:
        painter.setPen(QPen(QColor(22, 26, 32), 1.6))
        painter.setBrush(QColor(67, 160, 71))
        painter.drawEllipse(QPointF(25.0, 7.0), 4.5, 4.5)
    painter.end()
    return QIcon(pixmap)


def _pgn_clock_header(doc, color):
    headers = getattr(doc, "headers", None) or {}
    name = str(headers.get("White" if color else "Black") or "").strip()
    elo = str(headers.get("WhiteElo" if color else "BlackElo") or "").strip()
    if name and name != "?":
        if elo and elo not in ("?", "-"):
            return f"{name} ({elo})"
        return name
    return ""


def clock_engine_display(game, color):
    """Return (primary_name, detail_line, full_tooltip) for a clock card."""
    color = bool(color)
    online = getattr(game, "online_session", None)
    if online is not None:
        label = online.clock_label(color)
        compact = label[len("Lichess · "):] if label.startswith("Lichess · ") else label
        return compact, "", label

    doc = getattr(game, "_pgn_document", None)
    if doc is not None and getattr(game, "_pgn_imported", False) and not getattr(game, "game_started", False):
        label = _pgn_clock_header(doc, color)
        if label:
            return label, "", label

    if getattr(game, "game_started", False) and not getattr(game, "game_over", False):
        engine_color = getattr(game, "engine_side", None)
    else:
        side_var = getattr(game, "engine_side_var", None)
        side_name = side_var.get() if side_var is not None else "None"
        engine_color = True if side_name == "White" else False if side_name == "Black" else None

    manager = getattr(game, "engine_manager", None)
    if (
        getattr(game, "engine_enabled", True)
        and manager is not None
        and manager.engine is not None
        and engine_color == color
    ):
        config = manager.loaded_configuration or {}
        family = config.get("engine_id", "")
        engine_name = {
            "fairy-stockfish": "Fairy-Stockfish",
            "stockfish": "Stockfish",
            "rodent": "Rodent IV",
        }.get(family, config.get("name", "Engine"))
        strength = game.cfg.get("engine_elo")

        if family == "rodent":
            from otb_chess.services.personalities import PERSONALITIES

            key = config.get("settings", {}).get("rodent", {}).get("personality") or game.cfg.get(
                "engine_personality", "default"
            )
            personality_label = PERSONALITIES.get(key, (key, ""))[0].split(" — ")[0]
            detail = f"{personality_label} · {'~' + str(strength) if strength is not None else 'Full'}"
            return engine_name, detail, detail

        from otb_chess.services.difficulty import DIFFICULTIES

        profile_key = config.get("profile")
        if profile_key not in DIFFICULTIES:
            if profile_key is None:
                cfg_key = game.cfg.get("engine_difficulty")
                if cfg_key in DIFFICULTIES and DIFFICULTIES[cfg_key].engine == family:
                    profile_key = cfg_key
        if profile_key in DIFFICULTIES:
            preset = DIFFICULTIES[profile_key]
            matches_strength = (preset.skill is not None) or (preset.rating == strength)
            if matches_strength:
                return engine_name, preset.label, f"{engine_name} · {preset.label}"

        detail = f"Custom · {strength}" if strength is not None else "Full Strength"
        tooltip = f"{engine_name} · {strength if strength is not None else 'Full'}"
        return engine_name, detail, tooltip

    if doc is not None and getattr(game, "_pgn_user_edited", False):
        label = _pgn_clock_header(doc, color)
        if label:
            return label, "", label

    return "", "", ""


def clock_engine_label(game, color):
    return clock_engine_display(game, color)[2]
