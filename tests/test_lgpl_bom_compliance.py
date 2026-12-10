"""Tests for Milestone 2.2: LGPLv3 dynamic compliance and Python 3.13 BOM/notices."""

import hashlib
import json
from pathlib import Path
import unittest

from otb_chess.ui.licenses_dialog import licence_documents

ROOT = Path(__file__).resolve().parents[1]


class LgplAndBomComplianceTests(unittest.TestCase):
    def test_third_party_bom_has_zero_python_chess_and_valid_hashes(self):
        bom = json.loads((ROOT / "third_party_bom.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(bom["schema_version"], 2)
        self.assertTrue(bom["python"].startswith("3.13."))

        names = {c["name"] for c in bom["components"]}
        self.assertNotIn("chess", names)
        self.assertNotIn("python-chess", names)
        for required in (
            "PySide6",
            "PySide6_Essentials",
            "PySide6_Addons",
            "shiboken6",
            "cozy-chess-py",
            "glfw",
            "PyOpenGL",
            "Pillow",
            "Qt runtime and plugins",
            "GLFW native library",
            "Stockfish",
            "Fairy-Stockfish",
            "Rodent IV",
        ):
            self.assertIn(required, names, f"Missing component in third_party_bom.json: {required}")

        # Zero runtime python-chess imports
        runtime_chess = [
            imp
            for imp in bom["imports"]
            if imp["scope"] == "runtime"
            and (imp["module"] == "chess" or imp["module"].startswith("chess."))
        ]
        self.assertEqual(runtime_chess, [])

        # Only LGPLv3 Qt modules imported at runtime
        allowed_qt = {
            "PySide6.QtCore",
            "PySide6.QtGui",
            "PySide6.QtWidgets",
            "PySide6.QtOpenGL",
            "PySide6.QtOpenGLWidgets",
        }
        self.assertTrue(set(bom["qt_modules"]).issubset(allowed_qt), bom["qt_modules"])

        # Every referenced licence/notice file exists and matches its SHA-256
        for comp in bom["components"]:
            for lf in comp.get("license_files", ()):
                path = ROOT / lf["path"]
                self.assertTrue(path.is_file(), f"Missing licence file {lf['path']} for {comp['name']}")
                if "sha256" in lf:
                    actual = hashlib.sha256(path.read_bytes()).hexdigest()
                    self.assertEqual(actual, lf["sha256"], f"SHA-256 mismatch for {lf['path']}")

    def test_pyinstaller_spec_enforces_onedir_lgplv3_dynamic_deployment(self):
        spec = (ROOT / "packaging/windows-folder.spec").read_text(encoding="utf-8")
        self.assertIn("exclude_binaries=True", spec)
        self.assertIn("COLLECT(", spec)
        self.assertIn("module_collection_mode={'PySide6':'py','shiboken6':'py'}", spec)
        self.assertIn("qt_modules = {'QtCore','QtGui','QtWidgets','QtOpenGL','QtOpenGLWidgets'}", spec)

    def test_build_and_replace_and_notices_reflect_python313_lgplv3_without_python_chess(self):
        build_replace = (ROOT / "docs/licensing/BUILD_AND_REPLACE.md").read_text(encoding="utf-8")
        self.assertIn("6.11.2", build_replace)
        self.assertIn("3.13", build_replace)
        self.assertIn("LGPLv3 Section 4(a)", build_replace)
        self.assertNotIn("| python-chess 1.11.2 |", build_replace)

        notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        self.assertIn("cozy-chess-py", notices)
        self.assertIn("LGPL-3.0-only", notices)
        self.assertIn("3.13.12", notices)
        self.assertNotIn("| chess |", notices)

        third_party = (ROOT / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8")
        self.assertIn("cozy-chess-py 0.1.1", third_party)
        self.assertIn("LGPLv3 Section 4(a)", third_party)
        self.assertNotIn("| python-chess 1.11.2", third_party)

        self.assertFalse((ROOT / "licenses/chess").exists())

    def test_licenses_dialog_includes_lgplv3_and_cozy_chess_mit(self):
        docs = {p.relative_to(ROOT).as_posix() for p in licence_documents(ROOT)}
        for expected in (
            "licenses/Qt/LGPL-3.0.txt",
            "licenses/cozy-chess-py/LICENSE",
            "licenses/PyOpenGL/LICENSE.txt",
            "licenses/Pillow/LICENSE",
            "licenses/glfw/LICENSE.txt",
            "licenses/glfw/NATIVE-LICENSE.txt",
        ):
            self.assertIn(expected, docs)


if __name__ == "__main__":
    unittest.main()
