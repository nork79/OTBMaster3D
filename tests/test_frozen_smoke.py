"""Tests for Milestone 3.3: Frozen executable smoke verification."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import run_frozen_smoke


class FrozenSmokeTests(unittest.TestCase):
    def test_build_installer_runs_frozen_smoke_before_inno_setup(self):
        ps1 = (ROOT / "tools/build_installer.ps1").read_text(encoding="utf-8")
        self.assertIn("tools/run_frozen_smoke.py", ps1)
        self.assertLess(
            ps1.index("Invoke-BuildStep 'Frozen smoke test'"),
            ps1.index("Invoke-BuildStep 'Installer compilation'"),
        )

    def test_frozen_executable_smoke_passes_when_dist_present(self):
        dist_dir = ROOT / "dist" / "OTBMaster3D"
        if not (dist_dir / "OTBMaster3D.exe").is_file():
            self.skipTest("Built dist/OTBMaster3D/OTBMaster3D.exe not present")

        report = run_frozen_smoke.run_frozen_smoke(dist_dir)
        self.assertTrue(report["ok"])
        self.assertTrue(report["frozen"])
        self.assertTrue(report["window_closed"])
        self.assertEqual(report["event_loop_exit"], 0)
        if report.get("build_profile", "commercial") == "commercial":
            self.assertGreaterEqual(report["native_pyd_count"], 20)
        self.assertEqual(
            sorted(report["engines"].keys()),
            ["fairy-stockfish-14", "rodent-iv", "stockfish-19"],
        )
        self.assertGreater(report["puzzles_total"], 0)
        self.assertTrue(report["bookmarks_verified"])
        self.assertTrue(report["lichess_dpapi_verified"])
        self.assertTrue(all(dim > 0 for dim in report["framebuffer_3d"]))
        self.assertTrue(all(dim > 0 for dim in report["framebuffer_2d"]))
        self.assertEqual(
            sorted(report["books"].keys()),
            [
                "lichess-all.bin",
                "lichess-d4.bin",
                "lichess-e4.bin",
                "lichess-gambits.bin",
                "lichess-unorthodox.bin",
            ],
        )


if __name__ == "__main__":
    unittest.main()
