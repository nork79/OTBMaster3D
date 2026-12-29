"""Unit and fake-subprocess tests for the standalone python-chess-free UCI client."""

import ast
from io import StringIO
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
import unittest

from otb_chess.chess_backend import rules, uci
from otb_chess.engine_state import EngineScore
from otb_chess_core import Board, Move


_FAKE_UCI_ENGINE = r'''
import sys

def emit(line):
    sys.stdout.write(line + "\n")
    sys.stdout.flush()

last_multipv = 1
last_side = "w"

for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    if line == "uci":
        emit("id name FakeEngine 1.0")
        emit("id author OTBMaster3D Test")
        emit("option name Hash type spin default 16 min 1 max 1024")
        emit("option name Threads type spin default 1 min 1 max 64")
        emit("option name MultiPV type spin default 1 min 1 max 10")
        emit("option name UCI_LimitStrength type check default false")
        emit("option name UCI_Elo type spin default 1500 min 800 max 2800")
        emit("option name Skill Level type spin default 20 min 0 max 20")
        emit("option name Style Type type combo default Normal var Normal var Sharp Attack")
        emit("option name SyzygyPath type string default <empty>")
        emit("option name Clear Hash type button")
        emit("uciok")
    elif line == "isready":
        emit("readyok")
    elif line.startswith("setoption name MultiPV value "):
        last_multipv = int(line.rsplit(" ", 1)[-1])
    elif line.startswith("position fen "):
        parts = line.split()
        last_side = parts[3] if len(parts) > 3 else "w"
    elif line.startswith("go "):
        if "searchmoves" in line:
            mv = line.split("searchmoves", 1)[1].strip().split()[0]
            emit(f"info depth 10 seldepth 12 nodes 500 nps 1000 score cp 40 pv {mv}")
            emit(f"bestmove {mv}")
        elif "movetime 700" in line:
            # Higher-depth fail-high bound after exact lower depth must not clobber exact score
            emit("info depth 10 multipv 1 score cp 42 pv e2e4 e7e5")
            emit("info depth 10 multipv 2 score cp 15 pv d2d4 d7d5")
            emit("info depth 11 multipv 1 score cp 150 lowerbound pv e2e4 c7c5")
            emit("bestmove e2e4")
        elif "movetime 800" in line:
            # Mid-iteration PV swap at depth+1 leaves duplicate pv[0] across mixed depths
            emit("info depth 10 multipv 1 score cp 50 pv e2e4 e7e5")
            emit("info depth 10 multipv 2 score cp 10 pv d2d4 d7d5")
            emit("info depth 11 multipv 1 score cp 55 pv d2d4 d7d5")
            emit("bestmove d2d4")
        elif last_multipv >= 2 and last_side == "b":
            emit("info depth 12 multipv 1 score cp 75 pv e7e5 g1f3")
            emit("info depth 12 multipv 2 score mate -2 pv c7c5 d2d4 e7e8q")
            emit("bestmove e7e5 ponder g1f3")
        elif last_multipv >= 2:
            emit("info depth 12 multipv 1 score cp 30 pv e2e4 e7e5")
            emit("info depth 12 multipv 2 score cp 20 pv d2d4 d7d5")
            emit("bestmove e2e4 ponder e7e5")
        elif "movetime 3000" in line:
            # Wait for stop from caller
            for next_raw in sys.stdin:
                if next_raw.strip() == "stop":
                    emit("info depth 4 score cp 12 pv d2d4")
                    emit("bestmove d2d4")
                    break
                if next_raw.strip() == "quit":
                    sys.exit(0)
        elif "movetime 500" in line:
            emit("info string unexpected exit")
            sys.exit(1)
        else:
            emit("info string ignore this diagnostic text depth 99")
            emit("info depth 9 currmove e2e4")
            emit("info depth 8 score cp 25 pv e2e4 e7e5")
            emit("info depth 8 score cp 99 lowerbound pv d2d4")
            emit("bestmove e2e4 ponder e7e5")
    elif line == "stop":
        pass
    elif line == "quit":
        break
'''


class StandaloneUciTests(unittest.TestCase):
    def test_uci_module_has_no_python_chess_imports(self):
        uci_path = Path(__file__).resolve().parents[1] / "otb_chess" / "chess_backend" / "uci.py"
        tree = ast.parse(uci_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertFalse(
                        alias.name == "chess" or alias.name.startswith("chess."),
                        f"Unexpected python-chess import: {alias.name}",
                    )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                self.assertFalse(
                    mod == "chess" or mod.startswith("chess."),
                    f"Unexpected python-chess import: {mod}",
                )

    def test_option_parsing_and_validation(self):
        spin = uci._parse_option_line("option name Skill Level type spin default 20 min 0 max 20")
        self.assertEqual(spin.name, "Skill Level")
        self.assertEqual(spin.type, "spin")
        self.assertEqual((spin.default, spin.min, spin.max), (20, 0, 20))
        self.assertEqual(spin.parse(12), 12)
        with self.assertRaises(ValueError):
            spin.parse(True)
        with self.assertRaises(ValueError):
            spin.parse(25)

        empty_str = uci._parse_option_line("option name SyzygyPath type string default <empty>")
        self.assertEqual(empty_str.default, "")
        with self.assertRaises(ValueError):
            empty_str.parse("foo\nsetoption name Hack value 1")

        combo = uci._parse_option_line("option name Style Type type combo default Normal var Normal var Sharp Attack")
        self.assertEqual(combo.default, "Normal")
        self.assertEqual(combo.var, ("Normal", "Sharp Attack"))
        self.assertEqual(combo.parse("Sharp Attack"), "Sharp Attack")
        with self.assertRaises(ValueError):
            combo.parse("Unknown")

        btn = uci._parse_option_line("option name Clear Hash type button")
        self.assertIsNone(btn.default)
        self.assertTrue(uci.UciOption("MultiPV", "spin").is_managed())
        self.assertFalse(uci.UciOption("Hash", "spin").is_managed())

    def test_info_line_parsing_pov_and_diagnostics(self):
        # Black to move: UCI +150 cp means Black is +1.50, so White-POV score is -150
        res = uci._parse_info_line(
            "info depth 14 seldepth 19 multipv 2 nodes 12345 nps 67890 score cp 150 pv e7e8q g1f3",
            white_to_move=False,
        )
        self.assertIsNotNone(res)
        mpv, info = res
        self.assertEqual(mpv, 2)
        self.assertEqual(info["depth"], 14)
        self.assertEqual(info["seldepth"], 19)
        self.assertEqual(info["nodes"], 12345)
        self.assertEqual(info["nps"], 67890)
        self.assertEqual(info["score"], EngineScore(centipawns=-150))
        self.assertEqual(len(info["pv"]), 2)
        self.assertIsNotNone(info["pv"][0].promotion)

        # Mate for Black (+2 from Black's POV) -> -2 in White normalization
        _, mate_info = uci._parse_info_line("info depth 6 score mate 2 pv d2d1q", white_to_move=False)
        self.assertEqual(mate_info["score"], EngineScore(mate=-2))

        self.assertIsNone(uci._parse_info_line("info string nnue file loaded score cp 10", white_to_move=True))
        self.assertIsNone(uci._parse_info_line("info depth 10 currmove e2e4 currmovenumber 1", white_to_move=True))

    def test_subprocess_transport_configure_multipv_stop_and_quit(self):
        transport = uci.UciTransport.popen([sys.executable, "-u", "-c", _FAKE_UCI_ENGINE])
        engine = uci.Engine(transport)
        self.addCleanup(engine.quit)

        self.assertEqual(transport.id["name"], "FakeEngine 1.0")
        self.assertEqual(engine.strength_range(), (800, 2800))

        engine.configure_strength(1600)
        snap = engine.configuration_snapshot()
        self.assertEqual(snap["uci_options"]["UCI_LimitStrength"], True)
        self.assertEqual(snap["uci_options"]["UCI_Elo"], 1600)

        # Analyse variations from Black's turn with temporary options (does not mutate snapshot)
        board = Board()
        board.push(Move(rules.square(4, 1), rules.square(4, 3)))  # e2e4
        history = rules.snapshot_history(rules.Board("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"))
        evals = engine.analyse_variations(history, seconds=0.2, depth=12, multipv=2, threads=2, hash_mb=64)
        self.assertEqual(len(evals), 2)
        self.assertEqual(evals[0].score, EngineScore(centipawns=-75))
        self.assertEqual(evals[1].score, EngineScore(mate=2))
        self.assertEqual(engine.configuration_snapshot()["uci_options"]["UCI_LimitStrength"], True)

        # Subsequent play restores exact score over bound and resets MultiPV to 1
        start_history = rules.snapshot_history(rules.Board())
        played = engine.play(start_history, seconds=0.1, style="Balanced")
        self.assertEqual(played.move, Move(rules.square(4, 1), rules.square(4, 3)))
        self.assertEqual(played.info.score, EngineScore(centipawns=25))

        # Active style triggers MultiPV + root_moves paths cleanly
        active = engine.play(start_history, seconds=0.1, style="Active")
        self.assertEqual(active.move, Move(rules.square(4, 1), rules.square(4, 3)))

        # stop_search cancels an active search cleanly
        result_holder = []
        t = threading.Thread(
            target=lambda: result_holder.append(engine._transport.play(start_history, uci.SearchLimit(time=3.0))),
            daemon=True,
        )
        t.start()
        time.sleep(0.15)
        engine.stop_search()
        t.join(timeout=3.0)
        self.assertFalse(t.is_alive())
        self.assertEqual(len(result_holder), 1)
        self.assertEqual(result_holder[0].move, Move(rules.square(3, 1), rules.square(3, 3)))

        # Unexpected subprocess exit during search raises RuntimeError cleanly
        with self.assertRaises(RuntimeError):
            engine._transport.play(start_history, uci.SearchLimit(time=0.5))

    def test_move_now_during_setup_stops_after_go_and_skips_style_search(self):
        process = SimpleNamespace(stdin=StringIO(), stdout=StringIO("readyok\nbestmove d2d4\n"))
        multipv = uci._parse_option_line("option name MultiPV type spin default 1 min 1 max 10")
        transport = uci.UciTransport(process, {}, {"MultiPV": multipv})
        engine = uci.Engine(transport)
        history = rules.snapshot_history(rules.Board())
        requested = threading.Event()
        requested.set()
        result = engine.play(history, seconds=3, style="Active", move_now=requested)
        self.assertEqual(result.move, Move(rules.square(3, 1), rules.square(3, 3)))
        self.assertEqual(process.stdin.getvalue().splitlines()[-2:], ["go movetime 3000", "stop"])

    def test_multipv_bound_and_cross_depth_duplicate_protection(self):
        transport = uci.UciTransport.popen([sys.executable, "-u", "-c", _FAKE_UCI_ENGINE])
        engine = uci.Engine(transport)
        self.addCleanup(engine.quit)
        start_history = rules.snapshot_history(rules.Board())

        # Depth 11 lowerbound must NOT overwrite exact depth 10 score
        evals_bound = engine.analyse_variations(start_history, seconds=0.7, depth=0, multipv=2)
        self.assertEqual(len(evals_bound), 2)
        self.assertEqual(evals_bound[0].depth, 10)
        self.assertEqual(evals_bound[0].score, EngineScore(centipawns=42))
        self.assertEqual(evals_bound[1].depth, 10)
        self.assertEqual(evals_bound[1].score, EngineScore(centipawns=15))

        # Mid-iteration swap causing duplicate d2d4 at depth 11/10 falls back to exact depth 10 snapshot
        evals_dup = engine.analyse_variations(start_history, seconds=0.8, depth=0, multipv=2)
        self.assertEqual(len(evals_dup), 2)
        self.assertEqual(evals_dup[0].depth, 10)
        self.assertEqual(evals_dup[0].score, EngineScore(centipawns=50))
        self.assertEqual(evals_dup[1].depth, 10)
        self.assertEqual(evals_dup[1].score, EngineScore(centipawns=10))
        self.assertNotEqual(evals_dup[0].pv[0], evals_dup[1].pv[0])


if __name__ == "__main__":
    unittest.main()
