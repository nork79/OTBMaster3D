import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog

from otb_chess.chess_backend import rules as chess
from otb_chess.services import settings
from otb_chess.ui.desktop_ui import MainWindow
from otb_chess.ui.new_game_dialog import NewGameDialog, discover_available_books, discover_available_engines


def _app():
    return QApplication.instance() or QApplication([])


class NewGameDialogTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_cfg = settings.CONFIG_PATH
        self._orig_auth = settings.LICHESS_AUTH_PATH
        settings.CONFIG_PATH = Path(self._tmp.name) / "config.json"
        settings.LICHESS_AUTH_PATH = Path(self._tmp.name) / "lichess_auth.json"
        _app()
        self.win = MainWindow()
        self.win.timer.stop()

    def tearDown(self):
        self.win.close()
        settings.CONFIG_PATH = self._orig_cfg
        settings.LICHESS_AUTH_PATH = self._orig_auth
        self._tmp.cleanup()

    def test_dialog_has_engine_and_lichess_tabs(self):
        dlg = NewGameDialog(self.win)
        try:
            self.assertEqual(dlg.tabs.count(), 2)
            self.assertEqual(dlg.tabs.tabText(0), "Engine")
            self.assertEqual(dlg.tabs.tabText(1), "Lichess")
            self.assertEqual(dlg.primary_button.text(), "Start Game")
        finally:
            dlg.deleteLater()

    def test_untimed_preset_starts_without_clock_controls_or_timeouts(self):
        dlg = NewGameDialog(self.win)
        self.addCleanup(dlg.deleteLater)
        dlg.side_combo.setCurrentIndex(dlg.side_combo.findData("None"))
        dlg.time_control_combo.setCurrentText("Custom")
        self.assertTrue(dlg.clock_form.isRowVisible(dlg.custom_initial_spin))
        dlg.time_control_combo.setCurrentText("Untimed")
        self.assertIn("Untimed", dlg.summary_label.text())
        for widget in (dlg.custom_initial_spin, dlg.custom_increment_spin, dlg.clock_mode_combo):
            self.assertFalse(dlg.clock_form.isRowVisible(widget))
        self.assertEqual(dlg.lichess_preset_combo.findText("Untimed"), -1)
        dlg._accept_engine_game()
        self.win.apply_new_game_config(dlg.engine_launch_config)
        g = self.win.game
        self.assertTrue(g.clocks_disabled)
        self.assertIn("Untimed", self.win.clock_summary.text())
        self.assertTrue(g.try_move(chess.E2, chess.E4))
        g.last_clock_tick -= 3600
        g.update_clock()
        self.assertFalse(g.game_over)
        self.assertEqual((g.white_time, g.black_time), (0, 0))
        self.assertEqual(settings.load_config()["time_control"], "Untimed")

    def test_rodent_shows_personality_options(self):
        engines = discover_available_engines(settings.ENGINE_DIR)
        rodent_idx = next((i for i, (_, p) in enumerate(engines) if "rodent" in Path(p).name.lower()), None)
        sf_idx = next((i for i, (_, p) in enumerate(engines) if "stockfish" in Path(p).name.lower() and "fairy" not in Path(p).name.lower()), None)
        self.assertIsNotNone(rodent_idx, "Rodent IV executable should be discovered in engines/")
        self.assertIsNotNone(sf_idx, "Stockfish executable should be discovered in engines/")

        dlg = NewGameDialog(self.win)
        try:
            dlg.show()
            dlg.engine_combo.setCurrentIndex(sf_idx)
            self.assertFalse(dlg.personality_card.isVisible())

            dlg.engine_combo.setCurrentIndex(rodent_idx)
            self.assertTrue(dlg.personality_card.isVisible())
            self.assertGreater(dlg.personality_combo.count(), 0)
            self.assertGreater(dlg.book_mode_combo.count(), 0)
        finally:
            dlg.deleteLater()

    def test_ranked_checkbox_switches_none_side_to_black(self):
        dlg = NewGameDialog(self.win)
        try:
            self.assertEqual(dlg.ranked_checkbox.text(), "Rated Game (counts toward Local Elo)")
            none_idx = dlg.side_combo.findData("None")
            dlg.side_combo.setCurrentIndex(none_idx)
            self.assertFalse(dlg.ranked_checkbox.isChecked())
            self.assertIn("Unrated", dlg.summary_label.text())

            dlg.ranked_checkbox.setChecked(True)
            self.assertEqual(dlg.side_combo.currentData(), "Black")
            self.assertIn("Rated", dlg.summary_label.text())
            self.assertNotIn("Unrated", dlg.summary_label.text())
        finally:
            dlg.deleteLater()

    def test_accept_engine_game_populates_launch_config(self):
        dlg = NewGameDialog(self.win)
        try:
            rodent_idx = next(
                i for i in range(dlg.engine_combo.count())
                if "rodent" in Path(str(dlg.engine_combo.itemData(i))).name.lower()
            )
            dlg.engine_combo.setCurrentIndex(rodent_idx)
            dlg.side_combo.setCurrentIndex(dlg.side_combo.findData("White"))
            dlg.rating_spin.setValue(1650)
            dlg.personality_combo.setCurrentIndex(dlg.personality_combo.findData("kasparov"))
            dlg.time_control_combo.setCurrentText("Blitz 5+3")
            dlg.ranked_checkbox.setChecked(True)

            dlg._accept_engine_game()
            self.assertEqual(dlg.result(), QDialog.DialogCode.Accepted)
            cfg = dlg.engine_launch_config
            self.assertIsNotNone(cfg)
            self.assertEqual(cfg["engine_family"], "rodent")
            self.assertEqual(cfg["engine_side"], "White")
            self.assertEqual(cfg["elo"], 1650)
            self.assertEqual(cfg["personality"], "kasparov")
            self.assertEqual(cfg["time_control"], "Blitz 5+3")
            self.assertTrue(cfg["ranked"])
        finally:
            dlg.deleteLater()

    def test_slider_all_the_way_right_is_full_strength(self):
        dlg = NewGameDialog(self.win)
        try:
            dlg.rating_slider.setValue(dlg.rating_slider.maximum())
            self.assertEqual(dlg.rating_spin.textFromValue(dlg.rating_spin.value()), "Full strength")
            dlg._accept_engine_game()
            self.assertEqual(dlg.result(), QDialog.DialogCode.Accepted)
            self.assertIsNone(dlg.engine_launch_config["elo"])
            self.assertEqual(dlg.engine_launch_config["strength_mode"], "full")
        finally:
            dlg.deleteLater()

    def test_apply_new_game_config_updates_game_state(self):
        self.win.game.engine_manager.engine = object()
        with patch.object(self.win.game, "load_engine_path"):
            self.win.apply_new_game_config({
                "engine_path": str(settings.ENGINE_DIR / "rodent-iv" / "rodent-iv.exe"),
                "engine_family": "rodent",
                "engine_side": "White",
                "strength_mode": "elo",
                "elo": 1700,
                "rating": 1700,
                "personality": "tal",
                "book_mode": "personality",
                "custom_book": "",
                "time_control": "Rapid 10+5",
                "custom_initial": 600.0,
                "custom_increment": 5.0,
                "clock_mode": "Online",
                "ranked": True,
            })
        g = self.win.game
        self.assertEqual(g.time_control_var.get(), "Rapid 10+5")
        self.assertTrue(g.ranked_play)
        self.assertEqual(g.engine_side, chess.WHITE)
        self.assertEqual(g.board_facing, "black")
        self.assertEqual(g.cfg.get("engine_difficulty"), "personality")
        self.assertEqual(g.cfg.get("engine_personality"), "tal")
        self.assertEqual(g.cfg.get("engine_elo"), 1700)
        from otb_chess.core.documents import read_pgn
        self.assertEqual(read_pgn(g.export_pgn())[0].headers["Event"], "Rated Game")

        with patch.object(self.win.game, "load_engine_path"):
            self.win.apply_new_game_config({
                "engine_path": str(settings.ENGINE_DIR / "rodent-iv" / "rodent-iv.exe"),
                "engine_family": "rodent",
                "engine_side": "White",
                "strength_mode": "elo",
                "elo": 1700,
                "rating": 1700,
                "personality": "tal",
                "book_mode": "personality",
                "custom_book": "",
                "time_control": "Rapid 10+5",
                "custom_initial": 600.0,
                "custom_increment": 5.0,
                "clock_mode": "Online",
                "ranked": False,
            })
        self.assertFalse(g.ranked_play)
        self.assertEqual(read_pgn(g.export_pgn())[0].headers["Event"], "Casual Game")

    def test_slider_and_personality_persist_across_engines_and_reopen(self):
        dlg = NewGameDialog(self.win)
        try:
            rodent_idx = next(
                i for i in range(dlg.engine_combo.count())
                if "rodent" in Path(str(dlg.engine_combo.itemData(i))).name.lower()
            )
            sf_idx = next(
                i for i in range(dlg.engine_combo.count())
                if "stockfish" in Path(str(dlg.engine_combo.itemData(i))).name.lower()
                and "fairy" not in Path(str(dlg.engine_combo.itemData(i))).name.lower()
            )
            dlg.engine_combo.setCurrentIndex(rodent_idx)
            dlg.rating_spin.setValue(1650)
            dlg.personality_combo.setCurrentIndex(dlg.personality_combo.findData("karpov"))

            dlg.engine_combo.setCurrentIndex(sf_idx)
            dlg.rating_spin.setValue(2200)

            # Switch back to Rodent: slider and personality should be preserved
            dlg.engine_combo.setCurrentIndex(rodent_idx)
            self.assertEqual(dlg.rating_spin.value(), 1650)
            self.assertEqual(dlg.personality_combo.currentData(), "karpov")

            # Switch back to Stockfish and accept
            dlg.engine_combo.setCurrentIndex(sf_idx)
            self.assertEqual(dlg.rating_spin.value(), 2200)
            dlg._accept_engine_game()
            cfg = dlg.engine_launch_config
        finally:
            dlg.deleteLater()

        self.win.game.engine_manager.engine = object()
        with patch.object(self.win.game, "load_engine_path"):
            self.win.apply_new_game_config(cfg)

        # Reopen dialog: both Stockfish rating and Rodent rating + personality persist
        dlg2 = NewGameDialog(self.win)
        try:
            self.assertEqual(dlg2.rating_spin.value(), 2200)
            dlg2.engine_combo.setCurrentIndex(rodent_idx)
            self.assertEqual(dlg2.rating_spin.value(), 1650)
            self.assertEqual(dlg2.personality_combo.currentData(), "karpov")
        finally:
            dlg2.deleteLater()

    def test_lichess_tab_shows_login_card_when_signed_out(self):
        self.win.lichess.token = ""
        self.win.lichess.account = None
        dlg = NewGameDialog(self.win, initial_tab="lichess")
        try:
            dlg.show()
            self.assertEqual(dlg.tabs.currentIndex(), 1)
            self.assertTrue(dlg.lichess_login_card.isVisible())
            self.assertFalse(dlg.lichess_play_card.isVisible())
            self.assertFalse(dlg.primary_button.isEnabled())
        finally:
            dlg.deleteLater()

    def test_lichess_tab_shows_challenge_form_when_signed_in(self):
        self.win.lichess.token = "lip_test_token"
        dlg = NewGameDialog(self.win, initial_tab="lichess")
        try:
            dlg.show()
            self.assertFalse(dlg.lichess_login_card.isVisible())
            self.assertTrue(dlg.lichess_play_card.isVisible())
            self.assertTrue(dlg.lichess_bot_details_pane.isVisible())
            self.assertTrue(dlg.primary_button.isEnabled())
            self.assertEqual(dlg.primary_button.text(), "Send Challenge")
        finally:
            dlg.deleteLater()

    def test_lichess_tab_bot_selection_displays_bot_details_and_assets(self):
        import json
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QColor, QPixmap
        from PySide6.QtTest import QTest
        from otb_chess.services.lichess import LichessAccount

        self.win.lichess.token = "lip_bot_list_token"
        self.win.lichess.account = LichessAccount(user_id="nork79", username="nork79")

        sample_pm = QPixmap(16, 16)
        sample_pm.fill(QColor("#80bfab"))
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        sample_pm.save(buf, "PNG")
        sample_png_bytes = bytes(buf.data())

        ndjson_bots = "\n".join([
            json.dumps({
                "id": "leelachess",
                "username": "LeelaChess",
                "title": "BOT",
                "flair": "activity.chess-pawn",
                "profile": {
                    "bio": "LCZero neural network bot.",
                    "realName": "LCZero Team",
                    "country": "US",
                },
                "perfs": {
                    "bullet": {"rating": 2650},
                    "blitz": {"rating": 2590},
                    "rapid": {"rating": 2510},
                    "classical": {"rating": 2430},
                },
            }),
            json.dumps({
                "id": "maia1",
                "username": "maia1",
                "title": "BOT",
                "patron": True,
                "flair": "smileys.robot",
                "profile": {
                    "bio": "Maia 1 is a human-like neural network chess engine trained on 1100-rated Lichess games.",
                    "realName": "CSSLab / University of Toronto",
                    "location": "Toronto",
                    "flag": "CA",
                    "links": "https://maiachess.com\nhttps://github.com/CSSLab/maia-chess",
                },
                "count": {"all": 500000, "win": 250000, "loss": 220000, "draw": 30000},
                "perfs": {
                    "bullet": {"rating": 1520, "games": 120000},
                    "blitz": {"rating": 1480, "games": 210000},
                    "rapid": {"rating": 1440, "games": 170000},
                },
            }),
        ])

        class _FakeRawBytesResponse:
            def __init__(self, data: bytes):
                self._data = data

            def read(self):
                return self._data

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        def fake_opener(req, timeout=10.0):
            if "/api/bot/online" in req.full_url:
                return _FakeRawBytesResponse(ndjson_bots.encode("utf-8"))
            if any(ext in req.full_url for ext in (".webp", ".png")):
                return _FakeRawBytesResponse(sample_png_bytes)
            return _FakeRawBytesResponse(b"{}")

        self.win.lichess._opener = fake_opener

        # Verify dark ("Blue") and light ("Light") themes both construct cleanly
        for theme_name in ("Blue", "Light"):
            self.win.interface_theme = theme_name
            themed_dlg = NewGameDialog(self.win, initial_tab="lichess")
            try:
                themed_dlg.show()
                self.assertTrue(themed_dlg.lichess_bot_details_pane.isVisible())
            finally:
                themed_dlg.close()
                themed_dlg.deleteLater()

        self.win.interface_theme = "Blue"
        dlg = NewGameDialog(self.win, initial_tab="lichess")
        try:
            dlg.show()
            deadline = 100
            while (dlg._loading_bots or dlg.lichess_bot_combo.count() < 3) and deadline > 0:
                QTest.qWait(10)
                _app().processEvents()
                deadline -= 1

            # Sorted by average rating ascending (maia1 before LeelaChess) + online count placeholder
            self.assertIn("2 online", dlg.lichess_bot_combo.itemText(0))
            self.assertEqual(dlg.lichess_bot_combo.itemData(1), "maia1")
            self.assertEqual(dlg.lichess_bot_combo.itemData(2), "LeelaChess")
            self.assertTrue(dlg.lichess_bot_details_pane.isVisible())

            # Switching to Seek hides the bot details pane; switching back shows it
            dlg.lichess_mode_combo.setCurrentIndex(dlg.lichess_mode_combo.findData("seek"))
            self.assertFalse(dlg.lichess_bot_details_pane.isVisible())
            dlg.lichess_mode_combo.setCurrentIndex(dlg.lichess_mode_combo.findData("player"))
            self.assertTrue(dlg.lichess_bot_details_pane.isVisible())

            # Selecting maia1 populates opponent & renders full bot profile + assets
            dlg.lichess_bot_combo.setCurrentIndex(1)
            deadline = 100
            while "maia1" not in dlg._bot_assets_cache and deadline > 0:
                QTest.qWait(10)
                _app().processEvents()
                deadline -= 1
            _app().processEvents()

            pane = dlg.lichess_bot_details_pane
            self.assertEqual(dlg.lichess_opponent_edit.text(), "maia1")
            self.assertIn("BOT maia1", pane.title_label.text())
            self.assertIn("Patron", pane.title_label.text())
            ratings_text = pane.ratings_label.text()
            self.assertIn("Bullet", ratings_text)
            self.assertIn("1520", ratings_text)
            self.assertIn("Blitz", ratings_text)
            self.assertIn("1480", ratings_text)
            self.assertIn("Total Games", ratings_text)
            desc_text = pane.description_browser.toPlainText()
            self.assertIn("human-like neural network chess engine", desc_text)
            self.assertIn("maiachess.com", desc_text)
            self.assertFalse(pane.avatar_label.pixmap().isNull())
            self.assertTrue(pane.flair_label.isVisible())
            self.assertFalse(pane.flair_label.pixmap().isNull())
            self.assertTrue(pane.flag_label.isVisible())
            self.assertFalse(pane.flag_label.pixmap().isNull())

            # Typing LeelaChess syncs dropdown and displays LeelaChess details
            dlg.lichess_opponent_edit.setText("LeelaChess")
            dlg._on_lichess_opponent_text_edited("LeelaChess")
            deadline = 100
            while "leelachess" not in dlg._bot_assets_cache and deadline > 0:
                QTest.qWait(10)
                _app().processEvents()
                deadline -= 1
            _app().processEvents()
            self.assertEqual(dlg.lichess_bot_combo.currentData(), "LeelaChess")
            self.assertIn("LeelaChess", pane.title_label.text())
            self.assertIn("LCZero neural network bot.", pane.description_browser.toPlainText())
            self.assertIn("2650", pane.ratings_label.text())

            # Typing unknown username resets dropdown to index 0 and shows placeholder
            dlg.lichess_opponent_edit.setText("SomeHumanPlayer")
            dlg._on_lichess_opponent_text_edited("SomeHumanPlayer")
            self.assertEqual(dlg.lichess_bot_combo.currentIndex(), 0)
            self.assertEqual(pane.title_label.text(), "Select an Online Bot")
        finally:
            dlg.close()
            dlg.deleteLater()

    def test_lichess_bot_details_hidden_when_signed_out(self):
        self.win.lichess.token = ""
        self.win.lichess.account = None
        dlg = NewGameDialog(self.win, initial_tab="lichess")
        try:
            dlg.show()
            self.assertFalse(dlg.lichess_bot_details_pane.isVisible())
        finally:
            dlg.deleteLater()

    def test_dialog_is_resizable_and_maximizable(self):
        from PySide6.QtCore import Qt
        dlg = NewGameDialog(self.win)
        try:
            flags = dlg.windowFlags()
            self.assertTrue(bool(flags & Qt.WindowType.WindowMaximizeButtonHint))
            self.assertTrue(bool(flags & Qt.WindowType.WindowMinimizeButtonHint))
            self.assertTrue(dlg.isSizeGripEnabled())
            self.assertGreaterEqual(dlg.maximumWidth(), 16777215)
            self.assertGreaterEqual(dlg.maximumHeight(), 16777215)
            dlg.show()
            dlg.resize(1400, 900)
            _app().processEvents()
            self.assertGreaterEqual(dlg.width(), 1400)
            self.assertGreaterEqual(dlg.height(), 900)
        finally:
            dlg.close()
            dlg.deleteLater()

    def test_ranked_and_lichess_checkboxes_render_visible_tick_across_styles_and_themes(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QStyleFactory
        from otb_chess.ui.interface_themes import THEMES

        app = _app()
        prev_style = app.style().objectName()
        prev_theme = self.win.interface_theme
        self.win.lichess.token = "lip_tick_test"
        try:
            available = {name.lower(): name for name in QStyleFactory.keys()}
            styles = [available[k] for k in ("windows", "windowsvista", "fusion") if k in available]
            self.assertTrue(styles)
            for style_name in styles:
                app.setStyle(style_name)
                for theme_name in ("Blue", "Light"):
                    self.win.interface_theme = theme_name
                    p = THEMES[theme_name]
                    accent = QColor(p["accent"])
                    tick = QColor(p["accent_text"])
                    dlg = NewGameDialog(self.win)
                    try:
                        dlg.show()
                        for tab_idx, cb in ((0, dlg.ranked_checkbox), (1, dlg.lichess_rated_checkbox)):
                            dlg.tabs.setCurrentIndex(tab_idx)
                            cb.setChecked(False)
                            app.processEvents()
                            img_off = cb.grab().toImage()

                            cb.setChecked(True)
                            app.processEvents()
                            img_on = cb.grab().toImage()

                            diff_px = 0
                            accent_px = 0
                            tick_px = 0
                            scan_w = min(22, img_on.width())
                            for y in range(img_on.height()):
                                for x in range(scan_w):
                                    c_off = img_off.pixelColor(x, y)
                                    c_on = img_on.pixelColor(x, y)
                                    if c_off != c_on:
                                        diff_px += 1
                                    if (
                                        abs(c_on.red() - accent.red()) <= 20
                                        and abs(c_on.green() - accent.green()) <= 20
                                        and abs(c_on.blue() - accent.blue()) <= 20
                                    ):
                                        accent_px += 1
                                    if (
                                        abs(c_on.red() - tick.red()) <= 35
                                        and abs(c_on.green() - tick.green()) <= 35
                                        and abs(c_on.blue() - tick.blue()) <= 35
                                    ):
                                        tick_px += 1

                            self.assertGreater(diff_px, 20, f"{style_name}/{theme_name}/{cb.objectName()} diff={diff_px}")
                            self.assertGreater(accent_px, 20, f"{style_name}/{theme_name}/{cb.objectName()} accent={accent_px}")
                            self.assertGreater(tick_px, 4, f"{style_name}/{theme_name}/{cb.objectName()} tick={tick_px}")
                    finally:
                        dlg.close()
                        dlg.deleteLater()
        finally:
            self.win.interface_theme = prev_theme
            if prev_style:
                app.setStyle(prev_style)

    def test_engine_side_persists_across_new_games_switch_sides_and_restarts(self):
        self.win.game.engine_manager.engine = object()
        for choice in ("White", "Black", "Random", "None"):
            dlg = NewGameDialog(self.win)
            try:
                idx = dlg.side_combo.findData(choice)
                self.assertGreaterEqual(idx, 0)
                dlg.side_combo.setCurrentIndex(idx)
                dlg._accept_engine_game()
                self.assertEqual(dlg.result(), QDialog.DialogCode.Accepted)
                cfg = dlg.engine_launch_config
                self.assertEqual(cfg["engine_side_choice"], choice)
            finally:
                dlg.deleteLater()

            with patch.object(self.win.game, "load_engine_path"):
                self.win.apply_new_game_config(cfg)

            self.assertEqual(self.win.game.cfg["engine_new_game_side"], choice)
            self.assertEqual(settings.load_config()["engine_new_game_side"], choice)

            # Switching sides in-game must not overwrite the New Game Engine Side preference
            if choice in ("White", "Black"):
                self.win.game.engine_manager.engine = object()
                self.win.game.switch_sides()
                self.assertEqual(self.win.game.cfg["engine_new_game_side"], choice)

            dlg_reopen = NewGameDialog(self.win)
            try:
                self.assertEqual(dlg_reopen.side_combo.currentData(), choice)
            finally:
                dlg_reopen.deleteLater()

        # Verify persistence across a fresh MainWindow instance
        with patch.object(self.win.game, "load_engine_path"):
            dlg = NewGameDialog(self.win)
            try:
                dlg.side_combo.setCurrentIndex(dlg.side_combo.findData("Random"))
                dlg._accept_engine_game()
                cfg = dlg.engine_launch_config
            finally:
                dlg.deleteLater()
            self.win.apply_new_game_config(cfg)

        fresh = MainWindow()
        try:
            fresh.timer.stop()
            dlg_fresh = NewGameDialog(fresh)
            try:
                self.assertEqual(dlg_fresh.side_combo.currentData(), "Random")
            finally:
                dlg_fresh.deleteLater()
        finally:
            fresh.close()

    def test_rated_checkbox_disabled_without_engine_and_pass_and_play_cannot_be_rated(self):
        with patch("otb_chess.ui.new_game_dialog.discover_available_engines", return_value=[]):
            self.win.game.engine_var.set("")
            self.win.game.engine_manager.path = ""
            self.win.game.cfg["ranked_play"] = True
            dlg = NewGameDialog(self.win)
            try:
                self.assertFalse(dlg.ranked_checkbox.isEnabled())
                self.assertFalse(dlg.ranked_checkbox.isChecked())
                dlg.ranked_checkbox.setChecked(True)
                self.assertFalse(dlg.ranked_checkbox.isChecked())
            finally:
                dlg.deleteLater()

        # Passing ranked=True for Pass & Play must never start a rated game
        self.win.apply_new_game_config({
            "engine_path": "",
            "engine_family": "",
            "engine_side": "None",
            "engine_side_choice": "None",
            "strength_mode": "full",
            "elo": None,
            "rating": 3190,
            "personality": "tal",
            "book_mode": "personality",
            "custom_book": "",
            "time_control": "Blitz 3+2",
            "custom_initial": 180.0,
            "custom_increment": 2.0,
            "clock_mode": "Online",
            "ranked": True,
        })
        self.assertFalse(self.win.game.ranked_play)
        self.assertFalse(self.win.game._ranked_game_active)
        self.assertFalse(self.win.is_ranked_lock_active())

        # Lichess tab rated checkbox remains independent and unaffected
        self.win.lichess.token = "lip_test_token"
        dlg2 = NewGameDialog(self.win, initial_tab="lichess")
        try:
            self.assertTrue(dlg2.lichess_rated_checkbox.isEnabled())
            dlg2.lichess_rated_checkbox.setChecked(True)
            self.assertTrue(dlg2.lichess_rated_checkbox.isChecked())
        finally:
            dlg2.deleteLater()

    def test_discover_available_books_returns_friendly_labels(self):
        books = discover_available_books(settings.BOOK_DIR)
        by_name = {Path(p).name: label for label, p in books}
        self.assertIn("lichess-all.bin", by_name)
        self.assertIn("lichess-unorthodox.bin", by_name)
        self.assertIn("lichess-gambits.bin", by_name)
        self.assertEqual(by_name["lichess-unorthodox.bin"], "Lichess — Unorthodox & Weird")
        self.assertEqual(by_name["lichess-gambits.bin"], "Lichess — Wild Gambits")

    def test_opening_book_selection_for_stockfish_persists_and_clears(self):
        unorthodox_path = str(settings.BOOK_DIR / "lichess-unorthodox.bin")
        dlg = NewGameDialog(self.win)
        try:
            dlg.show()
            sf_idx = next(
                i for i in range(dlg.engine_combo.count())
                if "stockfish" in Path(str(dlg.engine_combo.itemData(i))).name.lower()
                and "fairy" not in Path(str(dlg.engine_combo.itemData(i))).name.lower()
            )
            dlg.engine_combo.setCurrentIndex(sf_idx)
            self.assertTrue(dlg.opening_book_row.isVisible())
            self.assertFalse(dlg.personality_card.isVisible())

            book_idx = dlg.opening_book_combo.findData(unorthodox_path)
            self.assertGreaterEqual(book_idx, 0)
            dlg.opening_book_combo.setCurrentIndex(book_idx)
            self.assertIn("Unorthodox", dlg.summary_label.text())

            dlg._accept_engine_game()
            self.assertEqual(dlg.result(), QDialog.DialogCode.Accepted)
            cfg = dlg.engine_launch_config
            self.assertEqual(cfg["opening_book"], unorthodox_path)
        finally:
            dlg.deleteLater()

        self.win.game.engine_manager.engine = object()
        with patch.object(self.win.game, "load_engine_path"):
            self.win.apply_new_game_config(cfg)

        g = self.win.game
        self.assertEqual(g.cfg["book_path"], unorthodox_path)
        self.assertEqual(g.book_var.get(), unorthodox_path)
        self.assertEqual(g.book_path, unorthodox_path)

        # Reopen dialog: selected book is restored; choosing "No opening book" clears it
        dlg2 = NewGameDialog(self.win)
        try:
            self.assertEqual(dlg2.opening_book_combo.currentData(), unorthodox_path)
            none_idx = dlg2.opening_book_combo.findData("")
            self.assertGreaterEqual(none_idx, 0)
            dlg2.opening_book_combo.setCurrentIndex(none_idx)
            dlg2._accept_engine_game()
            cfg2 = dlg2.engine_launch_config
            self.assertEqual(cfg2["opening_book"], "")
        finally:
            dlg2.deleteLater()

        with patch.object(self.win.game, "load_engine_path"):
            self.win.apply_new_game_config(cfg2)
        self.assertEqual(g.cfg["book_path"], "")
        self.assertEqual(g.book_var.get(), "")
        self.assertEqual(g.book_path, "")

    def test_rodent_hides_main_book_row_and_supports_custom_book_combo(self):
        gambits_path = str(settings.BOOK_DIR / "lichess-gambits.bin")
        dlg = NewGameDialog(self.win)
        try:
            dlg.show()
            rodent_idx = next(
                i for i in range(dlg.engine_combo.count())
                if "rodent" in Path(str(dlg.engine_combo.itemData(i))).name.lower()
            )
            dlg.engine_combo.setCurrentIndex(rodent_idx)
            self.assertFalse(dlg.opening_book_row.isVisible())
            self.assertTrue(dlg.personality_card.isVisible())

            custom_mode_idx = dlg.book_mode_combo.findData("custom")
            self.assertGreaterEqual(custom_mode_idx, 0)
            dlg.book_mode_combo.setCurrentIndex(custom_mode_idx)
            self.assertTrue(dlg.custom_book_row.isVisible())

            book_idx = dlg.rodent_book_combo.findData(gambits_path)
            self.assertGreaterEqual(book_idx, 0)
            dlg.rodent_book_combo.setCurrentIndex(book_idx)
            self.assertEqual(dlg.custom_book_edit.text(), gambits_path)
            self.assertIn("Wild Gambits", dlg.summary_label.text())

            dlg._accept_engine_game()
            self.assertEqual(dlg.result(), QDialog.DialogCode.Accepted)
            self.assertEqual(dlg.engine_launch_config["custom_book"], gambits_path)
            self.assertEqual(dlg.engine_launch_config["opening_book"], gambits_path)
        finally:
            dlg.deleteLater()


if __name__ == "__main__":
    unittest.main()
