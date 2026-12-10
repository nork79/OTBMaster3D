# Third-party licences and acknowledgements

## Component acknowledgements

The dated component assessment is docs/licensing/LICENSING-CLOSURE.md in the
source archive; it is not distribution clearance for current `main`. See
[source preparation status](docs/releases/1.6.0-source.md) for the retained 1.6.0 build.
Qt/PySide6/Shiboken6 6.11.2 are used under **LGPL-3.0-only** with dynamic `onedir`
deployment so users can replace those libraries with compatible builds; exact
versions, sources, notices, and replacement instructions are retained in
[docs/licensing/BUILD_AND_REPLACE.md](docs/licensing/BUILD_AND_REPLACE.md) and
`licenses/Qt/LGPL-3.0.txt`. Users are permitted to modify and reverse-engineer
OTBMaster3D solely to the extent necessary to debug user modifications to these
LGPLv3 libraries (LGPLv3 Section 4(a)). Mesa 11.2.2/LLVM 3.6.2 remain included
under their permissive licences. GLFW 3.4 is rebuilt from retained source. The
frozen Windows runtime uses CPython 3.13.12; `build-info.json`, when present,
identifies the installed build. Supported standalone UCI engines are Stockfish 19,
Fairy-Stockfish 14, and Rodent IV 0.33 (see [engines/GPL_ENGINES_NOTICE.md](engines/GPL_ENGINES_NOTICE.md)).
Original per-component grants remain in effect.

This software is based in part on the work of the Independent JPEG Group.
It uses the FreeType Project (https://freetype.org/), copyright its authors and
contributors; original years and notices are preserved in the FreeType texts.

Microsoft Visual C++ x64 Redistributable is an external prerequisite obtained
directly from Microsoft under its own terms. Current packaging excludes its
installer and standalone DLLs. Those terms do not apply to the
application's GPL-covered source. See licenses/Microsoft/DISTRIBUTION.md.

Third-party material retains its own copyright and licence. Full credits,
modification descriptions, Python 3.13 wheel inventory, and upstream links are
preserved in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and
[third_party_bom.json](third_party_bom.json). `build-info.json` identifies an actual build.

| Component / copyright holder or source | Terms and offline text |
| --- | --- |
| cozy-chess-py 0.1.1, Copyright (c) 2026 akina; cozy-chess, Copyright (c) 2021 analog-hors | MIT; [complete notice](licenses/cozy-chess-py/LICENSE). Provides the owned orthodox chess rules core (`otb_chess_core`). |
| PySide6, PySide6_Essentials, PySide6_Addons, shiboken6, and Qt 6.11.2, The Qt Company and contributors | LGPL-3.0-only for the selected Qt components (`QtCore`, `QtGui`, `QtWidgets`, `QtOpenGL`, `QtOpenGLWidgets`); [LGPLv3](licenses/Qt/LGPL-3.0.txt). Deployed dynamically (`onedir`); replacement guide in [BUILD_AND_REPLACE.md](docs/licensing/BUILD_AND_REPLACE.md). |
| pyGLFW, Florian Rhiem and contributors | MIT; [notice](licenses/glfw/LICENSE.txt). Native GLFW has separate zlib/libpng terms and is rebuilt from retained source. |
| Pillow, Secret Labs AB, Fredrik Lundh and contributors | HPND/MIT-CMU and bundled component terms; [complete supplied notice](licenses/Pillow/LICENSE). Check actual codec payload. |
| PyOpenGL, upstream contributors | BSD-style upstream terms; [complete 3.1.10 notice](licenses/PyOpenGL/LICENSE.txt). |
| CPython, Python Software Foundation and contributors | PSF and included historical/component terms; staging copies runtime LICENSE.txt to licenses/build/CPython-LICENSE.txt. |
| Stockfish team and contributors | GPL-3.0-or-later (standalone UCI aggregate component, separate from OTBMaster3D licence); retained in `engines/stockfish-19/` and `licenses/Stockfish/`. See [GPL_ENGINES_NOTICE.md](engines/GPL_ENGINES_NOTICE.md) and [Stockfish 19 evidence](docs/licensing/STOCKFISH_19.md). |
| Staunton, Copyright (c) 2014 clarkerubber | MIT; [complete notice](assets/pieces/tournament/LICENSE). Converted to compressed application meshes. |
| Sci-fi Vehicles, Drummyfish | CC0-1.0; [full text](assets/pieces/scifi/LICENSE). Blender geometry converted and scaled to OBJ; original Blender source retained. |
| Fantasy, Celtic, Spatial, Skulls, Eyes, Maurizio Monge | MIT; full notices in each assets/pieces_2d set, e.g. [Fantasy](assets/pieces_2d/fantasy/LICENSE). Configured colours and rasterised SVGs; historical editor metadata cleaned. |
| Textbook, Colin M. L. Burnett | BSD-3-Clause; [complete notice](assets/pieces_2d/textbook/LICENSE). Extracted artwork and rasterised SVGs; source artwork and notices retained. |
| Chessnut, Copyright 2015 Alexis Luengas | Apache-2.0; [licence](assets/pieces_2d/chessnut/LICENSE) and [copyright](assets/pieces_2d/chessnut/COPYRIGHT.txt). Rasterised, designs unchanged. |
| Firi, James Faure (jfaure) | CC-BY-4.0; [full text](assets/pieces_2d/firi/LICENSE). Standard SVGs rasterised; attribution and modification notice retained. |
| ambientCG, Marble012 / Wood049 / Fabric030 | CC0-1.0; [source URLs and hashes](assets/boards/sources.json), [CC0 text](assets/pieces/scifi/LICENSE). |
| Lichess opening data contributors | CC0; [notice](books/sources/COPYING.txt); original TSV data and conversion script included. |
| Lichess puzzle data (`Lichess/chess-puzzles`) | CC0-1.0; [Lichess Open Database](https://database.lichess.org/#puzzles); verified subsets stored in `assets/puzzles/puzzles.db`. |
| PyInstaller and Inno Setup authors | Build tools; PyInstaller bootloader is distributed with its GPL exception. Full installed PyInstaller notices are copied to licenses/build/pyinstaller; [Inno Setup licence](licenses/InnoSetup/LICENSE.txt) retained; preserve its existing notices. |

No fonts are bundled in the tracked asset tree. UI fonts come from Windows.
Original icon, procedural geometry and synthesised sounds are documented in the
project; the maintainer has confirmed rights to these original materials.

For application terms, see [EULA.txt](EULA.txt). For LGPLv3 Qt replacement
instructions, see [docs/licensing/BUILD_AND_REPLACE.md](docs/licensing/BUILD_AND_REPLACE.md),
and for standalone GPLv3 bundled engine corresponding source, see
[engines/GPL_ENGINES_NOTICE.md](engines/GPL_ENGINES_NOTICE.md).
Offline documents, including per-asset and per-engine notices, are readable in
Help > Open Source Licences. Preserve these files in every redistribution.

## Standalone GPLv3 Chess Engines (Aggregate Components)

Stockfish 19, Fairy-Stockfish 14, and Rodent IV 0.33 are bundled as **separate, standalone aggregate executables** under `engines/`, invoked exclusively as UCI child processes and governed solely by GNU GPL-3.0-or-later (separately from OTBMaster3D's application licence / EULA). See [engines/GPL_ENGINES_NOTICE.md](engines/GPL_ENGINES_NOTICE.md) for complete corresponding-source locations and checksums.

### Fairy-Stockfish 14

Fairy-Stockfish is distributed under GPL-3.0-or-later. Original authors and licence
texts are retained in `licenses/Fairy-Stockfish/`; the installed engine directory
contains `fairy-stockfish-14.zip` with corresponding upstream source and build
scripts. The selected standard-chess configuration disables NNUE and uses no
external model files. See [component evidence](docs/licensing/FAIRY_STOCKFISH.md).

### Rodent IV

Rodent IV 0.33 is GPL-3.0-or-later. Upstream credits include Pawel Koziol,
Bernhard C. Maerz and Pablo Vazquez (Sungorus). Original licence text and upstream
credits are mirrored in `licenses/Rodent-IV/`, and the installed engine directory
retains source archive `rodent-iv-source.zip`, build script, manifest checksums,
and opening-book attributions beside the engine. See [integration details](docs/licensing/RODENT_IV.md).
