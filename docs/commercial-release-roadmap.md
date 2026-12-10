# Commercial & Closed-Source Release Roadmap

> Engineering handoff specification for transitioning OTBMaster3D from `GPL-3.0-only` (`v1.9.5`) to a closed-source, paid Windows product (`v2.0+`).
> This is an engineering and packaging specification, not legal advice. Review final EULA, LGPLv3 compliance, and bundled engine distribution with software licensing counsel prior to sale.

---

## 0. Branching & Repository Isolation Rules

1. **Keep `main` untouched for GPL `v1.9.x` releases:**
   - Only `main` exists today (`https://github.com/nork79/OTBMaster3D.git`, `GPL-3.0-only`).
   - All GPL `v1.0.0–v1.9.5` commits remain publicly redistributable under GPL-3.0 permanently.
2. **Branch & remote hygiene:**
   - **Stage 1 (open `python-chess` replacement):** If keeping the backend refactor open-source temporarily, work on `chore/replace-python-chess` branched from `main`.
   - **Stage 2+ (closed-source / licensing / Pro features):** Do **not** push proprietary code, licensing keys, or closed-source features to the public `nork79/OTBMaster3D` repository. Create a **separate private repository** (e.g., `commercial/2.0-dev` pushed only to a private remote) before changing `LICENSE` or adding monetization/obfuscation.
3. **Contributor IP check:** Verify that `nork79` owns copyright (or holds contributor assignments) for every file in the codebase prior to relicensing beyond GPL-3.0.

---

## 1. Milestone 1 — Remove `python-chess` (`chess==1.11.2`, GPL-3.0-or-later)

Production imports `chess` **only** inside `otb_chess/chess_backend/` (enforced by `tests/test_chess_backend.py::test_third_party_imports_stay_inside_boundary`). Execute the 4 stages below in order, keeping `tests/test_chess_backend.py` and the full desktop/UI suite green after each stage.

### Stage 1A — Replace `otb_chess/chess_backend/uci.py` (131 lines)
- **Goal:** Eliminate `import chess` and `import chess.engine` from `uci.py`.
- **Current public API to preserve:**
  - `Engine.open(command)` (Windows: pass `creationflags=subprocess.CREATE_NO_WINDOW`)
  - `Engine.strength_range() -> tuple[int, int] | None` (reads `UCI_Elo` min/max and presence of `UCI_LimitStrength`)
  - `Engine.configuration_snapshot() -> dict` (`{"name": ..., "uci_options": {...}}`)
  - `Engine.stop_search()` (thread-safe non-blocking `"stop\n"` write to engine stdin)
  - `Engine.restore_options(options: dict)` (validate option existence, check `PersonalityFile`/`WeightsFile`/`EvalFile` path existence, parse/verify types, track `practice_skill` from `Skill Level` & `UCI_LimitStrength`)
  - `Engine.configure_strength(elo=None)` (`UCI_LimitStrength`, `Skill Level`, `UCI_Elo`)
  - `Engine.play(history: History, seconds=0.12, style="Balanced") -> EngineResult`
    - *Note:* `style_preference(board, move, style)` currently uses `board.gives_check(move)` and `board.is_capture(move)`. Move check/capture classification either into an owned helper on `ChessPosition` or inspect `rules` / UCI `"info"` flags rather than `_chess.Board`.
  - `Engine.analyse(history: History, seconds=0.25) -> EngineEvaluation`
  - `Engine.analyse_variations(history: History, *, seconds=1.0, depth=20, multipv=3, threads=1, hash_mb=64) -> tuple[EngineEvaluation, ...]`
  - `Engine.quit()`
- **Implementation design:**
  - Direct `subprocess.Popen(..., stdin=PIPE, stdout=PIPE, stderr=DEVNULL, text=True, bufsize=1)` + background reader thread parsing UCI handshake (`id name`, `option name ... type ... default ... min ... max ... var ...`, `uciok`, `readyok`), `info depth ... seldepth ... multipv ... score cp|mate ... nodes ... nps ... pv ...`, and `bestmove <uci> [ponder <uci>]`.
  - Send `position fen <history.root_fen> moves <uci...>` directly from `history` (`Engine.open` no longer needs `_chess.Board` to validate/replay moves if `history.moves` are valid `otb_chess_core.Move` objects).
  - Return `EngineScore`, `EngineEvaluation`, and `EngineResult` using `otb_chess_core.Move`.
  - Normalize `score` to **White's perspective** (UCI reports side-to-move POV; flip sign when `board_turn == BLACK`, derived from the active turn in `history` or `history.final_fen.split()[1] == 'b'`).
- **Verification:** `tests.test_engine_features`, `tests.test_difficulty`, `tests.test_position_evaluation`, and `tests.test_desktop_ui` (with live Stockfish / Fairy-Stockfish / Rodent IV).

### Stage 1B — Replace `otb_chess/chess_backend/books.py` (5 lines)
- **Goal:** Eliminate `from chess.polyglot import open_reader`.
- **Current contract:** Expose `open_reader(path)` as a context manager whose `.choice(board)` (or `.weighted_choice(board)` / `.find_all(board)`) returns an entry with `.move` (`Move(from_square, to_square, promotion)`) and `.weight`.
- **Implementation design:**
  - Implement standard Polyglot `.bin` reader (`>QHHI` / 16-byte big-endian records: `key: uint64`, `raw_move: uint16`, `weight: uint16`, `learn: uint32`) with binary search over sorted `key` entries.
  - Implement exact Polyglot Zobrist 64-bit key computation using the published Polyglot Random64 table (781 constants: `12 * 64` piece-squares + `4` castling + `8` en-passant files + `1` turn). Note Polyglot EP hash quirk: EP file key is hashed **only** when a pseudo-legal/legal pawn capture onto the EP square exists.
  - Decode Polyglot 16-bit move encoding (`to_file + 8*to_rank`, `from_file + 8*from_rank`, promotion `1..4 -> N,B,R,Q`) and map Polyglot castling (`e1h1 -> e1g1`, `e1a1 -> e1c1`, `e8h8 -> e8g8`, `e8a8 -> e8c8`).
- **Verification:** Add golden hash/move unit tests against `books/lichess-e4.bin` and `otb_chess/services/personalities.py` (`test_desktop_ui` Rodent IV + book tests).

### Stage 1C — Replace `otb_chess/chess_backend/notation.py` (126 lines)
- **Goal:** Eliminate `import chess` and `import chess.pgn`.
- **Current public API to preserve:**
  - `MAX_PGN_BYTES = 10 * 1024 * 1024`, `MAX_PGN_GAMES = 500`
  - `read_pgn(text, *, max_games=MAX_PGN_GAMES) -> list[Document]`
    - Preserve headers (`dict`), `History(root_fen, moves, final_fen)`, `annotated_pgn` (normalized PGN string), UTF-8 BOM stripping, `FEN`/`SetUp` root boards, nested `(...)` variations, `{...}` comments, `$n` NAGs, `[%clk ...]` annotations, and strict validation errors on illegal moves or invalid root positions.
  - `export_pgn(history: History, original: Document | None = None, result=None) -> str`
    - When `original` matches `(root_fen, moves)`, preserve original annotations/variations while refreshing headers + `Result`. Otherwise serialize `history` cleanly with headers (`Event`, `Site`, `Date`, `Round`, `White`, `Black`, `Result`, plus `FEN`/`SetUp` for non-standard roots).
  - `san(fen: str, move: Move) -> str`
    - Standard SAN disambiguation (file, rank, or both), captures (`x`, pawn file prefix), promotions (`=Q`), castling (`O-O`, `O-O-O`), `+` check, `#` checkmate.
  - `extract_ply_clocks(document: Document | None) -> list[tuple[float, float]]`
    - Parse `[%clk HH:MM:SS(.d)]` comments along mainline plies + `TimeControl` header fallback.
- **Implementation design:** Build a clean recursive-descent PGN lexer/parser operating against the `rules` board interface (no regex backtracking on nested parentheses; reuse linear depth-tracking style).
- **Verification:** `tests.test_documents`, `tests.test_notation_boundary`, `tests.test_pgn_details`, `tests.test_security_hardening`, `tests.test_lichess`.

### Stage 1D — Replace `otb_chess/chess_backend/rules.py` & Remove `chess==1.11.2`
- **Goal:** Switch production rules from `chess.Board/Move/Piece` to the MIT-licensed `otb_chess_core` (backed by `cozy-chess-py==0.1.1`) and remove `chess==1.11.2` from `requirements.txt` and `.venv-test`.
- **Gap analysis (`otb_chess_core` vs current `python-chess` callers):**
  Audit every caller of `otb_chess.chess_backend.rules` (`board.attackers`, `board.is_attacked_by`, `board.legal_moves` iteration vs `.count()`, `board.peek()`, `board.turn`, `board.move_stack`, `board.copy(stack=False)`, `board.root()`, `board.fen(en_passant='fen')`, `board.is_fifty_moves()`, `board.is_repetition(3)`, `board.push_uci()`, `board.san()`, `board.parse_uci()`, `board.is_valid()`, `board.remove_piece_at()`, `ChessPosition` methods in `position.py`).
  - Either add the missing methods/properties cleanly to `otb_chess_core.Board` (repetition tracking across position hashes, `legal_moves` iterable proxy supporting both `in` and `.count()`, `peek()`, `san()`/`parse_uci()`/`push_uci()`, `attackers(color, sq)`, `is_attacked_by(color, sq)`, `is_fifty_moves()`, `is_repetition(count=3)`, `fen(en_passant=...)`) **or** migrate remaining legacy callers in `core/`, `graphics/`, and `ui/` onto `ChessPosition`!
- **Final Stage 1 gate:**
  1. Remove `chess==1.11.2` from `requirements.txt`.
  2. Create a fresh Python 3.13 venv **without** `python-chess` installed.
  3. Run the entire test suite (`test_chess_backend`, `test_otb_chess_core`, `test_documents`, `test_desktop_ui`, `test_engine_analysis_ui`, `test_lichess`, `test_puzzles`, `test_bookmark_ui`, `test_move_classification`, `test_security_hardening`) and confirm 100% pass.

---

## 2. Milestone 2 — Third-Party Licensing, Notices & Installer Cleanup

1. **Bundled Engines (`engines/`) — Selected: Option B (Implemented):**
   - Stockfish 19, Fairy-Stockfish 14, and Rodent IV 0.33 are **GPLv3** standalone binaries (`subprocess`, not linked).
   - **Selected Option B:** Bundled as clearly separated standalone aggregate components in `engines/` (and as an independent optional Inno Setup `[Components]` entry `engines`), governed separately from the proprietary OTBMaster3D EULA:
     - `engines/GPL_ENGINES_NOTICE.md` documents GPLv3 Section 5 aggregate separation and GPLv3 Section 6 corresponding source paths/URLs/SHA-256 checksums for all three engines (surfaced offline in `Help > Open Source Licences`).
     - Notice mirrors retained in `licenses/Stockfish/`, `licenses/Fairy-Stockfish/`, and `licenses/Rodent-IV/`.
     - Unified build/staging verification gate `tools/verify_bundled_engines.py` wired into `packaging/windows-folder.spec` and `tools/prepare_installer_payload.py`.
2. **LGPLv3 Compliance for PySide6 / Qt 6 / Shiboken6 — Implemented (EULA clause wired in 2.3)** *(unless purchasing a Qt Commercial licence)*:
   - Kept PyInstaller `onedir` dynamic deployment (`packaging/windows-folder.spec`) with Qt DLLs/plugins/`.pyd` external to the app executable (enforced by `tests/test_lgpl_bom_compliance.py`).
   - Updated `tools/audit_dependencies.py` and regenerated `third_party_bom.json`, `THIRD_PARTY_NOTICES.md`, `THIRD_PARTY_LICENSES.md`, and `licenses/` for Python 3.13.12 without `python-chess` (covering `cozy-chess-py` MIT, PySide6/Shiboken6/Qt 6.11.2 LGPLv3, Pillow, PyOpenGL, GLFW, OpenJPEG, artwork, and the 3 standalone GPLv3 aggregate engines).
   - Updated `docs/licensing/BUILD_AND_REPLACE.md` for Python 3.13 / Qt 6.11.2 / PySide6 / Shiboken6 wheel versions and replacement instructions (and removed obsolete `python-chess`).
   - Documented the LGPLv3 Section 4(a) reverse-engineering carve-out for debugging user-modified LGPLv3 libraries (to be included verbatim in `EULA.txt` in Milestone 2.3).
3. **Remove GPL Open-Source Packaging Artifacts — Implemented:**
   - Replaced root `LICENSE` (GPL-3.0) with commercial EULA (`EULA.txt`, including LGPLv3 Section 4(a) debugging reverse-engineering carve-out and standalone GPLv3 aggregate engine carve-out) and updated `COPYRIGHT.md`, `otb_chess/__init__.py`, `otb_chess_core/__init__.py`, and `packaging/version-info.txt`.
   - Removed `SOURCE_ACCESS.md` and `source/OTBMaster3D-source.zip` generation/packaging from `packaging/windows-folder.spec`, `packaging/windows-installer.iss`, and `tools/prepare_installer_payload.py`.
   - Rewrote [otb_chess/ui/licenses_dialog.py](file:///c:/Users/norch/Documents/Code/otb_3d_chess_py314_v7_2/otb_chess/ui/licenses_dialog.py): updated `Help > About` with proprietary copyright, licence status placeholder (ready for Milestone 4), EULA/Open Source Licences/GPLv3 Engine Notices buttons while keeping `Help > Open Source Licences` displaying all LGPL/MIT/CC0/GPLv3-engine notices.

---

## 3. Milestone 3 — Code Protection (Closing the Source)

PyInstaller's default `PYZ` bundles easily reversible `.pyc` files. Before distributing a paid binary:
1. **Native compilation with Cython + MSVC 2022 — Implemented (3.1):**
   - `tools/compile_native_modules.py` compiles all 67 implementation modules under `otb_chess/` and `otb_chess_core/` into native x64 `.pyd` extension modules using Cython 3.3.2 (`docstrings=False`, `emit_code_comments=False`, `emit_linenums=False`) and MSVC 2022 (`/O2 /MD /DNDEBUG /DEBUG:NONE`), leaving only thin `__init__.py` / `__main__.py` package markers.
   - `packaging/windows-folder.spec` verifies `build/native-modules/native-manifest.json` (fail-closed when `OTB_REQUIRE_NATIVE=1`), removes all compiled module names from `a.pure` (`PYZ`), packages the `.pyd` files as `EXTENSION` entries, rejects `.pdb` debug symbols, and keeps `PySide6` / `shiboken6` / Qt 6.11.2 external for LGPLv3 dynamic replacement.
   - `tools/build_installer.ps1` runs `tools/compile_native_modules.py --clean` before PyInstaller with `OTB_REQUIRE_NATIVE=1`; build-only tools are pinned in `requirements-build.txt` and verified by `tests/test_native_compilation.py`.
2. **Strip non-runtime files & audit `dist/` — Implemented (3.2):**
   - `packaging/windows-folder.spec` excludes `tests`, `tools`, `Cython`, `pytest`, and `chess` from `Analysis`/`PYZ` and fails closed on any non-runtime directories (`tests/`, `tools/`, `docs/`, `.git/`, `source/`, `__pycache__/`) or debug/build artifacts (`.pdb`, `.ilk`, `.exp`, `.lib`, `.map`, `.pxd`, `.pyx`, `.pyc`, `.pyo`, `.pyi`).
   - `packaging/windows-installer.iss` adds defensive `Excludes:` guards against debug symbols and non-runtime directories; `tools/prepare_installer_payload.py` strips obsolete/non-runtime paths and omits raw local `working_tree_status` file paths from `build-info.json`.
   - `tools/audit_dist.py` (wired into `tools/build_installer.ps1` before Inno Setup and tested by `tests/test_dist_audit.py`) audits both the `dist/OTBMaster3D/` filesystem and `OTBMaster3D.exe`'s embedded `PYZ` archive to enforce zero proprietary `.py`/`.pyc` leaks, zero non-runtime/debug leaks, external LGPLv3 `PySide6`/`shiboken6`, valid native x64 `.pyd` modules, external CRT compliance, and standalone GPLv3 engine verification.
3. **Verify frozen execution — Implemented (3.3; clean-VM test deferred to manual release QA):**
   - Extended `otb_chess/packaging_smoke.py` (`--smoke-test`) to verify `%LOCALAPPDATA%\OTBMaster3D` isolation, 3D & 2D OpenGL framebuffers, commercial `EULA.txt` & `engines/GPL_ENGINES_NOTICE.md`, all 3 standalone GPLv3 engines (Stockfish 19, Fairy-Stockfish 14, Rodent IV), opening books, PGN roundtrip, puzzles DB + progress store, bookmarks persistence, offline Lichess PKCE + Windows DPAPI roundtrip, `waveOut` audio, native `.pyd` provenance, and external LGPLv3 `PySide6`/`shiboken6` module loading.
   - Added `tools/run_frozen_smoke.py` (wired into `tools/build_installer.ps1` before Inno Setup) and `tests/test_frozen_smoke.py`. Clean-VM / no-dev-tools installer QA remains manual prior to public release.

---

## 4. Milestone 4 — Monetization, Licence Activation & Commercial Ops

Recommended positioning based on market economics: **Freemium or Free Trial + \$15–\$25 Pro Unlock** (e.g., Free local 3D/2D OTB play + puzzles; Paid Pro unlocks MultiPV=2 post-game review, Evaluation Graph, Move Variations, Rodent IV personalities, custom themes/backgrounds).

1. **Payment / Merchant of Record (MoR):**
   - Use **Paddle** or **Lemon Squeezy** (handles global VAT/GST/sales tax, invoicing, refunds, webhooks, and licence key issuance) — or **Microsoft Store** (`StoreContext` entitlement APIs) if targeting Store distribution.
2. **Licence Entitlement Module (`otb_chess/services/licensing.py`):**
   - **Signed offline-verifiable keys (Ed25519)** or **machine-bound HTTPS activation** with a cached signed entitlement token stored via `WindowsDPAPIProtector` (already implemented in `otb_chess/services/lichess.py`—extract a shared DPAPI helper so both Lichess auth and licence state reuse it).
   - Support an offline grace window so paying users can play/analyse without an active internet connection.
   - Gate selected Pro features cleanly behind `LicenseManager.is_pro()` + add `Help > Activate / Manage Licence…` dialog.
3. **Windows Authenticode Code Signing:**
   - Sign both `OTBMaster3D.exe` and `OTBMaster3D-<ver>-Setup.exe` (e.g., via Azure Trusted Signing or an EV/OV Authenticode certificate + timestamp server) inside `tools/build_installer.ps1` so Windows SmartScreen does not block paid downloads.
4. **Legal & Ops Checklist:**
   - Publish hosted **EULA / Terms of Service** and **Privacy Policy** (covering payment webhooks, licence telemetry if any, and Lichess OAuth client usage).
   - Add an in-app update check (`Help > Check for Updates…`) pointing to your commercial download/release endpoint.
