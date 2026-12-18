# Engineering Overview

This overview describes the **`2.4.4`** commercial source tree (`commercial/2.0-dev`; see [CHANGELOG.md](../CHANGELOG.md)).
OTBMaster3D is a Windows desktop chess studio built with **Python 3.13**, **PySide6 (Qt 6.11.2)**, **OpenGL 2.1**, **SQLite**, standalone GPLv3 UCI engines, and a clean-room chess backend backed by MIT-licensed `otb_chess_core` (`cozy-chess-py`).
The standard launch path is the single-window Qt desktop application (`main.py` / `python -m otb_chess`), packaged into native x64 `.pyd` extensions via Cython 3.3.2 and MSVC 2022 `/LTCG`.

## Runtime Architecture

```text
main.py or python -m otb_chess
    -> otb_chess.ui.desktop_ui.run()
    -> MainWindow & DesktopGame controller (PySide6 + OpenGL 2.1)
        -> otb_chess/core        (game lifecycle, clocks, evaluation, classification, review summary)
        -> otb_chess/services    (UCI engines, two-pass review worker, SQLite history & puzzles, bookmarks, Lichess, DPAPI)
        -> otb_chess/graphics    (3D OpenGL meshes/shaders/pick buffer, 2D view, OTBMaster Studio backdrops, arrows)
        -> otb_chess/chess_backend (zero python-chess: rules, SAN/PGN notation, Polyglot books, UCI transport, ChessPosition)
            -> otb_chess_core    (MIT bitboard legal-move engine via cozy-chess-py)
```

`main.py` handles normal desktop launch (with an animated startup `SplashScreen`) and the packaged `--smoke-test` verification entry point (`otb_chess/packaging_smoke.py`).
`DesktopGame` connects the UI to `Chess3D` across cohesive core mixins that share a single mutable game/position state rather than maintaining parallel board copies.

## Packages and Responsibilities

| Area | Main responsibilities |
| --- | --- |
| `otb_chess/ui/` | Qt desktop window shell (`desktop_ui.py`, `desktop_widgets.py`, `splash_screen.py`), mixin controllers (`game_controller.py`, `analysis_controller.py`, `settings_dialogs.py`, `lichess_controller.py`, `document_actions.py`), docked sidebar tabs (`Moves`, `Engine`, clickable `EvaluationGraph`, `GameReviewPanel`), Master-Detail `BookmarkPanel`, unified `GameHistoryDialog`, Lichess dialogs & dockable Opponent Dossier chat, `PuzzlePanel`, and `PositionSetupDialog` |
| `otb_chess/core/` | Game lifecycle (`game.py`), clocks (`clocks.py`), input/board orientation & arrows (`board_input.py`), PGN/FEN document flow (`documents.py`), static evaluation (`evaluation.py`), Chess.com-grade move classification with SEE & desperado guards (`move_classification.py`), and strictly Elo-free / Time-Control-free Tier-2 Game Rating & post-game summary (`game_summary.py`, `_rating_model.py`) |
| `otb_chess/graphics/` | 3D OpenGL 2.1 piece meshes and board shaders (`rendering.py`, `gl_primitives.py`, `board_types.py`, `board_colors.py`), procedural backdrops including `otb_studio` (`backgrounds.py`), and 2D vector board rendering |
| `otb_chess/services/` | Confined UCI engine manager (`engine.py`), two-pass Stockfish 19 review & analysis workers (`position_evaluation.py`), atomic settings (`settings.py`), session recovery (`session.py`), unified SQLite `GameHistoryStore` (`game_history.py`), bookmark store & transactional actions (`bookmarks.py`, `bookmark_actions.py`), offline SQLite Puzzle Trainer & `.csv`/`.zst` importers (`puzzles.py`), audio (`sound.py`), and Lichess REST/NDJSON/PKCE/DPAPI client (`lichess.py`) |
| `otb_chess/chess_backend/` | Zero-`python-chess` domain layer: production rules (`rules.py`), recursive SAN/PGN parser & exporter with `[%clk]` support (`notation.py`), subprocess UCI transport with stall watchdog (`uci.py`), Polyglot `.bin` opening book reader & Zobrist hashing (`books.py`, `openings.py`), domain facade (`position.py`), and owned constants (`values.py`) |
| `otb_chess_core/` | Active production MIT-licensed chess rules adapter backed by `cozy-chess-py==0.1.1` |
| `assets/`, `books/`, `engines/` | 3D/2D piece sets, 8 sound profiles, `assets/puzzles/puzzles.db` (500 verified puzzles), Polyglot `.bin` opening books, and standalone GPLv3 UCI binaries (Stockfish 19, Fairy-Stockfish 14, Rodent IV 0.33) |

Production code has **zero `python-chess` imports**, verified statically and at runtime by `tests/test_chess_backend.py`. See [docs/chess_core_architecture.md](chess_core_architecture.md) and [docs/chess-backend-migration.md](chess-backend-migration.md).

## State, Persistence, Security & Integrations

- **Preferences (`services/settings.py`):** Saves `config.json` atomically. Source runs store config beside the checkout; frozen Windows builds isolate user data under `%LOCALAPPDATA%\OTBMaster3D` while reading bundled resources from the install directory. `load_config()` validates `engine_path` against `ENGINE_DIR` and blocks UNC/device paths.
- **Session recovery (`services/session.py`):** Persists the active PGN document, review ply, and clock state to `session.json` with backup rotation. Clocks always restore paused.
- **Unified Game History (`services/game_history.py`):** Local SQLite store (`games_history.db`) unifying completed engine/local games (auto-saved on game end), imported/pasted PGNs, and synced Lichess games with deduplication, favorites, filter state, and stored review accuracy percentages.
- **Bookmarks (`services/bookmarks.py`, `services/bookmark_actions.py`):** Stores hierarchical folders, FEN/history snapshots, starred flags, tags, and Study Notes in `bookmarks.json` with atomic save/recovery.
- **Post-Game Review (`services/position_evaluation.py`, `core/game_summary.py`, `core/_rating_model.py`, `core/move_classification.py`):** Reverse-order two-pass Stockfish 19 analysis (`Pass 1: depth=16`; `Pass 2: depth=20, MultiPV=3` on top turning points) with atomic MultiPV cache isolation, SEE sacrifice detection, and strictly Elo-free, Time-Control-free FIDE/OTB-scale Performance Game Rating powered by a zero-dependency two-stage pure-Python tree ensemble (`120` Stage-1 pure-play trees trained on `25,686` Rapid/Classical/FIDE OTB player-games + `35` Stage-2 `MultiPV=2` sharpness residual trees calibrated on `2,030` local Stockfish 19 parity games).
- **Puzzle Trainer (`services/puzzles.py`):** Manages `assets/puzzles/puzzles.db` (500 puzzles indexed across 5 categories), step-by-step mate/move verification, solved-ID progress (`puzzles_progress.json`), and HTTPS host-verified CC0 Lichess puzzle importers with bounded decompression (`128 MiB`) and API read caps (`8 MiB`).
- **UCI Engines (`services/engine.py`):** Runs Stockfish 19, Fairy-Stockfish 14, and Rodent IV 0.33 as separate aggregate subprocesses confined within `ENGINE_DIR` (and `ENGINE_DIR/rodent-iv` for Rodent resources), using a 15s stall watchdog in `UciTransport._wait_ready()`.
- **Lichess (`services/lichess.py`, `ui/lichess_dialog.py`, `ui/lichess_controller.py`):** Supports browser OAuth2 PKCE (loopback state verified via `secrets.compare_digest()`) or personal tokens, Windows DPAPI (`CurrentUser`) token storage bound to `server_url`, `_SafeRedirectHandler` stripping `Authorization` headers across cross-origin redirects and blocking HTTPS downgrades, bounded NDJSON stream lines (`256 KiB`), Quick Pairing, Opponent Dossier + dockable chat, and fair-play lock disabling local engine play/evaluation during live games.
- **UI Safety:** Dynamic labels displaying external PGN/Lichess/engine text enforce `Qt.TextFormat.PlainText` to prevent unintended RichText/HTML parsing.

Network requests and engine searches execute on worker threads and marshal results cleanly back to the Qt main thread before mutating UI state.

## Tests and CI

The automated suite (`tests/`, 45 modules) verifies chess correctness, Hustler Mode rules/UCI interception, notation roundtrips, SQLite persistence, bookmarks, Game Review math, native binary compilation & dist audits, Lichess service/UI workflows, Puzzle Trainer behavior, and security hardening.

The GitHub Actions Windows CI workflow (`.github/workflows/windows-ci.yml`) runs on `windows-latest` with Python 3.13 across two jobs:

- **`test`:** Installs `requirements.txt`, compiles all Python packages (`compileall`), runs headless unit/security suites (110 tests), and runs `tests.test_lichess` + `tests.test_puzzles` + `tests.test_hustler_mode` under `QT_QPA_PLATFORM=offscreen` and `QT_OPENGL=software` (47 tests).
- **`engine-integration`:** Installs Stockfish and Fairy-Stockfish and executes live UCI integration suites (`tests.test_difficulty.DifficultyIntegrationTests`, `tests.test_engine_features.EngineIntegrationTests`, `tests.test_bookmark_ui.BookmarkEngineIntegrationTests`, and `tests.test_rodent`).

See [CONTRIBUTING.md](../CONTRIBUTING.md) for local test environment setup.

## Windows Native Build & Packaging

`tools/build_installer.ps1` orchestrates pre-build checks, native compilation, PyInstaller bundling, audits, frozen smoke verification, and Inno Setup packaging:

1. `tools/compile_native_modules.py --clean --optimize --obfuscate` stages AST-stripped sources (docstrings, `assert`, and dead `__debug__`/`False` branches removed in `build/native-modules-temp/`), compiles all **72** implementation modules under `otb_chess/` and `otb_chess_core/` with Cython 3.3.2 (`mNNN.c` opaque filenames, `__pyx_f[]` and `.py` path scrubbing, `auto_pickle=False`) and MSVC 2022 (`/O2 /Ob3 /Oi /Ot /GL /Zc:inline /guard:cf` + `/LTCG /OPT:REF /OPT:ICF=5 /DEBUG:NONE /PDBALTPATH:none /Brepro /DYNAMICBASE /HIGHENTROPYVA /NXCOMPAT /GUARD:CF`), and validates hardened `.pyd` outputs (zero host paths, zero PDB debug directory, strict `PyInit_*`-only exports).
2. `packaging/windows-folder.spec` bundles the PyInstaller `onedir` application (`optimize=2`, `-OO` frozen runtime, `OTB_REQUIRE_NATIVE=1`), keeping `PySide6` / `shiboken6` / Qt 6.11.2 DLLs dynamically linked for LGPLv3 compliance and excluding tests/tools/source code.
3. `tools/audit_dist.py` audits both `dist/OTBMaster3D/` and `OTBMaster3D.exe`'s `PYZ` archive for zero `.py`/`.pyc` proprietary source leaks or debug artifacts, and `tools/run_frozen_smoke.py` verifies frozen startup via `--smoke-test`.
4. `packaging/windows-installer.iss` (Inno Setup 6.4.3) creates `installer-output/OTBMaster3D-<version>-Setup.exe` with `main` and optional standalone GPLv3 `engines` components, requiring Microsoft Visual C++ x64 Redistributable `14.44.35211.0+`.

See [docs/windows-installer.md](windows-installer.md) for full build details.

## Further Reading

- [User guide](user-guide.md)
- [Commercial roadmap](commercial-release-roadmap.md)
- [Chess core architecture](chess_core_architecture.md) and [python-chess migration record](chess-backend-migration.md)
- [Bookmark model and storage](bookmarks.md) and [bookmark UI](bookmark-ui.md)
- [Windows installer build guide](windows-installer.md)
- [Changelog](../CHANGELOG.md)
- [Maintenance policy](MAINTENANCE.md)
