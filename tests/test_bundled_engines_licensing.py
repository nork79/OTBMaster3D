"""Tests for Milestone 2.1 (Option B): standalone GPLv3 bundled engines & aggregate notices."""

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from otb_chess.ui.licenses_dialog import licence_documents
from tools import install_fairy_stockfish, install_stockfish, verify_bundled_engines

ROOT = Path(__file__).resolve().parents[1]


class BundledEnginesLicensingTests(unittest.TestCase):
    def test_stockfish_verify_installation_accepts_complete_and_rejects_missing_or_tampered(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            exe = target / install_stockfish.EXE_RELPATH
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe_bytes = b"fake-stockfish-19-binary"
            exe.write_bytes(exe_bytes)
            digest = hashlib.sha256(exe_bytes).hexdigest()

            for rel in install_stockfish.REQUIRED_SOURCE_FILES:
                path = target / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.name == "Copying.txt":
                    path.write_text("GNU GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007\n", encoding="utf-8")
                else:
                    path.write_text("placeholder", encoding="utf-8")

            with patch.object(install_stockfish, "EXE_SHA256", digest):
                install_stockfish.verify_installation(target)

                # Tampered executable must fail
                exe.write_bytes(b"tampered")
                with self.assertRaisesRegex(RuntimeError, "Stockfish 19 executable"):
                    install_stockfish.verify_installation(target)
                exe.write_bytes(exe_bytes)

                # Missing Makefile must fail
                (target / "stockfish/src/Makefile").unlink()
                with self.assertRaisesRegex(RuntimeError, "Makefile"):
                    install_stockfish.verify_installation(target)
                (target / "stockfish/src/Makefile").write_text("all:\n", encoding="utf-8")

                # Invalid Copying.txt without GPLv3 text must fail
                (target / "stockfish/Copying.txt").write_text("MIT License", encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "GNU GPLv3"):
                    install_stockfish.verify_installation(target)

    def test_fairy_stockfish_verify_installation_accepts_target_override(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            exe_bytes = b"fake-fairy-stockfish"
            (target / install_fairy_stockfish.EXE_NAME).write_bytes(exe_bytes)

            zip_path = target / install_fairy_stockfish.SOURCE_NAME
            notices = {
                "Copying.txt": b"GNU GENERAL PUBLIC LICENSE Version 3",
                "AUTHORS": b"Fairy-Stockfish authors",
                "README.md": b"# Fairy-Stockfish",
            }
            with zipfile.ZipFile(zip_path, "w") as archive:
                for name, data in notices.items():
                    archive.writestr(install_fairy_stockfish.SOURCE_PREFIX + name, data)
                    (target / name).write_bytes(data)

            exe_sha = hashlib.sha256(exe_bytes).hexdigest()
            zip_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
            with patch.object(install_fairy_stockfish, "EXE_SHA256", exe_sha), \
                    patch.object(install_fairy_stockfish, "SOURCE_SHA256", zip_sha):
                install_fairy_stockfish.verify_installation(target)

                (target / "Copying.txt").write_bytes(b"corrupted")
                with self.assertRaisesRegex(RuntimeError, "Copying.txt"):
                    install_fairy_stockfish.verify_installation(target)

    def test_workspace_bundled_engines_and_gpl_aggregate_notices_verified(self):
        engine_dirs = (
            ROOT / "engines/stockfish-19",
            ROOT / "engines/fairy-stockfish-14",
            ROOT / "engines/rodent-iv",
        )
        if not all(d.is_dir() for d in engine_dirs):
            self.skipTest("Bundled Windows engine directories not installed in this checkout")
        verify_bundled_engines.verify_all(ROOT, check_license_mirrors=True)

    def test_licenses_dialog_surfaces_gpl_engines_notice_and_all_engine_licenses(self):
        docs = {path.relative_to(ROOT).as_posix() for path in licence_documents(ROOT)}
        for required in (
            "engines/GPL_ENGINES_NOTICE.md",
            "licenses/Stockfish/Copying.txt",
            "licenses/Stockfish/AUTHORS",
            "licenses/Fairy-Stockfish/Copying.txt",
            "licenses/Fairy-Stockfish/AUTHORS",
            "licenses/Rodent-IV/LICENSE",
            "licenses/Rodent-IV/UPSTREAM-README.md",
        ):
            self.assertIn(required, docs, f"{required} missing from Help > Open Source Licences")

    def test_installer_separates_engines_component_and_spec_bundles_notice(self):
        iss_text = (ROOT / "packaging/windows-installer.iss").read_text(encoding="utf-8")
        self.assertIn("[Components]", iss_text)
        self.assertIn('Name: "main";', iss_text)
        self.assertIn('Name: "engines";', iss_text)
        self.assertRegex(iss_text, r'Excludes:\s*"engines\\\*[,"]')
        self.assertIn("Standalone GPLv3 Chess Engines", iss_text)

        spec_text = (ROOT / "packaging/windows-folder.spec").read_text(encoding="utf-8")
        self.assertIn("verify_bundled_engines", spec_text)
        self.assertIn("GPL_ENGINES_NOTICE.md", spec_text)


if __name__ == "__main__":
    unittest.main()
