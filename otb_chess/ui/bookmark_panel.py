"""Modeless Master-Detail Bookmarks Studio dialog; UUID-backed tree with 2D preview & notes."""
from functools import lru_cache
import logging
import re

from PySide6.QtCore import Qt, QPoint, QRectF, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from otb_chess.bookmarks import restore_position
from otb_chess.chess_backend import openings, rules as chess
from otb_chess.services.bookmark_actions import BookmarkActions
from otb_chess.services.bookmarks import BookmarkStore
from otb_chess.services.settings import APP_DIR

log = logging.getLogger(__name__)

_ECO_RE = re.compile(r"\(([A-E]\d{2})\)\s*$")


@lru_cache(maxsize=1)
def _mini_piece_pixmaps() -> dict[str, QPixmap]:
    base = APP_DIR / "assets" / "pieces_2d" / "textbook"
    pixmaps: dict[str, QPixmap] = {}
    for symbol in "KQRBNPkqrbnp":
        prefix = "w" if symbol.isupper() else "b"
        path = base / f"{prefix}{symbol.lower()}.png"
        if path.is_file():
            pixmaps[symbol] = QPixmap(str(path))
    return pixmaps


class MiniChessBoardWidget(QWidget):
    """Crisp 2D miniature chessboard thumbnail painted with bundled Staunton sprites."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pieces: dict[int, str] = {}
        self._flipped = False
        self._last_squares: tuple[int, int] | None = None
        self._has_position = False
        self.setFixedSize(224, 224)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_position(self, fen: str | None, *, facing: str = "white", last_move_uci: str | None = None):
        self._flipped = (facing == "black")
        self._last_squares = None
        self._pieces = {}
        self._has_position = False
        if fen:
            try:
                board = chess.Board(fen)
                if board.is_valid():
                    self._pieces = {sq: piece.symbol() for sq, piece in board.piece_map().items()}
                    self._has_position = True
                    if last_move_uci and len(last_move_uci) >= 4:
                        try:
                            mv = chess.Move.from_uci(last_move_uci)
                            self._last_squares = (mv.from_square, mv.to_square)
                        except ValueError:
                            self._last_squares = None
            except Exception:
                self._pieces = {}
                self._has_position = False
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        margin = 4.0
        side = min(self.width(), self.height()) - 2.0 * margin
        sq_size = side / 8.0
        ox = (self.width() - side) / 2.0
        oy = (self.height() - side) / 2.0

        light = QColor("#e8e2d5")
        dark = QColor("#6f849c")
        highlight = QColor(213, 148, 74, 115)
        pixmaps = _mini_piece_pixmaps()

        coord_font = QFont("Segoe UI", 6, QFont.Weight.DemiBold)
        painter.setFont(coord_font)

        for row in range(8):
            for col in range(8):
                file_idx = (7 - col) if self._flipped else col
                rank_idx = row if self._flipped else (7 - row)
                sq = chess.square(file_idx, rank_idx)
                rect = QRectF(ox + col * sq_size, oy + row * sq_size, sq_size, sq_size)
                is_light = ((file_idx + rank_idx) % 2 == 1)
                painter.fillRect(rect, light if is_light else dark)
                if self._last_squares and sq in self._last_squares:
                    painter.fillRect(rect, highlight)

                # Subtle edge coordinates
                coord_color = dark if is_light else light
                painter.setPen(coord_color)
                if col == 0:
                    painter.drawText(
                        rect.adjusted(2, 1, -2, -1),
                        Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
                        str(rank_idx + 1),
                    )
                if row == 7:
                    painter.drawText(
                        rect.adjusted(2, 1, -2, -1),
                        Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight,
                        chr(ord("a") + file_idx),
                    )

                symbol = self._pieces.get(sq)
                if symbol and symbol in pixmaps:
                    pad = sq_size * 0.06
                    target = rect.adjusted(pad, pad, -pad, -pad)
                    painter.drawPixmap(target.toRect(), pixmaps[symbol])

        painter.setPen(QPen(QColor("#3b4759"), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(ox, oy, side, side), 3.0, 3.0)
        painter.end()


class BookmarkNameDelegate(QStyledItemDelegate):
    """Keep inline editors compact instead of inheriting dialog input padding."""
    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(max(size.height(), option.fontMetrics.height() + 8))
        return size

    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        editor.setObjectName("bookmarkNameEditor")
        editor.setStyleSheet("QLineEdit#bookmarkNameEditor { padding: 0px 3px; margin: 0px; min-height: 0px; border-radius: 2px; }")
        editor.setTextMargins(0, 0, 0, 0)
        editor.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return editor

    def updateEditorGeometry(self, editor, option, index):
        super().updateEditorGeometry(editor, option, index)
        rect = editor.geometry()  # Retain the style's icon/text indentation.
        rect.setTop(option.rect.top() + 1)
        rect.setBottom(option.rect.bottom() - 1)
        editor.setGeometry(rect)


class BookmarkMenu(QMenu):
    """Rebuild disposable menu actions from the shared authoritative collection."""
    def __init__(self, owner):
        super().__init__("Bookmarks", owner)
        self.owner = owner
        owner.bookmarks_action = owner.action(self, "Manage Bookmarks", owner.toggle_bookmarks,
                                              "Ctrl+Shift+B", True)
        owner.bookmarks_action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        self.add_bookmark_action = owner.action(self, "Add Bookmark", lambda: self.create("add_bookmark"))
        self.new_folder_action = owner.action(self, "New Folder", lambda: self.create("add_folder"))
        self.addSeparator()
        self.aboutToShow.connect(self.rebuild)

    def create(self, method):
        self.owner.bookmarks_action.setChecked(True)
        self.owner.toggle_bookmarks(True)
        getattr(self.owner.get_bookmark_panel(), method)()

    def open_bookmark(self, node_id):
        panel = self.owner.get_bookmark_panel()
        try:
            node = panel.actions.collection.get(node_id)
        except KeyError:
            panel.error(ValueError("This bookmark no longer exists."))
            return
        self.owner.open_bookmark(node)

    def rebuild(self):
        for action in self.actions()[4:]:
            submenu = action.menu()
            self.removeAction(action)
            if submenu is not None:
                submenu.deleteLater()
            else:
                action.deleteLater()
        collection = self.owner.get_bookmark_panel().actions.collection
        nodes = {node["id"]: node for node in collection.to_dict()["nodes"]}
        pending = [(self, collection.root_id)]
        while pending:
            menu, folder_id = pending.pop()
            for node_id in nodes[folder_id]["children"]:
                node = nodes[node_id]
                name = node["name"].replace("&", "&&")
                if node["type"] == "folder":
                    submenu = menu.addMenu(name)
                    submenu.menuAction().setData(node_id)
                    pending.append((submenu, node_id))
                else:
                    action = menu.addAction(name)
                    action.setData(node_id)
                    action.triggered.connect(lambda *_, key=node_id: self.open_bookmark(key))


class BookmarkTree(QTreeWidget):
    open_requested = Signal()
    delete_requested = Signal()
    rename_requested = Signal()

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if self.itemAt(event.position().toPoint()) is None:
            self.clearSelection()
            self.setCurrentItem(None)

    def startDrag(self, supported_actions):
        if not self.selectedItems():
            return
        drag = QDrag(self)
        drag.setMimeData(self.mimeData(self.selectedItems()))
        # The service owns movement; Qt must not remove source rows afterward.
        drag.exec(Qt.DropAction.MoveAction)

    def dropEvent(self, event):
        if event.source() is not self:
            event.ignore()
            return
        target = self.itemAt(event.position().toPoint())
        if self.move_item(self.currentItem(), target, self.dropIndicatorPosition()):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def keyPressEvent(self, event):
        if self.state() != QAbstractItemView.State.EditingState:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.open_requested.emit()
                return
            if event.key() == Qt.Key.Key_Delete:
                self.delete_requested.emit()
                return
            if event.key() == Qt.Key.Key_F2:
                self.rename_requested.emit()
                return
        super().keyPressEvent(event)


class BookmarkPanel(QDialog):
    """Master-Detail Bookmarks Studio dialog with 2D preview, search/filter pills, and Study Notes."""

    _FILTERS = (
        ("all", "All"),
        ("starred", "★ Starred"),
        ("openings", "Openings"),
        ("endgames", "Endgames"),
        ("tactics", "Tactics"),
    )

    _TAGS = (
        ("", "Tag: None"),
        ("openings", "Tag: Openings"),
        ("endgames", "Tag: Endgames"),
        ("tactics", "Tag: Tactics"),
    )

    def __init__(self, owner):
        super().__init__(owner, Qt.WindowType.Tool)
        self.owner = owner
        self.setObjectName("bookmarkPanel")
        self.setWindowTitle("Bookmarks")
        self.setModal(False)
        self.actions = BookmarkActions(BookmarkStore())
        self.items = {}
        self.positioned = False
        self._active_filter = "all"
        self._detail_node_id: str | None = None
        self._syncing_detail = False
        self._opening_cache: dict[tuple, str] = {}

        self._notes_timer = QTimer(self)
        self._notes_timer.setSingleShot(True)
        self._notes_timer.setInterval(350)
        self._notes_timer.timeout.connect(self._flush_pending_notes)

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.setInterval(1200)
        self._copy_reset_timer.timeout.connect(lambda: self.copy_fen_button.setText("Copy FEN"))

        self.setMinimumSize(640, 460)
        self.resize(820, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Top Toolbar Row: Search + Segmented Filter Pills + Primary Actions
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("bookmarkSearchInput")
        self.search_edit.setPlaceholderText("Search bookmarks, openings, notes…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda *_: self.rebuild(self.selected_id()))
        toolbar.addWidget(self.search_edit, 1)

        filter_track = QFrame()
        filter_track.setObjectName("historySourceTrack")
        filter_layout = QHBoxLayout(filter_track)
        filter_layout.setContentsMargins(3, 3, 3, 3)
        filter_layout.setSpacing(3)
        self.filter_buttons: dict[str, QPushButton] = {}
        for key, label in self._FILTERS:
            btn = QPushButton(label)
            btn.setObjectName("historySourceTab")
            btn.setCheckable(True)
            btn.setChecked(key == self._active_filter)
            btn.setFixedHeight(26)
            btn.clicked.connect(lambda *_, f=key: self.set_filter(f))
            self.filter_buttons[key] = btn
            filter_layout.addWidget(btn)
        toolbar.addWidget(filter_track)

        self.add_bookmark_button = QPushButton("+ Bookmark Current")
        self.add_bookmark_button.setObjectName("primary")
        self.add_bookmark_button.setToolTip("Bookmark current board position")
        self.add_bookmark_button.setFixedHeight(32)
        self.add_bookmark_button.clicked.connect(self.add_bookmark)
        toolbar.addWidget(self.add_bookmark_button)

        self.new_folder_button = QPushButton("New Folder")
        self.new_folder_button.setToolTip("Create a new bookmark folder")
        self.new_folder_button.setFixedHeight(32)
        self.new_folder_button.clicked.connect(self.add_folder)
        toolbar.addWidget(self.new_folder_button)
        root.addLayout(toolbar)

        # Master-Detail Two-Pane Splitter
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        # Left Pane: Folder & Bookmark Tree
        left_pane = QFrame()
        left_pane.setObjectName("reviewSummaryCard")
        left_layout = QVBoxLayout(left_pane)
        left_layout.setContentsMargins(6, 6, 6, 6)
        left_layout.setSpacing(4)

        self.tree = BookmarkTree()
        self.tree.setObjectName("bookmarkTree")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setItemDelegate(BookmarkNameDelegate(self.tree))
        self.tree.setIndentation(16)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.tree.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.tree.setDropIndicatorShown(True)
        self.tree.move_item = self.move_item
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.context_menu)
        self.tree.itemChanged.connect(self.rename_committed)
        self.tree.itemDoubleClicked.connect(lambda item, column: self.open_selected())
        self.tree.currentItemChanged.connect(lambda *_: self._on_selection_changed())
        self.tree.itemSelectionChanged.connect(self._on_selection_changed)
        self.tree.open_requested.connect(self.open_selected)
        self.tree.delete_requested.connect(self.delete_selected)
        self.tree.rename_requested.connect(self.rename_selected)
        left_layout.addWidget(self.tree, 1)
        self.splitter.addWidget(left_pane)

        # Right Pane: Live 2D Preview, Metadata Badges, Study Notes & Actions
        self.detail_card = QFrame()
        self.detail_card.setObjectName("reviewSummaryCard")
        detail_outer = QVBoxLayout(self.detail_card)
        detail_outer.setContentsMargins(14, 12, 14, 12)
        detail_outer.setSpacing(8)

        self.detail_stack = QStackedWidget()
        detail_outer.addWidget(self.detail_stack, 1)

        # Page 0: Empty or Folder Selected
        empty_page = QWidget()
        empty_layout = QVBoxLayout(empty_page)
        empty_layout.setContentsMargins(16, 24, 16, 16)
        empty_layout.setSpacing(10)
        empty_layout.addStretch(1)
        self.empty_title = QLabel("Bookmarks Studio")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_title.setStyleSheet("font-size: 15px; font-weight: 700;")
        empty_layout.addWidget(self.empty_title)
        self.empty_hint = QLabel(
            "Select a bookmark on the left to inspect its 2D board preview, opening details, "
            "and study notes, or click '+ Bookmark Current' to save the current position."
        )
        self.empty_hint.setObjectName("hint")
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_hint)
        empty_actions = QHBoxLayout()
        empty_actions.setSpacing(8)
        empty_actions.addStretch(1)
        self.empty_add_btn = QPushButton("+ Bookmark Here")
        self.empty_add_btn.setObjectName("primary")
        self.empty_add_btn.clicked.connect(self.add_bookmark)
        empty_actions.addWidget(self.empty_add_btn)
        self.empty_folder_btn = QPushButton("New Folder")
        self.empty_folder_btn.clicked.connect(self.add_folder)
        empty_actions.addWidget(self.empty_folder_btn)
        empty_actions.addStretch(1)
        empty_layout.addLayout(empty_actions)
        empty_layout.addStretch(1)
        self.detail_stack.addWidget(empty_page)

        # Page 1: Bookmark Details & 2D Preview
        detail_page = QWidget()
        detail_layout = QVBoxLayout(detail_page)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(8)

        board_row = QHBoxLayout()
        board_row.addStretch(1)
        self.mini_board = MiniChessBoardWidget(detail_page)
        board_row.addWidget(self.mini_board)
        board_row.addStretch(1)
        detail_layout.addLayout(board_row)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.detail_title = QLabel("")
        self.detail_title.setTextFormat(Qt.TextFormat.PlainText)
        self.detail_title.setStyleSheet("font-size: 14px; font-weight: 700;")
        self.detail_title.setWordWrap(True)
        title_row.addWidget(self.detail_title, 1)

        self.star_button = QPushButton("☆ Star")
        self.star_button.setObjectName("reviewActionButton")
        self.star_button.setCheckable(True)
        self.star_button.setFixedHeight(28)
        self.star_button.clicked.connect(self.toggle_selected_star)
        title_row.addWidget(self.star_button)
        detail_layout.addLayout(title_row)

        # Metadata badges row
        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        self.eco_badge = QLabel("")
        self.eco_badge.setObjectName("historyPillEngine")
        self.eco_badge.setTextFormat(Qt.TextFormat.PlainText)
        self.eco_badge.setFixedHeight(22)
        meta_row.addWidget(self.eco_badge)

        self.turn_badge = QLabel("")
        self.turn_badge.setObjectName("historyPillPgn")
        self.turn_badge.setTextFormat(Qt.TextFormat.PlainText)
        self.turn_badge.setFixedHeight(22)
        meta_row.addWidget(self.turn_badge)

        self.clock_badge = QLabel("")
        self.clock_badge.setObjectName("historyPillLichess")
        self.clock_badge.setTextFormat(Qt.TextFormat.PlainText)
        self.clock_badge.setFixedHeight(22)
        meta_row.addWidget(self.clock_badge)

        meta_row.addStretch(1)
        self.tag_combo = QComboBox()
        self.tag_combo.setObjectName("bookmarkTagCombo")
        for val, label in self._TAGS:
            self.tag_combo.addItem(label, val)
        self.tag_combo.currentIndexChanged.connect(self._on_tag_changed)
        meta_row.addWidget(self.tag_combo)
        detail_layout.addLayout(meta_row)

        self.opening_label = QLabel("")
        self.opening_label.setObjectName("hint")
        self.opening_label.setTextFormat(Qt.TextFormat.PlainText)
        self.opening_label.setWordWrap(True)
        detail_layout.addWidget(self.opening_label)

        notes_hdr = QLabel("Study Notes")
        notes_hdr.setObjectName("section")
        detail_layout.addWidget(notes_hdr)

        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setObjectName("bookmarkNotesEdit")
        self.notes_edit.setPlaceholderText("Add study notes, candidate moves, or reminders for this position…")
        self.notes_edit.setMinimumHeight(76)
        self.notes_edit.textChanged.connect(self._on_notes_edited)
        detail_layout.addWidget(self.notes_edit, 1)

        # Bottom Action Row
        actions_row = QHBoxLayout()
        actions_row.setSpacing(6)
        self.copy_fen_button = QPushButton("Copy FEN")
        self.copy_fen_button.clicked.connect(self.copy_selected_fen)
        actions_row.addWidget(self.copy_fen_button)

        self.rename_button = QPushButton("Rename")
        self.rename_button.clicked.connect(self.rename_selected)
        actions_row.addWidget(self.rename_button)

        self.delete_button = QPushButton("Delete")
        self.delete_button.setObjectName("historyDeleteButton")
        self.delete_button.clicked.connect(self.delete_selected)
        actions_row.addWidget(self.delete_button)

        actions_row.addStretch(1)
        self.load_button = QPushButton("Load Position")
        self.load_button.setObjectName("primary")
        self.load_button.clicked.connect(self.open_selected)
        actions_row.addWidget(self.load_button)
        detail_layout.addLayout(actions_row)

        self.detail_stack.addWidget(detail_page)
        self.splitter.addWidget(self.detail_card)
        self.splitter.setSizes([340, 440])
        root.addWidget(self.splitter, 1)

        self.rebuild()

    def selected_id(self):
        item = self.tree.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item else None

    def set_filter(self, filter_key: str):
        self._flush_pending_notes()
        self._active_filter = filter_key if filter_key in self.filter_buttons else "all"
        for key, btn in self.filter_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(key == self._active_filter)
            btn.blockSignals(False)
        self.rebuild(self.selected_id())

    def _detect_node_opening(self, node: dict) -> str:
        pos = node.get("position") or {}
        cache_key = (pos.get("root_fen", ""), tuple(pos.get("moves") or ()), pos.get("fen", ""))
        if cache_key in self._opening_cache:
            return self._opening_cache[cache_key]
        found = ""
        try:
            board = restore_position(pos)
            if board.move_stack:
                detected = openings.detect_opening(board, APP_DIR / "books" / "sources")
                if detected:
                    found = detected
        except Exception:
            found = ""
        if len(self._opening_cache) > 512:
            self._opening_cache.clear()
        self._opening_cache[cache_key] = found
        return found

    def _node_matches_filter(self, node: dict, ancestor_names: tuple[str, ...], query: str) -> bool:
        if node["type"] != "bookmark":
            return False
        tag = str(node.get("tag") or "").lower()
        starred = bool(node.get("starred", False))
        ancestors_lower = " ".join(ancestor_names).lower()

        if self._active_filter == "starred":
            if not starred:
                return False
        elif self._active_filter == "openings":
            if tag != "openings" and "opening" not in ancestors_lower:
                return False
        elif self._active_filter == "endgames":
            if tag != "endgames" and "endgame" not in ancestors_lower:
                return False
        elif self._active_filter == "tactics":
            if tag != "tactics" and "tactic" not in ancestors_lower and "trap" not in ancestors_lower:
                return False

        if query:
            opening_name = self._detect_node_opening(node).lower()
            haystack = " ".join((
                str(node.get("name") or ""),
                str(node.get("notes") or ""),
                tag,
                opening_name,
                ancestors_lower,
            )).lower()
            if query not in haystack:
                return False
        return True

    def _compute_visible_ids(self, nodes: dict, root_id: str) -> set[str] | None:
        query = self.search_edit.text().strip().lower()
        if self._active_filter == "all" and not query:
            return None
        visible: set[str] = set()

        def walk(node_id: str, ancestors: tuple[str, ...]) -> bool:
            node = nodes[node_id]
            if node["type"] == "bookmark":
                matched = self._node_matches_filter(node, ancestors, query)
                if matched:
                    visible.add(node_id)
                return matched
            next_ancestors = ancestors + ((node["name"],) if node_id != root_id else ())
            any_child = False
            for child_id in node.get("children", []):
                if walk(child_id, next_ancestors):
                    any_child = True
            if any_child or (query and node_id != root_id and query in node["name"].lower()):
                visible.add(node_id)
                return True
            return False

        walk(root_id, ())
        return visible

    def show_panel(self):
        self.setStyleSheet(self.owner.styleSheet())
        self.rebuild(self.selected_id())
        screen = self.owner.screen().availableGeometry()
        if not self.positioned:
            saved = self.owner.game.cfg.get("bookmark_panel_geometry")
            if (isinstance(saved, list) and len(saved) == 4
                    and all(type(value) is int for value in saved)
                    and saved[2] >= self.minimumWidth() and saved[3] >= self.minimumHeight()):
                self.resize(min(saved[2], screen.width()), min(saved[3], screen.height() - 48))
                self.move(saved[0], saved[1])
                self.positioned = True
        if not self.positioned:
            w = min(max(self.width(), 780), screen.width() - 40)
            h = min(max(self.height(), 520), screen.height() - 64)
            self.resize(w, h)
            center = self.owner.geometry().center()
            self.move(center.x() - w // 2, center.y() - h // 2)
            self.positioned = True
        self.move(max(screen.left(), min(self.x(), screen.right() - self.width())),
                  max(screen.top(), min(self.y(), screen.bottom() - self.height() - 32)))
        self.show()
        self.raise_()
        self.activateWindow()
        if self.actions.load_error:
            self.error(ValueError(self.actions.load_error))

    def remember_geometry(self):
        if self.positioned:
            self.owner.game.cfg["bookmark_panel_geometry"] = [self.x(), self.y(), self.width(), self.height()]

    def hideEvent(self, event):
        self._flush_pending_notes()
        self.remember_geometry()
        self.owner.game.persist()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._flush_pending_notes()
        self.owner.bookmarks_action.setChecked(False)
        super().closeEvent(event)

    def reject(self):
        self._flush_pending_notes()
        self.owner.bookmarks_action.setChecked(False)
        super().reject()

    def error(self, exc):
        log.warning("Bookmark action failed: %s", exc)
        QMessageBox.warning(self, "Bookmarks", str(exc))

    def _item_badge_text(self, node: dict) -> str:
        if node["type"] != "bookmark":
            count = len(node.get("children", []))
            return f"{count}" if count else ""
        parts = []
        if node.get("starred"):
            parts.append("★")
        moves = (node.get("position") or {}).get("moves") or []
        if moves:
            parts.append(f"{len(moves)}p")
        opening = self._detect_node_opening(node)
        if opening:
            match = _ECO_RE.search(opening)
            if match:
                parts.append(match.group(1))
        return " · ".join(parts)

    def rebuild(self, selected=None, edit=False):
        self._flush_pending_notes()
        expanded = {key for key, item in self.items.items() if item.isExpanded()}
        collection = self.actions.collection
        nodes = {node["id"]: node for node in collection.to_dict()["nodes"]}
        visible_ids = self._compute_visible_ids(nodes, collection.root_id)
        is_filtered = visible_ids is not None

        self.tree.setDragDropMode(
            QAbstractItemView.DragDropMode.NoDragDrop
            if is_filtered
            else QAbstractItemView.DragDropMode.InternalMove
        )

        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            self.items = {}
            pending = [(child, self.tree.invisibleRootItem())
                       for child in reversed(nodes[collection.root_id]["children"])]
            while pending:
                node_id, parent = pending.pop()
                if visible_ids is not None and node_id not in visible_ids:
                    continue
                node = nodes[node_id]
                badge = self._item_badge_text(node)
                item = QTreeWidgetItem(parent, [node["name"], badge])
                item.setData(0, Qt.ItemDataRole.UserRole, node_id)
                item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setForeground(1, QColor("#f5b942" if node.get("starred") else "#8c9ab0"))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                if node["type"] == "bookmark":
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
                icon = QStyle.StandardPixmap.SP_DirIcon if node["type"] == "folder" else QStyle.StandardPixmap.SP_FileIcon
                item.setIcon(0, self.style().standardIcon(icon))
                self.items[node_id] = item
                item.setExpanded(is_filtered or (node_id in expanded))
                pending.extend((child, item) for child in reversed(node.get("children", [])))
            if selected in self.items:
                item = self.items[selected]
                parent = item.parent()
                while parent is not None:
                    parent.setExpanded(True)
                    parent = parent.parent()
                self.tree.setCurrentItem(item)
                self.tree.scrollToItem(item)
        finally:
            self.tree.blockSignals(False)
        self._refresh_details()
        if edit and selected in self.items:
            self.tree.editItem(self.items[selected], 0)

    def _on_selection_changed(self):
        self._flush_pending_notes()
        self._refresh_details()

    def _refresh_details(self):
        node_id = self.selected_id()
        self._detail_node_id = None
        if node_id is None:
            self.empty_title.setText("Bookmarks Studio")
            self.empty_hint.setText(
                "Select a bookmark on the left to inspect its 2D board preview, opening details, "
                "and study notes, or click '+ Bookmark Current' to save the current position."
            )
            self.empty_add_btn.setText("+ Bookmark Current")
            self.detail_stack.setCurrentIndex(0)
            return
        try:
            node = self.actions.collection.get(node_id)
        except KeyError:
            self.detail_stack.setCurrentIndex(0)
            return

        if node["type"] != "bookmark":
            children = node.get("children", [])
            self.empty_title.setText(node["name"])
            self.empty_hint.setText(
                f"Folder containing {len(children)} item(s). Select a bookmark inside to view "
                "its 2D preview and study notes, or add a new bookmark here."
            )
            self.empty_add_btn.setText("+ Bookmark Here")
            self.detail_stack.setCurrentIndex(0)
            return

        self._detail_node_id = node_id
        pos = node.get("position") or {}
        fen = pos.get("fen", "")
        moves = pos.get("moves") or []
        last_uci = moves[-1] if moves else None
        facing = node.get("facing", "white")
        self.mini_board.set_position(fen, facing=facing, last_move_uci=last_uci)

        self.detail_title.setText(node["name"])
        starred = bool(node.get("starred", False))
        self.star_button.blockSignals(True)
        self.star_button.setChecked(starred)
        self.star_button.setText("★ Starred" if starred else "☆ Star")
        self.star_button.blockSignals(False)

        opening = self._detect_node_opening(node)
        eco_match = _ECO_RE.search(opening) if opening else None
        if eco_match:
            self.eco_badge.setText(eco_match.group(1))
            self.eco_badge.setVisible(True)
        else:
            self.eco_badge.setVisible(False)
        self.opening_label.setText(opening)
        self.opening_label.setVisible(bool(opening))

        try:
            board = chess.Board(fen)
            side_txt = "White to move" if board.turn == chess.WHITE else "Black to move"
            turn_txt = f"{side_txt} · Move {board.fullmove_number}"
        except Exception:
            turn_txt = "Position saved"
        self.turn_badge.setText(turn_txt)

        tc = node.get("time_control")
        if isinstance(tc, dict) and tc.get("preset_name"):
            self.clock_badge.setText(str(tc["preset_name"]))
            self.clock_badge.setVisible(True)
        else:
            self.clock_badge.setText(f"Facing: {facing.title()}")
            self.clock_badge.setVisible(True)

        self._syncing_detail = True
        try:
            tag_val = str(node.get("tag") or "").lower()
            idx = self.tag_combo.findData(tag_val)
            self.tag_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.notes_edit.setPlainText(str(node.get("notes") or ""))
        finally:
            self._syncing_detail = False

        self.copy_fen_button.setText("Copy FEN")
        self.detail_stack.setCurrentIndex(1)

    def _on_notes_edited(self):
        if self._syncing_detail or self._detail_node_id is None:
            return
        self._notes_timer.start()

    def _flush_pending_notes(self):
        if self._notes_timer.isActive():
            self._notes_timer.stop()
        node_id = self._detail_node_id
        if node_id is None or self.actions.load_error:
            return
        try:
            node = self.actions.collection.get(node_id)
        except KeyError:
            return
        if node["type"] != "bookmark":
            return
        current_text = self.notes_edit.toPlainText()
        if current_text == str(node.get("notes") or ""):
            return
        try:
            self.actions.set_notes(node_id, current_text)
        except Exception as exc:
            self.error(exc)

    def _on_tag_changed(self):
        if self._syncing_detail or self._detail_node_id is None:
            return
        node_id = self._detail_node_id
        tag = str(self.tag_combo.currentData() or "")
        try:
            self.actions.set_tag(node_id, tag)
            if self._active_filter not in ("all", "starred"):
                self.rebuild(node_id)
        except Exception as exc:
            self.error(exc)

    def toggle_selected_star(self):
        node_id = self.selected_id()
        if node_id is None:
            return
        try:
            node = self.actions.collection.get(node_id)
            if node["type"] != "bookmark":
                return
            self.actions.set_starred(node_id, not bool(node.get("starred", False)))
            self.rebuild(node_id)
        except Exception as exc:
            self.error(exc)

    def copy_selected_fen(self):
        node_id = self.selected_id()
        if node_id is None:
            return
        try:
            node = self.actions.collection.get(node_id)
        except KeyError:
            return
        if node["type"] != "bookmark":
            return
        fen = str((node.get("position") or {}).get("fen") or "").strip()
        if not fen:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(fen)
        self.copy_fen_button.setText("Copied!")
        self._copy_reset_timer.start()

    def add_bookmark(self):
        try:
            self._flush_pending_notes()
            if self.owner.bookmark_pending is not None:
                raise ValueError("Wait for the bookmark to finish opening.")
            node_id = self.actions.create_bookmark(self.owner.game, self.selected_id())
            self.owner.last_selected_bookmark = self.actions.collection.get(node_id)
            if self._active_filter != "all" or self.search_edit.text().strip():
                self.search_edit.blockSignals(True)
                self.search_edit.clear()
                self.search_edit.blockSignals(False)
                self._active_filter = "all"
                for key, btn in self.filter_buttons.items():
                    btn.blockSignals(True)
                    btn.setChecked(key == "all")
                    btn.blockSignals(False)
            self.rebuild(node_id, edit=True)
        except Exception as exc:
            self.error(exc)

    def move_item(self, item, target, indicator):
        if item is None:
            return False
        node_id = item.data(0, Qt.ItemDataRole.UserRole)
        collection = self.actions.collection
        positions = QAbstractItemView.DropIndicatorPosition
        try:
            parent_id = collection.root_id
            index = None
            if target is not None and indicator != positions.OnViewport:
                target_id = target.data(0, Qt.ItemDataRole.UserRole)
                if indicator == positions.OnItem:
                    if collection.get(target_id)["type"] != "folder":
                        return False
                    parent_id = target_id
                else:
                    parent_id = self.actions.parent(target_id)
                    children = collection.get(parent_id)["children"]
                    index = children.index(target_id) + (indicator == positions.BelowItem)
                    # Model indices describe the list after removing the source.
                    if node_id in children and children.index(node_id) < index:
                        index -= 1
            self.actions.move(node_id, parent_id, index)
            self.rebuild(node_id)
            return True
        except Exception as exc:
            self.error(exc)
            return False

    def add_folder(self):
        try:
            self._flush_pending_notes()
            node_id = self.actions.create_folder(self.selected_id())
            if self._active_filter != "all" or self.search_edit.text().strip():
                self.search_edit.blockSignals(True)
                self.search_edit.clear()
                self.search_edit.blockSignals(False)
                self._active_filter = "all"
                for key, btn in self.filter_buttons.items():
                    btn.blockSignals(True)
                    btn.setChecked(key == "all")
                    btn.blockSignals(False)
            self.rebuild(node_id, edit=True)
        except Exception as exc:
            self.error(exc)

    def rename_selected(self):
        if self.tree.currentItem() is not None:
            self.tree.editItem(self.tree.currentItem(), 0)

    def rename_committed(self, item, column):
        if column != 0:
            return
        node_id = item.data(0, Qt.ItemDataRole.UserRole)
        try:
            self.actions.rename(node_id, item.text(0))
        except Exception as exc:
            self.error(exc)
        # Keep the delegate/item alive until Qt finishes committing the editor.
        self.tree.blockSignals(True)
        item.setText(0, self.actions.collection.get(node_id)["name"])
        self.tree.blockSignals(False)
        if node_id == self._detail_node_id:
            self.detail_title.setText(self.actions.collection.get(node_id)["name"])

    def open_selected(self):
        self._flush_pending_notes()
        node_id = self.selected_id()
        if node_id is not None:
            node = self.actions.collection.get(node_id)
            if node["type"] == "bookmark":
                self.owner.open_bookmark(node)

    def delete_selected(self):
        node_id = self.selected_id()
        if node_id is None:
            return
        if node_id == self._detail_node_id:
            self._notes_timer.stop()
            self._detail_node_id = None
        else:
            self._flush_pending_notes()
        try:
            node = self.actions.collection.get(node_id)
            if node.get("children"):
                answer = QMessageBox.question(self, "Delete folder", f'Delete “{node["name"]}” and all bookmarks and folders inside it?',
                                              QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                              QMessageBox.StandardButton.No)
                if answer != QMessageBox.StandardButton.Yes:
                    return
            parent = self.actions.delete(node_id)
            self.rebuild(parent)
        except Exception as exc:
            self.error(exc)

    def context_menu(self, point):
        item = self.tree.itemAt(point)
        self.tree.setCurrentItem(item)
        menu = QMenu(self)
        node = self.actions.collection.get(self.selected_id()) if item else None
        if node and node["type"] == "bookmark":
            menu.addAction("Open", self.open_selected)
            menu.addAction("Remove Star" if node.get("starred") else "Star Bookmark", self.toggle_selected_star)
            menu.addAction("Copy FEN", self.copy_selected_fen)
        else:
            menu.addAction("New Bookmark Here" if node else "Add Bookmark", self.add_bookmark)
            menu.addAction("New Folder", self.add_folder)
        if node:
            menu.addSeparator()
            menu.addAction("Rename", self.rename_selected)
            menu.addAction("Delete", self.delete_selected)
        menu.exec(self.tree.viewport().mapToGlobal(point))
