"""Tests for Milestone 3.1: Native Cython .pyd compilation and PyInstaller integration."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import compile_native_modules as cnm


def _sample_x64_pe() -> Path:
    """Locate an existing x64 Python extension binary on disk for isolated PE tests."""
    for candidate in (
        Path(sys.base_prefix) / "DLLs" / "_socket.pyd",
        Path(sys.base_prefix) / "DLLs" / "select.pyd",
        Path(sys.executable),
    ):
        if candidate.is_file():
            return candidate
    raise unittest.SkipTest("No x64 PE fixture available")


class NativeCompilationTests(unittest.TestCase):
    def test_discover_modules_covers_packages_and_keeps_thin_markers(self):
        compiled, kept = cnm.discover_modules(ROOT)
        compiled_names = {name for name, _ in compiled}
        kept_names = {rel.as_posix() for rel in kept}

        self.assertGreaterEqual(len(compiled_names), 60)
        for expected in (
            "otb_chess_core.board",
            "otb_chess_core.move",
            "otb_chess_core.piece",
            "otb_chess.version",
            "otb_chess.chess_backend.rules",
            "otb_chess.chess_backend.notation",
            "otb_chess.chess_backend.books",
            "otb_chess.chess_backend.uci",
            "otb_chess.core.game",
            "otb_chess.services.settings",
            "otb_chess.ui.desktop_ui",
            "otb_chess.ui.licenses_dialog",
        ):
            self.assertIn(expected, compiled_names)

        for rel in kept:
            self.assertIn(rel.name, cnm.KEEP_AS_PY)
        self.assertIn("otb_chess/__init__.py", kept_names)
        self.assertIn("otb_chess/__main__.py", kept_names)
        self.assertIn("otb_chess_core/__init__.py", kept_names)
        self.assertFalse(any(name.endswith(".__init__") or name.endswith(".__main__") for name in compiled_names))

    def test_verify_native_tree_validates_pe_hashes_and_rejects_leaks(self):
        sample_pe = _sample_x64_pe()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_repo = tmp_path / "repo"
            out_root = tmp_path / "out"
            (fake_repo / "otb_chess").mkdir(parents=True)
            (fake_repo / "otb_chess_core").mkdir(parents=True)
            (fake_repo / "otb_chess" / "__init__.py").write_text("# pkg\n", encoding="utf-8")
            (fake_repo / "otb_chess" / "sample.py").write_text("X = 1\n", encoding="utf-8")
            (fake_repo / "otb_chess_core" / "__init__.py").write_text("# core\n", encoding="utf-8")

            (out_root / "otb_chess").mkdir(parents=True)
            (out_root / "otb_chess_core").mkdir(parents=True)
            shutil.copy2(fake_repo / "otb_chess" / "__init__.py", out_root / "otb_chess" / "__init__.py")
            shutil.copy2(fake_repo / "otb_chess_core" / "__init__.py", out_root / "otb_chess_core" / "__init__.py")

            pyd_rel = "otb_chess/sample.cp313-win_amd64.pyd"
            pyd_dst = out_root / pyd_rel
            shutil.copy2(sample_pe, pyd_dst)
            digest = hashlib.sha256(pyd_dst.read_bytes()).hexdigest()

            manifest = {
                "module_count": 1,
                "modules": {"otb_chess.sample": {"pyd": pyd_rel, "sha256": digest}},
            }
            (out_root / "native-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

            # Clean native tree passes.
            verified = cnm.verify_native_tree(out_root, fake_repo)
            self.assertEqual(verified["module_count"], 1)

            # Rejects .pdb debug symbols.
            pdb_path = out_root / "otb_chess" / "sample.pdb"
            pdb_path.write_bytes(b"pdb")
            with self.assertRaisesRegex(RuntimeError, "Disallowed build artifact"):
                cnm.verify_native_tree(out_root, fake_repo)
            pdb_path.unlink()

            # Rejects uncompiled .py implementation files.
            stray_py = out_root / "otb_chess" / "sample.py"
            stray_py.write_text("X = 1\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "Uncompiled .py implementation"):
                cnm.verify_native_tree(out_root, fake_repo)
            stray_py.unlink()

            # Rejects SHA-256 mismatch.
            bad_manifest = dict(manifest)
            bad_manifest["modules"] = {"otb_chess.sample": {"pyd": pyd_rel, "sha256": "0" * 64}}
            (out_root / "native-manifest.json").write_text(json.dumps(bad_manifest), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "SHA-256 mismatch"):
                cnm.verify_native_tree(out_root, fake_repo)

            # Rejects missing .pyd file.
            (out_root / "native-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            pyd_dst.unlink()
            with self.assertRaisesRegex(RuntimeError, "Missing compiled .pyd"):
                cnm.verify_native_tree(out_root, fake_repo)

    def test_packaging_spec_and_installer_script_wire_native_compilation_and_preserve_lgpl(self):
        spec = (ROOT / "packaging/windows-folder.spec").read_text(encoding="utf-8")
        self.assertIn("OTB_REQUIRE_NATIVE", spec)
        self.assertIn("verify_native_tree", spec)
        self.assertIn("a.pure = [entry for entry in a.pure if entry[0] not in compiled_modules]", spec)
        self.assertIn("'.pdb'", spec)
        self.assertIn("normalized.endswith(_forbidden_exts)", spec)
        # LGPLv3 dynamic replacement requirements remain intact.
        self.assertIn("exclude_binaries=True", spec)
        self.assertIn("COLLECT(", spec)
        self.assertIn("module_collection_mode={'PySide6':'py','shiboken6':'py'}", spec)

        build_ps1 = (ROOT / "tools/build_installer.ps1").read_text(encoding="utf-8")
        self.assertIn("tools/compile_native_modules.py", build_ps1)
        self.assertIn("OTB_REQUIRE_NATIVE", build_ps1)
        compile_idx = build_ps1.index("tools/compile_native_modules.py")
        pyinstaller_idx = build_ps1.index("packaging/windows-folder.spec")
        self.assertLess(compile_idx, pyinstaller_idx)

        req_build = (ROOT / "requirements-build.txt").read_text(encoding="utf-8")
        self.assertIn("Cython==", req_build)
        self.assertIn("pyinstaller==", req_build)
        req_runtime = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertNotIn("Cython", req_runtime)
        self.assertNotIn("chess==", req_runtime)

    def test_compiled_native_tree_imports_and_executes_when_present(self):
        native_root = ROOT / "build" / "native-modules"
        if not (native_root / "native-manifest.json").is_file():
            self.skipTest("Native modules not compiled in build/native-modules")

        manifest = cnm.verify_native_tree(native_root, ROOT)
        self.assertGreaterEqual(manifest["module_count"], 60)

        probe = (
            "import importlib, sys\n"
            "from pathlib import Path\n"
            f"native_root = Path({str(native_root.resolve())!r})\n"
            f"repo_root = Path({str(ROOT.resolve())!r})\n"
            "sys.path = [p for p in sys.path if Path(p or '.').resolve() != repo_root]\n"
            "sys.path.insert(0, str(native_root))\n"
            "for name in ('otb_chess_core.board', 'otb_chess.chess_backend.rules', "
            "'otb_chess.chess_backend.notation', 'otb_chess.chess_backend.books', "
            "'otb_chess.core.game', 'otb_chess.services.settings', 'otb_chess.ui.desktop_ui'):\n"
            "    mod = importlib.import_module(name)\n"
            "    f = Path(mod.__file__).resolve()\n"
            "    assert f.suffix.lower() == '.pyd', (name, f)\n"
            "    assert native_root in f.parents, (name, f)\n"
            "from otb_chess.chess_backend import books, notation, rules\n"
            "b = rules.Board()\n"
            "b.push(b.parse_san('e4'))\n"
            "assert b.fen().startswith('rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq')\n"
            "docs = notation.read_pgn('[Event \"T\"]\\n\\n1. e4 e5 2. Nf3 *\\n')\n"
            "assert len(docs) == 1 and len(docs[0].history.moves) == 3\n"
            "with books.open_reader(repo_root / 'books' / 'lichess-e4.bin') as reader:\n"
            "    assert list(reader.find_all(rules.Board()))\n"
            "from otb_chess.services import settings\n"
            "assert settings.APP_DIR.resolve() == repo_root\n"
            "import tempfile\n"
            "from PySide6.QtWidgets import QApplication\n"
            "from otb_chess.ui.desktop_ui import MainWindow\n"
            "with tempfile.TemporaryDirectory() as tmpdir:\n"
            "    tp = Path(tmpdir)\n"
            "    settings.USER_DATA_DIR = tp\n"
            "    settings.CONFIG_PATH = tp / 'config.json'\n"
            "    settings.SOUND_DIR = tp / 'sounds'\n"
            "    app = QApplication.instance() or QApplication([])\n"
            "    win = MainWindow()\n"
            "    win.show()\n"
            "    app.processEvents()\n"
            "    try:\n"
            "        win.fix_orientation_action.setChecked(False)\n"
            "        win.game.fix_orientation = False\n"
            "        win.fix_orientation_action.trigger()\n"
            "        assert win.game.fix_orientation is True, 'Fix Orientation failed under Cython'\n"
            "        win.fix_orientation_action.trigger()\n"
            "        assert win.game.fix_orientation is False, 'Fix Orientation untoggle failed under Cython'\n"
            "        win.analysis_action.setChecked(False)\n"
            "        win.sidebar_tabs.setCurrentWidget(win.moves_panel)\n"
            "        win.analysis_action.trigger()\n"
            "        app.processEvents()\n"
            "        assert win.game.analysis_enabled is True, 'Engine Analysis action failed under Cython'\n"
            "        assert win.sidebar_tabs.currentWidget() is win.engine_panel, 'Engine tab not selected under Cython'\n"
            "        assert win.engine_panel.isVisible(), 'Engine tab panel not visible under Cython'\n"
            "        win.engine_panel.settings_button.click()\n"
            "        assert win.engine_panel.mode_stack.currentIndex() == 1, 'Engine settings toggle failed under Cython'\n"
            "        win.engine_panel.settings_button.click()\n"
            "        assert win.engine_panel.mode_stack.currentIndex() == 0, 'Engine settings untoggle failed under Cython'\n"
            "        win.analysis_button.click()\n"
            "        assert win.game.analysis_enabled is False, 'analysis_button click failed under Cython'\n"
            "        win.analysis_button.click()\n"
            "        assert win.game.analysis_enabled is True, 'analysis_button re-enable failed under Cython'\n"
            "        win.open_evaluation_graph()\n"
            "        app.processEvents()\n"
            "        assert win.sidebar_tabs.currentWidget() is win.evaluation_graph, 'Graph tab not selected under Cython'\n"
            "        assert win.evaluation_graph.isVisible(), 'Graph tab panel not visible under Cython'\n"
            "        win.open_game_review()\n"
            "        app.processEvents()\n"
            "        assert win.sidebar_tabs.currentWidget() is win.review_panel, 'Review tab not selected under Cython'\n"
            "        assert win.review_panel.isVisible(), 'Review tab panel not visible under Cython'\n"
            "        from otb_chess.ui.game_history_dialog import GameHistoryDialog\n"
            "        win.game_history.save_from_pgn('[White \"A\"]\\n[Black \"B\"]\\n[Result \"*\"]\\n\\n1. e4 e5 *\\n')\n"
            "        hdlg = GameHistoryDialog(win)\n"
            "        assert hdlg.table.rowCount() == 1, 'GameHistoryDialog failed under Cython'\n"
            "        hdlg.close()\n"
            "        win.mode_2d_btn.click()\n"
            "        assert win.game.board_mode == '2D' and win.mode_2d_btn.isChecked(), 'Header 2D toggle failed under Cython'\n"
            "        win.mode_3d_btn.click()\n"
            "        assert win.game.board_mode == '3D' and win.mode_3d_btn.isChecked(), 'Header 3D toggle failed under Cython'\n"
            "    finally:\n"
            "        win.close()\n"
            "        app.processEvents()\n"
            "print('NATIVE_PROBE_OK')\n"
        )
        env = dict(os.environ)
        env["OTB_APP_DIR"] = str(ROOT.resolve())
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("NATIVE_PROBE_OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
