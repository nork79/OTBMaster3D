"""Tests for Milestone 3.2: Stripping non-runtime files and fail-closed dist/ audit."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import audit_dist
import compile_native_modules as cnm


def _sample_x64_pe() -> Path:
    for candidate in (
        Path(sys.base_prefix) / "DLLs" / "_socket.pyd",
        Path(sys.base_prefix) / "DLLs" / "select.pyd",
        Path(sys.executable),
    ):
        if candidate.is_file():
            return candidate
    raise unittest.SkipTest("No x64 PE fixture available")


def _make_clean_synthetic_dist(base: Path) -> tuple[Path, Path]:
    """Create an isolated minimal repo + clean dist tree matching Milestone 3.2 rules."""
    sample_pe = _sample_x64_pe()
    fake_repo = base / "repo"
    dist_dir = base / "dist" / "OTBMaster3D"

    (fake_repo / "otb_chess").mkdir(parents=True)
    (fake_repo / "otb_chess_core").mkdir(parents=True)
    (fake_repo / "otb_chess" / "__init__.py").write_text("# pkg\n", encoding="utf-8")
    (fake_repo / "otb_chess" / "sample.py").write_text("VALUE = 1\n", encoding="utf-8")
    (fake_repo / "otb_chess_core" / "__init__.py").write_text("# core\n", encoding="utf-8")

    dist_dir.mkdir(parents=True)
    for rel in audit_dist.REQUIRED_FILES:
        path = dist_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if rel == "build-info.json":
            path.write_text(
                json.dumps({"distribution_mode": "commercial-closed-source", "working_tree_clean": True}),
                encoding="utf-8",
            )
        else:
            path.write_bytes(b"placeholder")

    # Wavefront 3D mesh .obj inside assets/ is allowed.
    mesh = dist_dir / "assets" / "pieces" / "scifi" / "king.obj"
    mesh.parent.mkdir(parents=True, exist_ok=True)
    mesh.write_text("v 0 0 0\n", encoding="utf-8")

    # External LGPLv3 PySide6 / shiboken6 directories.
    for pkg in ("PySide6", "shiboken6"):
        pkg_dir = dist_dir / pkg
        pkg_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sample_pe, pkg_dir / f"{pkg}.pyd")

    # Compiled native module inside otb_chess/.
    ext = cnm._ext_suffix()
    pyd_path = dist_dir / "otb_chess" / f"sample{ext}"
    pyd_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(sample_pe, pyd_path)

    return fake_repo, dist_dir


class DistAuditTests(unittest.TestCase):
    def test_clean_synthetic_dist_passes_and_allows_asset_3d_obj(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo, dist_dir = _make_clean_synthetic_dist(Path(tmp))
            summary = audit_dist.audit_dist_folder(
                dist_dir,
                fake_repo,
                require_native_modules=True,
                require_pyz=False,
                verify_external_runtime=False,
                verify_engines=False,
            )
            self.assertEqual(summary["native_pyd_count"], 1)

    def test_audit_rejects_non_runtime_dirs_debug_symbols_and_source_leaks(self):
        cases = [
            ("tests/test_smoke.py", "Forbidden top-level tests/"),
            ("tools/build_installer.ps1", "Forbidden top-level tools/"),
            ("docs/releases/v1.9.5.md", "Forbidden top-level docs/"),
            (".git/HEAD", "Forbidden top-level .git/"),
            ("otb_chess/sample.pdb", "Debug symbol .pdb"),
            ("otb_chess/sample.py", "Uncompiled .py in otb_chess/"),
            ("otb_chess/sample.pyc", "Loose .pyc bytecode"),
            ("otb_chess/sample.c", "Generated Cython .c"),
            ("sample.obj", "Compiler .obj outside assets/"),
            ("LICENSE", "Legacy root GPL LICENSE"),
            ("SOURCE_ACCESS.md", "Legacy SOURCE_ACCESS.md"),
            ("source/OTBMaster3D-source.zip", "Legacy source zip"),
            ("assets/__pycache__/cached.pyc", "Nested __pycache__"),
        ]
        for rel_path, label in cases:
            with self.subTest(case=label, path=rel_path):
                with tempfile.TemporaryDirectory() as tmp:
                    fake_repo, dist_dir = _make_clean_synthetic_dist(Path(tmp))
                    leak = dist_dir / rel_path
                    leak.parent.mkdir(parents=True, exist_ok=True)
                    leak.write_bytes(b"leak")
                    with self.assertRaises(RuntimeError):
                        audit_dist.audit_dist_folder(
                            dist_dir,
                            fake_repo,
                            require_native_modules=True,
                            require_pyz=False,
                            verify_external_runtime=False,
                            verify_engines=False,
                        )

    def test_audit_rejects_working_tree_status_leak_in_build_info(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo, dist_dir = _make_clean_synthetic_dist(Path(tmp))
            (dist_dir / "build-info.json").write_text(
                json.dumps(
                    {
                        "distribution_mode": "commercial-closed-source",
                        "working_tree_status": [" M tests/test_secret.py"],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "working_tree_status"):
                audit_dist.audit_dist_folder(
                    dist_dir,
                    fake_repo,
                    require_native_modules=True,
                    require_pyz=False,
                    verify_external_runtime=False,
                    verify_engines=False,
                )

    def test_packaging_files_strip_non_runtime_and_wire_dist_audit(self):
        spec = (ROOT / "packaging/windows-folder.spec").read_text(encoding="utf-8")
        for token in ("'tests'", "'tools'", "'Cython'", "'chess'", "_forbidden_top_dirs", "_forbidden_exts", "_forbidden_pyz_roots"):
            self.assertIn(token, spec)

        iss = (ROOT / "packaging/windows-installer.iss").read_text(encoding="utf-8")
        self.assertIn("*.pdb", iss)
        self.assertIn("tests\\*", iss)
        self.assertIn("tools\\*", iss)
        self.assertIn("docs\\*", iss)
        self.assertIn(".git\\*", iss)

        ps1 = (ROOT / "tools/build_installer.ps1").read_text(encoding="utf-8")
        self.assertIn("tools/audit_dist.py", ps1)
        self.assertLess(
            ps1.index("Invoke-BuildStep 'Distribution payload audit'"),
            ps1.index("Invoke-BuildStep 'Installer compilation'"),
        )

        payload = (ROOT / "tools/prepare_installer_payload.py").read_text(encoding="utf-8")
        self.assertIn('"working_tree_clean"', payload)
        self.assertNotIn('"working_tree_status"', payload)

    def test_standard_profile_synthetic_dist_passes_without_pyd_and_rejects_commercial_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo, dist_dir = _make_clean_synthetic_dist(Path(tmp))
            # Remove compiled .pyd files to simulate a standard pure-Python PYZ bundle.
            shutil.rmtree(dist_dir / "otb_chess")
            (dist_dir / "build-info.json").write_text(
                json.dumps(
                    {
                        "build_profile": "standard",
                        "distribution_mode": "standard-fast",
                        "working_tree_clean": True,
                    }
                ),
                encoding="utf-8",
            )
            summary = audit_dist.audit_dist_folder(
                dist_dir,
                fake_repo,
                profile="standard",
                require_pyz=False,
                verify_external_runtime=False,
                verify_engines=False,
            )
            self.assertEqual(summary["build_profile"], "standard")
            self.assertEqual(summary["native_pyd_count"], 0)

            # Still rejects forbidden dirs / debug symbols / working_tree_status.
            leak = dist_dir / "tests" / "leak.py"
            leak.parent.mkdir(parents=True, exist_ok=True)
            leak.write_bytes(b"leak")
            with self.assertRaises(RuntimeError):
                audit_dist.audit_dist_folder(
                    dist_dir,
                    fake_repo,
                    profile="standard",
                    require_pyz=False,
                    verify_external_runtime=False,
                    verify_engines=False,
                )
            shutil.rmtree(dist_dir / "tests")

            # Commercial profile audit must fail closed on a standard build.
            with self.assertRaises(RuntimeError):
                audit_dist.audit_dist_folder(
                    dist_dir,
                    fake_repo,
                    profile="commercial",
                    require_pyz=False,
                    verify_external_runtime=False,
                    verify_engines=False,
                )

    def test_real_dist_folder_passes_full_audit_when_present(self):
        dist_dir = ROOT / "dist" / "OTBMaster3D"
        if not (dist_dir / "OTBMaster3D.exe").is_file():
            self.skipTest("Built dist/OTBMaster3D not present")
        summary = audit_dist.audit_dist_folder(dist_dir, ROOT, profile="auto")
        if summary["build_profile"] == "commercial":
            self.assertGreaterEqual(summary["native_pyd_count"], 60)
        self.assertGreater(summary["pyz_module_count"], 0)


if __name__ == "__main__":
    unittest.main()
