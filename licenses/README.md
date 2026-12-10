# Third-Party Licence Texts and Evidence

This directory stores verbatim third-party licence texts, copyright notices, and
upstream attributions for components used or aggregated with OTBMaster3D. Every
third-party component retains its original copyright and licence terms.

## Current Python 3.13 Commercial Preparation Inventory

- **Qt 6.11.2 / PySide6 6.11.2 / shiboken6 6.11.2 (LGPL-3.0-only):**
  - Full GNU LGPLv3 text: `licenses/Qt/LGPL-3.0.txt`
  - Version-specific Qt and PySide/Shiboken attribution trees: `licenses/Qt-6.11.2/` and `licenses/PySide-Shiboken-6.11.2/`
  - Installed wheel metadata files (`LicenseRef-Qt-Commercial.txt` under `PySide6/`, `PySide6_Essentials/`, `PySide6_Addons/`, `shiboken6/`) are preserved verbatim as wheel-metadata evidence only and do not represent a Qt Commercial entitlement.
  - Dynamic replacement procedure: [../docs/licensing/BUILD_AND_REPLACE.md](../docs/licensing/BUILD_AND_REPLACE.md)
- **cozy-chess-py 0.1.1 (MIT):** `licenses/cozy-chess-py/LICENSE` (replaces `python-chess`, which has been completely removed).
- **PyOpenGL 3.1.10 (BSD-3-Clause):** `licenses/PyOpenGL/LICENSE.txt`
- **Pillow 12.3.0 & native codecs (MIT-CMU / HPND / BSD / Zlib / Apache-2.0):** `licenses/Pillow/LICENSE`, `licenses/libyuv/`, and `licenses/collected-source-notices/`
- **pyGLFW 2.10.2 & GLFW 3.4 native library (MIT / Zlib):** `licenses/glfw/LICENSE.txt`, `licenses/glfw/NATIVE-LICENSE.txt`
- **Mesa 11.2.2 / LLVM 3.6.2 (`opengl32sw.dll`):** `licenses/software-opengl/`
- **Microsoft VC++ x64 Redistributable (external prerequisite, not bundled):** `licenses/Microsoft/DISTRIBUTION.md`
- **Standalone GPLv3 Aggregate Engines (separate from OTBMaster3D EULA):**
  - Stockfish 19: `licenses/Stockfish/` (`Copying.txt`, `AUTHORS`, `README.md`)
  - Fairy-Stockfish 14: `licenses/Fairy-Stockfish/` (`Copying.txt`, `AUTHORS`, `README.md`)
  - Rodent IV 0.33: `licenses/Rodent-IV/` (`LICENSE`, `UPSTREAM-README.md`)
  - Aggregate notice: [../engines/GPL_ENGINES_NOTICE.md](../engines/GPL_ENGINES_NOTICE.md)
- **Artwork & Build Tools:** `licenses/assets/Staunton-MIT.txt`, per-set licences in `assets/`, and `licenses/InnoSetup/LICENSE.txt`.

Machine-readable SHA-256 hashes and component metadata are maintained in
[../third_party_bom.json](../third_party_bom.json) via `tools/audit_dependencies.py`.
See [../THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) and
[../THIRD_PARTY_LICENSES.md](../THIRD_PARTY_LICENSES.md).
