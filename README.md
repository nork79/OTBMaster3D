# OTBMaster3D

**A Windows 3D & 2D Desktop Chess Studio** — built with **Python 3.13**, **PySide6 (Qt 6)**, **OpenGL 2.1**, **Stockfish 19 / Fairy-Stockfish 14 / Rodent IV**, **SQLite**, and a **clean-room, zero-`python-chess` rules engine** compiled to **73 native x64 `.pyd` binaries via Cython & MSVC `/LTCG`**.

[![Windows x64](https://img.shields.io/badge/Platform-Windows%20x64-0078D4?style=flat-square&logo=windows)](https://github.com/nork79/OTBMaster3D/releases/tag/v2.4.4)
[![Release v2.4.4](https://img.shields.io/badge/Release-v2.4.4-2ea44f?style=flat-square)](https://github.com/nork79/OTBMaster3D/releases/tag/v2.4.4)
[![Windows CI](https://img.shields.io/badge/Windows%20CI-passing-2ea44f?style=flat-square)](https://github.com/nork79/OTBMaster3D/actions/workflows/windows-ci.yml)
[![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white)](#developer-quick-start)
[![PySide6 Qt6](https://img.shields.io/badge/UI-PySide6%20%2F%20Qt%206.11-41CD52?style=flat-square&logo=qt&logoColor=white)](#architecture--engineering-highlights)
[![Cython Native](https://img.shields.io/badge/Native-73%20Cython%20%2B%20MSVC%20LTCG%20.pyd-f59e0b?style=flat-square)](#architecture--engineering-highlights)

[Feature Tour](#feature-tour) ·
[Download & Install (v2.4.4)](#download--install) ·
[Architecture & Engineering](#architecture--engineering-highlights) ·
[Developer Quick Start](#developer-quick-start) ·
[Licensing & Docs](#licensing--documentation)

![OTBMaster3D v2.4.4 3D Studio Workspace with DGT Clocks, Evaluation Bar, and Move List](docs/images/01-hero-3d-studio.png)

---

## Feature Tour

Whether you want an over-the-board 3D feel, focused 2D analysis, post-game coaching, or live Lichess competition, everything lives inside one responsive desktop studio.

### 1. 3D & 2D Chess Studio, DGT Clocks & Custom Themes
- **Switch seamlessly between 3D OpenGL & flat 2D boards** (`[2D | 3D]` header toggle) with multiple wood/marble materials, Staunton/Sci-Fi 3D sets, 2D vector pieces, **OTBMaster Studio** dark checkered backdrop, custom camera orbit/zoom, and **Blindfold Training Modes** (Blindfold, Half-Blindfold, Pawns/Pieces only, Remove Squares).
- **DGT-style dual square clocks** display player names, historical PGN/Lichess Elo ratings (`Name (Elo)`), or two-line engine & difficulty badges (`Stockfish · IM Level · 2400`).
- **Switch Sides & Auto-Flip (`⇄`):** Automatically rotates or orients the board to place the human player at the bottom in both 3D and 2D modes.

---

### 2. Chess.com-Grade Post-Game Review & Elo-Free Game Rating

![Post-Game Review Tab with Circular Accuracy Rings, Elo-Free Performance Ratings, and Phase Breakdown](docs/images/02-game-review.png)

- **Two-pass Stockfish 19 analysis** evaluates every move in reverse ply order (`Pass 1` fast transposition-table warm-up + `Pass 2` `depth=20, MultiPV=3` refinement on top turning points) with live progressive UI updates.
- **Strictly Elo-free & Time-Control-free Game Rating & Accuracy %:** Predicts FIDE/OTB-scale performance ratings strictly from own-side board play using a zero-dependency two-stage pure-Python gradient-boosted tree ensemble (`120` Stage-1 pure-play trees trained on `25,686` Rapid/Classical/official FIDE OTB player-games + `35` Stage-2 `MultiPV=2` sharpness residual trees calibrated on `2,030` local Stockfish 19 parity games) — **never** anchored to player Elo, opponent Elo, or time control.
- **Rich move classification badges:** Identifies **Brilliant (`!!`)**, **Great (`!`)**, **Best (`★`)**, **Book (`Bk`)**, **Inaccuracy (`?!`)**, **Mistake (`?`)**, **Miss (`✖`)**, and **Blunder (`??`)** with transposition-safe Polyglot opening-book detection, Phase Accuracy bars (**Opening / Middlegame / Endgame**), ACPL comparison, and one-click **`Next key moment →`** jumping.

---

### 3. Stockfish 19 MultiPV Analysis & Right-Drag Board Arrows

![Stockfish 19 MultiPV Analysis Tab with Fix Orientation Padlock and Yellow Board Arrows](docs/images/03-engine-multipv-arrows.png)

- **Docked Engine tab (`Moves | Engine | Graph | Review`)** displays interactive `MultiPV` engine lines and top candidate moves; click any move in a variation to preview and play exploratory sidelines directly on the board without mutating game history.
- **Inline Engine Settings (`⚙`)** tune MultiPV count, depth, search time, threads, and hash MB on the fly, alongside idle auto-shutdown to keep CPU usage at zero when not analysing.
- **Fix Orientation & Study Arrows:** Lock the 3D camera (`🔒`) and **right-drag on squares** to draw yellow tactical arrows (re-drag to toggle off; left-click any empty square to clear all arrows).

---

### 4. 2D Study Mode & Clickable Evaluation Graph

![2D Study Board Mode paired with Clickable Area-Filled Stockfish Evaluation Graph](docs/images/04-eval-graph-2d.png)

- Switch to crisp **2D Study mode** paired with an **area-filled interactive Evaluation Graph** plotting every ply from move 1 to the end of the game.
- Click any point on the chart to jump immediately to that critical moment on the board, backed by the vertical **Evaluation Bar** (automatically hidden during live Lichess games for fair-play compliance).

---

### 5. Unified SQLite Game History Archive (`Ctrl+H`)

![Unified Tabbed SQLite Game History Dialog with Favorites, Filters, and Accuracy Columns](docs/images/05-game-history.png)

- **Local SQLite database (`games_history.db`)** automatically archives completed engine and local games alongside imported/pasted PGNs (`File > Paste PGN…`) and synced Lichess games.
- Dedicated **`All Games | ★ Favorites | Engine Games | Saved PGNs | Lichess`** tabs, instant player/opening search, persistent **Result / Source / Speed** dropdown filters, star toggles, stored White/Black accuracy percentages, and one-click **`Open in Review`** or **`Load on Board`**.

---

### 6. Master-Detail Position Bookmarks Studio

![Master-Detail Bookmarks Studio with Nested Folders, Live 2D Preview, Tags, and Study Notes](docs/images/06-bookmarks-studio.png)

- Two-pane **Bookmarks Studio** (`Bookmarks > Manage Bookmarks…`) with nested folders, segmented filter pills (**All / ★ Starred / Openings / Endgames / Tactics**), live 2D `MiniChessBoardWidget` position thumbnail, ECO/turn/clock badges, one-click **`Copy FEN`**, and auto-saving **Study Notes**.

---

### 7. Lichess Live Play, Opponent Dossier & Dockable Chat

![Live Lichess Match with Green Status Pill, Docked Opponent Dossier, Streaks, and Game Chat](docs/images/07-lichess-dossier.png)

- Sign in securely via **browser OAuth2 PKCE** or personal access token (encrypted at rest on Windows with **DPAPI `CurrentUser`**).
- Issue **Quick Pairing** seeks, direct player/bot challenges (Bullet, Blitz, Rapid, Classical), and review past Lichess games.
- During live human games, the **header pill lights green (`Live · User`)** and opens a **dockable, collapsible Opponent Dossier & Chat** showing opponent title (`GM`/`IM`/`FM`), avatar/flag, live ratings across pools, current win streak, peak rating, recent `W/D/L` form dots, quick-chat buttons, and **Fair Play Lock** (engine assistance and evaluation bars strictly disabled).

### More Included Features
- **Offline Puzzle Trainer (`Puzzles > Puzzle Trainer…`, `Ctrl+Shift+P`):** 500 verified tactical puzzles stored in SQLite (`assets/puzzles/puzzles.db`) across **Mate in 1**, **Mate in 2**, **Mate in 3**, **Combinations & Exchanges**, and **Endgame Studies**, plus `.csv` / `.zst` Lichess puzzle database importers.
- **20+ Engine Difficulty Presets + Personalities:** Play **Fairy-Stockfish 14** (`500`–`1500`), **Stockfish 19** (`1600`–`Super GM Full Strength`), or **Rodent IV 0.33** personality opponents (Tal, Petrosian, Fisher, etc.).
- **Experimental Hustler Mode (`Game > Hustler Mode (Experimental)`):** Play street-chess rules where check sounds and non-mate check indicators are hidden, kings can step into attacked squares (outside strict castling), and capturing the opponent's king ends the game immediately — with Checkmate, standard Stalemate, `[Variant "Hustler"]` PGN export, and full engine support via pre-UCI king-capture interception.
- **8 Sound Profiles & Per-Ply Clock Replay:** Crisp audio cues and full `[%clk]` historical clock playback during PGN/Lichess review.

---

## Architecture & Engineering Highlights

> Built as a commercial-grade Windows desktop engineering project emphasizing **clean architecture, zero third-party rules lock-in, adversarial security hardening, deterministic testing, and native binary optimization**.

### Codebase & Build Metrics

| Metric | Measured Value |
| --- | --- |
| Production codebase (`main.py`, `otb_chess/`, `otb_chess_core/`) | **83 modules · 28,119 LOC** |
| Automated test suite (`tests/`) | **45 test modules · 14,085 LOC** |
| Build, compilation, audit & verification tooling (`tools/`) | **33 scripts · 3,618 LOC** |
| Compiled native x64 `.pyd` extensions (`v2.4.4`) | **73 native binaries** (Cython 3.3.2 + MSVC 2022 `/LTCG` + CFG) |
| `python-chess` runtime dependency | **0** (100% replaced by clean-room owned backend) |
| Bundled engines (standalone GPLv3 aggregate binaries) | **Stockfish 19**, **Fairy-Stockfish 14**, **Rodent IV 0.33** |
| CI Pipeline (`GitHub Actions windows-latest`) | Headless Core/Security (110 tests) + Offscreen Qt/Hustler UI (47 tests) + Live UCI Engines |

### System Architecture

```mermaid
flowchart TD
    UI["otb_chess/ui — PySide6 Desktop Shell & Mixin Controllers<br/>(MainWindow, GameActions, AnalysisController, LichessController, Dialogs)"]
    Core["otb_chess/core — Domain State & Review Engine<br/>(Chess3D, Evaluation, MoveClassification, Pure-Performance GameSummary)"]
    Gfx["otb_chess/graphics — 3D OpenGL 2.1 & 2D Vector Rendering<br/>(BoardWidget, Piece Meshes, Shaders/Materials, Arrows & Pick Buffer)"]
    Svc["otb_chess/services — Persistence, UCI & Network Workers<br/>(EngineManager, GameReviewEvaluator, SQLite GameHistory & Puzzles, Bookmarks, Lichess PKCE + DPAPI)"]
    Backend["otb_chess/chess_backend — Owned Clean-Room Chess Layer<br/>(rules, SAN/PGN notation + [%clk], Polyglot .bin books, standalone UCI transport)"]
    MitCore["otb_chess_core — MIT Bitboard Rules Adapter<br/>(cozy-chess-py)"]
    Native["Cython 3.3.2 + MSVC 2022 (/O2 /GL /LTCG)<br/>73 Compiled x64 .pyd Modules -> PyInstaller onedir + Inno Setup"]

    UI --> Core
    UI --> Gfx
    UI --> Svc
    Core --> Backend
    Svc --> Backend
    Backend --> MitCore
    Core -.-> Native
    Svc -.-> Native
    Gfx -.-> Native
    UI -.-> Native
    Backend -.-> Native
```

### Four Technical Deep-Dives

1. **Clean-Room Chess Backend (`otb_chess/chess_backend/` + `otb_chess_core/`)**
   - Eliminated `python-chess` across the entire runtime and packaging tree (enforced by automated AST/import boundary tests in `tests/test_chess_backend.py`).
   - Built an application-owned SAN/PGN lexer, recursive variation parser/serializer, `[%clk]` extractor, Polyglot Zobrist book reader/hasher (`books/lichess-{all,e4,d4}.bin`), and thread-safe UCI subprocess transport (`uci.py`) over bitboard legal-move generation (`cozy-chess-py`), enforcing automatic checkmate, stalemate, insufficient material, 50-move rule, and threefold-repetition endings (with checkmate taking precedence).

2. **Two-Pass Stockfish 19 Game Review & Tier-2 Elo-Free Game Rating (`core/game_summary.py`, `core/_rating_model.py`, `core/move_classification.py`)**
   - Uses reverse-order TT-warmed two-pass analysis (`Pass 1: depth=16`, `Pass 2: depth=20, MultiPV=3` on key inflection plies) with atomic MultiPV cache isolation (`_stockfish_best_moves` / `_stockfish_second_scores`).
   - Classifies sacrifices (`!!`) and forced/critical moves (`!`) using Static Exchange Evaluation (`SEE`), mutual-tension & cascading hanging-piece anti-false-positive filters, and trapped-piece desperado guards.
   - Computes **Game Rating** strictly from own-side board play (zero Elo, zero Time Control) via a compiled pure-Python two-stage tree ensemble (`40` pure-play accuracy/quantile/phase/tension features + `12` `MultiPV=2` sharpness/difficulty features), reducing 5-fold CV error on local Stockfish 19 parity games from `330.9` → `241.7` MAE (`R² 0.623` → `0.799`, `Spearman ρ 0.895`) and official FIDE OTB error from `268.2` → `206.3` MAE across all 13 rating bands (`400`–`3000`).

3. **Adversarial Security Hardening (`v2.4.2`, verified by `tests/test_security_hardening.py`)**
   - **Credential binding:** Lichess tokens are encrypted via Windows DPAPI (`CurrentUser` scope) in a JSON envelope binding `server_url` inside the ciphertext so outer tampering fails closed.
   - **Process & path confinement:** External UCI engine paths, UNC/device paths (`\\server\share`, `\\.\`), and Rodent IV personality/book paths are confined under `ENGINE_DIR` and `ENGINE_DIR/rodent-iv` prior to spawn.
   - **HTTP & stream safety:** OAuth2 PKCE loopback listener survives stray browser probes (`/favicon.ico`) and validates `state` with `secrets.compare_digest()`; `_SafeRedirectHandler` strips `Authorization` headers across cross-origin redirects, blocks HTTPS-to-HTTP downgrades, enforces trusted hosts / non-`.svg` checks; stream readers cap NDJSON line size (`256 KiB`), `.zst` decompression (`128 MiB`), HuggingFace API reads (`8 MiB`), PGN imports, and background images (`32 MP`).
   - **UI & build hygiene:** `Qt.TextFormat.PlainText` enforced on dynamic labels populated by external strings; Zip-Slip path traversal guards in build scripts; 15s stall watchdog timer in `UciTransport._wait_ready()`.

4. **Native Compilation, Performance & Commercial Packaging (`v2.4.4`, `tools/compile_native_modules.py`)**
   - Pre-compilation AST pipeline strips docstrings, `assert` statements, and dead `__debug__`/`False` branches in an isolated staging area (`build/native-modules-temp/`) without altering source files.
   - Compiles all 73 modules via Cython 3.3.2 into opaque `mNNN.c` units with `__pyx_f[]` and `.py` literal path scrubbing, plus fast-call/dict-version/GIL macros and strict compiler optimizations (`nonecheck=False`, `initializedcheck=False`, `embedsignature=False`, `auto_pickle=False`, method-call unpacking, switch-table generation).
   - Links native `.pyd` extensions and GLFW 3.4 with MSVC 2022 `/O2 /Ob3 /Oi /Ot /GL /Zc:inline /guard:cf` + `/LTCG /OPT:REF /OPT:ICF=5 /DEBUG:NONE /PDBALTPATH:none /Brepro /DYNAMICBASE /HIGHENTROPYVA /NXCOMPAT /GUARD:CF`, bundles PyInstaller with `optimize=2` (`-OO` runtime), and verifies every binary via `_check_pyd_hardening` (host paths, debug directories, export tables), `tools/audit_dist.py`, and `tools/run_frozen_smoke.py`.

---

## Download & Install

### Windows x64 Installer (Recommended for Players)
- **Download:** [`OTBMaster3D-2.4.4-Setup.exe`](https://github.com/nork79/OTBMaster3D/releases/tag/v2.4.4) (`192.10 MB`)
- **SHA-256:** `9D850DD2EE344AD4870D7F9AEE833053C01AD81B4953A6DDB6896B9EFAC7B38E`
- **Requirements:** Windows 10 or later (x64), GPU driver supporting OpenGL 2.1+, and Microsoft Visual C++ x64 Redistributable `14.44.35211.0+` (the installer checks automatically).
- Includes an optional **Standalone GPLv3 Chess Engines** component (Stockfish 19, Fairy-Stockfish 14, Rodent IV 0.33).

---

## Developer Quick Start

### Run from Source (Windows x64, Python 3.13)

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Optional engine installation into a source checkout:

```powershell
.\.venv\Scripts\python.exe tools/install_stockfish.py
.\.venv\Scripts\python.exe tools/install_fairy_stockfish.py
```

### Run Verification Suites & Compliance Audits

```powershell
# 1. Full test environment setup (Python 3.13, excludes python-chess)
powershell -NoProfile -File tools/setup_test_env.ps1 -Python C:\path\to\Python313\python.exe

# 2. Core, UI, Lichess, Puzzles & Security Hardening suites
.\.venv-test\Scripts\python.exe -m unittest discover -s tests -v

# 3. Packaging, Dependency & Engine Checksum Audits
.\.venv-test\Scripts\python.exe tools/audit_dependencies.py
.\.venv-test\Scripts\python.exe tools/verify_bundled_engines.py
```

### Build Native Commercial Installer

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\build_installer.ps1 -Version 2.4.4
```

---

## Licensing & Documentation

| Area | Details |
| --- | --- |
| **Application (`commercial/2.0-dev`)** | Proprietary commercial software governed by [EULA.txt](EULA.txt) and [COPYRIGHT.md](COPYRIGHT.md) (legacy open-source releases `v1.0.0`–`v1.9.5` remain on public `main` under `GPL-3.0-only`). |
| **Qt / PySide6 (`6.11.2`)** | Dynamically linked (`onedir`) under `LGPL-3.0-only`; see [licenses/Qt/LGPL-3.0.txt](licenses/Qt/LGPL-3.0.txt) and [docs/licensing/BUILD_AND_REPLACE.md](docs/licensing/BUILD_AND_REPLACE.md). |
| **Bundled Chess Engines (`engines/`)** | Stockfish 19, Fairy-Stockfish 14, and Rodent IV 0.33 are separate standalone GPLv3 aggregate executables; see [engines/GPL_ENGINES_NOTICE.md](engines/GPL_ENGINES_NOTICE.md). |
| **Documentation** | [User Guide](docs/user-guide.md) · [Engineering Overview](docs/engineering.md) · [Commercial Roadmap](docs/commercial-release-roadmap.md) · [Third-Party Licences](THIRD_PARTY_LICENSES.md) · [BOM](third_party_bom.json) · [Changelog](CHANGELOG.md) |
