# Changelog

## 2.4.5 - 2026-12-26

- **Unified New Game Dialog (`ui/new_game_dialog.py`, `ui/game_controller.py`, `ui/lichess_dialog.py`)**:
  - Replaced the old New Game prompt (`Ctrl+N`) with a resizable/maximizable two-tab **Engine** and **Lichess** launcher featuring per-engine Elo sliders (full-strength cap plus remembered ratings per engine family), Rodent IV personality & opening book controls, time control/clock mode setup, a rated-game toggle, and a custom-painted `ThemedCheckBox` ensuring a crisp high-contrast tick across all Qt styles (`Windows`, `windowsvista`, `windows11`, `Fusion`) and themes.
  - Extracted the bot profile & Lichess assets panel from `LichessChallengeDialog` into a reusable theme-aware `LichessBotDetailsPane` and integrated it side-by-side into the **New Game -> Lichess** tab, displaying sorted online bots, speed-icon ratings, total games W/D/L, bio, external links, and downloaded avatar/flair/flag assets when selecting or typing a bot username.
- **Volatile Local Elo & Rated Play (`services/local_elo.py`, `core/game.py`, `ui/desktop_ui.py`, `ui/desktop_widgets.py`, `ui/analysis_controller.py`, `ui/settings_dialogs.py`)**:
  - Added a per-category (`Bullet`, `Blitz`, `Rapid`, `Classical`) volatile local Elo rating system (`K = 50` scaling linearly past a 200 Elo gap) persisted in `config.json`.
  - Added **`Game > Rated Play`** enforcing a fair-play lock (disables engine analysis, eval bar, Hustler Mode, takebacks, position setup, and free analysis) with move-1 abort protection (resigning before Black replies aborts with no Elo change).
  - Added the non-clickable top-left Elo HUD (`View > Show local Elo`) showing category ratings and latest deltas across all 12 themes.
- **Lichess Elo HUD Switching (`services/local_elo.py`, `ui/desktop_widgets.py`, `core/documents.py`, `ui/lichess_controller.py`, `ui/game_history_dialog.py`, `ui/document_actions.py`)**:
  - Automatically switches the top-left HUD to the player's Lichess Elo numbers (with `"Lichess Elo"` header, `"—"` for unplayed pools, and post-game rating deltas) whenever playing a live/finished Lichess game or observing a historical Lichess game (including direct Lichess PGN imports via the `Site` header), and reverts cleanly to Local Elo for local/engine/non-Lichess games.
- **Ephemeral Analysis Variations (`core/analysis_variations.py`, `core/documents.py`, `core/game.py`, `core/clocks.py`, `ui/analysis_controller.py`, `ui/desktop_ui.py`, `ui/variation_preview.py`, `ui/lichess_controller.py`)**:
  - Added an in-memory post-game/paused-clock variation move tree (`AnalysisVariationTree`) with nested sub-variations, branch deduplication, and inline clickable move-list variation rows with automatic splitter reflow.
  - Wired board keyboard navigation (`Left`/`Right`/`Home`/`End`) and navigation buttons through the active variation tree, clearing ephemeral variations automatically on clock resume, takeback, new game, position setup, or Lichess load (never persisted to PGN, session, or game history).
- **Native Build**:
  - Compiled **76** native x64 `.pyd` extensions (Cython 3.3.2 + MSVC 2022 `/LTCG` + CFG) into `OTBMaster3D-2.4.5-Setup.exe` (`201,742,034` bytes / `192.40 MB`, SHA-256 `08001605E01A5695FC8170DC62C82F3216443140847086774829C428A215BC21`).

## 2.4.4 - 2026-12-26

- **Game Review Disabled-Text Font-Doubling Fix (`ui/desktop_widgets.py`, `ui/desktop_ui.py`, `ui/game_review_panel.py`, `packaging_smoke.py`)**:
  - Added `NoEtchProxyStyle` / `install_no_etch_style()` to return `0` for `QStyle.StyleHint.SH_EtchDisabledText`, eliminating legacy Windows etched-text doubling over `"Brilliant"` and disabled count labels (`0`) in `GameReviewPanel` when the frozen build omits Qt style plugins and falls back to `Windows` style.
  - Added a frozen smoke-test assertion confirming `SH_EtchDisabledText == 0` and a regression test checking pixel-exact parity with `Fusion`.

- **Post-Game Move Annotation & Evaluation Audit Fixes (`core/move_classification.py`, `core/evaluation.py`, `core/game_summary.py`, `chess_backend/uci.py`, `services/position_evaluation.py`, `ui/analysis_controller.py`)**:
  - Added `classification_win_chance()` Expected Points scaling (`_CLASSIFICATION_SIGMOID_K = 0.00368208`, clamped `±1200` cp) with refined `MISS`/`MISTAKE`/opponent-error thresholds, lowered the trivial non-safe capture SEE threshold to `150` cp, passed `opponent_errored` and `mover_material_before` into `classify_move()`, refined `BRILLIANT` tooltip text when the top-move gap is under `6.0` points, and prioritized meaningful mate flips in Pass-2 refinement selection.
  - Suppressed repeated `!` (Great) and `!!` (Brilliant) annotations on perpetual-check continuations and repeated board positions (`seen_positions` + consecutive draw-check guard), excluded them from sharpness weighting, and prevented forced single-legal moves from counting as `★ Best`.
  - Added terminal 3-fold repetition and 50-move draw detection to `evaluate_position()` and fixed Hustler king-capture terminal scores (`Mate ±1`) so final drawn/won positions are scored accurately.
  - Protected exact UCI `MultiPV` lines from higher-depth fail-high/fail-low bound overwrites and mixed-depth/duplicate `pv[0]` pairs, deduplicated `pv[0]` in `GameReviewEvaluator._rank_valid()`, skipped repeated/non-adjacent plies in Pass-2 refinement selection, and enabled Pass-2 refinement and `MultiPV` progress tracking even after earlier `EvaluationGraph` Pass-1 runs.
  - Fixed `MISS` vs `BLUNDER` inversion (`+7.00 → +2.00` vs `+7.00 → 0.00`), classified winning stalemates as `??` Blunder, fixed non-`best_move` top-move gap comparisons (`before_win` instead of `second_win`), made `mate == 0` symmetric, expanded trivial-move/desperado/counter-capture guards, stopped post-book Polyglot transposition `Bk` tags, and added `"Best move (★)"` tooltips.

- **Tier-2 Data-Driven Elo-Free & Time-Control-Free Game Rating (`core/game_summary.py`, `core/_rating_model.py`)**:
  - Replaced the hand-tuned heuristic formula inside `compute_game_summary()` with a two-stage pure-Python gradient-boosted tree ensemble calibrated to the FIDE/OTB Elo scale strictly from own-side board play (zero player/opponent Elo and zero Time Control features, zero new runtime dependencies, compiled natively to `.pyd` via Cython + MSVC `/LTCG`).
  - **Stage 1 (`120` depth-5 trees, 40 pure-play features):** Trained on `25,686` Rapid, Classical, and official FIDE OTB player-games (`508`–`2841` Elo, including Super-GM tournaments) using criticality-weighted accuracy, top-85%/top-75% sustained accuracy, centipawn/win-drop quantiles (`p50`/`p75`/`p90`/`p95`), error-tier densities, opening/middlegame/endgame phase breakdowns, non-trivial move accuracy, balanced/pressure/conversion accuracy, and position tension.
  - **Stage 2 (`35` depth-3 residual trees, 12 `MultiPV=2` features):** Calibrated on `2,030` local Stockfish 19 `MultiPV=2` parity games to incorporate non-recapture sharpness gaps, confirmed-best rate, complexity per decision, and `!!`/`!` tactical signals (plus `is_trivial_move` forwarding from `analysis_controller.py` and `confirmed_best` win-drop guarding on repetition moves).
  - Cut grouped 5-fold CV error on local Stockfish 19 `MultiPV=2` parity games from `330.9` → `241.7` MAE (`R² 0.623` → `0.799`, `Spearman ρ 0.831` → `0.895`) and official FIDE OTB error from `268.2` → `206.3` MAE (bias `+37.6` → `-8.5`), improving all 13 rating bands (`400`–`3000`).
- **Experimental Hustler Mode (`Game > Hustler Mode (Experimental)`)**:
  - Added optional Hustler rules allowing kings to move onto attacked squares, pinned pieces to move, and checks to be ignored, while keeping castling rules strictly standard and preserving immediate **Checkmate** (`1-0`/`0-1`) and standard **Stalemate** (`1/2-1/2`) endings.
  - Legalized king capture to immediately end the game (`King captured - White wins` / `King captured - Black wins`), with `[Variant "Hustler"]` PGN export/import roundtrip and `· Hustler Mode` clock-summary badge.
  - Suppressed check sounds (`sound_check`) and non-mate visual check indicators (red check halo hidden until Checkmate; `"Check"` status text hidden).
  - Integrated all three bundled engines (Stockfish 19, Fairy-Stockfish 14, Rodent IV) via pre-UCI king-capture interception (instant capture move + synthetic `Mate ±1` evaluation, bypassing opening books when the enemy king hangs) and `_resolve_uci_history()` `position fen` fallback after earlier Hustler-only plies; automatically disabled during live Lichess play and Puzzle Trainer.
- **UI Fixes**:
  - Fixed a Qt reparenting visibility bug in `LichessChatDialog` where docking/leaving a game could leave `content_widget` hidden and render a blank black box when opening chat for a new opponent.
  - Widened the **Source** column in `GameHistoryDialog` (`96px` interactive, `68px` pill minimum width) so `Lichess`, `Engine`, `PGN`, and `Local` badges never clip.
- **Game Menu Reorganization**:
  - Moved **`Time control and clock…`** from **Settings** into the **Game** dropdown alongside **`Start / pause clock`** and **`Press OTB clock`**.
- **CPU, Engine, Session & OpenGL Optimization Pass**:
  - Cached `cozy_chess` module/square/piece singletons and per-position `_legal_map` in `otb_chess_core`, eliminating redundant Rust `generate_moves()` passes during `Board.push()` (`3.1×` faster replay), and added versioned caches for `fen()`, `root_fen()`, `legal_moves`, `moves_tuple`, and direct `_iter_attackers()` king-capture lookup (`205×` faster repeated board queries).
  - Added a Rust fast path to `uci.synthetic_hustler_evaluation()` (`67×` faster on standard positions) and eliminated the redundant third engine search on `Active`/`Quiet` styles when `best_move` is already scored.
  - Eliminated per-tick allocations across `analysis_position_token()`, `poll_position_evaluation()`, `refresh_navigation()`, `refresh_header_controls()`, `refresh_engine_toggle()`, `maybe_auto_save_completed_game()`, `refresh_moves()` (per-cell diff cache), `GameReviewPanel.set_summary()`, and `EvaluationGraph.refresh()` (O(N) incremental score updates + idle repaint suppression).
  - Added dirty-state short-circuiting, PGN export caching, and verified byte-match backup rotation to `SessionStore.save()` (idle checks `33 ms` → `<0.02 ms`; ticking-clock saves `92.5 ms` → `5.6 ms`).
  - Eliminated passive mouse-hover OpenGL raycasting/redraw storms in `BoardWidget.mouseMoveEvent()`, cached rounded board outlines and normals, batched all 64 textured board squares into a single `glPushAttrib`/`glBindTexture`/`glPopAttrib` block, and skipped empty piece accent display lists.
- **Permanent Build-Script Optimization & Obfuscation Flags**:
  - Enabled optimization and obfuscation by default across `tools/build_installer.ps1`, `tools/compile_native_modules.py` (`--optimize`/`--obfuscate`), `tools/build_native_runtime.py`, `packaging/windows-folder.spec` (`optimize=2` + `-OO` frozen runtime), and `tools/prepare_installer_payload.py`.
  - Added MSVC `/Zc:inline`, Control Flow Guard (`/guard:cf` + `/GUARD:CF`), Cython fast-call/dict-version/GIL macros, expanded AST dead-branch pruning & `.py` literal path scrubbing, and `pefile` export-table / PDB debug-directory verification.

## 2.4.3 - 2026-12-16

- **Native Binary Optimization & Obfuscation Pass**:
  - Added pre-compilation AST staging in `tools/compile_native_modules.py` to strip docstrings, `assert` checks, and `__debug__` branches from compiled native modules without touching source files.
  - Enabled Cython optimization and metadata-stripping directives (`nonecheck=False`, `initializedcheck=False`, `unraisable_tracebacks=False`, `embedsignature=False`, `optimize.use_switch=True`, `optimize.unpack_method_calls=True`, `optimize.unpack_method_calls_in_pyinit=True`, `optimize.inline_defnode_calls=True`), opaque C source filenames (`mNNN.c`), and `__pyx_f[]` path scrubbing.
  - Enabled MSVC 2022 whole-program optimization and binary hardening (`/O2 /Ob3 /Oi /Ot /GL /Gy /Gw /GF` + `/LTCG /OPT:REF /OPT:ICF=5 /DEBUG:NONE /PDBALTPATH:none /Brepro /DYNAMICBASE /HIGHENTROPYVA /NXCOMPAT`) with automated verification against build-host path/username leakage, plus `optimize=1` in PyInstaller `Analysis`.
- **Switch Sides Auto-Flip**:
  - `Switch sides and pause` (`⇄` / `Game > Switch sides`) now automatically flips/orients the board in both 3D and 2D modes so the human player sits at the bottom; when no engine player is active, clicking the button flips the board without pausing clocks.

## 2.4.2 - 2026-12-16

- **Security Hardening Pass**:
  - Confined UCI engine executables to `ENGINE_DIR` and blocked UNC/network paths before spawning in `EngineManager.load()`, `load_config()`, and Engine Settings.
  - Added `_SafeRedirectHandler` stripping `Authorization` headers on cross-origin redirects, blocking HTTPS→HTTP downgrades, and re-validating redirected asset URLs against trusted hosts and non-`.svg` checks.
  - Bound `server_url` inside the DPAPI-protected Lichess credential payload so outer tampering fails closed.
  - Enforced `Qt.TextFormat.PlainText` on dynamic clock, status, opening, engine, and bookmark `QLabel` widgets to prevent RichText/HTML parsing of untrusted strings.
  - Capped Lichess NDJSON stream line lengths (`256 KiB`), restricted `.zst` puzzle imports to HTTPS on `database.lichess.org` with decompression caps (`128 MiB`), and bounded HuggingFace puzzle API reads (`8 MiB`).
  - Confined Rodent IV `personality_file` and `book_resources` under `ENGINE_DIR/rodent-iv`, hardened OAuth loopback listener against stray requests (e.g. `/favicon.ico`) with `secrets.compare_digest()`, added Zip-Slip guards to build scripts, sanitized exported PGN filenames, capped background images at `32 MP`, host-pinned Lichess bot profile URLs, and added a 15s watchdog timeout to `UciTransport._wait_ready()`.
- **Clock Action Button Label Fix**:
  - Updated the clock action button to display `"Start clock"` (or `"Start game"` when clocks are disabled) instead of `"Resume clock"` whenever the clock is paused before any move has been played.

## 2.4.1 - 2026-12-15

- **Calibrated Elo-Free Game Rating & Trivial Great-Move Guards**:
  - Added criticality-weighted baseline accuracy, trimmed sustained accuracy, win-drop-equivalent ACPL with Weibull mapping, non-recapture complexity scoring, Bayesian sharp-move shrinkage, and quiet-draw ceiling damping to strictly Elo-free `estimate_game_rating()`.
  - Suppressed `!` (`Great`) on trivial captures of undefended non-pawn pieces and forced non-capturing king check evasions.
- **Lichess Opponent Dossier, Dockable Chat & Green Status Pill**:
  - Upgraded `LichessChatDialog` with opponent avatar/title/ratings/streak/recent form and a collapsible `Player Info & Record` drawer, plus minimize, 1-click collapse, and sidebar `Dock`/`Float` controls with unread badge.
  - Fixed async opponent dossier event delivery and lit up the header Lichess status pill green when connected and during live games.
- **Punk Knight Splash & Matching OTBMaster Studio Backdrop**:
  - Redesigned the launch splash screen knight emblem with a punk-mohawk look and added the matching `OTBMaster Studio` (`otb_studio`) default 3D backdrop.
- **Engine & Difficulty Clock Labels**:
  - Updated `clock_engine_display` and `ClockCard` to display both the active engine and difficulty/personality/rating on two lines during engine games, updating immediately on difficulty/engine/side changes without being shadowed by auto-generated PGN headers.

## 2.4 - 2026-12-14

- **Chess.com-Grade Move Annotations, Accuracy % & Elo-Free Game Rating**:
  - Recalibrated Expected Points (`score_to_win_chance`) for Stockfish 19 normalized centipawns and upgraded `!!` Brilliant rules (supporting forced-mate and draw-saving sacrifices, piece-for-two-pawns sacrifices, and anti-false-positive guards for cascading hanging pieces, mutual tension, and trapped-piece desperadoes).
  - Added amber-gold **`Miss` (`✖`)**, **`Best` (`★`)**, and **`Book` (`Bk`)** rows to the Game Review tab, transposition-safe Polyglot opening-book detection (`books/lichess-all.bin`), and 1-line educational tooltips in the Move List.
  - Upgraded `GameReviewEvaluator` to two-pass reverse-order analysis (Pass 1 `depth=16` multi-threaded backwards TT warm-up; Pass 2 `depth=20`, `MultiPV=3` refinement on top turning points), fixed atomic MultiPV cache isolation, and restored live dynamic Game Review updates with a slim inline progress bar.
  - Upgraded Accuracy % (CAPS2-style curve with criticality, volatility, and MultiPV sharpness weights plus monotonic game phases) and strictly Elo-free Intrinsic Game Rating with effective-decision confidence shrinkage.
- **Game History Favorites & Persistent Filters**:
  - Added **`★ Favorites`** tab, clickable **`★` / `☆`** column, footer favorite toggle button, and persisted **Result**, **Source**, and **Speed** dropdown selections across reopens.
- **Master-Detail Bookmarks Studio (Option 1)**:
  - Redesigned `BookmarkPanel` into a two-pane Master-Detail Studio with live 2D Staunton board preview (`MiniChessBoardWidget`), search bar, segmented filter pills (`All | ★ Starred | Openings | Endgames | Tactics`), ECO/turn/clock badges, tags, `Copy FEN`, and auto-saving Study Notes (schema-v1 backwards compatible).

## 2.3 - 2026-12-14

- **Unified Game History Archive (`File > Game History…`, `Ctrl+H`)**:
  - Added local SQLite `GameHistoryStore` (`games_history.db`) unifying completed engine/local games (auto-saved on game end), imported/pasted PGNs, and synced Lichess games with deduplication and stored Review accuracy percentages.
  - Added Design 1 tabbed `GameHistoryDialog` (`All Games | Engine Games | Saved PGNs | Lichess`) with search, Result/Source/Speed filters, `+ Save Current Game`, `Import PGN…`, `Sync Lichess`, `Export PGN…`, `Open in Review`, and `Load on Board`.
- **Dedicated Game Review Tab (`Moves | Engine | Graph | Review`)**:
  - Added `otb_chess/core/game_summary.py` and `GameReviewPanel` with circular Accuracy % rings, pure-performance Game Rating (independent of player/opponent Elo), Opening/Middlegame/Endgame phase accuracy bars, clickable `!!`/`!`/`?!`/`?`/`??` counts, ACPL readout, and `Next key moment →` navigation.
  - Added `FullWidthTabBar` so all 4 sidebar tabs span the panel evenly.
- **Board, Header, Splash & PGN Improvements**:
  - Added **Design 2 Minimal Geometric Crest** `SplashScreen` with smooth animated loading stages on launch.
  - Added `File > Paste PGN…` and updated clock faces to display player names and ratings from loaded Lichess games and pasted/opened PGNs.
  - Added a checkable **Fix Orientation** padlock icon next to Flip Board in the slim top header bar.
  - Added right-drag yellow board arrows when **Fix Orientation** is enabled (with live drag preview, repeat-drag toggle-off, and vacant-square left-click clear-all), plus OpenGL alpha-mask fix for clean arrow blending over white pieces.

## 1.9.5 - 2026-12-10

- **Stockfish Engine & RAM Optimization**:
  - Stopped `DesktopGame.request_analysis()` from repeatedly re-searching the same unchanged position every second while idle, stopping evaluation-bar flickering and idle CPU load.
  - Added idle auto-shutdown to `PositionEvaluator` (`15 s`), `GameReviewEvaluator` (`3 s`), and `DesktopGame.analysis_engine` (`20 s` idle, plus immediate release when disabling analysis with panels closed, closing analysis/variations dialogs while paused, or entering live Lichess play).
  - Gated background `PositionEvaluator` requests on visible evaluation surfaces (evaluation bar, static evaluation text, Engine Analysis window, or Evaluation Graph).
- **Idle CPU & OpenGL Redraw Reduction**:
  - Skipped redundant 60 Hz `BoardWidget.update()` OpenGL repaints and unchanged sidebar/clock/material/opening updates in `MainWindow.tick()`, adapting timer cadence (`16 ms` animating, `50 ms` active clocks/searches/online play, `120 ms` idle).
- **Analysis Popup Scrollbars**:
  - Flipped vertical and horizontal scrollbar colors in `EngineAnalysisWindow` and `MoveVariationsDialog` to match the Move List (dark track / light handle across all 12 themes).
- **Regression Tests**:
  - Added idle-timeout, single-search, hidden-UI gating, and idle-repaint tests in `tests/test_position_evaluation.py` and `tests/test_engine_analysis_ui.py`.

## 1.9.4 - 2026-12-10

- **Desktop UI Refactor**:
  - Split `otb_chess/ui/desktop_ui.py` (3,302 → 727 lines) into focused mixin and widget modules (`desktop_widgets.py`, `lichess_controller.py`, `analysis_controller.py`, `settings_dialogs.py`, `game_controller.py`) while preserving all public imports and test compatibility hooks.
- **Move Classification Accuracy**:
  - Replaced the 1-ply hanging-piece heuristic in `is_piece_sacrifice()` with legal Static Exchange Evaluation (SEE) and promotion valuation accounting, eliminating false-positive sacrifices on promotions and handling pinned, King-guarded, and overloaded defenders (with regression tests in `tests/test_move_classification.py`).
- **Move Variations Layout**:
  - Increased the default width of `MoveVariationsDialog` from `440` px to `540` px in `otb_chess/ui/engine_analysis.py`.

## 1.9.3 - 2026-12-10

- **Security Hardening**:
  - Escaped OAuth loopback HTML callback outputs and added `Content-Security-Policy` (`default-src 'none'`), `X-Content-Type-Options: nosniff`, and cache-control headers.
  - Enforced HTTPS-only Lichess API/avatar/challenge endpoints, SSRF/trusted-host asset checks (`lichess.org` / `lichess1.org`), bounded HTTP response reads, username/game-ID/control-character input validation, DPAPI fallback warnings/protections, and linear-time `ply_count` parsing.
  - Added 10 MB / 500-game PGN limits, 256-character FEN bounds, Windows reserved device-name guards for exports/saves, `.exe` and `ENGINE_DIR` boundary checks before spawning saved engines, `WaveDevice` clip/buffer allocation caps, and a 25 MB image size cap for custom backgrounds.
  - Added regression coverage in `tests/test_security_hardening.py` and wired it into Windows CI.

## 1.9.2 - 2026-12-09

- Keep Stockfish variations visible when making experimental moves directly on
  the chessboard while `MoveVariationsDialog` is open
  (`otb_chess/ui/variation_preview.py`, `otb_chess/ui/engine_analysis.py`).
- Display a translucent yellow best-move arrow on the 2D/3D chessboard when
  selecting reviewed moves annotated with `??`, `?`, or `?!`
  (`otb_chess/graphics/gl_primitives.py`, `otb_chess/graphics/rendering.py`,
  `otb_chess/core/game.py`, `otb_chess/ui/desktop_ui.py`).
- Align post-game move classification with Chess.com standards using MultiPV=2
  `GameReviewEvaluator` searches (`otb_chess/engine_state.py`,
  `otb_chess/services/position_evaluation.py`), Expected-Points win-chance
  drops, `?!` Inaccuracy notation, opening-book/forced-move/recapture
  exclusions (`otb_chess/chess_backend/openings.py`,
  `otb_chess/core/move_classification.py`), and expanded piece-sacrifice
  detection.
- Prevent the Engine Analysis popup from automatically opening at game end when
  releasing the Lichess fair-play lock (`otb_chess/ui/desktop_ui.py`).
- Expand automated tests in `tests/test_move_classification.py`,
  `tests/test_position_evaluation.py`, `tests/test_board_highlights.py`,
  `tests/test_engine_analysis_ui.py`, and `tests/test_lichess.py`.

## 1.9.1 - 2026-12-09

- Compact sidebar layout (`otb_chess/ui/desktop_ui.py`): arranged White and
  Black clocks side-by-side (`clocks_row`), removed the redundant `GAME CLOCK`
  heading, replaced the `MOVE LIST` label with the live opening name beside the
  evaluation score, expanded the move list to 13+ visible rows, sized navigation
  buttons to `34×24`, and inverted the `#moveList` vertical scrollbar handle to
  high-contrast white.
- Clickable move numbers and white active highlight
  (`otb_chess/ui/document_actions.py`, `otb_chess/ui/desktop_ui.py`): clicking a
  move number navigates directly to that row, and the active move number is
  highlighted in bold white (`#ffffff`) with muted inactive numbers and no cell
  background or border.
- Interactive alternative-move variations popup and sandboxed board
  experimentation (`otb_chess/ui/engine_analysis.py`,
  `otb_chess/ui/variation_preview.py`, `otb_chess/core/board_input.py`,
  `otb_chess/graphics/rendering.py`): double-clicking a played move opens the
  modeless `MoveVariationsDialog` positioned to the right of the main window,
  showing Stockfish alternative lines (`Alternatives to ...`) separated by blank
  lines with clickable moves and move numbers, plus free two-sided
  experimentation moves directly on the 3D/2D board during variation preview.
- **View → Fix Orientation** (`otb_chess/services/settings.py`,
  `otb_chess/core/game.py`, `otb_chess/core/appearance.py`,
  `otb_chess/core/board_input.py`, `otb_chess/ui/desktop_ui.py`): persists
  `fix_orientation` to lock drag-rotation and board panning while keeping zoom
  in/out, **Flip board** (`Ctrl+F`), and zoom-only reset in **Reset view**
  (`Ctrl+R`) working.
- Expand automated tests in `tests/test_desktop_ui.py`,
  `tests/test_engine_analysis_ui.py`, `tests/test_clock_feedback.py`, and
  `tests/test_pgn_details.py`.

## 1.9.0 - 2026-12-08

- Move blindfold training options into a dedicated **View → Blindfold Modes**
  submenu (`otb_chess/graphics/blindfold.py`, `otb_chess/ui/desktop_ui.py`)
  with independent `blindfold_mode` persistence and automatic migration from
  legacy v1.8.9 blindfold piece sets, supporting **Off**, **Blindfold**,
  **Half-Blindfold Black**, **Half-Blindfold White**, **Blindfold Pawns**,
  **Half-Blindfold Pawns Black / White**, **Blindfold Major & Minor Pieces**,
  and **Half-Blindfold Major & Minor Pieces Black / White** (hiding Knights,
  Bishops, Rooks, Queens, and Kings) across all 2D and 3D piece sets.
- Add an independent **Remove Squares** toggle (`blindfold_remove_squares`)
  inside **View → Blindfold Modes** that hides all 64 board squares while
  preserving the board frame and piece/square click interaction in both 2D and
  3D (`otb_chess/graphics/rendering.py`).
- Restore **View → 3D piece set** and **View → 2D piece set** to pure piece
  sets and expand automated tests in `tests/test_desktop_ui.py`.

## 1.8.9 - 2026-12-08

- Add post-game Stockfish-backed move classification and colored annotations in
  **MOVE LIST** (`otb_chess/core/move_classification.py`,
  `otb_chess/ui/desktop_ui.py`): `??` Blunder (red `#e53935`), `?` Mistake
  (orange `#fb8c00`), `!?` Interesting (light blue `#64b5f6`), `!!` Brilliant
  (light neon green `#76ff03`), and `!` Great move (dark blue `#1e60d5`),
  styling move text and symbol colors without cell borders.
- Add **Blindfold**, **Half-Blindfold Black**, and **Half-Blindfold White**
  piece sets to both 3D (`otb_chess/graphics/piece_sets.py`) and 2D
  (`otb_chess/graphics/board_2d.py`), keeping full board interaction and
  visible promotion chooser icons (`otb_chess/ui/chess_symbols.py`).
- Expand automated tests in `tests/test_move_classification.py`,
  `tests/test_engine_analysis_ui.py`, and `tests/test_desktop_ui.py`.

## 1.8.8 - 2026-11-22

- Allow free moves for both sides for personal analysis whenever the clock is
  paused or the game is over (`Chess3D.free_analysis_active` in
  `otb_chess/core/game.py`), snapshotting the live board in `_review_live` and
  returning cleanly to the live game when resuming the clock or clicking
  **Return to latest move** (with safe bounds in `SessionStore`, navigation
  controls, and `EvaluationGraph`).
- Add a Lichess-style vertical **Evaluation Bar** (`EvaluationBar` in
  `otb_chess/ui/evaluation_graph.py`, `17px` wide) next to the chessboard pane
  that mirrors the **MOVE LIST** score, flips with board orientation, is
  toggleable via **View / Engine > Show evaluation bar** (`show_evaluation_bar`),
  and hides automatically during active Lichess games.
- Track and replay per-ply clock times (`ply_clocks` in `ClockControls`, PGN
  `[%clk]` parsing via `extract_ply_clocks`, and Lichess game history clocks) so
  stepping through completed games with navigation controls, **MOVE LIST**, or
  the **Evaluation Graph** updates both clock displays to each move's timestamp.
- Expand automated tests in `tests/test_clock_feedback.py`, `tests/test_desktop_ui.py`,
  and `tests/test_engine_analysis_ui.py`.

## 1.8.7 - 2026-11-16

- Add live Lichess player chat popup (`LichessChatDialog`, **Lichess > Game Chat…**)
  automatically positioned at the top-right of the main window during active games
  against non-bot opponents, with message deduplication and spectator-room filtering.
- Remove unsupported Bullet and Hyperbullet presets from `Lichess > New Challenge / Seek`
  (retaining Blitz, Rapid, and Classical, with a 3-minute custom minimum).
- Remove the **Fetch Games** button from `Lichess > Game History…` so the game
  list reloads automatically when changing **Speed**, **Type**, **Max**, or finishing
  a **Username** edit when parameters changed.
- Refresh live Lichess account ratings (`LichessClient.refresh_account`) in the
  background on startup and when opening the **Lichess** menu (with cooldown
  throttling and unplayed `0`-game pool filtering) so menu stats stay up to date.
- Synchronize **Evaluation Graph** (`EvaluationGraph`) and **MOVE LIST** review
  scores using sequential Stockfish game analysis (`GameReviewEvaluator`) and a
  shared per-ply Stockfish score cache (`_stockfish_scores`).
- Expand automated tests across `tests/test_lichess.py`, `tests/test_position_evaluation.py`,
  `tests/test_engine_analysis_ui.py`, and `tests/test_desktop_ui.py`.

## 1.8.6 - 2026-11-16

- Add **Puzzle Trainer** (`Puzzles > Puzzle Trainer…`, `Ctrl+Shift+P`) with a
  dedicated modeless control window (`otb_chess/ui/puzzle_panel.py`) supporting
  **Mate in 1**, **Mate in 2**, **Mate in 3**, **Combinations & Exchanges**, and
  **Endgame Studies**.
- Add local SQLite puzzle storage (`assets/puzzles/puzzles.db`) via
  `otb_chess/services/puzzles.py` (`PuzzleRepository`, `PuzzleSession`,
  `PuzzleProgressStore`) pre-populated with 500 verified puzzles (100 per
  category from curated studies and the CC0 Lichess puzzle dataset) plus
  `tools/build_puzzle_db.py` for rebuilding or importing additional CC0 CSV,
  `.csv.zst`, or HuggingFace `Lichess/chess-puzzles` rows.
- Add a direct puzzle selector dropdown below the category selector displaying
  solved markers, puzzle names, and difficulty ratings so players can jump to
  any puzzle immediately.
- Add visual board hint highlights (`hint_squares` in `otb_chess/core/game.py`
  and `otb_chess/graphics/rendering.py`) highlighting both the piece to move and
  target square in 2D and 3D views (fixing the `draw()` `hint_squares`
  `NameError` on startup), and animate **Solution** playback step-by-step on
  the board.
- Persist solved puzzle progress in `puzzles_progress.json` and add offline/Qt
  service and UI regression tests in `tests/test_puzzles.py`.

## 1.8.5 - 2026-11-15

- Harden Lichess Quick Pairing (`LichessClient.start_seek`) with explicit
  `/api/stream/event` readiness synchronization before submitting
  `/api/board/seek`, error propagation on stream failure, per-seek state
  isolation, unrelated `gameStart` filtering, and clean cancellation/thread
  termination.
- Encrypt stored Lichess access tokens at rest on Windows using DPAPI
  (`WindowsDPAPIProtector` via `CredentialProtector`) with automatic migration
  from legacy plaintext `lichess_auth.json` files and fail-closed error
  handling.
- Add `Moves` column and accurate ply/move-count calculation to `Lichess > Game History…`,
  and reject unsupported non-standard variants when loading onto the local board.
- Expand `tests/test_lichess.py` with deterministic Quick Pairing, credential
  storage, and Game History regression tests, and run `tests.test_lichess` in
  Windows CI under `QT_QPA_PLATFORM=offscreen` and `QT_OPENGL=software`.

## 1.8.4 - 2026-11-15

- Fix HTTP 406 (Not Acceptable) error on Lichess Quick Pairing (`POST /api/board/seek`)
  and monitor `GET /api/stream/event` concurrently for `gameStart` matches.
- Add `Lichess > Game History…` (`Ctrl+Shift+H`) to browse, filter, and load past
  Lichess games onto the 3D/2D board for replay or engine analysis.
- Improve the Bot Profile & Lichess Assets pane with a pure black description
  background and graphical speed rating icons.

## 1.8.0 - 2026-11-07

- Replace Lichess AI challenges with direct challenges to players and online bots.
- Add online bot discovery with profile details, ratings, avatars, flair, and flags.
- Default Lichess challenges to player mode and improve rich text field styling.

## 1.7.2 - 2026-11-07

- Add Lichess integration (`Lichess` menu) with OAuth2 PKCE browser sign-in,
  Personal Access Token authentication, and CLI login parameter support.
- Add Lichess challenge and lobby seek dialog supporting AI challenges, direct
  player challenges, and Quick Pairing seeks across common time controls.
- Add live Lichess Board API gameplay with real-time NDJSON stream sync, clock
  synchronization, draw/takeback/resign/abort controls, automatic post-game
  rating updates on the clocks and menu, and mandatory Fair Play engine/analysis
  locking during active online play.
- Add 1-move premoves with red square highlights, visual outcome preview on the
  board, and right-click cancellation.
- Add Minimum thinking time setting in Engine and opening book options.
- Add an Energetic overlay beneath Move indicator: isolated White influence is
  yellow, Black influence green, and shared influence red in both board views.
- Add independent White and Black piece colours with live preview, saved settings
  and reset to set defaults, for both 2D and 3D pieces.

## 1.6.9 - 2026-10-18

- Split the analysis popup into retained best-three variations and live analysis,
  with move previews in both panes and rankings for the side to move. Retain peak
  scores in the top pane even when later analysis reports a worse evaluation.

- Run a background two-second Stockfish search for each position, independently
  of the analysis window and opponent engine. Show its score beside the move
  list and discard results from previous positions. Update the number silently,
  retaining the last score while searching, and match the move-list heading font.

## 1.6.8 - 2026-10-15

- Keep the board frame appearance stable when flipping, and correct classic
  board face winding.
- Improve captured-piece rendering, use matching shapes for both colours,
  and keep the material divider centered even with many captures.
- Match game status typography to the time-control and opening descriptions.
- Add installer version arguments, terminal progress and error reporting,
  and a dry-run option; accept release labels and generate Windows metadata.
- Fix case-insensitive Visual Studio environment merging for native GLFW builds.
- Publish the Windows installer, matching application/dependency source archives,
  build metadata and verified SHA-256 checksums on GitHub Releases.
  Clean Windows install/upgrade/uninstall validation remains pending.

## 1.6.6 - 2026-10-14

- Reset board and clocks to the latest saved or opened bookmark, or the latest
  accepted setup position, whichever was created or opened most recently.
- Show the draw reason in the game status, including repetition, the fifty-move
  rule, stalemate and insufficient material.
- Keep board square colours stable when flipping the board; remove changing
  square highlights and inherited 3D lighting from textured 2D squares.
- Publish the Windows installer, matching application and dependency sources,
  build metadata and SHA-256 checksums on GitHub Releases.

## 1.6.5 - 2026-10-05

Public release of the existing 1.6.5 build (source commit `4e1ba00`).

- Add Reset board and clocks: return to the last opened bookmark, or the initial
  position when unavailable, with both clocks reset and paused.
- Apply saved clock settings immediately, resetting and pausing both clocks.
- Bundle Rodent IV, its personalities, repertoire books, matching source and notices.
- Publish the Windows installer, exact application source, dependency sources,
  build metadata and SHA-256 checksums together on GitHub Releases.
- Refresh the project page with an engineering overview and contributor entry points.
- Packaged smoke test passed; clean Windows install/upgrade/uninstall remains untested.

## 1.6.3 - 2026-10-04

Local installer and matching source preparation; public downloads and clean Windows
validation remain pending.

- Preserve the current engine, difficulty, personality and clock settings when
  opening bookmarks; restore the position and board facing with clocks paused.
- Stop capturing engine settings in bookmarks and discard legacy engine snapshots
  on load and subsequent save.
- Build the 1.6.3 installer and prepare its exact application source snapshot,
  70 hash-verified dependency inputs, release manifest and checksums.
- Select source-package versions and dependency inventories from the frozen build,
  and include version-specific release instructions.
- Packaged smoke test passed on retry. The source suite passed 264 of 265 tests;
  the remaining engine-analysis test passed when rerun alone.

## 1.6.2 - 2026-10-02

Local installer preparation; public distribution and clean-machine validation
remain pending. A changelog entry does not establish public availability.

- Default Rodent personality openings to Personality repertoire, preserving saved choices.
- Update the project identity and repository links to nork79.
- Redact personal filesystem usernames from source evidence and use a private commit email.
- Separate ordinary headless CI from installed-engine integration coverage.

- Allow position setup after automatic engine moves.
- Add optional Rodent IV personality opponents for the source workspace, fix
  rating controls, and refresh Help and release documentation.

## 1.6.0 - 2026-09-30

- Include the pending chess, PGN details, audio, engine and desktop UI updates.
- Package Stockfish 19 and Fairy-Stockfish 14 with updated source and licence notices.
- Require the separately installed Microsoft Visual C++ runtime and exclude standalone Microsoft runtime binaries from the installer.
- Retain the documented outstanding distribution review items.

## 1.4.0-beta.2 - 2026-09-27

- Fix Engine Analysis up arrows receiving clicks in all five numeric settings.
- Keep captured white piece symbols on the left and black symbols on the right.
- Show the detected opening name and ECO code below move navigation, using bundled
  opening data. Follow move review and leave the label blank when no opening matches.
- Replace the full-width engine button with a microchip icon beside Switch Sides;
  the icon is crossed out when engine play is off.
- Refresh application screenshots with Rounded Oak, Polished Marble, Marble & Brass
  and Canvas boards, and Forest, Midnight Ocean, Amethyst and Warm Paper themes.

## 1.4.0-beta.1 - 2026-09-19

- Stabilization snapshot with bookmark folders, ordering, restoration and the Bookmarks menu.
- Preserve bookmark panel size and position across restarts.
- Write preferences atomically and include new project source files in local build archives.
- Retain the compact game controls, switch-sides action and timeout flag styling.
- See [release notes](docs/releases/1.4.0-beta.1.md).

## 1.2.0-beta.1 - 2026-09-18

- Add difficulty presets, custom engine settings and persistent analysis state.
- Add position setup with live FEN and click-to-move editing, plus an interactive evaluation graph.
- Add eight sound profiles, improved pre-game clock editing, viewport-fitting Reset View and revised defaults.
- Update installer build support. See [release notes](docs/releases/1.2.0-beta.1.md).

## 1.0.0-beta.1 - 2026-09-18

First official public beta. Version numbering restarts at 1.0; earlier tags remain development history.
Application source is now GPL-3.0-or-later.

- Add instant static evaluation of the displayed position and an Engine Output start/stop analysis button.

- Queue New Game during engine startup/search so the first click starts the game when ready.

- Offer Queen/Rook/Bishop/Knight promotion choices and preserve engine/book underpromotions.

- Prepare installer scaffolding, an original gold-knight icon and per-user paths. Installer compilation remains paused; this release is source-only.
- Place Game before File in the menu bar.
- Add verified Stockfish 19 setup and three bundled Lichess-based opening books, with remembered engine selection.
- Add approximate Elo targets, Active/Quiet playing styles, and automatic current-position evaluation.
- Highlight selection, hover and completed moves; hide move dots on occupied squares.

## 8.6.0 - 2026-09-17

- Set Python 3.13 as the supported runtime and migration target in Windows CI,
  setup instructions and distribution planning.
- Add an independent cozy-chess-py 0.1.1 core with owned moves, FEN/history,
  special-move handling and material-only insufficient-material detection.
- Isolate PGN/SAN transfers using owned document/history snapshots while retaining
  the existing parser/writer, annotations, review and session recovery behaviour.
- Expand rules and integration coverage: all 69 tests pass. Production rules
  still use python-chess; UCI and Polyglot implementations remain unchanged.

## 8.4.0 - 2026-09-17

- Recover games, positions, move review and clocks automatically using atomic
  session saves and a backup; restored clocks always remain paused.
- Add compact move-history navigation, subtle legal-move dots controlled by the
  move-indicator setting, and right-click cancellation of selected pieces.
- Add saved movement animation speed, from Instant to 1.5 seconds, in 2D and 3D.
- Add eight built-in background options, including gradients, studio glow,
  textures and matching board colours.
- Add Sci-fi Vehicles in 3D and independent 2D selections: Fantasy, Celtic,
  Spatial, Skulls, Eyes, Textbook (Cburnett), Chessnut and Firi, with licence credits.
- Add Windows CI using Python 3.14 for syntax checks and non-graphics tests.
- Clarify preferences, automatic session recovery, PGN/FEN support and the absence
  of a built-in saved-game library in the README.

## 8.3.0 - 2026-09-16

- Add an auditable dependency BOM, copied third-party licence evidence, and explicit
  unresolved licence/source verification notices.
- Add Help → Open Source Licences and support notice/asset paths in folder builds.
- Add a draft dynamic Qt folder deployment, module audit and commercial distribution
  preparation guide. Python-chess remains a separate proprietary-release blocker.

## 8.2.0 - 2026-09-16

- Add seven interface themes: Forest, Midnight Ocean, Amethyst, Ember, Nordic Frost,
  Warm Paper and High Contrast.
- Add ten board colour themes: Ivory & Onyx, Walnut & Maple, Rosewood, Sage,
  Ocean, Amethyst, Terracotta, Slate & Silver, Honey & Espresso and Blush.
- Centralise board colour presets so menus and rendering use the same definitions.

## 8.1.0 - 2026-09-16

- Rename Board theme to Board Color Theme and add a separate remembered Board Type menu.
- Add Polished Marble, Rounded Oak, Tournament Wood, Canvas Roll-up and Marble & Brass,
  using original board geometry and bundled CC0 ambientCG material maps.
- Isolate python-chess behind rules, notation, UCI and opening-book boundaries,
  with application-owned rendering values, contract tests and a staged migration plan.
- Add PGN/FEN open, save and clipboard actions, including multi-game PGN selection.
- Add non-destructive move-list navigation while clocks are paused or inactive.
- Add Right Mouse as an OTB clock binding, keeping Ctrl+left-drag for rotation.
- Organise application code into the `otb_chess` package with `core`, `graphics`,
  `ui` and `services` directories; support `python -m otb_chess`.
- Refactor the main application into focused game, clock, rendering, input,
  appearance, engine, settings and audio modules.
- Isolate the legacy Tk UI and reduce `main.py` to the application launcher.
- Update Qt imports and regression tests to use the modules that own each API.

## 8.0.0 - 2026-09-16

- Add remembered Light, Dark, Blue, Cyberpunk and Pink/Lollipop interface themes.
- Keep both new-game clocks stopped until the first legal move is played.
- Restore live colour previews, with Cancel restoring the previous appearance.
- Apply saved clock settings immediately when no game is running.
- Allow either paused clock to be clicked and adjusted independently.
- Use whole minutes and seconds with separate, larger minus/plus buttons in the paused clock editor.
- Replace the two-window launch with a single PySide6 window and an embedded OpenGL board.
- Prioritise the board, large clickable clocks, move table and collapsible engine output.
- Move game, view, engine and appearance settings into menus and compact dialogs.
- Add a resizable/hideable sidebar, Focus mode, fullscreen and remembered layout preferences.
- Add background UCI position analysis with White-relative evaluation, depth and best line.
- Show the last engine move search separately from current-position analysis.
- Keep 2D/3D input, colours, piece sets, clock bindings, themes and backgrounds.
- Fit the 3D board to narrower viewports and reject engine moves from stale positions.
- Add native Qt interaction tests and a deterministic UCI subprocess integration test.
- Add PySide6 6.11.2; run the requirements installation when upgrading.

## 7.3.1 - 2026-09-16

- Enable wheel zoom in 2D as well as 3D: up zooms in, down zooms out.
- Enable left-drag panning on empty areas in 2D, with accurate picking after zooming and panning.
- Remember separate 2D zoom/pan preferences; Reset View restores the fitted board.
- Preserve the board's screen position when flipping a panned 2D view.

## 7.3.0 - 2026-09-16

### Added

- Switch instantly between a 3D board and a flat 2D board with chess symbols.
- Preserve square, frame, background and piece colours across both views.
- Remember the chosen view and retain the 3D camera when switching back.
- Live piece-set selector: Tournament Staunton, Wooden Staunton and Classic Club.
- Bundle all six MIT-licensed Staunton models, with attribution and a reproducible conversion tool.
- Discover complete custom OBJ sets from local asset folders.
- Cache piece geometry and 2D textures; add fill lighting for 3D pieces.
- Scroll the controls panel to keep settings accessible on smaller screens.
- Show the release version in both application window titles.
- Add seven tests covering assets, set switching, persistence, 2D moves and board picking.

### Fixed

- Align file labels, piece positions, square highlights and mouse selection.
- Display kings on E1/E8 and queens on D1/D8 in the starting position.
- Correct square colours: A1 is dark and queens start on their own colour.
- Account for framebuffer scaling when mapping the pointer to the board.

### Changed

- Tournament Staunton is the default set.
- Remove the Original set and its obsolete renderer; migrate saved selections to Tournament Staunton.
- Fall back to Classic Club if a saved set cannot be loaded.
- Replace the README's accumulated release notes with setup, controls and asset documentation.

## Earlier versions

The notes below retain the project's existing version history; dates were not recorded.

## 6.0

- rank numbers moved to visual left edge
- left-drag on empty board pans the whole board in-plane
- left-drag on a piece still moves that piece
- board pan offsets persist between sessions

## 6.1

- corrected board panning: only the board moves; the camera stays fixed
- left-drag on empty space now visibly pans the board
- pan follows the mouse direction

## 7.0

- full hyperbullet/bullet/blitz/rapid/classical time-control presets
- Custom time control in seconds + increment
- Online clock mode (automatic switch)
- OTB clock mode: move first, then hit the clock
- selectable OTB clock input: Spacebar, Middle Mouse, Mouse Button 4, Mouse Button 5
- human clock keeps running until the configured clock button is pressed
- engine automatically completes its clock action after moving
- opponent is blocked until the human hits the clock
- OTB clock mode/binding/custom time control persist between sessions

## 7.1

- added Reset Clock button
- custom time fields are hidden unless Custom is selected
- simple left clicks no longer nudge/pan the board
- board panning begins only after a real left-drag threshold is crossed

## 7.2

- Ctrl + left-drag rotates the board exactly like right-drag
- added Reset View button
- Reset View restores default rotation, pitch, pan and zoom without resetting the chess position
