# Third-Party Notices and Bill of Materials (Python 3.13)

Current user-facing acknowledgements are in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
Machine-readable evidence generated from the Python 3.13 environment is recorded in
[third_party_bom.json](third_party_bom.json), and retained licence texts are stored under
[licenses/README.md](licenses/README.md). Original copyright, attribution, and licence notices
remain applicable to every third-party component.

## LGPLv3 Dynamic Compliance (PySide6 / Qt 6 / Shiboken6)

OTBMaster3D uses **PySide6 6.11.2**, **PySide6_Essentials 6.11.2**, selected **PySide6_Addons 6.11.2**
modules (`QtOpenGL`, `QtOpenGLWidgets`), **shiboken6 6.11.2**, and **Qt 6.11.2** under **GNU LGPLv3**
(`LGPL-3.0-only`, retained in `licenses/Qt/LGPL-3.0.txt`, with version-specific notices under
`licenses/Qt-6.11.2/` and `licenses/PySide-Shiboken-6.11.2/`).

- Windows builds deploy Qt DLLs, platform/image plugins (`qwindows.dll`, `qico.dll`), and
  PySide6/shiboken6 `.pyd` bindings externally in a PyInstaller `onedir` layout
  (`packaging/windows-folder.spec`) so users can replace them with compatible LGPLv3 builds.
- Exact wheel versions, replaceable files, and user replacement instructions are documented in
  [docs/licensing/BUILD_AND_REPLACE.md](docs/licensing/BUILD_AND_REPLACE.md).
- Users are permitted to modify the LGPLv3 libraries and to perform reverse engineering solely
  to the extent necessary to debug their modifications to those LGPLv3 libraries (LGPLv3 Section 4(a)).

## Runtime, Asset, Artwork, Engine, and Build Inventory

| Component | Version | Licence | Category | Redistribution |
| --- | --- | --- | --- | --- |
| PySide6 | 6.11.2 | LGPL-3.0-only (selected) | runtime | Dynamic `onedir`; external replaceable DLL/`.pyd` |
| PySide6_Essentials | 6.11.2 | LGPL-3.0-only (selected) | runtime | Dynamic `onedir`; external replaceable DLL/`.pyd` |
| PySide6_Addons | 6.11.2 | LGPL-3.0-only (selected) | runtime | Selected runtime files only (`QtOpenGL`, `QtOpenGLWidgets`) |
| shiboken6 | 6.11.2 | LGPL-3.0-only (selected) | runtime | Dynamic `onedir`; external replaceable DLL/`.pyd` |
| Qt runtime and plugins | 6.11.2 | LGPL-3.0-only | runtime | Selected DLLs/plugins only (`qwindows.dll`, `qico.dll`) |
| cozy-chess-py | 0.1.1 | MIT | runtime | Intended; [licenses/cozy-chess-py/LICENSE](licenses/cozy-chess-py/LICENSE) |
| glfw (pyGLFW) | 2.10.2 | MIT | runtime | Intended; [licenses/glfw/LICENSE.txt](licenses/glfw/LICENSE.txt) |
| GLFW native library | 3.4.0 | Zlib | runtime | Intended; rebuilt from retained source with MSVC2022 (`licenses/glfw/NATIVE-LICENSE.txt`) |
| PyOpenGL | 3.1.10 | BSD-3-Clause | runtime | Intended; [licenses/PyOpenGL/LICENSE.txt](licenses/PyOpenGL/LICENSE.txt) |
| Pillow | 12.3.0 | MIT-CMU / HPND + bundled codecs | runtime | Intended; [licenses/Pillow/LICENSE](licenses/Pillow/LICENSE) and codec notices in `licenses/libyuv/` & `licenses/collected-source-notices/` |
| CPython | 3.13.12 | PSF-2.0 and bundled component licences | runtime | Intended; staging copies `LICENSE.txt` to `licenses/build/CPython-LICENSE.txt` |
| Mesa / LLVM software OpenGL | Mesa 11.2.2 / LLVM 3.6.2 | MIT / NCSA | runtime | Intended (`PySide6/opengl32sw.dll`; notices under `licenses/software-opengl/`) |
| Windows VC runtimes | >= 14.44.35211.0 | Microsoft redistribution terms | runtime | Not redistributed; external prerequisite enforced by installer (`licenses/Microsoft/DISTRIBUTION.md`) |
| OpenGL / GLU system drivers | OS / vendor supplied | OS / vendor terms | runtime | Not redistributed |
| Stockfish | 19 | GPL-3.0-or-later | engine | Standalone GPLv3 aggregate component in `engines/stockfish-19/`; separate from OTBMaster3D EULA (`engines/GPL_ENGINES_NOTICE.md`, `licenses/Stockfish/`) |
| Fairy-Stockfish | 14 | GPL-3.0-or-later | engine | Standalone GPLv3 aggregate component in `engines/fairy-stockfish-14/`; separate from OTBMaster3D EULA (`engines/GPL_ENGINES_NOTICE.md`, `licenses/Fairy-Stockfish/`) |
| Rodent IV | 0.33 | GPL-3.0-or-later | engine | Standalone GPLv3 aggregate component in `engines/rodent-iv/`; separate from OTBMaster3D EULA (`engines/GPL_ENGINES_NOTICE.md`, `licenses/Rodent-IV/`) |
| Staunton 3D models | 2014 source; converted meshes | MIT | artwork | Intended; [assets/pieces/tournament/LICENSE](assets/pieces/tournament/LICENSE) |
| Sci-fi Vehicles 3D models | Drummyfish | CC0-1.0 | artwork | Intended; [assets/pieces/scifi/LICENSE](assets/pieces/scifi/LICENSE) |
| Fantasy, Celtic, Spatial, Skulls, Eyes 2D sets | Maurizio Monge | MIT | artwork | Intended; full notices in each `assets/pieces_2d/<set>/LICENSE` |
| Textbook (Cburnett) 2D set | Colin M. L. Burnett | BSD-3-Clause | artwork | Intended; [assets/pieces_2d/textbook/LICENSE](assets/pieces_2d/textbook/LICENSE) |
| Chessnut 2D set | Alexis Luengas | Apache-2.0 | artwork | Intended; [assets/pieces_2d/chessnut/LICENSE](assets/pieces_2d/chessnut/LICENSE) |
| Firi 2D set | James Faure | CC-BY-4.0 | artwork | Intended; [assets/pieces_2d/firi/LICENSE](assets/pieces_2d/firi/LICENSE) |
| ambientCG board maps | Marble012, Wood049, Fabric030 | CC0-1.0 | asset | Intended; see `assets/boards/sources.json` |
| Lichess opening data | `lichess-org/chess-openings` | CC0-1.0 | asset | Intended; `books/sources/COPYING.txt` and Polyglot repertoires |
| Lichess puzzle data | `Lichess/chess-puzzles` | CC0-1.0 | asset | Intended; curated offline SQLite subset in `assets/puzzles/puzzles.db` |
| PyInstaller | 6.22.3 | GPL-2.0-or-later WITH Bootloader-exception | build | Bootloader only (with GPL exception) |
| Inno Setup | 6.4.3 | Inno Setup License | build | Installer stub; [licenses/InnoSetup/LICENSE.txt](licenses/InnoSetup/LICENSE.txt) |

## Runtime Scope & Excluded Components

- Production Python runtime imports are `PySide6`, `OpenGL` (`PyOpenGL`), `PIL` (`Pillow`), `glfw`, and `cozy_chess` (through `otb_chess_core`).
- `python-chess` (`chess`) has been completely removed from production code, `requirements.txt`, and `.venv-test`.
- `PySide6.QtTest`, `PySide6.QtNetwork`, `OpenGL.GLUT`, `OpenGL.GLE`, `freeglut`, and `gle32`/`gle64` are explicitly excluded from frozen builds by `packaging/windows-folder.spec`.
- Optional `numpy` / `PyOpenGL_accelerate` are not installed or required.
- Build/development packages (`altgraph`, `packaging`, `pefile`, `pip`, `pyinstaller-hooks-contrib`, `pywin32-ctypes`, `setuptools`) are inventoried separately in `third_party_bom.json` and are not shipped as runtime dependencies.

## Authoritative Sources

- PySide6 / Shiboken6: https://doc.qt.io/qtforpython-6/licenses.html
- Qt 6 runtime and plugins: https://doc.qt.io/qt-6/licensing.html
- cozy-chess-py: https://pypi.org/project/cozy-chess-py/
- pyGLFW: https://github.com/FlorianRhiem/pyGLFW
- GLFW native library: https://www.glfw.org/license.html
- PyOpenGL: https://github.com/mcfletch/pyopengl
- Pillow: https://pillow.readthedocs.io/en/stable/about.html
- CPython: https://docs.python.org/3/license.html
- Windows VC runtimes: https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files
- Stockfish 19: https://github.com/official-stockfish/Stockfish/tree/sf_19
- Fairy-Stockfish 14: https://github.com/fairy-stockfish/Fairy-Stockfish/tree/fairy_sf_14
- Rodent IV 0.33: https://github.com/nescitus/rodent-iv/tree/e8d84c8c8c189a1cf4eb27c578fc573af3b916d2
- Staunton models: https://github.com/clarkerubber/Staunton-Pieces
- Sci-fi Vehicles: https://opengameart.org/content/sci-fi-chess
- Maurizio Monge 2D sets: https://github.com/maurimo/chess-art
- Textbook (Cburnett): https://commons.wikimedia.org/wiki/File:Chess_nlt45.svg
- Chessnut: https://github.com/LexLuengas/chessnut-pieces
- Firi: https://github.com/jfaure/Firi-pieceset
- ambientCG board maps: https://docs.ambientcg.com/license/
- Lichess opening & puzzle data: https://github.com/lichess-org/chess-openings and https://database.lichess.org/#puzzles
- PyInstaller: https://pyinstaller.org/en/stable/license.html
- Inno Setup: https://jrsoftware.org/isinfo.php
