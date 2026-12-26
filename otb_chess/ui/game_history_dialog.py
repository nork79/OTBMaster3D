# Copyright (C) 2026 nork79
# SPDX-License-Identifier: LicenseRef-OTBMaster3D-Proprietary
"""Unified Design 1 Game History dialog (All Games | Engine Games | Saved PGNs | Lichess)."""

from __future__ import annotations

from pathlib import Path
import re
import threading
import urllib.parse
import webbrowser

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from otb_chess.services.game_history import GameHistoryRecord
from otb_chess.services.lichess import sanitize_external_url, validate_game_id


_SOURCE_PILL_OBJECT_NAME = {
    "lichess": "historyPillLichess",
    "engine": "historyPillEngine",
    "pgn": "historyPillPgn",
    "local": "historyPillLocal",
}


class GameHistoryDialog(QDialog):
    """Unified tabbed Game History dialog combining Lichess, engine/local games, and PGNs."""

    sync_finished = Signal(bool, int, str)

    _TABS = (
        ("all", "All Games"),
        ("favorites", "★ Favorites"),
        ("engine", "Engine Games"),
        ("pgn", "Saved PGNs"),
        ("lichess", "Lichess"),
    )

    def __init__(self, owner, *, initial_tab: str = "all"):
        super().__init__(owner)
        self.owner = owner
        self.store = owner.game_history
        self._active_tab = initial_tab if initial_tab in {k for k, _ in self._TABS} else "all"
        self._records: list[GameHistoryRecord] = []
        self._syncing = False
        self._last_sync_message = ""

        self.setObjectName("gameHistoryDialog")
        self.setWindowTitle("Game History")
        self.resize(1040, 620)
        self.setMinimumSize(860, 520)
        if owner is not None and owner.styleSheet():
            self.setStyleSheet(owner.styleSheet())

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Top Bar: Segmented Source Pills + Right Action Buttons
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        source_track = QFrame()
        source_track.setObjectName("historySourceTrack")
        track_layout = QHBoxLayout(source_track)
        track_layout.setContentsMargins(4, 4, 4, 4)
        track_layout.setSpacing(4)
        self.tab_buttons: dict[str, QPushButton] = {}
        for key, label in self._TABS:
            btn = QPushButton(label)
            btn.setObjectName("historySourceTab")
            btn.setCheckable(True)
            btn.setFixedHeight(28)
            btn.clicked.connect(lambda *_, t=key: self.set_active_tab(t))
            self.tab_buttons[key] = btn
            track_layout.addWidget(btn)
        top_bar.addWidget(source_track)
        top_bar.addStretch(1)

        self.save_current_button = QPushButton("+ Save Current Game")
        self.save_current_button.setObjectName("primary")
        self.save_current_button.setFixedHeight(34)
        self.save_current_button.clicked.connect(lambda *_: self.save_current_game())
        top_bar.addWidget(self.save_current_button)

        self.import_pgn_button = QPushButton("Import PGN…")
        self.import_pgn_button.setFixedHeight(34)
        self.import_pgn_button.clicked.connect(lambda *_: self.import_pgn_file())
        top_bar.addWidget(self.import_pgn_button)

        self.sync_lichess_button = QPushButton("Sync Lichess")
        self.sync_lichess_button.setFixedHeight(34)
        self.sync_lichess_button.clicked.connect(lambda *_: self.sync_lichess_games())
        top_bar.addWidget(self.sync_lichess_button)
        root.addLayout(top_bar)

        # Filter Row: Search Input + Result / Source / Speed Combos
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("historySearchInput")
        self.search_edit.setPlaceholderText("Search player, opening, event…")
        self.search_edit.textChanged.connect(lambda *_: self.refresh_table())
        filter_row.addWidget(self.search_edit, 1)

        self.result_combo = QComboBox()
        self.result_combo.setObjectName("historyResultFilter")
        self.result_combo.addItem("Result: All", "all")
        self.result_combo.addItem("Result: 1-0", "1-0")
        self.result_combo.addItem("Result: 0-1", "0-1")
        self.result_combo.addItem("Result: 1/2-1/2", "1/2-1/2")
        filter_row.addWidget(self.result_combo)

        self.source_combo = QComboBox()
        self.source_combo.setObjectName("historySourceFilter")
        self.source_combo.addItem("Source: All", "all")
        self.source_combo.addItem("Source: Lichess", "lichess")
        self.source_combo.addItem("Source: Engine", "engine")
        self.source_combo.addItem("Source: PGN", "pgn")
        self.source_combo.addItem("Source: Local", "local")
        filter_row.addWidget(self.source_combo)

        self.speed_combo = QComboBox()
        self.speed_combo.setObjectName("historySpeedFilter")
        self.speed_combo.addItem("Speed: All", "all")
        self.speed_combo.addItem("Speed: Bullet", "bullet")
        self.speed_combo.addItem("Speed: Blitz", "blitz")
        self.speed_combo.addItem("Speed: Rapid", "rapid")
        self.speed_combo.addItem("Speed: Classical", "classical")
        filter_row.addWidget(self.speed_combo)
        self._restore_filter_preferences()
        self.result_combo.currentIndexChanged.connect(lambda *_: self._on_filter_changed())
        self.source_combo.currentIndexChanged.connect(lambda *_: self._on_filter_changed())
        self.speed_combo.currentIndexChanged.connect(lambda *_: self._on_filter_changed())
        root.addLayout(filter_row)

        # 8-Column Game Table (with clickable ★ Favorites column)
        self.table = QTableWidget(0, 8)
        self.table.setObjectName("gameHistoryTable")
        self.table.setHorizontalHeaderLabels(["★", "Date", "Source", "White", "Black", "Result", "Moves", "Opening"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 34)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(2, 96)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(lambda *_: self._update_buttons())
        self.table.cellClicked.connect(self._on_cell_clicked)
        self.table.itemDoubleClicked.connect(self._on_item_double_clicked)
        root.addWidget(self.table, 1)

        # Footer Bar
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.status_label = QLabel("")
        self.status_label.setObjectName("hint")
        footer.addWidget(self.status_label, 1)

        self.favorite_button = QPushButton("☆ Favorite")
        self.favorite_button.setObjectName("historyFavoriteButton")
        self.favorite_button.clicked.connect(lambda *_: self.toggle_selected_favorite())
        footer.addWidget(self.favorite_button)

        self.open_web_button = QPushButton("View on Lichess…")
        self.open_web_button.setObjectName("historyOpenWebButton")
        self.open_web_button.clicked.connect(lambda *_: self.open_selected_on_lichess())
        footer.addWidget(self.open_web_button)

        self.delete_button = QPushButton("Delete")
        self.delete_button.setObjectName("historyDeleteButton")
        self.delete_button.clicked.connect(lambda *_: self.delete_selected())
        footer.addWidget(self.delete_button)

        self.export_button = QPushButton("Export PGN…")
        self.export_button.setObjectName("historyExportButton")
        self.export_button.clicked.connect(lambda *_: self.export_selected_pgn())
        footer.addWidget(self.export_button)

        self.review_button = QPushButton("Open in Review")
        self.review_button.setObjectName("reviewActionButton")
        self.review_button.clicked.connect(lambda *_: self.load_selected(open_review=True))
        footer.addWidget(self.review_button)

        self.load_button = QPushButton("Load on Board")
        self.load_button.setObjectName("primary")
        self.load_button.clicked.connect(lambda *_: self.load_selected(open_review=False))
        footer.addWidget(self.load_button)
        root.addLayout(footer)

        self.sync_finished.connect(self._on_sync_finished)
        self.set_active_tab(self._active_tab)

    def _restore_filter_preferences(self):
        game = getattr(self.owner, "game", None)
        cfg = getattr(game, "cfg", None) if game is not None else None
        if not isinstance(cfg, dict):
            return
        mapping = (
            (self.result_combo, "history_result_filter"),
            (self.source_combo, "history_source_filter"),
            (self.speed_combo, "history_speed_filter"),
        )
        for combo, key in mapping:
            saved = str(cfg.get(key) or "all")
            idx = combo.findData(saved)
            if idx >= 0:
                combo.blockSignals(True)
                combo.setCurrentIndex(idx)
                combo.blockSignals(False)

    def _save_filter_preferences(self):
        game = getattr(self.owner, "game", None)
        cfg = getattr(game, "cfg", None) if game is not None else None
        if not isinstance(cfg, dict):
            return
        cfg["history_result_filter"] = str(self.result_combo.currentData() or "all")
        cfg["history_source_filter"] = str(self.source_combo.currentData() or "all")
        cfg["history_speed_filter"] = str(self.speed_combo.currentData() or "all")
        game.persist()

    def _on_filter_changed(self):
        self._save_filter_preferences()
        self.refresh_table()

    def _on_cell_clicked(self, row: int, col: int):
        if col == 0 and 0 <= row < len(self._records):
            rec = self._records[row]
            self.store.set_favorite(rec.id, not rec.favorite)
            self.refresh_table(select_external_id=rec.external_id)

    def _on_item_double_clicked(self, item: QTableWidgetItem):
        if item is not None and item.column() == 0:
            return
        self.load_selected(open_review=False)

    def toggle_selected_favorite(self):
        rec = self._selected_record()
        if rec is None:
            return
        self.store.set_favorite(rec.id, not rec.favorite)
        self.refresh_table(select_external_id=rec.external_id)

    def _selected_record(self) -> GameHistoryRecord | None:
        row = self.table.currentRow()
        if 0 <= row < len(self._records):
            return self._records[row]
        return None

    def set_active_tab(self, tab: str):
        self._active_tab = tab if tab in self.tab_buttons else "all"
        for key, btn in self.tab_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(key == self._active_tab)
            btn.blockSignals(False)
        self.refresh_table()

    def _source_pill_widget(self, record: GameHistoryRecord) -> QWidget:
        holder = QWidget()
        holder.setStyleSheet("background: transparent;")
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(6, 3, 6, 3)
        pill = QLabel(record.source_label)
        pill.setObjectName(_SOURCE_PILL_OBJECT_NAME.get(record.source, "historyPillPgn"))
        pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pill.setFixedHeight(20)
        pill.setMinimumWidth(68)
        layout.addWidget(pill, 0, Qt.AlignmentFlag.AlignCenter)
        return holder

    def refresh_table(self, select_external_id: str | None = None):
        counts = self.store.counts()
        self._records = self.store.list_games(
            tab=self._active_tab,
            source_filter=str(self.source_combo.currentData() or "all"),
            search=self.search_edit.text(),
            result_filter=str(self.result_combo.currentData() or "all"),
            speed_filter=str(self.speed_combo.currentData() or "all"),
        )
        self.table.setRowCount(len(self._records))
        target_row = 0 if self._records else -1
        for row, rec in enumerate(self._records):
            if select_external_id and rec.external_id == select_external_id:
                target_row = row
            opening_text = rec.opening or "—"
            if rec.white_accuracy is not None and rec.black_accuracy is not None:
                opening_text = f"{opening_text} · {rec.white_accuracy:.0f}% / {rec.black_accuracy:.0f}%"
            values = (
                "★" if rec.favorite else "☆",
                rec.date_str,
                "",
                rec.side_label(True),
                rec.side_label(False),
                rec.result or "*",
                str(rec.moves_count) if rec.moves_count > 0 else "—",
                opening_text,
            )
            for col, text in enumerate(values):
                if col == 2:
                    self.table.setCellWidget(row, col, self._source_pill_widget(rec))
                    continue
                item = QTableWidgetItem(text)
                if col == 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    star_font = QFont(item.font())
                    star_font.setPointSize(12)
                    item.setFont(star_font)
                    item.setForeground(QColor("#f5b942" if rec.favorite else "#6e7b8e"))
                    item.setToolTip(
                        "Click to remove from Favorites" if rec.favorite else "Click to add to Favorites"
                    )
                elif col in (5, 6):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, col, item)
        if target_row >= 0:
            self.table.selectRow(target_row)
        total = counts["all"]
        shown = len(self._records)
        base_status = f"Showing {shown} of {total} saved game(s) · Stored locally in games_history.db"
        if self._last_sync_message:
            self.status_label.setText(f"{self._last_sync_message} · {base_status}")
        else:
            self.status_label.setText(base_status)
        self._update_buttons()

    def _update_buttons(self):
        has_moves = bool(self.owner.game.history_board().move_stack)
        self.save_current_button.setEnabled(has_moves and not self._syncing)
        self.import_pgn_button.setEnabled(not self._syncing)
        self.sync_lichess_button.setEnabled(not self._syncing)

        rec = self._selected_record()
        has_sel = rec is not None
        self.favorite_button.setEnabled(has_sel and not self._syncing)
        self.favorite_button.setText("★ Unfavorite" if (rec is not None and rec.favorite) else "☆ Favorite")
        self.load_button.setEnabled(has_sel and not self._syncing)
        self.review_button.setEnabled(has_sel and not self._syncing)
        self.export_button.setEnabled(has_sel and not self._syncing)
        self.delete_button.setEnabled(has_sel and not self._syncing)
        has_url = bool(rec is not None and rec.lichess_url)
        self.open_web_button.setVisible(has_url)
        self.open_web_button.setEnabled(has_url and not self._syncing)

    def save_current_game(self):
        record = self.owner.save_current_game_to_history()
        if record is None:
            QMessageBox.information(self, "Save Current Game", "Play at least one move before saving to history.")
            return
        self._last_sync_message = f"Saved current game ({record.side_label(True)} vs {record.side_label(False)})"
        self.refresh_table(select_external_id=record.external_id)

    def import_pgn_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import PGN into History", "", "PGN files (*.pgn);;All files (*.*)"
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
            records = self.store.save_from_pgn(text, source="pgn")
        except (OSError, UnicodeError, ValueError) as exc:
            QMessageBox.warning(self, "Import PGN", str(exc))
            return
        self._last_sync_message = f"Imported {len(records)} game(s) from {Path(path).name}"
        first_id = records[0].external_id if records else None
        self.refresh_table(select_external_id=first_id)

    def sync_lichess_games(self):
        if self._syncing:
            return
        client = self.owner.lichess
        username = (
            client.account.username
            if getattr(client, "account", None) is not None
            else str(self.owner.game.cfg.get("lichess_username") or "").strip()
        )
        if not username:
            entered, ok = QInputDialog.getText(self, "Sync Lichess", "Lichess username:")
            if not ok or not entered.strip():
                return
            username = entered.strip()
        self._syncing = True
        self.status_label.setText(f"Syncing recent Lichess games for {username}…")
        self._update_buttons()

        def worker():
            try:
                summaries = client.fetch_user_games(username, max_games=30)
                imported = 0
                for summary in summaries:
                    if not summary.is_supported_variant:
                        continue
                    pgn_text = (summary.pgn or "").strip()
                    if not pgn_text:
                        try:
                            pgn_text = client.fetch_game_pgn(summary.game_id)
                        except Exception:
                            pgn_text = ""
                    self.store.save_lichess_summary(summary, pgn_text, server_url=client.server_url)
                    imported += 1
                self.sync_finished.emit(True, imported, f"Synced {imported} Lichess game(s) for {username}")
            except Exception as exc:
                self.sync_finished.emit(False, 0, f"Lichess sync failed: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_sync_finished(self, ok: bool, _count: int, message: str):
        self._syncing = False
        self._last_sync_message = message
        self.refresh_table()

    def open_selected_on_lichess(self):
        rec = self._selected_record()
        if rec is None or not rec.lichess_url:
            return
        raw_url = rec.lichess_url
        if "/" in raw_url:
            gid = raw_url.rstrip("/").rsplit("/", 1)[-1]
            try:
                gid = validate_game_id(gid)
            except ValueError:
                return
            base = raw_url.rsplit("/", 1)[0]
            raw_url = f"{base}/{urllib.parse.quote(gid, safe='')}"
        safe = sanitize_external_url(raw_url, allow_localhost_http=True)
        if safe:
            webbrowser.open(safe)

    def export_selected_pgn(self):
        from otb_chess.ui.document_actions import _WINDOWS_RESERVED_NAMES

        rec = self._selected_record()
        if rec is None:
            return
        def _safe_part(value, fallback):
            return re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "")).strip("._") or fallback

        white = _safe_part(rec.white, "White")
        black = _safe_part(rec.black, "Black")
        date_part = _safe_part(rec.date_str, "date")
        default_name = f"{white}_vs_{black}_{date_part}.pgn"
        path, _ = QFileDialog.getSaveFileName(self, "Export PGN", default_name, "PGN (*.pgn)")
        if not path:
            return
        target = Path(path)
        if target.stem.upper() in _WINDOWS_RESERVED_NAMES:
            QMessageBox.warning(self, "Export PGN", "Cannot save to a reserved Windows device name.")
            return
        try:
            target.write_text(rec.pgn.rstrip() + "\n", encoding="utf-8")
            self._last_sync_message = f"Exported {target.name}"
            self.refresh_table(select_external_id=rec.external_id)
        except OSError as exc:
            QMessageBox.warning(self, "Export PGN", str(exc))

    def delete_selected(self):
        rec = self._selected_record()
        if rec is None:
            return
        self.store.delete(rec.id)
        self._last_sync_message = f"Deleted {rec.side_label(True)} vs {rec.side_label(False)}"
        self.refresh_table()

    def load_selected(self, *, open_review: bool = False):
        rec = self._selected_record()
        if rec is None:
            return
        if self.owner.game.online_session is not None and self.owner.game.online_session.active:
            QMessageBox.information(
                self,
                "Online Game Active",
                "Finish or resign the active Lichess game before loading a historical game.",
            )
            return
        if self.owner.import_notation(rec.pgn, "pgn"):
            self.owner.game._lichess_loaded_game = (rec.source == "lichess" or bool(rec.lichess_url))
            if hasattr(self.owner, "white_clock") and hasattr(self.owner, "black_clock"):
                self.owner.white_clock.refresh(self.owner.game)
                self.owner.black_clock.refresh(self.owner.game)
            if hasattr(self.owner, "local_elo_hud"):
                self.owner.local_elo_hud.refresh(self.owner.game)
            if open_review and hasattr(self.owner, "open_game_review"):
                self.owner.open_game_review()
            self.accept()
