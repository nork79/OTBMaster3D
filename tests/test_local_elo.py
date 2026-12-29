"""Unit and desktop UI integration tests for the volatile Local Elo system."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame

from otb_chess.chess_backend import rules as chess
from otb_chess.core.documents import read_pgn
from otb_chess.services import settings
from otb_chess.services.lichess import LichessAccount, LichessGameSession, LichessGameSummary
from otb_chess.services.local_elo import (
    CATEGORY_LABELS,
    DEFAULT_LOCAL_ELO,
    ELO_CATEGORIES,
    MAX_LOCAL_ELO,
    MIN_LOCAL_ELO,
    apply_local_elo_to_config,
    calculate_local_elo_update,
    clamp_elo,
    classify_time_control,
    effective_k_factor,
    human_score_from_result,
    is_lichess_hud_active,
    reset_local_elo_config,
    resolve_lichess_hud_ratings,
    resolve_opponent_elo,
)
from otb_chess.ui.interface_themes import THEMES
from tests import test_desktop_ui as fixture


class LocalEloAlgorithmTests(unittest.TestCase):
    def test_equal_strength_moves_by_25_per_game(self):
        win = calculate_local_elo_update(1500, 1500, 1.0)
        loss = calculate_local_elo_update(1500, 1500, 0.0)
        draw = calculate_local_elo_update(1500, 1500, 0.5)
        self.assertEqual(win.delta, 25)
        self.assertEqual(loss.delta, -25)
        self.assertEqual(draw.delta, 0)

        # 4 games matched to current Elo = exact +-100 movement
        rating = 1500
        for _ in range(4):
            rating = calculate_local_elo_update(rating, rating, 1.0).new_elo
        self.assertEqual(rating, 1600)

        rating = 1500
        for _ in range(4):
            rating = calculate_local_elo_update(rating, rating, 0.0).new_elo
        self.assertEqual(rating, 1400)

    def test_four_consecutive_games_vs_fixed_opponent(self):
        rating_up = 1500
        rating_down = 1500
        for _ in range(4):
            rating_up = calculate_local_elo_update(rating_up, 1500, 1.0).new_elo
            rating_down = calculate_local_elo_update(rating_down, 1500, 0.0).new_elo
        self.assertEqual(rating_up - 1500, 90)
        self.assertEqual(rating_down - 1500, -90)

    def test_stronger_and_weaker_opponent_scaling_and_symmetry(self):
        for diff, exp_win, exp_draw, exp_loss in (
            (200, 38, 13, -12),
            (400, 76, 34, -8),
            (800, 149, 74, -1),
        ):
            self.assertEqual(calculate_local_elo_update(1500, 1500 + diff, 1.0).delta, exp_win)
            self.assertEqual(calculate_local_elo_update(1500, 1500 + diff, 0.5).delta, exp_draw)
            self.assertEqual(calculate_local_elo_update(1500, 1500 + diff, 0.0).delta, exp_loss)
            self.assertEqual(calculate_local_elo_update(1500, 1500 - diff, 1.0).delta, -exp_loss)
            self.assertEqual(calculate_local_elo_update(1500, 1500 - diff, 0.5).delta, -exp_draw)
            self.assertEqual(calculate_local_elo_update(1500, 1500 - diff, 0.0).delta, -exp_win)

        # Large discrepancy (1450 vs 500 = 950-point gap): K scales up to 175
        self.assertEqual(effective_k_factor(1450, 500), 175.0)
        upset_loss = calculate_local_elo_update(1450, 500, 0.0)
        self.assertEqual(upset_loss.delta, -174)
        self.assertEqual(upset_loss.new_elo, 1276)
        self.assertEqual(calculate_local_elo_update(1450, 500, 1.0).delta, 1)
        self.assertEqual(calculate_local_elo_update(1450, 2400, 1.0).delta, 174)
        # Losing to a full-strength 3200 engine still costs 0 Elo
        self.assertEqual(calculate_local_elo_update(1500, 3200, 0.0).delta, 0)

    def test_clamping_and_validation(self):
        self.assertEqual(calculate_local_elo_update(MAX_LOCAL_ELO, MAX_LOCAL_ELO, 1.0).new_elo, MAX_LOCAL_ELO)
        self.assertEqual(calculate_local_elo_update(MIN_LOCAL_ELO, MIN_LOCAL_ELO, 0.0).new_elo, MIN_LOCAL_ELO)
        self.assertEqual(clamp_elo(True), DEFAULT_LOCAL_ELO)
        self.assertEqual(clamp_elo(float("nan")), DEFAULT_LOCAL_ELO)
        self.assertEqual(clamp_elo(99999), MAX_LOCAL_ELO)
        self.assertEqual(clamp_elo(-50), MIN_LOCAL_ELO)
        with self.assertRaises(ValueError):
            calculate_local_elo_update(1500, 1500, 0.75)
        with self.assertRaises(ValueError):
            calculate_local_elo_update(1500, 1500, True)

    def test_classify_time_control(self):
        self.assertEqual(classify_time_control("Hyperbullet 15+0"), "bullet")
        self.assertEqual(classify_time_control("Bullet 1+0"), "bullet")
        self.assertEqual(classify_time_control("Bullet 2+1"), "bullet")
        self.assertEqual(classify_time_control("Blitz 3+0"), "blitz")
        self.assertEqual(classify_time_control("Blitz 5+3"), "blitz")
        self.assertEqual(classify_time_control("Rapid 10+0"), "rapid")
        self.assertEqual(classify_time_control("Rapid 15+10"), "rapid")
        self.assertEqual(classify_time_control("Classical 30+0"), "classical")
        self.assertEqual(classify_time_control("Infinite (clocks disabled)"), "classical")
        self.assertEqual(classify_time_control("Untimed"), "classical")
        self.assertEqual(classify_time_control("Anything", clocks_disabled=True), "classical")
        self.assertEqual(classify_time_control("Custom", initial_seconds=60, increment_seconds=0), "bullet")
        self.assertEqual(classify_time_control("Custom", initial_seconds=180, increment_seconds=2), "blitz")
        self.assertEqual(classify_time_control("Custom", initial_seconds=600, increment_seconds=5), "rapid")
        self.assertEqual(classify_time_control("Custom", initial_seconds=1800, increment_seconds=0), "classical")

    def test_human_score_from_result(self):
        self.assertEqual(human_score_from_result("1-0", chess.WHITE), 1.0)
        self.assertEqual(human_score_from_result("1-0", chess.BLACK), 0.0)
        self.assertEqual(human_score_from_result("0-1", chess.WHITE), 0.0)
        self.assertEqual(human_score_from_result("0-1", chess.BLACK), 1.0)
        self.assertEqual(human_score_from_result("1/2-1/2", chess.WHITE), 0.5)
        self.assertEqual(human_score_from_result("1/2-1/2", chess.BLACK), 0.5)
        self.assertIsNone(human_score_from_result("*", chess.WHITE))
        self.assertIsNone(human_score_from_result(None, chess.BLACK))

    def test_resolve_opponent_elo_variants(self):
        g_fairy = SimpleNamespace(
            cfg={"engine_elo": 900, "engine_difficulty": "level_900"},
            engine_manager=SimpleNamespace(
                engine=Mock(),
                loaded_configuration={"engine_id": "fairy-stockfish", "profile": "level_900"},
            ),
        )
        elo, label = resolve_opponent_elo(g_fairy)
        self.assertEqual(elo, 900)
        self.assertIn("Fairy-Stockfish", label)
        self.assertIn("900", label)

        g_sf = SimpleNamespace(
            cfg={"engine_elo": 1800, "engine_difficulty": "level_1800"},
            engine_manager=SimpleNamespace(
                engine=Mock(),
                loaded_configuration={"engine_id": "stockfish", "profile": "level_1800"},
            ),
        )
        elo, label = resolve_opponent_elo(g_sf)
        self.assertEqual(elo, 1800)
        self.assertIn("Stockfish", label)

        g_sf_full = SimpleNamespace(
            cfg={"engine_elo": None, "engine_difficulty": "full"},
            engine_manager=SimpleNamespace(
                engine=Mock(),
                loaded_configuration={"engine_id": "stockfish", "profile": "full"},
            ),
        )
        elo, label = resolve_opponent_elo(g_sf_full)
        self.assertEqual(elo, 3200)
        self.assertIn("Full", label)

        g_rodent = SimpleNamespace(
            cfg={"engine_elo": 1650, "engine_difficulty": "personality", "engine_personality": "tal"},
            engine_manager=SimpleNamespace(
                engine=Mock(),
                loaded_configuration={
                    "engine_id": "rodent",
                    "profile": "personality",
                    "settings": {"rodent": {"personality": "tal"}},
                },
            ),
        )
        elo, label = resolve_opponent_elo(g_rodent)
        self.assertEqual(elo, 1650)
        self.assertIn("Rodent IV", label)
        self.assertIn("Tal", label)

        g_rodent_full = SimpleNamespace(
            cfg={"engine_elo": None, "engine_difficulty": "personality", "engine_personality": "karpov"},
            engine_manager=SimpleNamespace(
                engine=Mock(),
                loaded_configuration={"engine_id": "rodent", "profile": "personality"},
            ),
        )
        elo, _ = resolve_opponent_elo(g_rodent_full)
        self.assertEqual(elo, 2800)

        custom_engine = Mock()
        custom_engine.strength_range.return_value = (1000, 2600)
        g_custom = SimpleNamespace(
            cfg={"engine_elo": None, "engine_difficulty": "custom"},
            engine_manager=SimpleNamespace(
                engine=custom_engine,
                loaded_configuration={"engine_id": "uci:sha256:abc", "name": "MyEngine"},
            ),
        )
        elo, label = resolve_opponent_elo(g_custom)
        self.assertEqual(elo, 2600)
        self.assertIn("MyEngine", label)

        g_mock = SimpleNamespace(
            cfg={"engine_elo": None, "engine_difficulty": "custom"},
            engine_manager=SimpleNamespace(engine=Mock(), loaded_configuration={}),
        )
        elo, _ = resolve_opponent_elo(g_mock)
        self.assertEqual(elo, 2800)

    def test_config_persistence_and_corruption_sanitization(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(settings, "CONFIG_PATH", Path(folder) / "config.json"):
            cfg = settings.default_config()
            self.assertEqual(cfg["local_elo"], DEFAULT_LOCAL_ELO)
            self.assertEqual(cfg["local_elo_ratings"], {c: 1500 for c in ELO_CATEGORIES})
            self.assertEqual(cfg["local_elo_deltas"], {c: None for c in ELO_CATEGORIES})
            self.assertTrue(cfg["show_local_elo"])
            upd = calculate_local_elo_update(1500, 1500, 1.0, opponent_label="Stockfish · 1500", category="bullet")
            apply_local_elo_to_config(cfg, upd)
            self.assertTrue(settings.save_config(cfg))
            loaded = settings.load_config()
            self.assertEqual(loaded["local_elo_ratings"]["bullet"], 1525)
            self.assertEqual(loaded["local_elo_ratings"]["blitz"], 1500)
            self.assertEqual(loaded["local_elo_deltas"]["bullet"], 25)
            self.assertIsNone(loaded["local_elo_deltas"]["blitz"])
            self.assertEqual(loaded["local_elo_games"], 1)
            self.assertEqual(loaded["local_elo_wins"], 1)
            self.assertEqual(loaded["local_elo_peak"], 1525)
            self.assertEqual(loaded["local_elo_last_delta"], 25)
            self.assertEqual(loaded["local_elo_last_opponent"], "Stockfish · 1500")

            reset_local_elo_config(cfg, 1600, clear_record=True)
            self.assertEqual(cfg["local_elo_ratings"], {c: 1600 for c in ELO_CATEGORIES})
            self.assertEqual(cfg["local_elo_deltas"], {c: None for c in ELO_CATEGORIES})

            settings.CONFIG_PATH.write_text(
                json.dumps({
                    "local_elo": "bad",
                    "local_elo_ratings": {"bullet": "nope", "rapid": 99999, "classical": -5},
                    "local_elo_deltas": {"bullet": "x", "blitz": True, "rapid": -18},
                    "local_elo_peak": 500,
                    "local_elo_games": -5,
                    "local_elo_wins": True,
                    "local_elo_draws": "nope",
                    "local_elo_losses": -1,
                    "local_elo_last_delta": "x",
                    "local_elo_last_opponent": None,
                }),
                encoding="utf-8",
            )
            sanitized = settings.load_config()
            self.assertEqual(sanitized["local_elo"], DEFAULT_LOCAL_ELO)
            self.assertEqual(
                sanitized["local_elo_ratings"],
                {"bullet": 1500, "blitz": 1500, "rapid": MAX_LOCAL_ELO, "classical": MIN_LOCAL_ELO},
            )
            self.assertEqual(
                sanitized["local_elo_deltas"],
                {"bullet": None, "blitz": None, "rapid": -18, "classical": None},
            )
            self.assertEqual(sanitized["local_elo_peak"], DEFAULT_LOCAL_ELO)
            self.assertEqual(sanitized["local_elo_games"], 0)
            self.assertEqual(sanitized["local_elo_wins"], 0)
            self.assertEqual(sanitized["local_elo_draws"], 0)
            self.assertEqual(sanitized["local_elo_losses"], 0)
            self.assertIsNone(sanitized["local_elo_last_delta"])
            self.assertEqual(sanitized["local_elo_last_opponent"], "")

    def test_lichess_hud_helpers_live_and_historical(self):
        # Neither online_session nor _lichess_loaded_game -> local HUD
        local_game = SimpleNamespace(online_session=None, _lichess_loaded_game=False, cfg={})
        self.assertFalse(is_lichess_hud_active(local_game))

        # Active/finished online_session uses account.perfs (ignoring perf_games == 0)
        # and overlays session rating + rating_diff (including ultrabullet -> bullet)
        account = LichessAccount(
            user_id="alice",
            username="Alice",
            perfs={"bullet": 1700, "blitz": 1850, "rapid": 1920, "classical": 2000},
            perf_games={"bullet": 10, "blitz": 20, "rapid": 0, "classical": 5},
        )
        client = SimpleNamespace(account=account)
        live_game = SimpleNamespace(
            online_session=LichessGameSession(
                game_id="abc12345",
                my_color=True,
                speed="blitz",
                white_rating=1862,
                white_rating_diff=12,
                black_rating=1800,
                status="started",
            ),
            _lichess_loaded_game=False,
            cfg={"local_elo_deltas": {"blitz": -25}},
        )
        self.assertTrue(is_lichess_hud_active(live_game))
        ratings, deltas = resolve_lichess_hud_ratings(live_game, lichess=client)
        self.assertEqual(ratings, {"bullet": 1700, "blitz": 1862, "rapid": None, "classical": 2000})
        self.assertEqual(deltas, {"bullet": None, "blitz": 12, "rapid": None, "classical": None})

        # ultrabullet maps to bullet and black side uses black_rating / black_rating_diff
        ultra_game = SimpleNamespace(
            online_session=LichessGameSession(
                game_id="ult12345",
                my_color=False,
                speed="ultraBullet",
                white_rating=1750,
                black_rating=1694,
                black_rating_diff=-6,
                status="mate",
            ),
            _lichess_loaded_game=False,
            cfg={},
        )
        ratings, deltas = resolve_lichess_hud_ratings(ultra_game, lichess=client)
        self.assertEqual(ratings["bullet"], 1694)
        self.assertEqual(deltas["bullet"], -6)

        # Bool ratings/diffs are ignored safely
        bool_game = SimpleNamespace(
            online_session=LichessGameSession(
                game_id="bol12345",
                my_color=True,
                speed="classical",
                white_rating=True,  # type: ignore[arg-type]
                white_rating_diff=False,  # type: ignore[arg-type]
                status="started",
            ),
            _lichess_loaded_game=False,
            cfg={},
        )
        ratings, deltas = resolve_lichess_hud_ratings(bool_game, lichess=client)
        self.assertEqual(ratings["classical"], 2000)
        self.assertIsNone(deltas["classical"])

        # Historical Lichess game uses account.perfs without leaking local deltas
        hist_game = SimpleNamespace(
            online_session=None,
            _lichess_loaded_game=True,
            _pgn_document=None,
            cfg={"local_elo_deltas": {"bullet": 25, "blitz": -10}},
        )
        self.assertTrue(is_lichess_hud_active(hist_game))
        ratings, deltas = resolve_lichess_hud_ratings(hist_game, lichess=client)
        self.assertEqual(ratings, {"bullet": 1700, "blitz": 1850, "rapid": None, "classical": 2000})
        self.assertEqual(deltas, {cat: None for cat in ELO_CATEGORIES})

        # Historical Lichess game when logged out falls back to PGN headers when username matches
        logged_out = SimpleNamespace(account=None)
        hist_pgn_game = SimpleNamespace(
            online_session=None,
            _lichess_loaded_game=True,
            cfg={"lichess_username": "Alice"},
            _pgn_document=SimpleNamespace(
                headers={
                    "Event": "Rated Rapid game",
                    "Site": "https://lichess.org/hist9999",
                    "White": "Bob",
                    "Black": "FM Alice",
                    "WhiteElo": "1900",
                    "BlackElo": "1945",
                    "BlackRatingDiff": "+8",
                }
            ),
        )
        ratings, deltas = resolve_lichess_hud_ratings(hist_pgn_game, lichess=logged_out)
        self.assertEqual(ratings, {"bullet": None, "blitz": None, "rapid": 1945, "classical": None})
        self.assertEqual(deltas, {"bullet": None, "blitz": None, "rapid": 8, "classical": None})

        # TimeControl header fallback for Event without speed keyword and negative diff
        hist_tc_game = SimpleNamespace(
            online_session=None,
            _lichess_loaded_game=True,
            cfg={"lichess_username": "alice"},
            _pgn_document=SimpleNamespace(
                headers={
                    "Event": "Tournament game",
                    "Site": "https://lichess.org/tc1234",
                    "White": "alice",
                    "Black": "Charlie",
                    "WhiteElo": "1810",
                    "WhiteRatingDiff": "-7",
                    "TimeControl": "180+2",
                }
            ),
        )
        ratings, deltas = resolve_lichess_hud_ratings(hist_tc_game, lichess=logged_out)
        self.assertEqual(ratings, {"bullet": None, "blitz": 1810, "rapid": None, "classical": None})
        self.assertEqual(deltas, {"bullet": None, "blitz": -7, "rapid": None, "classical": None})

        # Unmatched username when logged out -> all None
        hist_other_game = SimpleNamespace(
            online_session=None,
            _lichess_loaded_game=True,
            cfg={"lichess_username": "SomeoneElse"},
            _pgn_document=SimpleNamespace(
                headers={
                    "Event": "Rated Blitz game",
                    "Site": "https://lichess.org/other123",
                    "White": "Bob",
                    "Black": "Charlie",
                    "WhiteElo": "2100",
                    "BlackElo": "2050",
                }
            ),
        )
        ratings, deltas = resolve_lichess_hud_ratings(hist_other_game, lichess=logged_out)
        self.assertEqual(ratings, {cat: None for cat in ELO_CATEGORIES})
        self.assertEqual(deltas, {cat: None for cat in ELO_CATEGORIES})


class LocalEloDesktopTests(unittest.TestCase):
    setUpClass = classmethod(fixture.DesktopTests.setUpClass.__func__)
    setUp = fixture.DesktopTests.setUp
    tearDown = fixture.DesktopTests.tearDown

    def _attach_engine(self, *, side="Black", elo=1500, engine_id="stockfish", profile=None):
        g = self.game
        g.engine_enabled = True
        g.engine_side_var.set(side)
        g.engine_side = chess.WHITE if side == "White" else chess.BLACK
        g.cfg["engine_elo"] = elo
        g.cfg["engine_difficulty"] = profile or (f"level_{elo}" if elo is not None else "full")
        g.engine_manager.engine = Mock(id={"name": "Stockfish"})
        g.engine_manager.loaded_configuration = {
            "engine_id": engine_id,
            "name": "Stockfish",
            "profile": g.cfg["engine_difficulty"],
        }

    def _play_uci(self, ucis):
        g = self.game
        with patch.object(g, "play_game_sound"):
            for idx, uci in enumerate(ucis):
                mv = chess.Move.from_uci(uci)
                is_eng = g.engine_enabled and g.engine_side == g.board.turn
                ok = g.try_move(mv.from_square, mv.to_square, is_engine=is_eng, promotion=mv.promotion)
                self.assertTrue(ok, msg=f"Failed move #{idx}: {uci}")

    def test_hud_is_non_clickable_unclipped_multiline_card_across_all_themes(self):
        w = self.window
        hud = w.local_elo_hud
        self.assertIsInstance(hud, QFrame)
        self.assertIs(hud.parentWidget(), w.board_pane)
        self.assertTrue(hud.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertFalse(hasattr(w, "open_local_elo_dialog"))
        self.assertTrue(hud.isVisible())
        self.assertEqual(hud.x(), 12)
        self.assertEqual(hud.y(), 10)
        self.assertGreaterEqual(hud.width(), 110)
        self.assertGreaterEqual(hud.height(), 70)

        for cat in ELO_CATEGORIES:
            title = hud.title_labels[cat]
            value = hud.value_labels[cat]
            self.assertEqual(title.text(), f"{CATEGORY_LABELS[cat]}:")
            self.assertEqual(value.text(), "1500")
            self.assertGreaterEqual(title.width(), title.fontMetrics().horizontalAdvance(title.text()))
            self.assertGreaterEqual(value.width(), value.fontMetrics().horizontalAdvance(value.text()))
            self.assertFalse(hud.delta_labels[cat].isVisible())

        # Must apply cleanly across all 12 themes without BLUE_ROLES KeyError or clipping
        for theme_name in THEMES:
            w.set_interface_theme(theme_name)
            self.qt.processEvents()
            hud.grab()
            for cat in ELO_CATEGORIES:
                title = hud.title_labels[cat]
                value = hud.value_labels[cat]
                self.assertGreaterEqual(title.width(), title.fontMetrics().horizontalAdvance(title.text()))
                self.assertGreaterEqual(value.width(), value.fontMetrics().horizontalAdvance(value.text()))

        w.focus_action.trigger()
        self.qt.processEvents()
        self.assertTrue(hud.isVisible())

    def test_per_category_updates_and_anti_double_count(self):
        w, g = self.window, self.game
        self._attach_engine(side="Black", elo=1500)
        g.ranked_play = True
        g.cfg["ranked_play"] = True
        self.assertTrue(g.ranked_play)

        # 1. Bullet 1+0: Human (White) wins by Scholar's mate -> Bullet 1525 (+25), others still 1500
        g.time_control_var.set("Bullet 1+0")
        g.start_game()
        self.assertTrue(g._ranked_game_active)
        self._play_uci(["e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"])
        self.assertTrue(g.game_over)
        self.assertEqual(g.local_elo_for("bullet"), 1525)
        self.assertEqual(g.local_elo_for("blitz"), 1500)
        self.assertEqual(g.local_elo_for("rapid"), 1500)
        self.assertEqual(g.local_elo_for("classical"), 1500)
        self.assertEqual(w.local_elo_hud.value_labels["bullet"].text(), "1525")
        self.assertEqual(w.local_elo_hud.delta_labels["bullet"].text(), "+25")
        self.assertTrue(w.local_elo_hud.delta_labels["bullet"].isVisible())
        self.assertFalse(w.local_elo_hud.delta_labels["blitz"].isVisible())
        self.assertEqual(settings.load_config()["local_elo_ratings"]["bullet"], 1525)

        # Anti-double-count on repeated tick(), blocked takeback, and session restore
        w.tick()
        w.tick()
        self.assertEqual(g.local_elo_for("bullet"), 1525)
        self.assertEqual(g.cfg["local_elo_games"], 1)
        g.takeback()
        self.assertTrue(g.game_over)
        self.assertEqual(g.local_elo_for("bullet"), 1525)
        self.assertEqual(g.cfg["local_elo_games"], 1)
        w.session.save(g, force=True)
        self.assertTrue(w.session.restore(g))
        self.assertTrue(g._local_elo_recorded)
        w.tick()
        self.assertEqual(g.local_elo_for("bullet"), 1525)
        self.assertEqual(g.cfg["local_elo_games"], 1)

        # 2. Blitz 3+2: Human (Black) wins by Fool's mate vs 1500 -> Blitz 1525 (+25)
        self._attach_engine(side="White", elo=1500)
        g.ranked_play = True
        g.time_control_var.set("Blitz 3+2")
        g.start_game()
        self._play_uci(["f2f3", "e7e5", "g2g4", "d8h4"])
        self.assertEqual(g.local_elo_for("blitz"), 1525)
        self.assertEqual(g.local_elo_for("bullet"), 1525)
        self.assertEqual(w.local_elo_hud.delta_labels["blitz"].text(), "+25")

        # 3. Rapid 10+0: Human (White) resigns vs 1500 -> Rapid 1475 (-25)
        self._attach_engine(side="Black", elo=1500)
        g.time_control_var.set("Rapid 10+0")
        g.start_game()
        self._play_uci(["e2e4", "e7e5"])
        w.human_game_action("resign")
        self.assertEqual(g.local_elo_for("rapid"), 1475)
        self.assertEqual(w.local_elo_hud.value_labels["rapid"].text(), "1475")
        self.assertEqual(w.local_elo_hud.delta_labels["rapid"].text(), "-25")

        # 4. Infinite (clocks disabled) maps to Classical: loss vs 1500 -> Classical 1475 (-25)
        self._attach_engine(side="Black", elo=1500)
        g.time_control_var.set("Infinite (clocks disabled)")
        g.start_game()
        self._play_uci(["f2f3", "e7e5", "g2g4", "d8h4"])
        self.assertEqual(g.local_elo_for("classical"), 1475)
        self.assertEqual(w.local_elo_hud.value_labels["classical"].text(), "1475")
        self.assertEqual(w.local_elo_hud.delta_labels["classical"].text(), "-25")

        # 5. Bullet 1+0 timeout loss vs 1525 -> Bullet 1500 (-25)
        self._attach_engine(side="Black", elo=1525)
        g.time_control_var.set("Bullet 1+0")
        g.start_game()
        self._play_uci(["e2e4", "e7e5"])
        with patch.object(time, "perf_counter", return_value=g.last_clock_tick + 120):
            g.update_clock()
        self.assertTrue(g.game_over)
        w.tick()
        self.assertEqual(g.local_elo_for("bullet"), 1500)
        self.assertEqual(w.local_elo_hud.delta_labels["bullet"].text(), "-25")

        # 6. Blitz draw vs equal 1525 -> Blitz 1525 (±0)
        self._attach_engine(side="Black", elo=1525)
        g.time_control_var.set("Blitz 3+2")
        g.start_game()
        self._play_uci(["g1f3", "g8f6", "f3g1", "f6g8", "g1f3", "g8f6", "f3g1", "f6g8"])
        self.assertTrue(g.game_over)
        self.assertEqual(g.local_elo_for("blitz"), 1525)
        self.assertEqual(w.local_elo_hud.delta_labels["blitz"].text(), "±0")
        self.assertEqual(g.cfg["local_elo_draws"], 1)
        self.assertEqual(g.cfg["local_elo_games"], 6)

        # Ensure persisted ratings round-trip
        persisted = settings.load_config()["local_elo_ratings"]
        self.assertEqual(
            persisted,
            {"bullet": 1500, "blitz": 1525, "rapid": 1475, "classical": 1475},
        )

    def test_exclusions_do_not_change_local_elo(self):
        w, g = self.window, self.game

        g.engine_enabled = False
        g.engine_side = None
        g.start_game()
        self._play_uci(["f2f3", "e7e5", "g2g4", "d8h4"])
        self.assertTrue(g.game_over)
        self.assertEqual(g.cfg["local_elo_games"], 0)

        self._attach_engine(side="Black", elo=1500)
        g.start_game()
        self._play_uci(["f2f3", "e7e5", "g2g4"])
        g.online_session = LichessGameSession(game_id="test123", my_color=chess.WHITE, status="mate")
        self._play_uci(["d8h4"])
        w.tick()
        self.assertEqual(g.cfg["local_elo_games"], 0)
        g.online_session = None

        g.start_game()
        g._lichess_loaded_game = True
        self._play_uci(["f2f3", "e7e5", "g2g4", "d8h4"])
        self.assertEqual(g.cfg["local_elo_games"], 0)
        g._lichess_loaded_game = False

        g.reset_board()
        w.import_notation(
            '[Event "Imported"]\n[White "A"]\n[Black "B"]\n[Result "0-1"]\n\n1. f3 e5 2. g4 Qh4# 0-1\n',
            "pgn",
        )
        w.tick()
        self.assertEqual(g.cfg["local_elo_games"], 0)

        g.start_game(starting_fen="6k1/p4ppp/8/8/8/8/7P/4R1K1 w - - 0 1")
        self._play_uci(["h2h3", "a7a6", "e1e8"])
        w.tick()
        self.assertEqual(g.cfg["local_elo_games"], 0)

        g.start_game()
        w.human_game_action("resign")
        self.assertEqual(g.cfg["local_elo_games"], 0)

        g.start_game()
        self._play_uci(["f2f3", "e7e5", "g2g4"])
        w.puzzle_session = SimpleNamespace(evaluate_player_move=lambda *_: ("solved", None))
        w.puzzle_panel = None
        self._play_uci(["d8h4"])
        w.tick()
        self.assertEqual(g.cfg["local_elo_games"], 0)
        w.puzzle_session = None

    def test_visibility_toggle(self):
        w = self.window
        self.assertTrue(w.local_elo_action.isChecked())
        self.assertTrue(w.local_elo_hud.isVisible())

        w.local_elo_action.trigger()
        self.qt.processEvents()
        self.assertFalse(w.local_elo_hud.isVisible())
        self.assertFalse(settings.load_config()["show_local_elo"])

        w.local_elo_action.trigger()
        self.qt.processEvents()
        self.assertTrue(w.local_elo_hud.isVisible())
        self.assertTrue(settings.load_config()["show_local_elo"])

    def test_ranked_play_menu_removed_locks_elo_gating_and_post_game_unlock(self):
        w, g = self.window, self.game
        game_menu = next(a.menu() for a in w.menuBar().actions() if a.text() == "Game")
        action_texts = [a.text() for a in game_menu.actions()]
        self.assertFalse(hasattr(w, "ranked_play_action"))
        self.assertFalse(hasattr(w, "toggle_ranked_play"))
        self.assertNotIn("Rated Play", action_texts)

        # Idle board is never locked even if saved config remembers rated checkbox
        g.cfg["ranked_play"] = True
        w._sync_ranked_fair_play_lock()
        self.assertFalse(w.is_ranked_lock_active())
        self.assertTrue(w.hustler_mode_action.isEnabled())
        self.assertTrue(w.eval_bar_action.isEnabled())
        g.cfg["ranked_play"] = False

        # Casual game vs engine (Rated Play OFF) does NOT update Elo
        self._attach_engine(side="Black", elo=1500)
        g.time_control_var.set("Blitz 3+2")
        g.start_game()
        self.assertFalse(g._ranked_game_active)
        self.assertEqual(read_pgn(g.export_pgn())[0].headers["Event"], "Casual Game")
        self._play_uci(["e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"])
        self.assertTrue(g.game_over)
        self.assertEqual(g.local_elo_for("blitz"), 1500)
        self.assertEqual(g.cfg["local_elo_games"], 0)

        # Flipping ranked_play mid-game does NOT rate the ongoing casual game
        g.start_game()
        self._play_uci(["f2f3", "e7e5"])
        g.ranked_play = True
        g.cfg["ranked_play"] = True
        g.persist()
        w._sync_ranked_fair_play_lock()
        self.assertFalse(g._ranked_game_active)
        self.assertFalse(w.is_ranked_lock_active())
        self.assertEqual(read_pgn(g.export_pgn())[0].headers["Event"], "Casual Game")
        self._play_uci(["g2g4", "d8h4"])
        self.assertTrue(g.game_over)
        self.assertEqual(g.local_elo_for("blitz"), 1500)
        self.assertEqual(g.cfg["local_elo_games"], 0)

        # Starting a new game with Rated Play ON vs engine enforces all fair-play locks
        self._attach_engine(side="Black", elo=1500)
        g.ranked_play = True
        g.cfg["ranked_play"] = True
        g.start_game()
        w.tick()
        self.assertTrue(g._ranked_game_active)
        self.assertTrue(g.is_rated_game_active())
        self.assertEqual(read_pgn(g.export_pgn())[0].headers["Event"], "Rated Game")
        self.assertTrue(w.is_ranked_lock_active())
        self.assertTrue(w.is_fair_play_locked())
        self.assertFalse(w.eval_bar.isVisible())
        self.assertFalse(w.eval_bar_action.isEnabled())
        self.assertFalse(w.static_evaluation_action.isEnabled())
        self.assertFalse(w.analysis_action.isEnabled())
        self.assertFalse(w.analysis_button.isEnabled())
        self.assertEqual(w.analysis_button.text(), "Disabled (Rated)")
        self.assertFalse(w.hustler_mode_action.isEnabled())
        self.assertFalse(g.effective_hustler_mode())
        self.assertFalse(w.setup_position_action.isEnabled())
        self.assertFalse(w.engine_enabled_button.isEnabled())
        self.assertFalse(w.clock_actions["takeback"].isEnabled())
        self.assertFalse(w.takeback_action.isEnabled())
        self.assertFalse(w.reset_board_button.isEnabled())
        self.assertFalse(w.reset_board_action.isEnabled())
        self.assertFalse(w.reset_clock_action.isEnabled())
        self.assertFalse(w.can_switch_sides())
        self.assertFalse(w.play_button.isEnabled())
        self.assertEqual(w.play_button.text(), "Rated game active")
        self.assertEqual(w.game_status.text(), "Rated Live")
        self.assertIn("Rated Play", w.clock_summary.text())
        for idx in range(1, w.sidebar_tabs.count()):
            self.assertFalse(w.sidebar_tabs.isTabEnabled(idx))

        # Game-layer protections block takeback, pause, edit, engine disable, free analysis, analysis tabs
        self._play_uci(["e2e4", "e7e5"])
        g.takeback()
        self.assertEqual(len(g.board.move_stack), 2)
        g.stop_clock()
        self.assertFalse(g.clock_paused)
        self.assertFalse(g.clocks_editable())
        self.assertFalse(g.free_analysis_active())
        g.set_engine_enabled(False)
        self.assertTrue(g.engine_enabled)
        w.sidebar_tabs.setCurrentIndex(1)
        self.assertEqual(w.sidebar_tabs.currentIndex(), 0)
        w.toggle_analysis(True)
        self.assertFalse(g.analysis_enabled)
        w.open_evaluation_graph()
        self.assertEqual(w.sidebar_tabs.currentIndex(), 0)
        w.open_game_review()
        self.assertEqual(w.sidebar_tabs.currentIndex(), 0)

        # Completing the ranked game updates Elo and unlocks post-game review & eval bar
        self._play_uci(["d1h5", "b8c6", "f1c4", "g8f6", "h5f7"])
        w.tick()
        self.assertTrue(g.game_over)
        self.assertEqual(g.local_elo_for("blitz"), 1525)
        self.assertEqual(g.cfg["local_elo_games"], 1)
        self.assertFalse(w.is_ranked_lock_active())
        self.assertTrue(w.eval_bar_action.isEnabled())
        self.assertTrue(w.analysis_action.isEnabled())
        self.assertTrue(w.analysis_button.isEnabled())
        for idx in range(1, w.sidebar_tabs.count()):
            self.assertTrue(w.sidebar_tabs.isTabEnabled(idx))
        # Takeback stays disabled for the finished rated game
        self.assertFalse(w.takeback_action.isEnabled())

        # Starting another game re-engages the fair-play lock immediately
        g.start_game()
        w.tick()
        self.assertTrue(w.is_ranked_lock_active())
        self.assertFalse(w.eval_bar.isVisible())
        self.assertFalse(w.sidebar_tabs.isTabEnabled(1))

        # Disabling Rated Play mid-game forfeits rated status & unlocks UI
        self._play_uci(["f2f3", "e7e5"])
        w.disable_ranked_play()
        self.assertFalse(g.ranked_play)
        self.assertFalse(g._ranked_game_active)
        self.assertEqual(read_pgn(g.export_pgn())[0].headers["Event"], "Casual Game")
        self.assertFalse(w.is_ranked_lock_active())
        self.assertTrue(w.eval_bar_action.isEnabled())
        self.assertTrue(w.hustler_mode_action.isEnabled())
        self.assertTrue(w.takeback_action.isEnabled())
        self._play_uci(["g2g4", "d8h4"])
        w.tick()
        self.assertEqual(g.local_elo_for("blitz"), 1525)
        self.assertEqual(g.cfg["local_elo_games"], 1)

    def test_rated_play_blocked_for_non_engine_and_restored_games(self):
        w, g = self.window, self.game

        # 1. Pass & Play cannot start rated
        g.engine_side_var.set("None")
        g.engine_side = None
        g.ranked_play = True
        g.cfg["ranked_play"] = True
        g.start_game()
        self.assertFalse(g.ranked_play)
        self.assertFalse(g._ranked_game_active)
        self.assertFalse(g.cfg["ranked_play"])
        self.assertFalse(w.is_ranked_lock_active())

        # 2. No engine loaded cannot start rated
        g.engine_enabled = True
        g.engine_side_var.set("Black")
        g.engine_manager.engine = None
        g.ranked_play = True
        g.cfg["ranked_play"] = True
        g.start_game()
        self.assertFalse(g.ranked_play)
        self.assertFalse(g._ranked_game_active)
        self.assertFalse(w.is_ranked_lock_active())

        # 3. Engine disabled cannot start rated
        self._attach_engine(side="Black", elo=1500)
        g.engine_enabled = False
        g.ranked_play = True
        g.cfg["ranked_play"] = True
        g.start_game()
        self.assertFalse(g.ranked_play)
        self.assertFalse(g._ranked_game_active)
        self.assertFalse(w.is_ranked_lock_active())

        # 4. Custom FEN start cannot be rated
        g.engine_enabled = True
        g.ranked_play = True
        g.cfg["ranked_play"] = True
        g.start_game(starting_fen="4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        self.assertFalse(g.ranked_play)
        self.assertFalse(g._ranked_game_active)
        self.assertFalse(w.is_ranked_lock_active())

        # 5. Restoring an unfinished rated session clears rated state & allows pause/takeback
        self._enable_rated_play(start_live=True)
        self._play_uci(["e2e4", "e7e5"])
        w.session.save(g, force=True)
        self.assertTrue(w.session.restore(g))
        self.assertFalse(g.game_over)
        self.assertFalse(g._ranked_game_active)
        self.assertFalse(g.ranked_play)
        self.assertFalse(g.is_rated_game_active())
        w._sync_ranked_fair_play_lock()
        self.assertFalse(w.is_ranked_lock_active())
        self.assertTrue(w.eval_bar_action.isEnabled())

        # 6. Enabling Hustler Mode outside a live rated game clears rated flag
        g.ranked_play = True
        g.cfg["ranked_play"] = True
        w.toggle_hustler_mode(True)
        self.assertFalse(g.ranked_play)
        self.assertFalse(g.cfg["ranked_play"])
        w.toggle_hustler_mode(False)

        # 7. Entering and leaving a live Lichess game never re-engages a stale rated lock
        self._enable_rated_play(start_live=True)
        w._enforce_lichess_fair_play_lock()
        self.assertFalse(g._ranked_game_active)
        self.assertFalse(g.ranked_play)
        w.leave_lichess_game()
        self.assertFalse(w.is_ranked_lock_active())
        self.assertTrue(w.eval_bar_action.isEnabled())

    def test_ranked_move_1_resign_aborts_without_elo_change(self):
        w = self.window
        g = w.game
        self._attach_engine(side="Black", elo=1500)
        g.ranked_play = True
        g.time_control_var.set("Blitz 5+0")
        g.start_game()
        w.tick()

        # Before any move (0 plies): resign aborts without changing Elo
        self.assertIn("Abort rated game", w.clock_actions["resign"].toolTip())
        w.human_game_action("resign")
        self.assertTrue(g.game_over)
        self.assertEqual(g.result_text, "Game aborted")
        self.assertEqual(g._declared_result, "*")
        self.assertEqual(g.local_elo_for("blitz"), 1500)
        self.assertEqual(g.cfg["local_elo_games"], 0)

        # After 1 ply (White played 1. e4, Black hasn't moved yet): resign still aborts
        g.start_game()
        w.tick()
        self._play_uci(["e2e4"])
        w.tick()
        self.assertIn("Abort rated game", w.clock_actions["resign"].toolTip())
        w.human_game_action("resign")
        self.assertTrue(g.game_over)
        self.assertEqual(g.result_text, "Game aborted")
        self.assertEqual(g._declared_result, "*")
        self.assertEqual(g.local_elo_for("blitz"), 1500)
        self.assertEqual(g.cfg["local_elo_games"], 0)

    def test_hud_switches_to_lichess_elo_for_live_and_historical_games(self):
        w, g = self.window, self.game
        hud = w.local_elo_hud

        # Seed distinct Local Elo values and deltas so we can verify no leakage and clean restoration
        g.cfg["local_elo_ratings"] = {"bullet": 1410, "blitz": 1525, "rapid": 1630, "classical": 1740}
        g.cfg["local_elo_deltas"] = {"bullet": -15, "blitz": 25, "rapid": None, "classical": 0}
        hud.refresh(g)
        self.assertEqual(hud.source_mode, "local")
        self.assertFalse(hud.source_label.isVisible())
        self.assertEqual(hud.value_labels["blitz"].text(), "1525")
        self.assertEqual(hud.delta_labels["blitz"].text(), "+25")
        self.assertTrue(hud.delta_labels["blitz"].isVisible())

        # Clear any local token and drain queued account_refreshed events so tests are deterministic
        w.lichess.token = ""
        while not w.lichess_events.empty():
            w.lichess_events.get_nowait()

        # Sign in to Lichess with known perfs (classical has 0 games -> "—")
        w.lichess.account = LichessAccount(
            user_id="myuser",
            username="MyUser",
            perfs={"bullet": 1780, "blitz": 1845, "rapid": 1910, "classical": 1500},
            perf_games={"bullet": 50, "blitz": 120, "rapid": 40, "classical": 0},
        )
        g.cfg["lichess_username"] = "MyUser"

        # 1. Live Lichess game via gameFull stream event
        w._handle_lichess_stream_event({
            "type": "gameFull",
            "id": "live1234",
            "rated": True,
            "speed": "blitz",
            "initialFen": "startpos",
            "clock": {"initial": 180000, "increment": 2000},
            "white": {"id": "myuser", "name": "MyUser", "rating": 1845},
            "black": {"id": "oppuser", "name": "OppUser", "rating": 1860},
            "state": {"type": "gameState", "moves": "", "wtime": 180000, "btime": 180000, "status": "started"},
        })
        self.qt.processEvents()
        self.assertEqual(hud.source_mode, "lichess")
        self.assertTrue(hud.source_label.isVisible())
        self.assertEqual(hud.source_label.text(), "Lichess Elo")
        self.assertEqual(hud.property("source"), "lichess")
        self.assertEqual(hud.value_labels["bullet"].text(), "1780")
        self.assertEqual(hud.value_labels["blitz"].text(), "1845")
        self.assertEqual(hud.value_labels["rapid"].text(), "1910")
        self.assertEqual(hud.value_labels["classical"].text(), "—")
        self.assertFalse(hud.delta_labels["blitz"].isVisible())
        self.assertFalse(hud.delta_labels["bullet"].isVisible())

        # Post-game ratings_updated overlays new rating & delta for the session speed
        w.lichess_active_game_id = "live1234"
        w.lichess_events.put((
            "ratings_updated",
            "live1234",
            {"white_rating": 1857, "white_diff": 12, "black_rating": 1848, "black_diff": -12},
        ))
        w.process_lichess_events()
        self.qt.processEvents()
        self.assertEqual(hud.value_labels["blitz"].text(), "1857")
        self.assertEqual(hud.delta_labels["blitz"].text(), "+12")
        self.assertTrue(hud.delta_labels["blitz"].isVisible())

        # Renders cleanly across all 12 themes in Lichess mode without clipping
        for theme_name in THEMES:
            w.set_interface_theme(theme_name)
            self.qt.processEvents()
            hud.grab()
            self.assertGreaterEqual(
                hud.source_label.width(),
                hud.source_label.fontMetrics().horizontalAdvance(hud.source_label.text()),
            )
            for cat in ELO_CATEGORIES:
                title = hud.title_labels[cat]
                value = hud.value_labels[cat]
                self.assertGreaterEqual(title.width(), title.fontMetrics().horizontalAdvance(title.text()))
                self.assertGreaterEqual(value.width(), value.fontMetrics().horizontalAdvance(value.text()))

        # Leaving live Lichess game restores Local Elo cleanly
        w.leave_lichess_game()
        self.qt.processEvents()
        self.assertEqual(hud.source_mode, "local")
        self.assertFalse(hud.source_label.isVisible())
        self.assertEqual(hud.value_labels["blitz"].text(), "1525")
        self.assertEqual(hud.delta_labels["blitz"].text(), "+25")
        self.assertTrue(hud.delta_labels["blitz"].isVisible())

        # 2. Observing a historical Lichess game via load_lichess_history_game
        summary = LichessGameSummary(
            game_id="hist5678",
            rated=True,
            speed="rapid",
            perf="rapid",
            status="mate",
            created_at_ms=1700000000000,
            white_name="AliceChess",
            black_name="BobMaster",
            white_rating=2010,
            black_rating=1990,
            winner="white",
            moves="e4 e5 Qh5 Nc6",
            opening_name="King's Pawn",
            pgn="",
        )
        lichess_pgn = (
            '[Event "Rated Rapid game"]\n'
            '[Site "https://lichess.org/hist5678"]\n'
            '[White "AliceChess"]\n'
            '[Black "BobMaster"]\n'
            '[WhiteElo "2010"]\n'
            '[BlackElo "1990"]\n'
            '[Result "1-0"]\n\n'
            '1. e4 e5 2. Qh5 Nc6 1-0\n'
        )
        with patch.object(w, "confirm", return_value=True):
            self.assertTrue(w.load_lichess_history_game(summary, lichess_pgn))
            self.qt.processEvents()
            self.assertEqual(hud.source_mode, "lichess")
            self.assertTrue(hud.source_label.isVisible())
            self.assertEqual(hud.value_labels["bullet"].text(), "1780")
            self.assertEqual(hud.value_labels["blitz"].text(), "1845")
            self.assertEqual(hud.value_labels["rapid"].text(), "1910")
            self.assertEqual(hud.value_labels["classical"].text(), "—")
            self.assertFalse(hud.delta_labels["blitz"].isVisible())

            # reset_board() restores Local Elo
            g.reset_board()
            w.tick()
            self.qt.processEvents()
            self.assertEqual(hud.source_mode, "local")
            self.assertFalse(hud.source_label.isVisible())
            self.assertEqual(hud.value_labels["rapid"].text(), "1630")
            self.assertEqual(hud.delta_labels["blitz"].text(), "+25")

            # 3. Importing a Lichess PGN directly switches HUD to Lichess Elo
            self.assertTrue(w.import_notation(lichess_pgn, "pgn"))
            self.qt.processEvents()
            self.assertEqual(hud.source_mode, "lichess")
            self.assertEqual(hud.value_labels["rapid"].text(), "1910")

            # start_game() restores Local Elo
            g.start_game()
            w.tick()
            self.qt.processEvents()
            self.assertEqual(hud.source_mode, "local")
            self.assertEqual(hud.value_labels["rapid"].text(), "1630")

            # 4. Loading a non-Lichess PGN restores Local Elo
            self.assertTrue(w.import_notation(lichess_pgn, "pgn"))
            self.assertEqual(hud.source_mode, "lichess")
            non_lichess_pgn = (
                '[Event "Club Match"]\n'
                '[Site "Local Club"]\n'
                '[White "PlayerA"]\n'
                '[Black "PlayerB"]\n'
                '[Result "1-0"]\n\n'
                '1. e4 e5 2. Nf3 Nc6 1-0\n'
            )
            self.assertTrue(w.import_notation(non_lichess_pgn, "pgn"))
            self.qt.processEvents()
            self.assertEqual(hud.source_mode, "local")
            self.assertFalse(hud.source_label.isVisible())
            self.assertEqual(hud.value_labels["blitz"].text(), "1525")
            self.assertEqual(hud.delta_labels["blitz"].text(), "+25")

    def _enable_rated_play(self, *, start_live=False):
        w, g = self.window, self.game
        self._attach_engine(side="Black", elo=1500)
        g.ranked_play = True
        g.cfg["ranked_play"] = True
        g.persist()
        w._sync_ranked_fair_play_lock()
        if start_live:
            g.start_game()
            w.tick()
            self.assertTrue(g._ranked_game_active)
            self.assertTrue(w.is_ranked_lock_active())
            self.assertIn("Rated Play", w.clock_summary.text())
        else:
            self.assertFalse(w.is_ranked_lock_active())
        self.assertTrue(g.ranked_play)

    def _assert_rated_disabled_and_unlocked(self):
        w, g = self.window, self.game
        self.assertFalse(g.ranked_play)
        self.assertFalse(g._ranked_game_active)
        self.assertFalse(settings.load_config()["ranked_play"])
        self.assertFalse(w.is_ranked_lock_active())
        self.assertTrue(w.eval_bar_action.isEnabled())
        self.assertTrue(w.analysis_action.isEnabled())
        self.assertTrue(w.analysis_button.isEnabled())
        self.assertTrue(w.hustler_mode_action.isEnabled())
        for idx in range(1, w.sidebar_tabs.count()):
            self.assertTrue(w.sidebar_tabs.isTabEnabled(idx))
        self.assertNotIn("Rated Play", w.clock_summary.text())

    def test_import_fen_disables_rated_play_immediately_and_cancel_or_invalid_keeps_it(self):
        w, g = self.window, self.game
        custom_fen = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"

        # Pre-game: valid FEN immediately disables Rated Play
        self._enable_rated_play(start_live=False)
        self.assertTrue(w.import_notation(custom_fen, "fen"))
        self._assert_rated_disabled_and_unlocked()

        # Invalid FEN leaves Rated Play enabled
        self._enable_rated_play(start_live=False)
        with patch("otb_chess.ui.document_actions.QMessageBox.warning") as warn:
            self.assertFalse(w.import_notation("not a valid fen", "fen"))
            warn.assert_called_once()
        self.assertTrue(g.ranked_play)
        self.assertFalse(w.is_ranked_lock_active())

        # Mid-live game: declining confirmation leaves Rated Play intact
        self._enable_rated_play(start_live=True)
        self._play_uci(["e2e4", "e7e5"])
        with patch.object(w, "confirm", return_value=False):
            self.assertFalse(w.import_notation(custom_fen, "fen"))
        self.assertTrue(g.ranked_play)
        self.assertTrue(g._ranked_game_active)
        self.assertTrue(w.is_ranked_lock_active())

        # Mid-live game: confirming immediately disables Rated Play
        with patch.object(w, "confirm", return_value=True):
            self.assertTrue(w.import_notation(custom_fen, "fen"))
        self._assert_rated_disabled_and_unlocked()

        # paste_fen path also disables Rated Play
        from PySide6.QtWidgets import QApplication
        self._enable_rated_play(start_live=False)
        QApplication.clipboard().setText(custom_fen)
        with patch("otb_chess.ui.document_actions.QInputDialog.getText", return_value=(custom_fen, True)):
            w.paste_fen()
        self._assert_rated_disabled_and_unlocked()

    def test_import_pgn_disables_rated_play_immediately(self):
        w, g = self.window, self.game
        unfinished_pgn = (
            '[Event "Study"]\n'
            '[White "Alice"]\n'
            '[Black "Bob"]\n'
            '[Result "*"]\n\n'
            '1. e4 e5 2. Nf3 Nc6 *\n'
        )
        finished_pgn = (
            '[Event "Club Game"]\n'
            '[White "Alice"]\n'
            '[Black "Bob"]\n'
            '[Result "1-0"]\n\n'
            '1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0\n'
        )

        # Unfinished PGN while Rated Play is ON (pre-game)
        self._enable_rated_play(start_live=False)
        self.assertTrue(w.import_notation(unfinished_pgn, "pgn"))
        self._assert_rated_disabled_and_unlocked()

        # Finished PGN while Rated Play is ON (mid-live game, confirmed)
        self._enable_rated_play(start_live=True)
        with patch.object(w, "confirm", return_value=True):
            self.assertTrue(w.import_notation(finished_pgn, "pgn"))
        self._assert_rated_disabled_and_unlocked()

    def test_setup_position_locks_only_during_live_rated_game_and_disables_rated_on_accept(self):
        from PySide6.QtWidgets import QDialog
        from otb_chess.ui.position_setup import PositionSetup

        w, g = self.window, self.game
        custom_fen = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"

        # Pre-game with Rated Play ON: Setup Position is enabled and board is unlocked
        self._enable_rated_play(start_live=False)
        w.refresh_navigation()
        self.assertTrue(w.setup_position_action.isEnabled())

        # Cancelling Setup Position keeps Rated Play preference ON
        with patch.object(PositionSetup, "exec", return_value=QDialog.DialogCode.Rejected):
            w.setup_position()
        self.assertTrue(g.ranked_play)
        self.assertFalse(w.is_ranked_lock_active())

        # Accepting Setup Position immediately disables Rated Play and unlocks fair-play locks
        def accept_with_custom_fen(dlg):
            dlg.board = chess.Board(custom_fen)
            return QDialog.DialogCode.Accepted

        with patch.object(PositionSetup, "exec", new=accept_with_custom_fen):
            w.setup_position()
        self._assert_rated_disabled_and_unlocked()

        # Live rated game: Setup Position is disabled and does not open dialog
        self._enable_rated_play(start_live=True)
        w.refresh_navigation()
        self.assertFalse(w.setup_position_action.isEnabled())
        with patch.object(PositionSetup, "exec") as mock_exec:
            w.setup_position()
            mock_exec.assert_not_called()
        self.assertTrue(g.ranked_play)
        self.assertTrue(g._ranked_game_active)

        # Post-game with Rated Play still ON: Setup Position is enabled again and disables Rated Play on accept
        self._play_uci(["e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"])
        w.tick()
        self.assertTrue(g.game_over)
        self.assertTrue(g.ranked_play)
        w.refresh_navigation()
        self.assertTrue(w.setup_position_action.isEnabled())
        with (
            patch.object(w, "confirm", return_value=True),
            patch.object(PositionSetup, "exec", new=accept_with_custom_fen),
        ):
            w.setup_position()
        self._assert_rated_disabled_and_unlocked()

    def test_open_bookmark_and_reset_board_disable_rated_play(self):
        from otb_chess.bookmarks import capture_position

        w, g = self.window, self.game
        custom_board = chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        node = {
            "type": "bookmark",
            "name": "Endgame study",
            "position": capture_position(custom_board),
            "facing": "white",
        }

        # Opening a bookmark while Rated Play is ON disables Rated Play and unlocks fair-play locks
        self._enable_rated_play(start_live=False)
        w.open_bookmark(node)
        self._assert_rated_disabled_and_unlocked()

        # Resetting to initial position via reset_board_and_clocks also disables Rated Play
        w.last_selected_bookmark = None
        self._enable_rated_play(start_live=False)
        w.reset_board_and_clocks()
        self._assert_rated_disabled_and_unlocked()
