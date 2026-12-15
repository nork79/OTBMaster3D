# OTBMaster3D

**Branch: `feature/ui-overhaul` (commercial `v2.4.1` on private repo `OTBMaster3D-Commercial`; public GPLv3 `v1.9.5` remains on `main`)**

OTBMaster3D is a Windows desktop chess studio for playing, analysing, and
organizing chess games and positions. It combines a dark-slate Qt desktop UI,
interactive 2D and 3D boards, standalone UCI chess engines, a unified local SQLite
Game History archive, PGN/FEN import & paste, bookmarks, offline tactical
puzzles, post-game accuracy & performance rating review, and online play through
Lichess.

[Commercial Roadmap](docs/commercial-release-roadmap.md) ·
[End User Licence (EULA)](EULA.txt) ·
[Third-Party Licences](THIRD_PARTY_LICENSES.md) ·
[GPLv3 Engine Notices](engines/GPL_ENGINES_NOTICE.md) ·
[User guide](docs/user-guide.md) ·
[Engineering overview](docs/engineering.md) ·
[Changelog](CHANGELOG.md)

![Ruy Lopez on Rounded Oak with the Forest interface and opening name below navigation](docs/images/3d-middlegame.png)

## Commercial 2.x Progress (`v2.4.1`)

- **Milestone 1 — Zero `python-chess` dependency (Complete):**
  - Replaced `python-chess` completely with owned modules in `otb_chess/chess_backend/`
    (`uci.py` standalone UCI subprocess transport, `books.py` Polyglot `.bin` reader
    & Zobrist hasher, `notation.py` PGN/SAN lexer/parser/serializer & `[%clk]`
    extractor, and `rules.py` backed by MIT-licensed `otb_chess_core` / `cozy-chess-py`).
  - Automatic endings for checkmate, stalemate, insufficient material, 50-move
    rule (`100` halfmoves), and threefold repetition (checkmate always takes
    precedence).
- **Milestone 2 — Licensing, Notices & Commercial Packaging (Complete):**
  - **Bundled Engines (Option B — Standalone Aggregate):** Stockfish 19,
    Fairy-Stockfish 14, and Rodent IV 0.33 are packaged as separate standalone
    GPLv3 UCI executables under `engines/` (and as an independent optional Inno
    Setup component) with full GPLv3 texts, retained source, checksum verification
    (`tools/verify_bundled_engines.py`), and [engines/GPL_ENGINES_NOTICE.md](engines/GPL_ENGINES_NOTICE.md).
  - **LGPLv3 Dynamic Compliance:** PySide6, Shiboken6, and Qt 6.11.2 remain
    dynamically deployed (`onedir`) with regenerated Python 3.13 BOM/notices
    ([third_party_bom.json](third_party_bom.json), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md),
    [docs/licensing/BUILD_AND_REPLACE.md](docs/licensing/BUILD_AND_REPLACE.md)).
  - **Commercial Packaging:** Replaced root GPL `LICENSE` and `SOURCE_ACCESS.md`
    with [EULA.txt](EULA.txt) (including the LGPLv3 Section 4(a) debugging
    carve-out and GPLv3 engine carve-out) and removed application source-zip
    bundling.
- **Milestone 3 — Native Compilation & Audits (3.1–3.3 Complete):**
  - All **72** implementation modules under `otb_chess/` and `otb_chess_core/`
    compile to native x64 `.pyd` binaries via Cython 3.3.2 + MSVC 2022, audited
    by `tools/audit_dist.py` and verified by `tools/run_frozen_smoke.py`.
- **v2.3 UI & Feature Overhaul (`feature/ui-overhaul`):**
  - **Design 2 Splash Screen** with smooth animated loading stages on startup.
  - **Slim Unified Header Bar** (`File` first, `[2D | 3D]` toggle, Flip Board,
    Fix Orientation padlock, Focus Mode, Settings, and live Lichess status pill).
  - **DGT-Style Dual Square Clocks** displaying player/engine names and historical
    Lichess/PGN ratings (`Name (Elo)`), paired with a redesigned vertical
    **Evaluation Bar** (`0.00` tick + unclipped score pill).
  - **Docked Full-Width Right-Panel Tabs (`Moves | Engine | Graph | Review`):**
    includes inline engine settings, area-filled clickable Evaluation Graph, and
    a Chess.com-style **Game Review** tab (Accuracy %, pure-performance Game
    Rating independent of player Elo, Opening/Middlegame/Endgame phase bars,
    clickable `!!`/`!`/`?!`/`?`/`??` counts, ACPL, and `Next key moment →`).
  - **Fix Orientation Right-Drag Yellow Arrows** (with live drag preview, repeat-drag
    toggle-off, and vacant-square left-click clear-all).
  - **Unified Game History (`File > Game History…`, `Ctrl+H`):** local SQLite
    archive (`games_history.db`) combining completed engine/local games (auto-saved),
    imported/pasted PGNs (`File > Paste PGN…`), and synced Lichess games.
- **Upcoming:** Final pre-release hardening/obfuscation pass (3.4), clean-VM QA,
  Windows Authenticode signing, and perpetual storefront distribution (Milestone 4).
  See [docs/commercial-release-roadmap.md](docs/commercial-release-roadmap.md).

## Features

- Interactive 3D and flat 2D boards, multiple piece sets, board materials,
  themes, colors, sound profiles, camera controls (including **View → Fix
  Orientation** to lock rotation and panning while preserving zoom and **Flip
  board**), move animations, and **View → Blindfold Modes** (Blindfold,
  Half-Blindfold Black/White, Pawns, Major & Minor Pieces, plus an independent
  **Remove Squares** toggle) across 2D and 3D sets.
- Automatic chess endings for checkmate, stalemate, insufficient material,
  50-move rule (`100` halfmoves), and threefold repetition (with checkmate
  always taking precedence).
- Play against standalone UCI engines, including Stockfish 19, Fairy-Stockfish 14,
  and Rodent IV 0.33 personality opponents. Engine difficulty and style controls
  are approximate and vary by engine.
- Engine analysis with idle auto-shutdown, move previews, double-click **Move
  Variations** popup for Stockfish alternative lines with interactive on-board
  experimentation, Stockfish-backed **Evaluation Graph**, vertical **Evaluation
  Bar** next to the chessboard (mirrored from the move-list score and hidden
  during live Lichess games), post-game colored move annotations (`??`, `?`,
  `?!`, `!!`, `!`) with MultiPV=2 accuracy, SEE sacrifice detection, and a yellow
  best-move arrow on suboptimal moves, move-list review scores, captured material,
  and offline opening recognition.
- Compact side-by-side White/Black clocks and expanded 13+ row move list with
  the opening name header, clickable white-highlighted move numbers, high-contrast
  scrollbar, PGN/FEN import and export, free two-sided analysis moves while
  paused or after game over, per-ply historical clock replay during review,
  session recovery, and nested position bookmarks.
- **Puzzle Trainer** (`Puzzles > Puzzle Trainer…`, `Ctrl+Shift+P`) with 500
  verified local tactical puzzles (100 each across **Mate in 1**, **Mate in 2**,
  **Mate in 3**, **Combinations & Exchanges**, and **Endgame Studies**) stored in
  `assets/puzzles/puzzles.db`, featuring category and direct puzzle/rating
  dropdowns, board-highlighted piece/square hints, and step-by-step animated
  solution playback.
- Lichess sign-in with browser OAuth (PKCE) or a personal access token; live
  account rating refresh; direct Blitz, Rapid, and Classical player and bot
  challenges; bot discovery and profiles; Quick Pairing; live games with top-right
  opponent chat against human players; and **Game History** (`Lichess > Game
  History…`) with automatic filter reload to browse and load past Lichess games
  onto the board for replay or analysis. During a live Lichess game, local engine
  play and analysis are disabled.

## Platform and installation

The installer targets **Windows 10 or later on x64** and requires a graphics
driver supporting OpenGL 2.1. Other operating systems are not supported by the
current packaging configuration.

The Inno Setup installer separates the core application (`main`) from the
optional **Standalone GPLv3 Chess Engines** aggregate component (`engines`).
Setup requires Microsoft Visual C++ x64 Redistributable **14.44.35211.0 or
newer**, installed separately from Microsoft; the installer checks for it and
displays Microsoft's download page if it is missing. See
[docs/windows-installer.md](docs/windows-installer.md) for build details.

## Run from source

Use 64-bit **Python 3.13** on Windows. From the repository folder:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Or with the existing local test environment:

```powershell
.\.venv-test\Scripts\python.exe main.py
```

The equivalent module entry point is `python -m otb_chess`. The pinned
`cozy-chess-py` dependency currently requires the Python 3.13 Windows wheel.
Stockfish 19 and Fairy-Stockfish 14 can be installed into a source workspace
with `tools/install_stockfish.py` and `tools/install_fairy_stockfish.py`; Rodent
IV setup additionally requires MinGW-w64 `g++` (see [engines/README.md](engines/README.md)).
Engine installation is optional if you want to play without an engine.

Runtime dependencies are pinned in [requirements.txt](requirements.txt):
**GLFW 2.10.2**, **PyOpenGL 3.1.10**, **cozy-chess-py 0.1.1** (MIT),
**Pillow 12.3.0**, and **PySide6 6.11.2** (LGPLv3). `python-chess` is no longer
required or installed. PyInstaller and Inno Setup are separate build tools.

## Basic use

Move by clicking a piece and destination square or by dragging. Use **View** to
switch board modes, flip the board, lock orientation, or toggle blindfold modes.
Configure board, piece, clock, sound, and interface preferences in **Settings**.
Use **File** to open or save PGN games and FEN positions. Add and
organize saved positions with **Bookmarks**, or open **Puzzles > Puzzle
Trainer…** (`Ctrl+Shift+P`).

See the [user guide](docs/user-guide.md) for controls, clocks, engines,
bookmarks, Lichess, setup, and troubleshooting.

## Lichess requirements and limits

Lichess play requires an internet connection and a Lichess account. Sign in from
the **Lichess** menu with browser OAuth (PKCE) or a personal access token with
`board:play`, `challenge:read`, and `challenge:write` scopes. Stored Lichess
access tokens are encrypted at rest on Windows using DPAPI (`CurrentUser` scope).
See [Lichess instructions and troubleshooting](docs/user-guide.md#lichess-online-play).

## Tests and verification

To set up the Python 3.13 test environment and run the full test suite (without
`python-chess` installed):

```powershell
powershell -NoProfile -File tools/setup_test_env.ps1 -Python C:\path\to\Python313\python.exe
.\.venv-test\Scripts\python.exe -m unittest discover -s tests -v
```

Additional packaging and compliance checks:

```powershell
.\.venv-test\Scripts\python.exe tools/audit_dependencies.py
.\.venv-test\Scripts\python.exe tools/verify_bundled_engines.py
```

## Project structure and licensing

`main.py` launches the Qt application. `otb_chess/ui` contains the desktop UI,
`otb_chess/core` owns game, move-classification, and clock coordination,
`otb_chess/services` contains settings, engines, bookmarks, puzzles, persistence,
and Lichess integration, and `otb_chess/graphics` renders the 2D/3D board.
Production chess rules, SAN/PGN notation, UCI engine transport, and Polyglot
opening books live in `otb_chess/chess_backend`, backed by the owned MIT-core
wrapper `otb_chess_core` (`cozy-chess-py`). See [docs/engineering.md](docs/engineering.md).

- **Application software (`commercial/2.0-dev`):** Proprietary commercial
  software governed by [EULA.txt](EULA.txt) (draft pending counsel review) and
  [COPYRIGHT.md](COPYRIGHT.md). Prior open-source releases (`v1.0.0`–`v1.9.5` on
  `main`) remain publicly available under `GPL-3.0-only`.
- **LGPLv3 libraries (`PySide6`, `Shiboken6`, `Qt 6.11.2`):** Deployed
  dynamically (`onedir`) under `LGPL-3.0-only`; see `licenses/Qt/LGPL-3.0.txt`
  and [docs/licensing/BUILD_AND_REPLACE.md](docs/licensing/BUILD_AND_REPLACE.md).
- **Standalone GPLv3 chess engines (`engines/`):** Stockfish 19,
  Fairy-Stockfish 14, and Rodent IV 0.33 are separate aggregate programs governed
  by GNU GPLv3; see [engines/GPL_ENGINES_NOTICE.md](engines/GPL_ENGINES_NOTICE.md).
- **Other third-party components & assets:** See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md),
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), and [third_party_bom.json](third_party_bom.json).
