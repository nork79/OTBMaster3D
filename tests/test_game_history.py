import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from otb_chess.chess_backend import rules as chess
from otb_chess.engine_state import EngineScore
from otb_chess.services import settings
from otb_chess.services.game_history import GameHistoryStore
from otb_chess.services.lichess import LichessGameSummary
from otb_chess.ui.desktop_ui import MainWindow
from otb_chess.ui.game_history_dialog import GameHistoryDialog
from otb_chess.ui.interface_themes import THEMES


_SAMPLE_PGN_MULTI = (
    '[Event "Rated Blitz game"]\n'
    '[Site "https://lichess.org/AbCdEfGh"]\n'
    '[Date "2026.12.14"]\n'
    '[White "nork79"]\n'
    '[Black "OpponentOne"]\n'
    '[WhiteElo "1708"]\n'
    '[BlackElo "1643"]\n'
    '[TimeControl "180+2"]\n'
    '[Result "1-0"]\n\n'
    '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0\n\n'
    '[Event "World Championship"]\n'
    '[Site "Dubai"]\n'
    '[Date "2026.12.13"]\n'
    '[White "Magnus Carlsen"]\n'
    '[Black "Ian Nepomniachtchi"]\n'
    '[WhiteElo "2855"]\n'
    '[BlackElo "2782"]\n'
    '[Result "1/2-1/2"]\n\n'
    '1. d4 d5 2. c4 e6 1/2-1/2\n'
)


class GameHistoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "games_history.db"
        self.store = GameHistoryStore(self.db_path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_from_pgn_deduplicates_and_filters_across_tabs(self):
        records = self.store.save_from_pgn(_SAMPLE_PGN_MULTI, source="pgn")
        self.assertEqual(len(records), 2)
        # Re-importing the exact same PGN updates cleanly without duplicates
        self.store.save_from_pgn(_SAMPLE_PGN_MULTI, source="pgn")
        self.assertEqual(self.store.counts()["all"], 2)
        self.assertEqual(self.store.counts()["pgn"], 2)

        # Save a Lichess summary + an Engine game
        summary = LichessGameSummary(
            game_id="li777",
            created_at_ms=1765670400000,
            speed="bullet",
            perf="bullet",
            rated=True,
            status="mate",
            winner="white",
            white_name="AliceChess",
            white_rating=1842,
            black_name="nork79",
            black_rating=1700,
            opening_name="King's Pawn Game",
            moves="e4 e5 Qh5 Nc6 Bc4 Nf6 Qxf7",
        )
        self.store.save_lichess_summary(summary, "")
        self.store.save_record(
            source="engine",
            external_id="engine:test1",
            date_str="2026-12-13",
            created_at_ms=1765600000000,
            white="nork",
            black="Stockfish * 1800",
            result="0-1",
            moves_count=42,
            opening="Sicilian Najdorf (B90)",
            speed="blitz",
            pgn='[Event "Engine Game"]\n[White "nork"]\n[Black "Stockfish * 1800"]\n[Result "0-1"]\n\n1. e4 c5 0-1\n',
        )

        counts = self.store.counts()
        self.assertEqual(counts["all"], 4)
        self.assertEqual(counts["engine"], 1)
        self.assertEqual(counts["pgn"], 2)
        self.assertEqual(counts["lichess"], 1)

        self.assertEqual(len(self.store.list_games(tab="lichess")), 1)
        self.assertEqual(len(self.store.list_games(tab="engine")), 1)
        self.assertEqual(len(self.store.list_games(search="Magnus")), 1)
        self.assertEqual(len(self.store.list_games(result_filter="1/2-1/2")), 1)
        self.assertEqual(len(self.store.list_games(speed_filter="bullet")), 1)

        rec = self.store.list_games(tab="engine")[0]
        self.store.update_accuracy(rec.external_id, 81.2, 92.4)
        updated = self.store.get(rec.id)
        self.assertAlmostEqual(updated.white_accuracy, 81.2)
        self.assertAlmostEqual(updated.black_accuracy, 92.4)

        self.store.set_favorite(rec.id, True)
        self.assertEqual(self.store.counts()["favorites"], 1)
        self.assertEqual(len(self.store.list_games(tab="favorites")), 1)
        self.store.set_favorite(rec.id, False)
        self.assertEqual(self.store.counts()["favorites"], 0)

        self.store.delete(rec.id)
        self.assertEqual(self.store.counts()["engine"], 0)


class GameHistoryDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg_patch = patch.object(settings, "CONFIG_PATH", Path(self.tmp.name) / "config.json")
        self.cfg_patch.start()
        self.window = MainWindow()
        self.window.resize(1280, 840)
        self.window.show()
        self.qt.processEvents()

    def tearDown(self):
        if hasattr(self.window, "timer"):
            self.window.timer.stop()
        self.window.close()
        self.window.deleteLater()
        self.qt.sendPostedEvents()
        self.qt.processEvents()
        self.cfg_patch.stop()
        self.tmp.cleanup()

    def test_file_menu_actions_auto_save_and_dialog_workflows(self):
        w, g = self.window, self.window.game
        file_menu = next(a.menu() for a in w.menuBar().actions() if a.text() == "File")
        labels = [a.text() for a in file_menu.actions() if not a.isSeparator()]
        self.assertIn("Game History…", labels)
        self.assertIn("Save Game to History", labels)

        # Play Fool's Mate -> tick() auto-saves once and refresh_moves updates accuracy
        with patch.object(g, "play_game_sound"):
            for uci in ("f2f3", "e7e5", "g2g4", "d8h4"):
                mv = chess.Move.from_uci(uci)
                self.assertTrue(g.try_move(mv.from_square, mv.to_square))
        self.assertTrue(g.game_over)
        w.tick()
        self.assertEqual(w.game_history.counts()["all"], 1)
        w.tick()
        self.assertEqual(w.game_history.counts()["all"], 1)  # no duplicate auto-save

        # Seeding scores + refreshing updates accuracy on the saved record
        hist = g.history_position()
        root_fen = g.history_board().root().fen()
        for idx, cp in enumerate((15, -80, -70, -650)):
            w._stockfish_scores[(root_fen, hist.at_ply(idx).moves)] = (EngineScore(centipawns=cp), 18)
        w._stockfish_scores[(root_fen, hist.at_ply(4).moves)] = (EngineScore(mate=-1), 18)
        w._stockfish_scores_version += 1
        w.refresh_moves()
        rec = w.game_history.list_games()[0]
        self.assertIsNotNone(rec.white_accuracy)
        self.assertIsNotNone(rec.black_accuracy)

        # Seed a PGN + mocked Lichess sync via GameHistoryDialog
        w.game_history.save_from_pgn(_SAMPLE_PGN_MULTI, source="pgn")

        mocked_summary = LichessGameSummary(
            game_id="sync999",
            created_at_ms=1765700000000,
            speed="rapid",
            perf="rapid",
            rated=True,
            status="resign",
            winner="white",
            white_name="LichessHero",
            white_rating=1950,
            black_name="Challenger",
            black_rating=1910,
            moves="e4 c5 Nf3 d6",
        )
        w.lichess.token = "tok"
        w.lichess.account = Mock(username="LichessHero")

        with patch.object(w.lichess, "fetch_user_games", return_value=[mocked_summary]), \
             patch.object(w.lichess, "fetch_game_pgn", return_value=""):
            dlg = GameHistoryDialog(w, initial_tab="all")
            dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            dlg.show()
            self.qt.processEvents()

            self.assertEqual(dlg.table.columnCount(), 8)
            self.assertGreaterEqual(dlg.table.columnWidth(2), 96)
            self.assertEqual(dlg.table.rowCount(), 3)

            # Sync Lichess adds sync999 without duplicating
            dlg.sync_lichess_games()
            deadline = 100
            while dlg._syncing and deadline > 0:
                QTest.qWait(10)
                self.qt.processEvents()
                deadline -= 1
            self.assertEqual(w.game_history.counts()["lichess"], 1)
            self.assertEqual(dlg.table.rowCount(), 4)

            # Filter by Saved PGNs tab + search box
            dlg.tab_buttons["pgn"].click()
            self.qt.processEvents()
            self.assertEqual(dlg.table.rowCount(), 2)
            dlg.search_edit.setText("Magnus")
            self.qt.processEvents()
            self.assertEqual(dlg.table.rowCount(), 1)

            # Load on Board via "Open in Review" with confirmation skipped
            with patch.object(w, "confirm", return_value=True):
                dlg.load_selected(open_review=True)
            self.qt.processEvents()
            self.assertIs(w.sidebar_tabs.currentWidget(), w.review_panel)
            self.assertEqual(w.white_clock.engine_label.toolTip(), "Magnus Carlsen (2855)")

            # Switch across all 12 themes with GameHistoryDialog styling active
            for theme_name in THEMES:
                w.set_interface_theme(theme_name)
                dlg.setStyleSheet(w.styleSheet())

            # Toggle favorite via star column click and verify Favorites tab
            dlg.search_edit.setText("")
            dlg.tab_buttons["all"].click()
            self.qt.processEvents()
            self.assertEqual(dlg.table.rowCount(), 4)
            dlg._on_cell_clicked(0, 0)
            self.qt.processEvents()
            self.assertEqual(dlg.table.item(0, 0).text(), "★")
            dlg.tab_buttons["favorites"].click()
            self.qt.processEvents()
            self.assertEqual(dlg.table.rowCount(), 1)

            # Dropdown selections (Result / Source / Speed) persist when reopening GameHistoryDialog
            dlg.result_combo.setCurrentIndex(dlg.result_combo.findData("1-0"))
            dlg.source_combo.setCurrentIndex(dlg.source_combo.findData("pgn"))
            dlg.speed_combo.setCurrentIndex(dlg.speed_combo.findData("blitz"))
            self.qt.processEvents()
            dlg.close()

            reopened = GameHistoryDialog(w, initial_tab="all")
            reopened.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            reopened.show()
            self.qt.processEvents()
            self.assertEqual(reopened.result_combo.currentData(), "1-0")
            self.assertEqual(reopened.source_combo.currentData(), "pgn")
            self.assertEqual(reopened.speed_combo.currentData(), "blitz")
            reopened.close()


if __name__ == "__main__":
    unittest.main()
