"""Lichess menu and login / account parameters dialog."""

import base64
import html
import threading
import urllib.parse
import webbrowser
from PySide6.QtCore import QBuffer, QEvent, QIODevice, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QFrame,
    QHeaderView, QLabel, QLineEdit, QPushButton, QDialogButtonBox, QMenu,
    QMessageBox, QComboBox, QSpinBox, QTableWidget, QTableWidgetItem,
    QTextBrowser, QWidget,
)

from otb_chess.services import settings
from otb_chess.services.lichess import (
    LichessAccount,
    LichessGameSummary,
    LichessLoginParameters,
    LichessChallengeOptions,
    LichessOpponentDossier,
    LICHESS_SCOPES,
    LICHESS_CHALLENGE_PRESETS,
    LICHESS_SEEK_PRESETS,
    format_bot_summary,
    sanitize_external_url,
    validate_game_id,
)
from otb_chess.ui.interface_themes import THEMES


class LichessMenu(QMenu):
    """Top-level Lichess menu displaying authentication status, challenge launcher, and live game actions."""

    def __init__(self, owner):
        super().__init__("Lichess", owner)
        self.owner = owner
        self.setObjectName("lichessMenu")
        self.status_action = self.addAction("Status: Not logged in")
        self.status_action.setEnabled(False)
        self.game_status_action = self.addAction("Live Game: None")
        self.game_status_action.setEnabled(False)
        self.addSeparator()
        self.challenge_action = owner.action(
            self, "New Challenge / Seek…", owner.open_lichess_challenge, "Ctrl+Shift+L"
        )
        self.history_action = owner.action(
            self, "Game History…", owner.open_lichess_history, "Ctrl+Shift+H"
        )
        self.resign_online_action = owner.action(
            self, "Resign / Abort Online Game", lambda: owner.lichess_game_action("resign")
        )
        self.draw_online_action = owner.action(
            self, "Offer / Accept Draw", lambda: owner.lichess_game_action("draw")
        )
        self.takeback_online_action = owner.action(
            self, "Request / Accept Takeback", lambda: owner.lichess_game_action("takeback")
        )
        self.chat_online_action = owner.action(
            self, "Game Chat…", owner.open_lichess_chat_window
        )
        self.addSeparator()
        self.login_action = owner.action(self, "Login / Account Settings…", owner.open_lichess_login)
        self.verify_action = owner.action(self, "Verify Connection", owner.verify_lichess_session)
        self.logout_action = owner.action(self, "Logout", owner.logout_lichess)
        self.aboutToShow.connect(self._on_about_to_show)
        self.refresh()

    def _on_about_to_show(self):
        self.refresh()
        refresh_fn = getattr(self.owner, "refresh_lichess_account", None)
        if callable(refresh_fn):
            refresh_fn(silent=True, min_interval=15.0)

    def refresh(self):
        client = getattr(self.owner, "lichess", None)
        authenticated = bool(client and client.is_authenticated)
        if authenticated:
            account = client.account
            ratings = []
            for key, label in (
                ("bullet", "Bullet"),
                ("blitz", "Blitz"),
                ("rapid", "Rapid"),
                ("classical", "Classical"),
            ):
                if key in account.perfs and account.perf_games.get(key, 1) > 0:
                    ratings.append(f"{label} {account.perfs[key]}")
            suffix = f" ({', '.join(ratings)})" if ratings else ""
            self.status_action.setText(f"Signed in as {account.display_name}{suffix}")
            self.login_action.setText("Account / Login Parameters…")
        elif client and client.token:
            self.status_action.setText("Status: Token configured (unverified)")
            self.login_action.setText("Login / Account Settings…")
        else:
            self.status_action.setText("Status: Not logged in")
            self.login_action.setText("Login to Lichess…")

        game = getattr(self.owner, "game", None)
        online = getattr(game, "online_session", None) if game is not None else None
        online_active = bool(online is not None and online.active)
        if online is not None:
            state_label = "Active" if online.active else f"Finished ({online.status})"
            self.game_status_action.setText(
                f"Live Game: {online.white_name} vs {online.black_name} — {state_label}"
            )
        else:
            self.game_status_action.setText("Live Game: None")

        self.challenge_action.setEnabled(bool(client and (client.is_authenticated or client.token)))
        self.resign_online_action.setEnabled(online_active)
        self.draw_online_action.setEnabled(online_active)
        self.takeback_online_action.setEnabled(
            online_active and bool(game is not None and game.history_board().move_stack)
        )
        self.chat_online_action.setEnabled(
            bool(online is not None and online.opponent_is_human)
        )
        self.verify_action.setEnabled(bool(client and client.token))
        self.logout_action.setEnabled(bool(client and (client.token or client.is_authenticated)))
        if hasattr(self.owner, "refresh_header_controls"):
            self.owner.refresh_header_controls()


class LichessLoginDialog(QDialog):
    """Configure Lichess login parameters and authenticate via Token or OAuth2 PKCE."""

    auth_finished = Signal(bool, object, str)

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.client = owner.lichess
        self.game = owner.game
        self._busy = False
        self.setObjectName("lichessLoginDialog")
        self.setWindowTitle("Lichess Login & Account Parameters")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        self.status_label = QLabel()
        self.status_label.setObjectName("lichessStatusLabel")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        form = QFormLayout()
        self.server_url_edit = QLineEdit(
            self.game.cfg.get("lichess_url", settings.DEFAULT_LICHESS_URL) or settings.DEFAULT_LICHESS_URL
        )
        self.server_url_edit.setObjectName("lichessServerUrl")
        self.server_url_edit.setPlaceholderText(settings.DEFAULT_LICHESS_URL)

        self.client_id_edit = QLineEdit(
            self.game.cfg.get("lichess_client_id", settings.DEFAULT_LICHESS_CLIENT_ID) or settings.DEFAULT_LICHESS_CLIENT_ID
        )
        self.client_id_edit.setObjectName("lichessClientId")
        self.client_id_edit.setPlaceholderText(settings.DEFAULT_LICHESS_CLIENT_ID)

        default_username = (
            self.client.account.username
            if self.client.account is not None
            else self.game.cfg.get("lichess_username", "")
        )
        self.username_edit = QLineEdit(default_username)
        self.username_edit.setObjectName("lichessUsername")
        self.username_edit.setPlaceholderText("Optional (verified against Lichess account)")

        self.token_edit = QLineEdit(self.client.token)
        self.token_edit.setObjectName("lichessToken")
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText("lip_... (Personal Access Token with board:play, challenge:write)")

        token_row = QHBoxLayout()
        token_row.addWidget(self.token_edit, 1)
        self.show_token_button = QPushButton("Show")
        self.show_token_button.setObjectName("lichessShowToken")
        self.show_token_button.setCheckable(True)
        self.show_token_button.toggled.connect(
            lambda checked: (
                self.token_edit.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password),
                self.show_token_button.setText("Hide" if checked else "Show"),
            )
        )
        token_row.addWidget(self.show_token_button)

        form.addRow("Server URL", self.server_url_edit)
        form.addRow("OAuth Client ID", self.client_id_edit)
        form.addRow("Username", self.username_edit)
        form.addRow("Access Token", token_row)
        layout.addLayout(form)

        scope_hint = QLabel(
            f"Required Lichess scopes: {LICHESS_SCOPES}.\n"
            "Sign in directly through your browser (OAuth2 PKCE) or paste a Personal Access Token."
        )
        scope_hint.setObjectName("hint")
        scope_hint.setWordWrap(True)
        layout.addWidget(scope_hint)

        action_row = QHBoxLayout()
        self.oauth_button = QPushButton("Sign in with Browser (OAuth)…")
        self.oauth_button.setObjectName("primary")
        self.oauth_button.clicked.connect(self.start_oauth_login)

        self.token_login_button = QPushButton("Login with Token")
        self.token_login_button.setObjectName("lichessTokenLogin")
        self.token_login_button.clicked.connect(self.start_token_login)

        self.create_token_button = QPushButton("Create Token on Lichess…")
        self.create_token_button.setObjectName("lichessCreateToken")
        self.create_token_button.clicked.connect(self.open_token_creation_page)

        action_row.addWidget(self.oauth_button)
        action_row.addWidget(self.token_login_button)
        action_row.addWidget(self.create_token_button)
        layout.addLayout(action_row)

        bottom_row = QHBoxLayout()
        self.logout_button = QPushButton("Logout")
        self.logout_button.setObjectName("lichessLogoutButton")
        self.logout_button.clicked.connect(self.handle_logout)
        bottom_row.addWidget(self.logout_button)
        bottom_row.addStretch()

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close
        )
        self.buttons.accepted.connect(self.save_parameters_only)
        self.buttons.rejected.connect(self.reject)
        bottom_row.addWidget(self.buttons)
        layout.addLayout(bottom_row)

        self.auth_finished.connect(self._on_auth_finished)
        self.refresh_state()

    def current_parameters(self) -> LichessLoginParameters:
        return LichessLoginParameters(
            server_url=self.server_url_edit.text(),
            client_id=self.client_id_edit.text(),
            token=self.token_edit.text(),
            username=self.username_edit.text(),
        )

    def refresh_state(self):
        if self._busy:
            return
        if self.client.is_authenticated and self.client.account is not None:
            acc = self.client.account
            self.status_label.setText(f"Connected to Lichess as {acc.display_name} ({self.client.server_url}).")
            self.status_label.setStyleSheet("font-weight: 600; color: #80bfab;")
        elif self.client.token:
            self.status_label.setText("Token saved. Click 'Login with Token' to verify your Lichess account.")
            self.status_label.setStyleSheet("color: #d5944a;")
        else:
            self.status_label.setText("Not signed in to Lichess.")
            self.status_label.setStyleSheet("")
        self.logout_button.setEnabled(bool(self.client.token or self.client.is_authenticated))

    def _set_busy(self, busy: bool, message: str = ""):
        self._busy = busy
        for widget in (
            self.server_url_edit, self.client_id_edit, self.username_edit,
            self.token_edit, self.oauth_button, self.token_login_button,
            self.create_token_button, self.logout_button,
            self.buttons.button(QDialogButtonBox.StandardButton.Save),
        ):
            if widget is not None:
                widget.setEnabled(not busy)
        if busy and message:
            self.status_label.setText(message)
            self.status_label.setStyleSheet("color: #d5944a;")

    def open_token_creation_page(self):
        try:
            base = self.current_parameters().normalized_url()
        except ValueError as exc:
            QMessageBox.warning(self, "Lichess", str(exc))
            return
        url = (
            f"{base}/account/oauth/token/create?"
            "scopes[]=board:play&scopes[]=challenge:read&scopes[]=challenge:write"
            "&description=OTBMaster3D+Desktop"
        )
        webbrowser.open(url)

    def start_token_login(self):
        try:
            params = self.current_parameters()
            params.normalized_url()
            params.normalized_client_id()
            if not params.normalized_token():
                raise ValueError("Paste a Lichess Personal Access Token first, or use 'Sign in with Browser'.")
        except ValueError as exc:
            QMessageBox.warning(self, "Lichess Login", str(exc))
            return

        self._set_busy(True, "Verifying Lichess access token…")

        def worker():
            try:
                account = self.client.login_with_parameters(params, persist=True)
                self.auth_finished.emit(True, account, f"Signed in to Lichess as {account.display_name}.")
            except Exception as exc:
                self.auth_finished.emit(False, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def start_oauth_login(self):
        try:
            params = self.current_parameters()
            params.normalized_url()
            params.normalized_client_id()
        except ValueError as exc:
            QMessageBox.warning(self, "Lichess Login", str(exc))
            return

        self._set_busy(True, "Waiting for Lichess authorization in your browser…")

        def worker():
            try:
                account = self.client.login_with_oauth_pkce(params, persist=True)
                self.auth_finished.emit(True, account, f"Signed in to Lichess as {account.display_name}.")
            except Exception as exc:
                self.auth_finished.emit(False, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_auth_finished(self, ok: bool, account, message: str):
        self._set_busy(False)
        if ok and account is not None:
            self.username_edit.setText(account.username)
            self.token_edit.setText(self.client.token)
            self._persist_config_fields(username=account.username)
            self.owner.on_lichess_auth_changed(message)
            self.refresh_state()
        else:
            self.status_label.setText(f"Login failed: {message}")
            self.status_label.setStyleSheet("color: #e36d65;")
            self.logout_button.setEnabled(bool(self.client.token or self.client.is_authenticated))

    def _persist_config_fields(self, username: str | None = None):
        params = self.current_parameters()
        self.game.cfg["lichess_url"] = params.normalized_url()
        self.game.cfg["lichess_client_id"] = params.normalized_client_id()
        resolved_username = username if username is not None else params.username.strip()
        self.game.cfg["lichess_username"] = resolved_username
        if resolved_username and not self.game.cfg.get("player_name"):
            self.game.cfg["player_name"] = resolved_username
        self.game.persist()

    def save_parameters_only(self):
        try:
            params = self.current_parameters()
            url = params.normalized_url()
            cid = params.normalized_client_id()
        except ValueError as exc:
            QMessageBox.warning(self, "Lichess Parameters", str(exc))
            return
        self.client.server_url = url
        self.client.client_id = cid
        token = params.normalized_token()
        if token != self.client.token:
            self.client.token = token
            self.client.account = None
        if token:
            from otb_chess.services.lichess import save_stored_auth
            save_stored_auth(token, self.client.account, url, cid)
        else:
            from otb_chess.services.lichess import clear_stored_auth
            clear_stored_auth()
        self._persist_config_fields()
        self.owner.on_lichess_auth_changed("Lichess parameters saved.")
        self.accept()

    def handle_logout(self):
        self.client.logout()
        self.token_edit.clear()
        self.game.cfg["lichess_username"] = ""
        self.game.persist()
        self.owner.on_lichess_auth_changed("Logged out of Lichess.")
        self.refresh_state()

    def reject(self):
        if self._busy:
            self.client.cancel_oauth()
            self._set_busy(False)
        super().reject()


def _pixmap_to_data_uri(pixmap: QPixmap) -> str:
    """Encode a QPixmap as an inline PNG data URI for rich HTML labels."""
    if pixmap.isNull():
        return ""
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(buf, "PNG")
    encoded = base64.b64encode(bytes(buf.data())).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _render_speed_icon_pixmap(speed_key: str, size: int = 16) -> QPixmap:
    """Render a crisp icon asset for Bullet, Blitz, Rapid, or Classical ratings."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    if speed_key == "bullet":
        # Sleek gold bullet projectile
        color = QColor("#e5a65c")
        painter.setPen(QPen(color, 1.4))
        painter.setBrush(color)
        poly = QPolygonF([
            QPointF(3.0, size - 4.0),
            QPointF(6.5, size - 4.0),
            QPointF(size - 2.5, 5.0),
            QPointF(size - 2.0, 2.0),
            QPointF(size - 5.0, 2.5),
            QPointF(3.0, size - 7.5),
        ])
        painter.drawPolygon(poly)
    elif speed_key == "blitz":
        # Lightning bolt
        color = QColor("#f4c542")
        painter.setPen(QPen(color, 1.0))
        painter.setBrush(color)
        bolt = QPolygonF([
            QPointF(size * 0.58, 1.5),
            QPointF(size * 0.22, size * 0.56),
            QPointF(size * 0.50, size * 0.56),
            QPointF(size * 0.38, size - 1.5),
            QPointF(size * 0.78, size * 0.44),
            QPointF(size * 0.50, size * 0.44),
        ])
        painter.drawPolygon(bolt)
    elif speed_key == "rapid":
        # Stopwatch / clock icon
        color = QColor("#80bfab")
        painter.setPen(QPen(color, 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(2, 3, size - 4, size - 4)
        painter.drawLine(int(size * 0.38), 1, int(size * 0.62), 1)
        painter.drawLine(int(size * 0.5), int(size * 0.55), int(size * 0.5), 5)
        painter.drawLine(int(size * 0.5), int(size * 0.55), int(size * 0.72), int(size * 0.55))
    else:
        # Classical hourglass / trophy emblem
        color = QColor("#78b7ec")
        painter.setPen(QPen(color, 1.5))
        painter.setBrush(QColor(120, 183, 236, 70))
        glass = QPolygonF([
            QPointF(3.0, 2.5),
            QPointF(size - 3.0, 2.5),
            QPointF(size * 0.56, size * 0.5),
            QPointF(size - 3.0, size - 2.5),
            QPointF(3.0, size - 2.5),
            QPointF(size * 0.44, size * 0.5),
        ])
        painter.drawPolygon(glass)

    painter.end()
    return pixmap


def _render_bot_emblem_pixmap(bot: LichessAccount | None, size: int = 64) -> QPixmap:
    """Render a stylized bot emblem pixmap as a fallback or base asset for the Bot Details pane."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    bg_color = QColor("#232b38")
    border_color = QColor("#d5944a") if (bot and bot.patron) else QColor("#80bfab")
    painter.setBrush(bg_color)
    painter.setPen(QPen(border_color, 2))
    painter.drawRoundedRect(2, 2, size - 4, size - 4, 10, 10)

    # Top "BOT" pill
    pill_color = QColor("#b65973")
    painter.setBrush(pill_color)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(10, 7, size - 20, 15, 4, 4)

    font_small = QFont("Segoe UI", 7, QFont.Weight.Bold)
    painter.setFont(font_small)
    painter.setPen(QColor("#ffffff"))
    painter.drawText(10, 7, size - 20, 15, int(Qt.AlignmentFlag.AlignCenter), "BOT")

    # Bot initials or chess knight glyph
    initials = (bot.username[:2].upper() if bot and bot.username else "♞")
    font_main = QFont("Segoe UI", 16, QFont.Weight.Bold)
    painter.setFont(font_main)
    painter.setPen(QColor("#e8eaf0"))
    painter.drawText(4, 22, size - 8, size - 26, int(Qt.AlignmentFlag.AlignCenter), initials)
    painter.end()
    return pixmap


class LichessBotDetailsPane(QFrame):
    """Reusable side pane displaying a Lichess bot's profile, ratings, bio, links, and assets."""

    def __init__(self, parent=None, *, palette: dict[str, str] | None = None):
        super().__init__(parent)
        if palette is None:
            self._colors = {
                "bg": "#000000",
                "browser_bg": "#000000",
                "border": "#414b5b",
                "header": "#d5944a",
                "accent": "#d5944a",
                "ratings": "#80bfab",
                "link": "#80bfab",
                "text": "#e8eaf0",
                "muted": "#a3afc1",
            }
        else:
            self._colors = {
                "bg": palette["sidebar"],
                "browser_bg": palette["input"],
                "border": palette["divider"],
                "header": palette["accent"],
                "accent": palette["accent"],
                "ratings": palette["waiting"],
                "link": palette["waiting"],
                "text": palette["text"],
                "muted": palette["muted"],
            }

        c = self._colors
        self.setObjectName("lichessBotDetailsPane")
        self.setMinimumWidth(320)
        self.setStyleSheet(
            "QFrame#lichessBotDetailsPane {"
            f"  background-color: {c['bg']};"
            f"  border: 1px solid {c['border']};"
            "  border-radius: 8px;"
            "}"
        )
        pane_layout = QVBoxLayout(self)
        pane_layout.setContentsMargins(14, 12, 14, 12)
        pane_layout.setSpacing(8)

        pane_header = QLabel("BOT PROFILE & LICHESS ASSETS")
        pane_header.setObjectName("section")
        pane_header.setStyleSheet(f"font-weight: 700; color: {c['header']}; letter-spacing: 0.5px;")
        pane_layout.addWidget(pane_header)

        identity_row = QHBoxLayout()
        identity_row.setSpacing(12)
        self.avatar_label = QLabel()
        self.avatar_label.setObjectName("lichessBotAvatar")
        self.avatar_label.setFixedSize(64, 64)
        self.avatar_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        identity_row.addWidget(self.avatar_label)

        identity_text_col = QVBoxLayout()
        identity_text_col.setSpacing(3)
        self.title_label = QLabel("No Bot Selected")
        self.title_label.setObjectName("lichessBotTitle")
        self.title_label.setTextFormat(Qt.TextFormat.PlainText)
        self.title_label.setWordWrap(True)
        self.title_label.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {c['text']};")
        identity_text_col.addWidget(self.title_label)

        self.meta_label = QLabel("")
        self.meta_label.setObjectName("lichessBotMeta")
        self.meta_label.setWordWrap(True)
        self.meta_label.setOpenExternalLinks(True)
        self.meta_label.setStyleSheet(f"color: {c['text']};")
        identity_text_col.addWidget(self.meta_label)

        assets_strip = QHBoxLayout()
        assets_strip.setContentsMargins(0, 2, 0, 0)
        assets_strip.setSpacing(8)
        self.flair_label = QLabel()
        self.flair_label.setObjectName("lichessBotFlairAsset")
        self.flair_label.setFixedSize(24, 24)
        self.flair_label.hide()
        self.flag_label = QLabel()
        self.flag_label.setObjectName("lichessBotFlagAsset")
        self.flag_label.setFixedSize(24, 18)
        self.flag_label.hide()
        self.asset_status_label = QLabel("")
        self.asset_status_label.setObjectName("hint")
        assets_strip.addWidget(self.flair_label)
        assets_strip.addWidget(self.flag_label)
        assets_strip.addWidget(self.asset_status_label, 1)
        identity_text_col.addLayout(assets_strip)

        identity_row.addLayout(identity_text_col, 1)
        pane_layout.addLayout(identity_row)

        self.ratings_label = QLabel("")
        self.ratings_label.setObjectName("lichessBotRatings")
        self.ratings_label.setWordWrap(True)
        self.ratings_label.setStyleSheet(f"color: {c['ratings']}; font-weight: 600;")
        pane_layout.addWidget(self.ratings_label)

        self.description_browser = QTextBrowser()
        self.description_browser.setObjectName("lichessBotDescription")
        self.description_browser.setOpenExternalLinks(True)
        self.description_browser.setMinimumHeight(140)
        desc_palette = self.description_browser.palette()
        desc_palette.setColor(QPalette.ColorRole.Base, QColor(c["browser_bg"]))
        desc_palette.setColor(QPalette.ColorRole.Window, QColor(c["browser_bg"]))
        desc_palette.setColor(QPalette.ColorRole.Text, QColor(c["text"]))
        desc_palette.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
        self.description_browser.setPalette(desc_palette)
        self.description_browser.viewport().setPalette(desc_palette)
        self.description_browser.setStyleSheet(
            "QTextBrowser#lichessBotDescription, QTextBrowser#lichessBotDescription QWidget {"
            f"  background-color: {c['browser_bg']};"
            f"  color: {c['text']};"
            f"  border: 1px solid {c['border']};"
            "  border-radius: 6px;"
            "  padding: 6px;"
            "}"
        )
        self.description_browser.viewport().setStyleSheet(
            f"background-color: {c['browser_bg']}; color: {c['text']}; border: none;"
        )
        pane_layout.addWidget(self.description_browser, 1)

        self.render_bot(None)

    def render_bot(
        self,
        bot: LichessAccount | None,
        assets: dict[str, bytes] | None = None,
        *,
        server_url: str = "",
    ):
        """Update the pane with the selected bot's description, ratings, and Lichess imagery."""
        c = self._colors
        if bot is None:
            self.avatar_label.setPixmap(_render_bot_emblem_pixmap(None, 64))
            self.title_label.setText("Select an Online Bot")
            self.meta_label.setText("Choose a bot from the Online Bots dropdown to inspect its Lichess profile.")
            self.flair_label.clear()
            self.flair_label.hide()
            self.flag_label.clear()
            self.flag_label.hide()
            self.asset_status_label.setText("")
            self.ratings_label.setText("")
            self.description_browser.setHtml(
                f"<body style='background-color:{c['browser_bg']}; color:{c['text']}; margin:0;'>"
                f"<p style='color:{c['muted']}; margin-top:0;'>When you select an online bot opponent from the dropdown, "
                "its Lichess description (bio), ratings across Bullet/Blitz/Rapid/Classical, author details, "
                "and Lichess imagery/flair assets are displayed here.</p></body>"
            )
            return

        # 1. Resolve Imagery / Assets (Avatar, Flair, Flag) first so inline HTML can embed them
        resolved_assets = assets or {}
        avatar_pixmap = None
        for key in ("avatar", "flair"):
            raw_bytes = resolved_assets.get(key)
            if raw_bytes:
                pm = QPixmap()
                if pm.loadFromData(raw_bytes) and not pm.isNull():
                    avatar_pixmap = pm.scaled(
                        64, 64, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                    )
                    break
        if avatar_pixmap is None:
            avatar_pixmap = _render_bot_emblem_pixmap(bot, 64)
        self.avatar_label.setPixmap(avatar_pixmap)

        flair_bytes = resolved_assets.get("flair")
        flair_pm = QPixmap()
        has_flair_img = bool(flair_bytes and flair_pm.loadFromData(flair_bytes) and not flair_pm.isNull())
        if has_flair_img:
            scaled_flair = flair_pm.scaled(
                24, 24, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            self.flair_label.setPixmap(scaled_flair)
            self.flair_label.setToolTip(f"Lichess Flair: {bot.flair}")
            self.flair_label.show()
        else:
            self.flair_label.clear()
            self.flair_label.hide()

        flag_bytes = resolved_assets.get("flag")
        flag_pm = QPixmap()
        has_flag_img = bool(flag_bytes and flag_pm.loadFromData(flag_bytes) and not flag_pm.isNull())
        if has_flag_img:
            scaled_flag = flag_pm.scaled(
                24, 18, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            self.flag_label.setPixmap(scaled_flag)
            self.flag_label.setToolTip(f"Country / Flag: {bot.country}")
            self.flag_label.show()
        else:
            self.flag_label.clear()
            self.flag_label.hide()

        self.asset_status_label.setText("")

        # 2. Title & Patron badge
        title_tag = bot.title or "BOT"
        patron_badge = " · ★ Patron" if bot.patron else ""
        self.title_label.setText(f"{title_tag} {bot.username}{patron_badge}")

        # 3. Metadata (Maintainer, Location/Flag icon, Profile Link)
        meta_parts = []
        if bot.real_name:
            meta_parts.append(f"<b>Author:</b> {html.escape(bot.real_name)}")
        if bot.location or has_flag_img or bot.country:
            flag_img_tag = ""
            if has_flag_img:
                flag_uri = _pixmap_to_data_uri(
                    flag_pm.scaled(16, 12, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                )
                if flag_uri:
                    flag_img_tag = f"<img src='{flag_uri}' width='16' height='12'> "
            loc_text = html.escape(bot.location) if bot.location else html.escape(bot.country)
            meta_parts.append(f"<b>Location:</b> {flag_img_tag}{loc_text}")
        allowed_hosts = {"lichess.org"}
        configured_host = urllib.parse.urlparse(server_url or "").hostname
        if configured_host:
            allowed_hosts.add(configured_host.lower())
        candidate_profile = sanitize_external_url(bot.profile_url)
        if candidate_profile and (urllib.parse.urlparse(candidate_profile).hostname or "").lower() in allowed_hosts:
            profile_href = candidate_profile
        else:
            profile_href = f"https://lichess.org/@/{urllib.parse.quote(bot.username, safe='')}"
        meta_parts.append(
            f"<a href='{html.escape(profile_href)}' style='color:{c['accent']};'>View on Lichess (@{html.escape(bot.username)})</a>"
        )
        self.meta_label.setText("<br>".join(meta_parts))

        # 4. Ratings with graphical speed icon assets (no "(58,653g)" character strings)
        rating_chunks = []
        for key, label in (
            ("bullet", "Bullet"),
            ("blitz", "Blitz"),
            ("rapid", "Rapid"),
            ("classical", "Classical"),
        ):
            if key in bot.perfs:
                icon_uri = _pixmap_to_data_uri(_render_speed_icon_pixmap(key, 16))
                img_html = f"<img src='{icon_uri}' width='14' height='14'> " if icon_uri else ""
                rating_chunks.append(f"{img_html}<b>{label}</b> {bot.perfs[key]}")
        ratings_html = "&nbsp;&nbsp;·&nbsp;&nbsp;".join(rating_chunks) if rating_chunks else "Unrated"
        if bot.total_games > 0:
            ratings_html += (
                f"<br><span style='color:{c['muted']}; font-size:11px; font-weight:normal;'>"
                f"Total Games: {bot.total_games:,} &nbsp;(Wins: {bot.wins:,} · Draws: {bot.draws:,} · Losses: {bot.losses:,})"
                f"</span>"
            )
        self.ratings_label.setText(ratings_html)

        # 5. Description (Bio) & External Links
        html_blocks = [f"<body style='background-color:{c['browser_bg']}; color:{c['text']}; margin:0;'>"]
        if bot.bio:
            escaped_bio = html.escape(bot.bio).replace("\n", "<br>")
            html_blocks.append(f"<p style='color:{c['text']}; margin-top:0; line-height:1.35;'>{escaped_bio}</p>")
        else:
            html_blocks.append(f"<p style='color:{c['muted']}; margin-top:0;'><i>No bio description provided on Lichess.</i></p>")

        if bot.links:
            link_items = []
            for raw_link in bot.links.splitlines():
                link = raw_link.strip()
                if not link:
                    continue
                href = link if link.startswith(("http://", "https://")) else f"https://{link}"
                safe_href = sanitize_external_url(href)
                if safe_href:
                    link_items.append(
                        f"<li><a href='{html.escape(safe_href)}' style='color:{c['link']};'>{html.escape(link)}</a></li>"
                    )
                else:
                    link_items.append(f"<li>{html.escape(link)}</li>")
            if link_items:
                html_blocks.append(
                    f"<p style='color:{c['text']}; margin-bottom:2px;'><b>Links &amp; Resources:</b></p>"
                    f"<ul style='color:{c['text']}; margin-top:2px; padding-left:18px;'>{''.join(link_items)}</ul>"
                )
        html_blocks.append("</body>")
        self.description_browser.setHtml("".join(html_blocks))


class LichessChallengeDialog(QDialog):
    """Issue a Lichess player/bot challenge or Quick Pairing seek using common time controls."""

    operation_finished = Signal(bool, str, str)
    bots_loaded = Signal(bool, object, str)
    bot_assets_loaded = Signal(str, object, object)

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.client = owner.lichess
        self.game = owner.game
        self._busy = False
        self._loading_bots = False
        self._bots_loaded_once = False
        self._online_bots: list[LichessAccount] = []
        self._bot_by_username: dict[str, LichessAccount] = {}
        self._bot_assets_cache: dict[str, dict[str, bytes]] = {}
        self._selected_bot: LichessAccount | None = None
        self._pending_challenge_id = ""
        self.started_game_id = ""
        self.setObjectName("lichessChallengeDialog")
        self.setWindowTitle("Lichess Challenge & Quick Pairing")
        self.setMinimumWidth(840)

        root_layout = QVBoxLayout(self)
        account_name = self.client.account.display_name if self.client.account else "Lichess"
        self.header_label = QLabel(f"Signed in as {account_name}. Choose opponent and time control:")
        self.header_label.setObjectName("lichessChallengeHeader")
        self.header_label.setWordWrap(True)
        root_layout.addWidget(self.header_label)

        content_row = QHBoxLayout()
        content_row.setSpacing(16)
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)

        self.form = QFormLayout()

        self.mode_combo = QComboBox()
        self.mode_combo.setObjectName("lichessChallengeMode")
        self.mode_combo.addItem("Challenge a Player by Username", "player")
        self.mode_combo.addItem("Quick Pairing (Lobby Seek)", "seek")
        saved_mode = self.game.cfg.get("lichess_challenge_mode", "player")
        if saved_mode not in ("player", "seek"):
            saved_mode = "player"
        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(saved_mode)))

        self.online_bot_row = QWidget()
        bot_row_layout = QHBoxLayout(self.online_bot_row)
        bot_row_layout.setContentsMargins(0, 0, 0, 0)
        self.online_bot_combo = QComboBox()
        self.online_bot_combo.setObjectName("lichessOnlineBotCombo")
        self.online_bot_combo.addItem("Select an online bot…", "")
        self.refresh_bots_button = QPushButton("Refresh")
        self.refresh_bots_button.setObjectName("lichessRefreshBotsButton")
        self.refresh_bots_button.setToolTip("Fetch online bots and their ratings from Lichess")
        self.refresh_bots_button.clicked.connect(self.refresh_online_bots)
        bot_row_layout.addWidget(self.online_bot_combo, 1)
        bot_row_layout.addWidget(self.refresh_bots_button)

        self.opponent_edit = QLineEdit(self.game.cfg.get("lichess_opponent", ""))
        self.opponent_edit.setObjectName("lichessOpponentEdit")
        self.opponent_edit.setPlaceholderText("Lichess username to challenge (or pick an online bot above)")

        self.preset_combo = QComboBox()
        self.preset_combo.setObjectName("lichessTimeControlPreset")

        self.custom_minutes_spin = QSpinBox()
        self.custom_minutes_spin.setObjectName("lichessCustomMinutes")
        self.custom_minutes_spin.setRange(1, 180)
        self.custom_minutes_spin.setSuffix(" min")
        self.custom_minutes_spin.setValue(int(self.game.cfg.get("lichess_custom_minutes", 10)))

        self.custom_increment_spin = QSpinBox()
        self.custom_increment_spin.setObjectName("lichessCustomIncrement")
        self.custom_increment_spin.setRange(0, 180)
        self.custom_increment_spin.setSuffix(" sec")
        self.custom_increment_spin.setValue(int(self.game.cfg.get("lichess_custom_increment", 0)))

        self.color_combo = QComboBox()
        self.color_combo.setObjectName("lichessColorCombo")
        self.color_combo.addItem("Random", "random")
        self.color_combo.addItem("White", "white")
        self.color_combo.addItem("Black", "black")
        saved_color = self.game.cfg.get("lichess_color", "random")
        self.color_combo.setCurrentIndex(max(0, self.color_combo.findData(saved_color)))

        self.rated_combo = QComboBox()
        self.rated_combo.setObjectName("lichessRatedCombo")
        self.rated_combo.addItem("Casual (Unrated)", False)
        self.rated_combo.addItem("Rated", True)
        self.rated_combo.setCurrentIndex(1 if self.game.cfg.get("lichess_rated", False) else 0)

        self.form.addRow("Game Mode", self.mode_combo)
        self.form.addRow("Online Bots", self.online_bot_row)
        self.form.addRow("Opponent Username", self.opponent_edit)
        self.form.addRow("Time Control", self.preset_combo)
        self.form.addRow("Initial Time", self.custom_minutes_spin)
        self.form.addRow("Increment", self.custom_increment_spin)
        self.form.addRow("Your Side", self.color_combo)
        self.form.addRow("Game Type", self.rated_combo)
        left_layout.addLayout(self.form)

        self.rule_note = QLabel()
        self.rule_note.setObjectName("hint")
        self.rule_note.setWordWrap(True)
        left_layout.addWidget(self.rule_note)

        self.status_label = QLabel("")
        self.status_label.setObjectName("lichessChallengeStatus")
        self.status_label.setWordWrap(True)
        left_layout.addWidget(self.status_label)
        left_layout.addStretch()

        # Separate Bot Profile, Description & Lichess Assets Pane
        self.bot_details_pane = LichessBotDetailsPane()
        self.bot_details_pane.setMinimumWidth(340)
        self.bot_avatar_label = self.bot_details_pane.avatar_label
        self.bot_title_label = self.bot_details_pane.title_label
        self.bot_meta_label = self.bot_details_pane.meta_label
        self.bot_flair_label = self.bot_details_pane.flair_label
        self.bot_flag_label = self.bot_details_pane.flag_label
        self.bot_asset_status_label = self.bot_details_pane.asset_status_label
        self.bot_ratings_label = self.bot_details_pane.ratings_label
        self.bot_description_browser = self.bot_details_pane.description_browser

        content_row.addWidget(left_panel, 3)
        content_row.addWidget(self.bot_details_pane, 2)
        root_layout.addLayout(content_row, 1)

        button_row = QHBoxLayout()
        self.submit_button = QPushButton("Send Challenge")
        self.submit_button.setObjectName("primary")
        self.submit_button.clicked.connect(self.start_challenge_or_seek)

        self.cancel_button = QPushButton("Close")
        self.cancel_button.setObjectName("lichessChallengeCancel")
        self.cancel_button.clicked.connect(self.reject)

        button_row.addStretch()
        button_row.addWidget(self.submit_button)
        button_row.addWidget(self.cancel_button)
        root_layout.addLayout(button_row)

        self.mode_combo.currentIndexChanged.connect(self._update_mode_fields)
        self.online_bot_combo.currentIndexChanged.connect(self._on_online_bot_selected)
        self.opponent_edit.textEdited.connect(self._on_opponent_text_edited)
        self.preset_combo.currentTextChanged.connect(self._update_custom_clock_visibility)
        self.operation_finished.connect(self._on_operation_finished)
        self.bots_loaded.connect(self._on_bots_loaded)
        self.bot_assets_loaded.connect(self._on_bot_assets_loaded)

        self._render_bot_pane(None)
        self._populate_presets(self.game.cfg.get("lichess_time_control", "Rapid 10+0"))
        self._update_mode_fields()

    def _render_bot_pane(self, bot: LichessAccount | None, assets: dict[str, bytes] | None = None):
        """Update the separate Bot Details pane with the selected bot's description, ratings, and Lichess imagery."""
        self._selected_bot = bot
        resolved_assets = assets if assets is not None else (
            self._bot_assets_cache.get(bot.username.lower(), {}) if bot is not None else None
        )
        self.bot_details_pane.render_bot(
            bot,
            resolved_assets,
            server_url=getattr(self.client, "server_url", "") or "",
        )

    def _request_bot_assets(self, bot: LichessAccount):
        key = bot.username.lower()
        if key in self._bot_assets_cache:
            self._render_bot_pane(bot, self._bot_assets_cache[key])
            return

        def worker():
            try:
                enriched_bot, assets = self.client.fetch_bot_details_and_assets(bot)
                try:
                    self.bot_assets_loaded.emit(bot.username, enriched_bot, assets)
                except RuntimeError:
                    pass
            except Exception:
                try:
                    self.bot_assets_loaded.emit(bot.username, bot, {})
                except RuntimeError:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    def _on_bot_assets_loaded(self, username: str, enriched_bot, assets):
        key = (username or "").strip().lower()
        if isinstance(assets, dict):
            self._bot_assets_cache[key] = assets
        if isinstance(enriched_bot, LichessAccount):
            self._bot_by_username[key] = enriched_bot
        if self._selected_bot is not None and self._selected_bot.username.lower() == key:
            target_bot = self._bot_by_username.get(key, self._selected_bot)
            self._render_bot_pane(target_bot, self._bot_assets_cache.get(key, {}))
            if not target_bot.asset_urls() and not self._bot_assets_cache.get(key):
                self.bot_asset_status_label.setText("Lichess Bot Emblem")
            elif not self._bot_assets_cache.get(key):
                self.bot_asset_status_label.setText("Lichess Bot Emblem")

    def _on_online_bot_selected(self, _index: int = 0):
        bot_username = str(self.online_bot_combo.currentData() or "").strip()
        if bot_username:
            self.opponent_edit.setText(bot_username)
            bot = self._bot_by_username.get(bot_username.lower())
            self.bot_details_pane.setVisible(self.mode_combo.currentData() == "player")
            self._render_bot_pane(bot)
            if bot is not None:
                self._request_bot_assets(bot)
        else:
            self._render_bot_pane(None)

    def _on_opponent_text_edited(self, text: str):
        typed = (text or "").strip().lower()
        self.online_bot_combo.blockSignals(True)
        matched_index = 0
        if typed:
            for idx in range(1, self.online_bot_combo.count()):
                data = str(self.online_bot_combo.itemData(idx) or "").strip().lower()
                if data == typed:
                    matched_index = idx
                    break
        self.online_bot_combo.setCurrentIndex(matched_index)
        self.online_bot_combo.blockSignals(False)
        bot = self._bot_by_username.get(typed) if matched_index > 0 else None
        self._render_bot_pane(bot)
        if bot is not None:
            self._request_bot_assets(bot)

    def set_online_bots(self, bots: list[LichessAccount]):
        """Populate the online bots dropdown with formatted 'bot: ratings' entries."""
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
        current_target = self.opponent_edit.text().strip().lower()
        self.online_bot_combo.blockSignals(True)
        self.online_bot_combo.clear()
        placeholder = (
            f"Select an online bot ({len(self._online_bots)} online)…"
            if self._online_bots
            else "No online bots available"
        )
        self.online_bot_combo.addItem(placeholder, "")
        selected_idx = 0
        for idx, bot in enumerate(self._online_bots, start=1):
            self.online_bot_combo.addItem(format_bot_summary(bot), bot.username)
            if current_target and bot.username.lower() == current_target:
                selected_idx = idx
        self.online_bot_combo.setCurrentIndex(selected_idx)
        self.online_bot_combo.blockSignals(False)
        if selected_idx > 0:
            bot = self._online_bots[selected_idx - 1]
            self._render_bot_pane(bot)
            self._request_bot_assets(bot)
        else:
            self._render_bot_pane(None)

    def refresh_online_bots(self):
        if self._loading_bots:
            return
        self._loading_bots = True
        self._bots_loaded_once = True
        self.refresh_bots_button.setEnabled(False)
        self.online_bot_combo.blockSignals(True)
        if self.online_bot_combo.count() == 0:
            self.online_bot_combo.addItem("Loading online bots…", "")
        else:
            self.online_bot_combo.setItemText(0, "Loading online bots…")
        self.online_bot_combo.blockSignals(False)

        def worker():
            try:
                bots = self.client.fetch_online_bots()
                self.bots_loaded.emit(True, bots, "")
            except Exception as exc:
                self.bots_loaded.emit(False, [], str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_bots_loaded(self, ok: bool, bots, error_message: str):
        self._loading_bots = False
        self.refresh_bots_button.setEnabled(not self._busy)
        if ok:
            self.set_online_bots(bots)
        else:
            self.online_bot_combo.blockSignals(True)
            self.online_bot_combo.clear()
            self.online_bot_combo.addItem("Select an online bot (click Refresh)…", "")
            self.online_bot_combo.blockSignals(False)
            if error_message and not self._busy:
                self.status_label.setText(error_message)
                self.status_label.setStyleSheet("color: #e36d65;")

    def _populate_presets(self, preferred: str):
        mode = self.mode_combo.currentData()
        presets = LICHESS_SEEK_PRESETS if mode == "seek" else LICHESS_CHALLENGE_PRESETS
        current = preferred or self.preset_combo.currentText() or "Rapid 10+0"
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItems([*presets, "Custom"])
        if current in presets or current == "Custom":
            self.preset_combo.setCurrentText(current)
        else:
            self.preset_combo.setCurrentText("Rapid 10+0")
        self.preset_combo.blockSignals(False)
        self._update_custom_clock_visibility()

    def _update_mode_fields(self):
        mode = self.mode_combo.currentData()
        current_preset = self.preset_combo.currentText()
        self._populate_presets(current_preset)
        self.custom_minutes_spin.setRange(8 if mode == "seek" else 3, 180)
        is_player_mode = mode == "player"
        self.form.setRowVisible(self.online_bot_row, is_player_mode)
        self.form.setRowVisible(self.opponent_edit, is_player_mode)
        self.bot_details_pane.setVisible(is_player_mode)
        if is_player_mode:
            self.submit_button.setText("Send Challenge")
            self.rule_note.setText(
                "Send a direct challenge to a Lichess user or select an online bot (Blitz, Rapid, or Classical)."
            )
            if not self._bots_loaded_once:
                self.refresh_online_bots()
        else:
            self.submit_button.setText("Find Opponent (Seek)")
            self.rule_note.setText(
                "Lichess Board API Quick Pairing (Lobby Seek) only accepts Rapid and Classical time controls (10+0 or slower)."
            )

    def _update_custom_clock_visibility(self):
        is_custom = self.preset_combo.currentText() == "Custom"
        self.form.setRowVisible(self.custom_minutes_spin, is_custom)
        self.form.setRowVisible(self.custom_increment_spin, is_custom)

    def current_options(self) -> LichessChallengeOptions:
        mode = self.mode_combo.currentData()
        opponent = self.opponent_edit.text().strip() or str(self.online_bot_combo.currentData() or "").strip()
        return LichessChallengeOptions(
            mode=mode,
            preset=self.preset_combo.currentText(),
            custom_minutes=self.custom_minutes_spin.value(),
            custom_increment=self.custom_increment_spin.value(),
            color=self.color_combo.currentData(),
            rated=bool(self.rated_combo.currentData()),
            opponent_username=opponent,
        )

    def _save_preferences(self, options: LichessChallengeOptions):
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

    def _set_busy(self, busy: bool, status_text: str = ""):
        self._busy = busy
        for widget in (
            self.mode_combo, self.online_bot_combo, self.refresh_bots_button,
            self.opponent_edit,
            self.preset_combo, self.custom_minutes_spin, self.custom_increment_spin,
            self.color_combo, self.rated_combo, self.submit_button,
        ):
            widget.setEnabled(not busy)
        self.cancel_button.setText("Cancel" if busy else "Close")
        if status_text:
            self.status_label.setText(status_text)
            self.status_label.setStyleSheet("color: #d5944a; font-weight: 600;")

    def start_challenge_or_seek(self):
        try:
            options = self.current_options()
            options.to_challenge_payload()
        except ValueError as exc:
            QMessageBox.warning(self, "Lichess Challenge", str(exc))
            return

        self._save_preferences(options)
        self._pending_challenge_id = ""
        if options.mode == "player":
            self._set_busy(True, f"Challenging {options.opponent_username} ({options.preset})…")
        else:
            self._set_busy(True, f"Searching Lichess lobby for {options.preset} opponent…")

        def worker():
            try:
                if options.mode == "seek":
                    game_id = self.client.start_seek(options)
                    if not game_id:
                        self.operation_finished.emit(False, "", "Lobby seek cancelled.")
                        return
                    self.operation_finished.emit(
                        True, game_id, f"Matched on Lichess ({options.preset}, ID: {game_id})."
                    )
                    return

                if options.mode == "player":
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
                                self.operation_finished.emit(
                                    True, gid, f"Challenge accepted by {options.opponent_username} (ID: {gid})."
                                )
                                return
                        elif etype == "challengeDeclined":
                            declined = event.get("challenge") or {}
                            if not cid or str(declined.get("id") or "") == cid:
                                reason = declined.get("declineReason") or "declined"
                                self._pending_challenge_id = ""
                                self.operation_finished.emit(
                                    False, "", f"Challenge to {options.opponent_username} was declined ({reason})."
                                )
                                return
                        elif etype == "challengeCanceled":
                            canceled = event.get("challenge") or {}
                            if not cid or str(canceled.get("id") or "") == cid:
                                self._pending_challenge_id = ""
                                self.operation_finished.emit(False, "", "Challenge cancelled.")
                                return
                    self.operation_finished.emit(False, "", "Challenge cancelled.")
            except Exception as exc:
                self._pending_challenge_id = ""
                self.operation_finished.emit(False, "", str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_operation_finished(self, ok: bool, game_id: str, message: str):
        self._set_busy(False)
        if ok and game_id:
            self.started_game_id = game_id
            self.status_label.setText(message)
            self.status_label.setStyleSheet("color: #80bfab; font-weight: 600;")
            self.owner.on_lichess_game_matched(game_id, self.current_options(), message)
            self.accept()
        else:
            self.status_label.setText(message)
            self.status_label.setStyleSheet("color: #e36d65;")

    def cancel_active_operation(self):
        cid = self._pending_challenge_id
        self._pending_challenge_id = ""
        self.client.cancel_seek()
        self.client.stop_event_stream()
        if cid:
            threading.Thread(
                target=lambda: self._safe_cancel_challenge(cid),
                daemon=True,
            ).start()

    def _safe_cancel_challenge(self, challenge_id: str):
        try:
            self.client.cancel_challenge(challenge_id)
        except Exception:
            pass

    def reject(self):
        if self._busy:
            self.cancel_active_operation()
            self._set_busy(False, "Cancelled.")
            return
        super().reject()


class LichessHistoryDialog(QDialog):
    """Browse a Lichess user's recent game history and load any game onto the board."""

    games_loaded = Signal(bool, object, str)
    pgn_loaded = Signal(bool, object, str)

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.client = owner.lichess
        self.game = owner.game
        self._busy = False
        self._games: list[LichessGameSummary] = []
        self._last_loaded_query: tuple[str, str, object, int] | None = None
        self._pending_query: tuple[str, str, object, int] | None = None
        self.loaded_game_id = ""
        self.setObjectName("lichessHistoryDialog")
        self.setWindowTitle("Lichess Game History")
        self.setMinimumSize(860, 520)

        layout = QVBoxLayout(self)

        default_user = (
            self.client.account.username
            if self.client.account is not None
            else self.game.cfg.get("lichess_username", "")
        )
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Username:"))
        self.username_edit = QLineEdit(default_user)
        self.username_edit.setObjectName("lichessHistoryUsername")
        self.username_edit.setPlaceholderText("Lichess username")
        self.username_edit.returnPressed.connect(self.fetch_games)
        self.username_edit.editingFinished.connect(self._on_filter_changed)
        filter_row.addWidget(self.username_edit, 2)

        filter_row.addWidget(QLabel("Speed:"))
        self.perf_combo = QComboBox()
        self.perf_combo.setObjectName("lichessHistoryPerf")
        self.perf_combo.addItem("All", "")
        self.perf_combo.addItem("Bullet", "bullet")
        self.perf_combo.addItem("Blitz", "blitz")
        self.perf_combo.addItem("Rapid", "rapid")
        self.perf_combo.addItem("Classical", "classical")
        self.perf_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self.perf_combo)

        filter_row.addWidget(QLabel("Type:"))
        self.rated_combo = QComboBox()
        self.rated_combo.setObjectName("lichessHistoryRated")
        self.rated_combo.addItem("All", None)
        self.rated_combo.addItem("Rated", True)
        self.rated_combo.addItem("Casual", False)
        self.rated_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self.rated_combo)

        filter_row.addWidget(QLabel("Max:"))
        self.max_spin = QSpinBox()
        self.max_spin.setObjectName("lichessHistoryMax")
        self.max_spin.setRange(5, 100)
        self.max_spin.setValue(30)
        self.max_spin.valueChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self.max_spin)
        layout.addLayout(filter_row)

        self.table = QTableWidget(0, 8)
        self.table.setObjectName("lichessHistoryTable")
        self.table.setHorizontalHeaderLabels(["Date", "Speed", "White", "Black", "Result", "Moves", "Opening", "Type"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.itemDoubleClicked.connect(lambda _item: self.load_selected_game())
        layout.addWidget(self.table, 1)

        self.status_label = QLabel("Enter a Lichess username and press Enter to load games.")
        self.status_label.setObjectName("lichessHistoryStatus")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        button_row = QHBoxLayout()
        self.open_web_button = QPushButton("View on Lichess…")
        self.open_web_button.setObjectName("lichessHistoryOpenWeb")
        self.open_web_button.clicked.connect(self.open_selected_on_lichess)

        self.load_button = QPushButton("Load Game on Board")
        self.load_button.setObjectName("primary")
        self.load_button.clicked.connect(self.load_selected_game)

        self.close_button = QPushButton("Close")
        self.close_button.setObjectName("lichessHistoryClose")
        self.close_button.clicked.connect(self.reject)

        button_row.addWidget(self.open_web_button)
        button_row.addStretch()
        button_row.addWidget(self.load_button)
        button_row.addWidget(self.close_button)
        layout.addLayout(button_row)

        self.games_loaded.connect(self._on_games_loaded)
        self.pgn_loaded.connect(self._on_pgn_loaded)
        self._update_buttons()

        if default_user.strip():
            self.fetch_games()

    def _selected_game(self) -> LichessGameSummary | None:
        row = self.table.currentRow()
        if 0 <= row < len(self._games):
            return self._games[row]
        return None

    def _update_buttons(self):
        has_sel = self._selected_game() is not None
        self.load_button.setEnabled(not self._busy and has_sel)
        self.open_web_button.setEnabled(not self._busy and has_sel)

    def _current_query_key(self) -> tuple[str, str, object, int]:
        return (
            self.username_edit.text().strip().lower(),
            str(self.perf_combo.currentData() or ""),
            self.rated_combo.currentData(),
            self.max_spin.value(),
        )

    def _on_filter_changed(self):
        if self._busy:
            return
        query_key = self._current_query_key()
        if not query_key[0] or query_key == self._last_loaded_query:
            return
        self.fetch_games()

    def _set_busy(self, busy: bool, status_text: str = ""):
        self._busy = busy
        for widget in (self.username_edit, self.perf_combo, self.rated_combo, self.max_spin):
            widget.setEnabled(not busy)
        self._update_buttons()
        if status_text:
            self.status_label.setText(status_text)
            self.status_label.setStyleSheet("color: #d5944a; font-weight: 600;")

    def fetch_games(self):
        username = self.username_edit.text().strip()
        if not username:
            QMessageBox.warning(self, "Lichess Game History", "Enter a Lichess username first.")
            return
        perf = str(self.perf_combo.currentData() or "")
        rated = self.rated_combo.currentData()
        max_games = self.max_spin.value()
        self._pending_query = self._current_query_key()
        self._set_busy(True, f"Fetching recent games for {username}…")

        def worker():
            try:
                games = self.client.fetch_user_games(
                    username,
                    max_games=max_games,
                    perf_type=perf,
                    rated=rated,
                )
                self.games_loaded.emit(True, games, f"Loaded {len(games)} game(s) for {username}.")
            except Exception as exc:
                self.games_loaded.emit(False, [], str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_games_loaded(self, ok: bool, games, message: str):
        self._set_busy(False)
        if not ok:
            self._last_loaded_query = None
            self.status_label.setText(message)
            self.status_label.setStyleSheet("color: #e36d65;")
            return
        self._last_loaded_query = self._pending_query
        self._games = list(games or [])
        self.table.setRowCount(len(self._games))
        for row, summary in enumerate(self._games):
            values = (
                summary.date_label,
                summary.speed.title(),
                summary.side_label(True),
                summary.side_label(False),
                summary.result_label,
                str(summary.move_count) if summary.move_count > 0 else "—",
                summary.opening_label,
                "Rated" if summary.rated else "Casual",
            )
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                if col in (1, 4, 5, 7):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, col, item)
        if self._games:
            self.table.selectRow(0)
        self.status_label.setText(message)
        self.status_label.setStyleSheet("color: #80bfab;")
        self._update_buttons()

    def open_selected_on_lichess(self):
        summary = self._selected_game()
        if summary is None:
            return
        try:
            gid = validate_game_id(summary.game_id)
        except ValueError:
            return
        base = self.client.server_url.rstrip("/")
        safe_url = sanitize_external_url(
            f"{base}/{urllib.parse.quote(gid, safe='')}",
            allow_localhost_http=True,
        )
        if safe_url:
            webbrowser.open(safe_url)

    def load_selected_game(self):
        summary = self._selected_game()
        if summary is None:
            return
        if not summary.is_supported_variant:
            self.owner.load_lichess_history_game(summary, "")
            return
        if summary.pgn:
            self._finish_load(summary, summary.pgn)
            return
        self._set_busy(True, f"Exporting PGN for game {summary.game_id}…")

        def worker():
            try:
                pgn_text = self.client.fetch_game_pgn(summary.game_id)
                self.pgn_loaded.emit(True, (summary, pgn_text), "")
            except Exception as exc:
                self.pgn_loaded.emit(False, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_pgn_loaded(self, ok: bool, payload, error_message: str):
        self._set_busy(False)
        if not ok or not payload:
            self.status_label.setText(error_message or "Could not export game PGN.")
            self.status_label.setStyleSheet("color: #e36d65;")
            return
        summary, pgn_text = payload
        self._finish_load(summary, pgn_text)

    def _finish_load(self, summary: LichessGameSummary, pgn_text: str):
        if self.owner.load_lichess_history_game(summary, pgn_text):
            self.loaded_game_id = summary.game_id
            self.accept()


def _render_opponent_initials_pixmap(name: str, size: int = 44, accent_hex: str = "#4a90e2") -> QPixmap:
    """Render a clean circular-style dark initials badge when no avatar image is available."""
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(QPen(QColor(accent_hex), 1.5))
    painter.setBrush(QColor("#1e2736"))
    painter.drawRoundedRect(1, 1, size - 2, size - 2, 10, 10)
    clean = "".join(ch for ch in (name or "OP").strip() if ch.isalnum())
    initials = (clean[:2] or "OP").upper()
    painter.setPen(QColor("#e8eef8"))
    painter.setFont(QFont("Segoe UI", max(10, int(size * 0.32)), QFont.Weight.Bold))
    painter.drawText(0, 0, size, size, int(Qt.AlignmentFlag.AlignCenter), initials)
    painter.end()
    return pixmap


class LichessChatDialog(QDialog):
    """Compact modeless opponent dossier and live game chat popup anchored top-right."""

    _PERF_CARDS = (
        ("bullet", "Bullet"),
        ("blitz", "Blitz"),
        ("rapid", "Rapid"),
        ("classical", "Classical"),
    )
    _QUICK_CHATS = ("gl hf", "gg", "Thanks!", "Rematch?")

    def __init__(self, owner):
        super().__init__(
            owner,
            Qt.WindowType.Dialog | Qt.WindowType.WindowMinimizeButtonHint | Qt.WindowType.WindowCloseButtonHint,
        )
        self.owner = owner
        if owner is not None and owner.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
            self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self._game_id = ""
        self._opponent_name = "Opponent"
        self._opponent_title = ""
        self._opponent_rating: int | None = None
        self._speed = "rapid"
        self._rated = False
        self._profile_url = ""
        self._my_username = ""
        self._pending_self_texts: list[str] = []
        self._dossier: LichessOpponentDossier | None = None
        self._drawer_expanded = True
        self._docked = False
        self._collapsed = False
        self._unread_count = 0
        self._expanded_size = None

        self.setObjectName("lichessChatPopup")
        self.setWindowTitle("Lichess Game Chat")
        self.setMinimumSize(340, 380)
        self.resize(372, 512)

        self._outer_layout = QVBoxLayout(self)
        self._outer_layout.setContentsMargins(0, 0, 0, 0)
        self._outer_layout.setSpacing(0)

        self.content_widget = QWidget()
        self.content_widget.setObjectName("lichessChatContent")
        layout = QVBoxLayout(self.content_widget)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(7)
        self._outer_layout.addWidget(self.content_widget)

        # Compact Window Control Bar (always visible whether expanded, collapsed, or docked)
        self.control_bar = QWidget()
        self.control_bar.setObjectName("lichessChatControlBar")
        cb_lay = QHBoxLayout(self.control_bar)
        cb_lay.setContentsMargins(0, 0, 0, 0)
        cb_lay.setSpacing(5)

        self.compact_summary_label = QLabel("Lichess Opponent")
        self.compact_summary_label.setObjectName("lichessChatCompactSummary")
        self.compact_summary_label.setTextFormat(Qt.TextFormat.PlainText)
        cb_lay.addWidget(self.compact_summary_label, 1)

        self.unread_badge = QLabel("")
        self.unread_badge.setObjectName("lichessChatUnreadBadge")
        self.unread_badge.setTextFormat(Qt.TextFormat.PlainText)
        self.unread_badge.hide()
        cb_lay.addWidget(self.unread_badge)

        self.collapse_button = QPushButton("—")
        self.collapse_button.setObjectName("lichessChatCollapseBtn")
        self.collapse_button.setFixedSize(26, 22)
        self.collapse_button.setToolTip("Minimize chat to header icon")
        self.collapse_button.clicked.connect(self.toggle_collapsed)
        cb_lay.addWidget(self.collapse_button)

        self.dock_button = QPushButton("Dock")
        self.dock_button.setObjectName("lichessChatDockBtn")
        self.dock_button.setFixedHeight(22)
        self.dock_button.setToolTip("Dock into right sidebar")
        self.dock_button.clicked.connect(self.toggle_docked)
        cb_lay.addWidget(self.dock_button)
        layout.addWidget(self.control_bar)

        self.body_container = QWidget()
        body_lay = QVBoxLayout(self.body_container)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(7)
        layout.addWidget(self.body_container, 1)

        # 1. Opponent Header Card
        self.header_card = QFrame()
        self.header_card.setObjectName("lichessChatHeaderCard")
        hc_layout = QHBoxLayout(self.header_card)
        hc_layout.setContentsMargins(9, 8, 9, 8)
        hc_layout.setSpacing(9)

        self.avatar_label = QLabel()
        self.avatar_label.setObjectName("lichessChatAvatar")
        self.avatar_label.setFixedSize(44, 44)
        self.avatar_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hc_layout.addWidget(self.avatar_label, 0, Qt.AlignmentFlag.AlignTop)

        id_col = QVBoxLayout()
        id_col.setContentsMargins(0, 0, 0, 0)
        id_col.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(5)

        self.title_badge = QLabel("")
        self.title_badge.setObjectName("lichessChatTitleBadge")
        self.title_badge.setTextFormat(Qt.TextFormat.PlainText)
        self.title_badge.hide()
        name_row.addWidget(self.title_badge)

        self.header_label = QLabel("Opponent")
        self.header_label.setObjectName("lichessChatHeader")
        self.header_label.setTextFormat(Qt.TextFormat.PlainText)
        name_row.addWidget(self.header_label)

        self.flag_label = QLabel()
        self.flag_label.setObjectName("lichessChatFlag")
        self.flag_label.setFixedSize(18, 13)
        self.flag_label.hide()
        name_row.addWidget(self.flag_label)

        self.profile_link_btn = QPushButton("↗")
        self.profile_link_btn.setObjectName("lichessChatProfileLink")
        self.profile_link_btn.setFixedSize(20, 20)
        self.profile_link_btn.setToolTip("Open opponent profile on Lichess")
        self.profile_link_btn.clicked.connect(self._open_profile_url)
        name_row.addWidget(self.profile_link_btn)
        name_row.addStretch(1)
        id_col.addLayout(name_row)

        self.subtitle_label = QLabel("Loading opponent profile…")
        self.subtitle_label.setObjectName("lichessChatSubtitle")
        self.subtitle_label.setTextFormat(Qt.TextFormat.PlainText)
        self.subtitle_label.setWordWrap(True)
        id_col.addWidget(self.subtitle_label)
        hc_layout.addLayout(id_col, 1)

        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(3)
        right_col.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)

        self.active_rating_label = QLabel("—")
        self.active_rating_label.setObjectName("lichessChatActiveRating")
        self.active_rating_label.setTextFormat(Qt.TextFormat.PlainText)
        self.active_rating_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        right_col.addWidget(self.active_rating_label)

        self.streak_badge = QLabel("")
        self.streak_badge.setObjectName("lichessChatStreak")
        self.streak_badge.setTextFormat(Qt.TextFormat.PlainText)
        self.streak_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.streak_badge.hide()
        right_col.addWidget(self.streak_badge, 0, Qt.AlignmentFlag.AlignRight)

        self.form_dots_widget = QWidget()
        self.form_dots_layout = QHBoxLayout(self.form_dots_widget)
        self.form_dots_layout.setContentsMargins(0, 1, 0, 0)
        self.form_dots_layout.setSpacing(3)
        self._form_dot_labels: list[QLabel] = []
        for _ in range(5):
            dot = QLabel("")
            dot.setFixedSize(14, 14)
            dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
            dot.hide()
            self._form_dot_labels.append(dot)
            self.form_dots_layout.addWidget(dot)
        self.form_dots_widget.hide()
        right_col.addWidget(self.form_dots_widget, 0, Qt.AlignmentFlag.AlignRight)

        hc_layout.addLayout(right_col)
        body_lay.addWidget(self.header_card)

        # 2. 4-Column Ratings Strip
        ratings_row = QHBoxLayout()
        ratings_row.setContentsMargins(0, 0, 0, 0)
        ratings_row.setSpacing(5)
        self._perf_cards_widgets: dict[str, tuple[QFrame, QLabel, QLabel]] = {}
        for key, title_txt in self._PERF_CARDS:
            card = QFrame()
            card.setObjectName(f"lichessChatPerf_{key}")
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(6, 4, 6, 4)
            c_lay.setSpacing(1)
            top_line = QHBoxLayout()
            top_line.setContentsMargins(0, 0, 0, 0)
            top_line.setSpacing(3)
            icon_lbl = QLabel()
            icon_lbl.setFixedSize(12, 12)
            icon_lbl.setPixmap(_render_speed_icon_pixmap(key, 12))
            top_line.addWidget(icon_lbl)
            name_lbl = QLabel(title_txt)
            name_lbl.setTextFormat(Qt.TextFormat.PlainText)
            top_line.addWidget(name_lbl)
            top_line.addStretch(1)
            val_lbl = QLabel("—")
            val_lbl.setTextFormat(Qt.TextFormat.PlainText)
            c_lay.addLayout(top_line)
            c_lay.addWidget(val_lbl)
            ratings_row.addWidget(card, 1)
            self._perf_cards_widgets[key] = (card, name_lbl, val_lbl)
        body_lay.addLayout(ratings_row)

        # 3. Collapsible Player Info & Record Drawer
        self.drawer_card = QFrame()
        self.drawer_card.setObjectName("lichessChatDrawer")
        dr_lay = QVBoxLayout(self.drawer_card)
        dr_lay.setContentsMargins(8, 5, 8, 6)
        dr_lay.setSpacing(4)

        self.drawer_toggle = QPushButton("▾ Player Info && Record")
        self.drawer_toggle.setObjectName("lichessChatDrawerToggle")
        self.drawer_toggle.clicked.connect(self._toggle_drawer)
        dr_lay.addWidget(self.drawer_toggle)

        self.drawer_body = QWidget()
        db_lay = QVBoxLayout(self.drawer_body)
        db_lay.setContentsMargins(0, 0, 0, 0)
        db_lay.setSpacing(3)
        self.bio_label = QLabel("")
        self.bio_label.setTextFormat(Qt.TextFormat.PlainText)
        self.bio_label.setWordWrap(True)
        self.bio_label.hide()
        db_lay.addWidget(self.bio_label)

        self.record_label = QLabel("Fetching rating record…")
        self.record_label.setTextFormat(Qt.TextFormat.PlainText)
        self.record_label.setWordWrap(True)
        db_lay.addWidget(self.record_label)
        dr_lay.addWidget(self.drawer_body)
        body_lay.addWidget(self.drawer_card)

        # 4. Recessed Live Chat Log
        self.messages_view = QTextBrowser()
        self.messages_view.setObjectName("lichessChatLog")
        self.messages_view.setOpenLinks(False)
        self.messages_view.setStyleSheet(
            "QTextBrowser { background: #0f1318; color: #e8eaf0; border: 1px solid #353f4d; border-radius: 4px; padding: 5px; }"
        )
        body_lay.addWidget(self.messages_view, 1)

        # 5. Quick-Chat Chips + Input Row
        chips_row = QHBoxLayout()
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(5)
        self._quick_buttons: list[QPushButton] = []
        for phrase in self._QUICK_CHATS:
            btn = QPushButton(phrase)
            btn.setObjectName("lichessChatQuickChip")
            btn.clicked.connect(lambda _checked=False, p=phrase: self._send_text(p))
            chips_row.addWidget(btn)
            self._quick_buttons.append(btn)
        chips_row.addStretch(1)
        body_lay.addLayout(chips_row)

        input_row = QHBoxLayout()
        input_row.setSpacing(6)
        self.input_edit = QLineEdit()
        self.input_edit.setObjectName("lichessChatInput")
        self.input_edit.setMaxLength(140)
        self.input_edit.setPlaceholderText("Send a message…")
        self.input_edit.returnPressed.connect(self.submit_message)
        input_row.addWidget(self.input_edit, 1)

        self.send_button = QPushButton("Send")
        self.send_button.setObjectName("lichessChatSendButton")
        self.send_button.clicked.connect(self.submit_message)
        input_row.addWidget(self.send_button)
        body_lay.addLayout(input_row)

        self.status_label = QLabel("")
        self.status_label.setObjectName("lichessChatStatus")
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #9ba8b8; font-size: 11px;")
        self.status_label.hide()
        body_lay.addWidget(self.status_label)

        self._apply_theme_styles()

    def _palette(self) -> dict[str, str]:
        theme_name = getattr(self.owner, "interface_theme", "Blue") if self.owner is not None else "Blue"
        return THEMES.get(theme_name, THEMES["Blue"])

    def _apply_theme_styles(self):
        p = self._palette()
        panel = p["sidebar"]
        panel_alt = p["input"]
        border = p["border"]
        accent = p["accent"]
        text = p["text"]
        muted = p["muted"]

        self.header_card.setStyleSheet(
            f"QFrame#lichessChatHeaderCard {{ background: {panel}; border: 1px solid {border}; border-radius: 7px; }}"
        )
        self.header_label.setStyleSheet(f"color: {text}; font-size: 13px; font-weight: 700;")
        self.subtitle_label.setStyleSheet(f"color: {muted}; font-size: 11px;")
        self.active_rating_label.setStyleSheet(f"color: {text}; font-size: 13px; font-weight: 700;")
        self.title_badge.setStyleSheet(
            "background: rgba(213, 148, 74, 0.22); color: #f0b267; border: 1px solid #d5944a; "
            "border-radius: 4px; padding: 0px 4px; font-size: 10px; font-weight: 700;"
        )
        self.profile_link_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {muted}; border: 1px solid transparent; border-radius: 4px; font-size: 11px; }}"
            f"QPushButton:hover {{ color: {text}; border-color: {border}; background: {panel_alt}; }}"
        )
        self.drawer_card.setStyleSheet(
            f"QFrame#lichessChatDrawer {{ background: {panel}; border: 1px solid {border}; border-radius: 6px; }}"
        )
        self.drawer_toggle.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {text}; font-size: 11px; font-weight: 600; text-align: left; padding: 0px; }}"
            f"QPushButton:hover {{ color: {accent}; }}"
        )
        self.bio_label.setStyleSheet(f"color: {text}; font-size: 11px; font-style: italic;")
        self.record_label.setStyleSheet(f"color: {muted}; font-size: 11px;")
        chip_css = (
            f"QPushButton {{ background: {panel_alt}; color: {text}; border: 1px solid {border}; border-radius: 10px; padding: 2px 8px; font-size: 11px; }}"
            f"QPushButton:hover {{ border-color: {accent}; }}"
        )
        for btn in self._quick_buttons:
            btn.setStyleSheet(chip_css)
        ctrl_btn_css = (
            f"QPushButton {{ background: {panel_alt}; color: {muted}; border: 1px solid {border}; border-radius: 5px; padding: 1px 7px; font-size: 11px; font-weight: 600; }}"
            f"QPushButton:hover {{ color: {text}; border-color: {accent}; }}"
        )
        self.collapse_button.setStyleSheet(ctrl_btn_css)
        self.dock_button.setStyleSheet(ctrl_btn_css)
        self.compact_summary_label.setStyleSheet(f"color: {muted}; font-size: 11px; font-weight: 600;")
        self.unread_badge.setStyleSheet(
            "background: rgba(67, 160, 71, 0.24); color: #81e6a8; border: 1px solid #43a047; "
            "border-radius: 8px; padding: 0px 6px; font-size: 10px; font-weight: 700;"
        )
        self._refresh_perf_card_styles()

    @property
    def is_docked(self) -> bool:
        return self._docked

    @property
    def is_collapsed(self) -> bool:
        return self._collapsed

    def _update_compact_summary(self):
        speed_lbl = self._speed.capitalize()
        rat_txt = f" · {self._opponent_rating} {speed_lbl}" if self._opponent_rating is not None else f" · {speed_lbl}"
        self.compact_summary_label.setText(f"{self._opponent_name}{rat_txt}")
        self._refresh_unread_indicators()

    def _notify_owner_header(self):
        if self.owner is not None and hasattr(self.owner, "refresh_header_controls"):
            self.owner.refresh_header_controls()

    def changeEvent(self, event):
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized() and not self._docked:
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
            self.set_collapsed(True)
            return
        super().changeEvent(event)

    def _refresh_unread_indicators(self):
        if self._unread_count > 0:
            self.unread_badge.setText(f"• {self._unread_count} new")
            self.unread_badge.show()
        else:
            self.unread_badge.clear()
            self.unread_badge.hide()
        tabs = getattr(self.owner, "sidebar_tabs", None)
        if self._docked and tabs is not None:
            idx = tabs.indexOf(self.content_widget)
            if idx != -1:
                tabs.setTabText(idx, f"Chat ({self._unread_count})" if self._unread_count > 0 else "Chat")
        self._notify_owner_header()

    def clear_unread(self):
        if self._unread_count != 0:
            self._unread_count = 0
            self._refresh_unread_indicators()

    def _attach_content_to_dialog(self):
        tabs = getattr(self.owner, "sidebar_tabs", None) if self.owner is not None else None
        if tabs is not None:
            idx = tabs.indexOf(self.content_widget)
            if idx != -1:
                tabs.removeTab(idx)
        if self.content_widget.parent() is not self:
            self.content_widget.setParent(self)
        if self._outer_layout.indexOf(self.content_widget) == -1:
            self._outer_layout.addWidget(self.content_widget)
        # Qt hides child widgets on setParent()/removeTab(); explicitly show them again.
        self.content_widget.show()
        self.body_container.show()
        self._outer_layout.activate()

    def _attach_content_to_sidebar(self, *, select: bool = True) -> bool:
        tabs = getattr(self.owner, "sidebar_tabs", None) if self.owner is not None else None
        if tabs is None:
            return False
        if self._outer_layout.indexOf(self.content_widget) != -1:
            self._outer_layout.removeWidget(self.content_widget)
        idx = tabs.indexOf(self.content_widget)
        if idx == -1:
            idx = tabs.addTab(self.content_widget, "Chat")
        tabs.setTabEnabled(idx, True)
        self.content_widget.show()
        self.body_container.show()
        if select:
            tabs.setCurrentIndex(idx)
        return True

    def restore_from_minimized(self):
        if self._collapsed:
            self.set_collapsed(False)
        elif self._docked:
            self._attach_content_to_sidebar(select=True)
        else:
            self._attach_content_to_dialog()
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
            self.show()
            self.raise_()

    def set_collapsed(self, collapsed: bool):
        want = bool(collapsed)
        if want == self._collapsed:
            if not want:
                self.clear_unread()
                if self._docked:
                    self._attach_content_to_sidebar(select=True)
                else:
                    self._attach_content_to_dialog()
                self._notify_owner_header()
            return
        self._collapsed = want
        tabs = getattr(self.owner, "sidebar_tabs", None) if self.owner is not None else None
        if want:
            if not self._docked and self.height() > 80:
                self._expanded_size = self.size()
            if self._docked and tabs is not None:
                idx = tabs.indexOf(self.content_widget)
                if idx != -1:
                    tabs.removeTab(idx)
                moves_panel = getattr(self.owner, "moves_panel", None)
                if moves_panel is not None:
                    tabs.setCurrentWidget(moves_panel)
            self.hide()
            self.collapse_button.setText("▢")
            self.collapse_button.setToolTip("Expand chat & profile")
        else:
            self.clear_unread()
            if self._docked and self._attach_content_to_sidebar(select=True):
                self.hide()
            else:
                self._attach_content_to_dialog()
                self.setMinimumSize(340, 380)
                restored = self._expanded_size
                self.resize(restored.width() if restored else 372, restored.height() if restored else 512)
                self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
                self.position_top_right()
                self.show()
                self.raise_()
            self.collapse_button.setText("—")
            self.collapse_button.setToolTip("Minimize chat to header icon")
        self._notify_owner_header()

    def toggle_collapsed(self):
        self.set_collapsed(not self._collapsed)

    def set_docked(self, docked: bool):
        want = bool(docked)
        tabs = getattr(self.owner, "sidebar_tabs", None) if self.owner is not None else None
        if want and tabs is None:
            return
        if want == self._docked:
            if want and tabs is not None:
                if self._collapsed:
                    self.set_collapsed(False)
                else:
                    self._attach_content_to_sidebar(select=True)
                    self.clear_unread()
            elif not want and not self._collapsed:
                self._attach_content_to_dialog()
            return
        self._docked = want
        if self._collapsed:
            self._collapsed = False
        self.setMinimumSize(340, 380)
        self.collapse_button.setText("—")
        self.collapse_button.setToolTip("Minimize chat to header icon")
        if want:
            self._attach_content_to_sidebar(select=True)
            self.dock_button.setText("Float")
            self.dock_button.setToolTip("Pop out as floating window")
            self.collapse_button.show()
            if hasattr(self.owner, "focus_action") and self.owner.focus_action.isChecked():
                self.owner.focus_action.setChecked(False)
            self.hide()
            self.clear_unread()
        else:
            self._attach_content_to_dialog()
            self.dock_button.setText("Dock")
            self.dock_button.setToolTip("Dock into right sidebar")
            self.collapse_button.show()
            if self.owner is not None and self.owner.styleSheet():
                self.setStyleSheet(self.owner.styleSheet())
            self._apply_theme_styles()
            self.setMinimumSize(340, 380)
            self.resize(372, 512)
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
            self.position_top_right()
            self.show()
            self.raise_()
            self.clear_unread()
        self._notify_owner_header()

    def toggle_docked(self):
        self.set_docked(not self._docked)

    def undock_and_close(self):
        self._docked = False
        self._attach_content_to_dialog()
        self.dock_button.setText("Dock")
        self.dock_button.setToolTip("Dock into right sidebar")
        self.collapse_button.show()
        self._collapsed = False
        self._game_id = ""
        self.setMinimumSize(340, 380)
        self.collapse_button.setText("—")
        self.collapse_button.setToolTip("Minimize chat to header icon")
        self.clear_unread()
        self._notify_owner_header()
        self.close()

    def _refresh_perf_card_styles(self):
        p = self._palette()
        active_key = (self._speed or "rapid").strip().lower()
        for key, (card, name_lbl, val_lbl) in self._perf_cards_widgets.items():
            is_active = key == active_key
            border_color = p["accent"] if is_active else p["border"]
            bg_color = p["input"] if is_active else p["sidebar"]
            card.setStyleSheet(
                f"QFrame#lichessChatPerf_{key} {{ background: {bg_color}; border: 1px solid {border_color}; border-radius: 6px; }}"
            )
            name_lbl.setStyleSheet(f"color: {p['muted']}; font-size: 10px;")
            val_lbl.setStyleSheet(f"color: {p['text']}; font-size: 12px; font-weight: 700;")

    def _toggle_drawer(self):
        self._drawer_expanded = not self._drawer_expanded
        self.drawer_body.setVisible(self._drawer_expanded)
        arrow = "▾" if self._drawer_expanded else "▸"
        self.drawer_toggle.setText(f"{arrow} Player Info && Record")

    def _open_profile_url(self):
        safe = sanitize_external_url(self._profile_url)
        if safe:
            webbrowser.open(safe)

    def position_top_right(self):
        if self.owner is None:
            return
        top_left = self.owner.mapToGlobal(QPoint(0, 0))
        right_edge = top_left.x() + self.owner.width()
        menu_bar = self.owner.menuBar() if hasattr(self.owner, "menuBar") else None
        menu_offset = menu_bar.height() if menu_bar is not None else 0
        target_x = right_edge - self.width() - 16
        target_y = top_left.y() + menu_offset + 12
        screen = self.owner.screen()
        if screen is not None:
            avail = screen.availableGeometry()
            target_x = max(avail.left(), min(target_x, avail.right() - self.width()))
            target_y = max(avail.top(), min(target_y, avail.bottom() - self.height()))
        self.move(target_x, target_y)

    def show_for_game(
        self,
        game_id: str,
        opponent_name: str,
        my_username: str = "",
        *,
        opponent_title: str = "",
        opponent_rating: int | None = None,
        speed: str = "rapid",
        rated: bool = False,
        profile_url: str = "",
    ):
        gid = (game_id or "").strip()
        opp = (opponent_name or "Opponent").strip() or "Opponent"
        self._my_username = (my_username or "").strip()
        self._opponent_title = (opponent_title or "").strip().upper()
        self._opponent_rating = opponent_rating if isinstance(opponent_rating, int) else None
        self._speed = (speed or "rapid").strip().lower()
        self._rated = bool(rated)
        clean_name = opp.split()[-1] if self._opponent_title and opp.upper().startswith(self._opponent_title + " ") else opp
        self._profile_url = (profile_url or f"https://lichess.org/@/{urllib.parse.quote(clean_name, safe='')}").strip()

        if gid != self._game_id:
            self._game_id = gid
            self._pending_self_texts.clear()
            self._dossier = None
            self.messages_view.clear()
            self.status_label.clear()
            self.status_label.hide()
            self._render_initial_header(clean_name)

        self._opponent_name = clean_name
        self._update_compact_summary()
        speed_title = self._speed.capitalize()
        mode_txt = "Rated" if self._rated else "Casual"
        self.setWindowTitle(f"Chat — {clean_name} ({mode_txt} {speed_title})")
        if self.owner is not None and self.owner.styleSheet():
            self.setStyleSheet(self.owner.styleSheet())
        self._apply_theme_styles()
        self.clear_unread()
        self._collapsed = False
        self.collapse_button.setText("—")
        self.collapse_button.setToolTip("Minimize chat to header icon")
        if self._docked and self._attach_content_to_sidebar(select=True):
            self.hide()
        else:
            if self._docked:
                self._docked = False
                self.dock_button.setText("Dock")
                self.dock_button.setToolTip("Dock into right sidebar")
            self._attach_content_to_dialog()
            self.setMinimumSize(340, 380)
            if self.width() < 340 or self.height() < 380:
                self.resize(372, 512)
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
            self.position_top_right()
            self.show()
            self.raise_()
        self._notify_owner_header()

    def _render_initial_header(self, clean_name: str):
        p = self._palette()
        self.avatar_label.setPixmap(_render_opponent_initials_pixmap(clean_name, 44, p["accent"]))
        self.header_label.setText(clean_name)
        if self._opponent_title:
            self.title_badge.setText(self._opponent_title)
            self.title_badge.show()
        else:
            self.title_badge.hide()
        self.flag_label.clear()
        self.flag_label.hide()
        self.subtitle_label.setText("Loading opponent profile…")
        speed_label = self._speed.capitalize()
        self.active_rating_label.setText(
            f"{self._opponent_rating} {speed_label}" if self._opponent_rating is not None else speed_label
        )
        self.streak_badge.hide()
        self.form_dots_widget.hide()
        for key, (_card, _nl, val_lbl) in self._perf_cards_widgets.items():
            val_lbl.setText(str(self._opponent_rating) if (key == self._speed and self._opponent_rating is not None) else "—")
        self.bio_label.hide()
        self.record_label.setText("Fetching rating record…")
        self.profile_link_btn.setEnabled(bool(sanitize_external_url(self._profile_url)))

    def set_opponent_dossier(self, dossier: LichessOpponentDossier | None, *, game_id: str = ""):
        """Populate opponent ratings, streaks, form, bio, and imagery from fetched dossier."""
        if game_id and self._game_id and game_id != self._game_id:
            return
        self._dossier = dossier
        if dossier is None:
            self.subtitle_label.setText("Lichess opponent")
            self.record_label.setText("Profile stats unavailable.")
            return

        acct = dossier.account
        p = self._palette()
        if acct.profile_url:
            self._profile_url = acct.profile_url
            self.profile_link_btn.setEnabled(bool(sanitize_external_url(self._profile_url)))

        # Avatar / Flair
        avatar_pm = None
        for key in ("avatar", "flair"):
            raw_bytes = dossier.assets.get(key)
            if raw_bytes:
                pm = QPixmap()
                if pm.loadFromData(raw_bytes) and not pm.isNull():
                    avatar_pm = pm.scaled(44, 44, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
                    break
        if avatar_pm is None:
            avatar_pm = _render_opponent_initials_pixmap(acct.username, 44, p["accent"])
        self.avatar_label.setPixmap(avatar_pm)

        # Name, Title, Flag, Subtitle
        self.header_label.setText(acct.username)
        if acct.title:
            self.title_badge.setText(acct.title.upper())
            self.title_badge.show()
        else:
            self.title_badge.hide()

        flag_bytes = dossier.assets.get("flag")
        flag_pm = QPixmap()
        if flag_bytes and flag_pm.loadFromData(flag_bytes) and not flag_pm.isNull():
            self.flag_label.setPixmap(flag_pm.scaled(18, 13, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.flag_label.setToolTip(acct.country or "Country")
            self.flag_label.show()
        else:
            self.flag_label.clear()
            self.flag_label.hide()

        sub_parts = [part for part in (acct.real_name, acct.location or acct.country) if part]
        self.subtitle_label.setText(" · ".join(sub_parts) if sub_parts else "Lichess player")

        # Active Rating + Streak Badge + Recent Form Dots
        active_key = dossier.perf_key or self._speed
        active_rat = acct.perfs.get(active_key, self._opponent_rating)
        if isinstance(active_rat, int):
            self._opponent_rating = active_rat
        self._update_compact_summary()
        self.active_rating_label.setText(
            f"{active_rat} {active_key.capitalize()}" if active_rat is not None else active_key.capitalize()
        )
        if dossier.current_streak > 0:
            self.streak_badge.setText(f"🔥 {dossier.current_streak}W streak")
            self.streak_badge.setStyleSheet(
                "background: rgba(67, 160, 71, 0.22); color: #81c784; border: 1px solid #43a047; "
                "border-radius: 9px; padding: 1px 7px; font-size: 10px; font-weight: 700;"
            )
            self.streak_badge.show()
        elif dossier.current_streak < 0:
            self.streak_badge.setText(f"❄ {abs(dossier.current_streak)}L streak")
            self.streak_badge.setStyleSheet(
                "background: rgba(229, 57, 53, 0.18); color: #ef9a9a; border: 1px solid #c62828; "
                "border-radius: 9px; padding: 1px 7px; font-size: 10px; font-weight: 700;"
            )
            self.streak_badge.show()
        else:
            self.streak_badge.hide()

        recent = dossier.recent_results[-5:]
        if recent:
            for idx, dot in enumerate(self._form_dot_labels):
                if idx < len(recent):
                    res = recent[idx]
                    if res == "W":
                        bg, fg = "#2e7d32", "#e8f5e9"
                    elif res == "L":
                        bg, fg = "#b71c1c", "#ffebee"
                    else:
                        bg, fg = "#455a64", "#eceff1"
                    dot.setText(res)
                    dot.setStyleSheet(
                        f"background: {bg}; color: {fg}; border-radius: 3px; font-size: 9px; font-weight: 700;"
                    )
                    dot.show()
                else:
                    dot.hide()
            self.form_dots_widget.setToolTip("Recent form (oldest → latest): " + " ".join(recent))
            self.form_dots_widget.show()
        else:
            self.form_dots_widget.hide()

        # 4-Column Ratings Strip (hide unplayed 0-game provisional pools except the active game's pool)
        for key, (_card, _nl, val_lbl) in self._perf_cards_widgets.items():
            rating_val = acct.perfs.get(key)
            has_games = acct.perf_games.get(key, 1) > 0 or key == active_key
            val_lbl.setText(str(rating_val) if (isinstance(rating_val, int) and has_games) else "—")
        self._refresh_perf_card_styles()

        # Drawer: Bio + Record
        if acct.bio:
            bio_one_line = " ".join(acct.bio.splitlines()).strip()
            if len(bio_one_line) > 140:
                bio_one_line = bio_one_line[:137].rstrip() + "…"
            self.bio_label.setText(f"“{bio_one_line}”")
            self.bio_label.show()
        else:
            self.bio_label.hide()

        rec_parts: list[str] = []
        if acct.total_games > 0:
            w_pct = round(100.0 * acct.wins / acct.total_games)
            d_pct = round(100.0 * acct.draws / acct.total_games)
            l_pct = max(0, 100 - w_pct - d_pct)
            rec_parts.append(f"{acct.total_games:,} games · {w_pct}%W / {d_pct}%D / {l_pct}%L")
        if dossier.peak_rating is not None:
            rec_parts.append(f"Peak {dossier.peak_rating}")
        if dossier.best_win_streak > 0:
            rec_parts.append(f"Best {dossier.best_win_streak}W")
        self.record_label.setText(" · ".join(rec_parts) if rec_parts else "No rated game history yet.")

    def _append_html_line(self, sender: str, text: str):
        clean_sender = (sender or "").strip() or "Lichess"
        low = clean_sender.lower()
        if low == "lichess":
            color = "#9ba8b8"
        elif self._my_username and low == self._my_username.lower():
            color = "#80bfab"
        else:
            color = "#d5944a"
        line = (
            f"<div style='margin-bottom:3px;'>"
            f"<span style='color:{color}; font-weight:600;'>{html.escape(clean_sender)}:</span> "
            f"<span>{html.escape(text)}</span>"
            f"</div>"
        )
        self.messages_view.append(line)
        bar = self.messages_view.verticalScrollBar()
        if bar is not None:
            bar.setValue(bar.maximum())

    def append_stream_message(self, username: str, text: str):
        clean_text = (text or "").strip()
        if not clean_text:
            return
        sender = (username or "").strip() or "Lichess"
        if (
            self._my_username
            and sender.lower() == self._my_username.lower()
            and self._pending_self_texts
            and self._pending_self_texts[0] == clean_text
        ):
            self._pending_self_texts.pop(0)
            return
        self._append_html_line(sender, clean_text)
        tabs = getattr(self.owner, "sidebar_tabs", None) if self.owner is not None else None
        hidden_in_tab = self._docked and tabs is not None and tabs.currentWidget() is not self.content_widget
        is_self = bool(self._my_username and sender.lower() == self._my_username.lower())
        if not is_self and (self._collapsed or hidden_in_tab):
            self._unread_count += 1
            self._refresh_unread_indicators()

    def _send_text(self, text: str):
        clean = (text or "").strip()
        if not clean or not self._game_id:
            return
        self.status_label.clear()
        self.status_label.hide()
        sender = self._my_username or "You"
        if self._my_username:
            self._pending_self_texts.append(clean)
        self._append_html_line(sender, clean)
        self.owner.send_lichess_chat_message(self._game_id, clean)

    def submit_message(self):
        text = self.input_edit.text().strip()
        if not text or not self._game_id:
            return
        self.input_edit.clear()
        self._send_text(text)

    def set_error(self, message: str):
        msg = (message or "").strip()
        if not msg:
            return
        self.status_label.setText(msg)
        self.status_label.setStyleSheet("color: #e36d65; font-size: 11px;")
        self.status_label.show()
