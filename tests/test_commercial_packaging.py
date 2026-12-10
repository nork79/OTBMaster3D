"""Tests for Milestone 2.3: Commercial EULA, removal of GPL packaging artifacts, and About UI."""

from pathlib import Path
import unittest

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLabel

from otb_chess.ui.licenses_dialog import licence_documents, show_about

ROOT = Path(__file__).resolve().parents[1]


class CommercialPackagingTests(unittest.TestCase):
    def test_commercial_eula_replaces_root_gpl_license_and_source_access(self):
        eula_path = ROOT / "EULA.txt"
        self.assertTrue(eula_path.is_file())
        self.assertFalse((ROOT / "LICENSE").exists())
        self.assertFalse((ROOT / "SOURCE_ACCESS.md").exists())

        eula = eula_path.read_text(encoding="utf-8")
        self.assertIn("OTBMaster3D End User License Agreement", eula)
        self.assertIn("LGPLv3 SECTION 4(a)", eula)
        self.assertIn("reverse engineering", eula.lower())
        self.assertIn("Stockfish 19", eula)
        self.assertIn("engines/GPL_ENGINES_NOTICE.md", eula)

        copyright_text = (ROOT / "COPYRIGHT.md").read_text(encoding="utf-8")
        self.assertIn("LicenseRef-OTBMaster3D-Proprietary", copyright_text)
        self.assertIn("EULA.txt", copyright_text)

    def test_packaging_files_ship_eula_and_never_bundle_app_source_zip(self):
        iss = (ROOT / "packaging/windows-installer.iss").read_text(encoding="utf-8")
        self.assertIn(r"LicenseFile=..\EULA.txt", iss)
        self.assertNotIn("SOURCE_ACCESS.md", iss)
        self.assertNotIn(r"LicenseFile=..\LICENSE", iss)

        spec = (ROOT / "packaging/windows-folder.spec").read_text(encoding="utf-8")
        self.assertIn("'EULA.txt'", spec)
        self.assertNotIn("'SOURCE_ACCESS.md'", spec)
        self.assertNotIn("'LICENSE'", spec)

        payload_script = (ROOT / "tools/prepare_installer_payload.py").read_text(encoding="utf-8")
        self.assertIn('"EULA.txt"', payload_script)
        self.assertIn("commercial-closed-source", payload_script)
        self.assertNotIn("OTBMaster3D-source.zip", payload_script)
        self.assertNotIn("write_application_source", payload_script)

        version_info = (ROOT / "packaging/version-info.txt").read_text(encoding="utf-8")
        self.assertNotIn("GPL-3.0-only", version_info)
        self.assertIn("EULA.txt", version_info)

    def test_about_dialog_displays_proprietary_notice_status_and_buttons(self):
        app = QApplication.instance() or QApplication([])
        captured = {}

        def inspect_about():
            dialog = app.activeModalWidget()
            try:
                captured["name"] = dialog.objectName()
                captured["labels"] = "\n".join(lbl.text() for lbl in dialog.findChildren(QLabel))
                box = dialog.findChild(QDialogButtonBox)
                captured["buttons"] = [btn.text() for btn in box.buttons()]
            finally:
                dialog.reject()

        QTimer.singleShot(0, inspect_about)
        show_about(None, licence_status="Pro (Activated)")

        self.assertEqual(captured["name"], "aboutDialog")
        self.assertIn("All rights reserved", captured["labels"])
        self.assertIn("Licence status: Pro (Activated)", captured["labels"])
        self.assertIn("GNU LGPL version 3", captured["labels"])
        self.assertIn("Stockfish 19", captured["labels"])
        self.assertNotIn("Free and open-source software", captured["labels"])
        self.assertIn("End User Licence (EULA)", captured["buttons"])
        self.assertIn("Open Source Licences", captured["buttons"])
        self.assertIn("GPLv3 Engine Notices", captured["buttons"])
        self.assertNotIn("GNU GPL version 3", captured["buttons"])
        self.assertNotIn("Corresponding source", captured["buttons"])

    def test_licence_documents_surface_eula_without_missing_gpl_files(self):
        docs = {p.relative_to(ROOT).as_posix() for p in licence_documents(ROOT)}
        self.assertIn("EULA.txt", docs)
        self.assertIn("COPYRIGHT.md", docs)
        self.assertIn("THIRD_PARTY_LICENSES.md", docs)
        self.assertIn("engines/GPL_ENGINES_NOTICE.md", docs)
        self.assertNotIn("LICENSE", docs)
        self.assertNotIn("SOURCE_ACCESS.md", docs)


if __name__ == "__main__":
    unittest.main()
