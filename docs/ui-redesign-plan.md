# OTBMaster3D v2.x UI Redesign Plan

> Engineering plan for modernizing OTBMaster3D's desktop workspace (inspired by modern docked chess GUIs while preserving OTBMaster3D's distinct 3D OpenGL wooden board, dark-slate palette, and warm-amber `#e5a146` visual identity).

---

## Branching & Isolation

- **Base branch:** `commercial/2.0-dev` (clean commercial `v2.0` baseline with native Cython `.pyd` packaging).
- **UI overhaul branch:** `feature/ui-overhaul` (branched from `commercial/2.0-dev`). Keep `main` untouched on GPL `v1.9.5` and merge `feature/ui-overhaul` back into `commercial/2.0-dev` once all UI phases, native compilation, and frozen smoke tests pass.

---

## Design Principles & Differentiation

1. **Lead with 3D & Maximize Board Viewport:** Keep the real-time 3D OpenGL Staunton / Sci-Fi board (`BoardWidget`), walnut/maple wood themes, and OTB clock/personality workflow front-and-center. The 3D board must always have **maximum space and camera flexibility**:
   - **Full-bleed 3D canvas:** In 3D mode, `BoardWidget` expands to fill all available horizontal and vertical stage space (never boxed into a fixed square) so camera orbit, tilt, and zoom feel open and unrestricted.
   - **Resizable & collapsible right dock:** Use a `QSplitter` between the board stage and right workspace with a **one-click collapse/expand toggle** so users can widen the 3D board anytime.
   - **Ultra-slim player bars + Focus Mode:** Keep top/bottom player/clock bars compact (~36–40px) in 3D mode (or toggleable), and provide **Focus Mode (`F11`)** to collapse the left rail, tab bar, and right dock so the 3D board fills 100% of the window.
   - **Optional multi-monitor pop-out:** Support undocking Engine/Variations for dual-monitor setups while keeping docked mode as the clean default.
2. **Eliminate Popup Juggling:** Dock engine MultiPV lines, move variations, and the evaluation graph directly into the main window so users never lose sight of the board.
3. **Eliminate Dead Canvas Space:** Frame the 2D/3D board cleanly with compact player bars (`ClockCard` + `CapturedPieces`) and fix eval-bar clipping without cramping the 3D perspective.
4. **Incremental & Test-Safe:** Each phase below can be shipped independently while keeping `tests/test_desktop_ui.py`, `tests/test_engine_analysis_ui.py`, `tools/compile_native_modules.py`, and `otb_chess/packaging_smoke.py` green.

---

## Phase 1 — Board Stage Framing & Visual Polish (Low Risk, High Impact)

### 1.1 Fix Evaluation Bar Score Clipping (`otb_chess/ui/evaluation_graph.py`)
- **Current issue:** In `EvaluationBar`, the numeric score label (e.g. `+0.5`) at the bottom/top edge can clip against the widget boundary.
- **Change:**
  - Increase `EvaluationBar` minimum width slightly (e.g., `28–34px` with horizontal padding) and render the active score inside a rounded pill badge anchored to the winning side (or centered at the split line) with explicit `QFontMetrics` bounding checks so text never clips.

### 1.2 Top & Bottom Player Bars Around `BoardWidget` (`otb_chess/ui/desktop_ui.py`, `desktop_widgets.py`, `material.py`)
- **Current issue:** Clocks and captured pieces sit exclusively in the right sidebar while wide windows leave empty dark margins above/below/around the board.
- **Change:**
  - Wrap `BoardWidget` in a centered stage container with:
    - **Top player bar:** Opponent name/engine badge (e.g., `Black · Stockfish 19`), `CapturedPieces`, material advantage (`+3`), and top `ClockCard`.
    - **Bottom player bar:** Player name, `CapturedPieces`, material advantage, and bottom `ClockCard`.
  - Keep `ClockCard` click-to-edit behavior intact when clocks are editable.

### 1.3 Action Toolbar Clarity (`otb_chess/ui/desktop_ui.py`)
- Give the 6 quick-action buttons (Resign, Draw, Takeback, Flip View, Reset, Engine Toggle) subtle rounded pill backgrounds, consistent hover/checked states in `interface_themes.py`, and descriptive tooltips.

---

## Phase 2 — Docked Right Workspace (Replaces Floating Analysis & Variations Popups)

### 2.1 Refactor `EngineAnalysisWindow` & `MoveVariationsDialog` (`otb_chess/ui/engine_analysis.py`)
- Extract the inner UI of `EngineAnalysisWindow` and `MoveVariationsDialog` into reusable `QWidget` panels (`EnginePanelWidget`, `VariationsPanelWidget`) and reuse `EvaluationChart` (`otb_chess/ui/evaluation_graph.py`).
- Preserve `VariationPreview` (`otb_chess/ui/variation_preview.py`) token validation and sandbox-variation behavior so clicking any engine line or alternative move previews cleanly on the main board.

### 2.2 Two-Card Right Dock (`otb_chess/ui/desktop_ui.py`)
- **Top Card (Tabbed):** `Engine` | `Graph` | `Book`
  - **Engine tab:** Active engine name + depth + score badge + clickable MultiPV lines (`VariationText`) + Start/Stop toggle.
  - **Graph tab:** Docked `EvaluationChart` synced with current ply (clicking jumps to that ply, replacing the modal `EvaluationGraph` popup as primary view).
  - **Book tab:** Added in Phase 4.
- **Bottom Card:** Opening name header (`Ruy Lopez: Closed, Chigorin Defense (C97)`), 2-column Move List with inline variation snippets & NAG badges (`!`, `!?`, `?`, `??`), move navigation bar (`<<`, `<`, `>`, `>>`), `Start game` amber CTA, and `Flip` / `Export` actions.
- Keep pop-out window support optional (or via `View` menu) so existing `engine_analysis_geometry` tests/workflows degrade gracefully.

---

## Phase 3 — Left Icon Navigation Rail & 3D Focus Mode

### 3.1 Compact 56px Left Navigation Rail (`otb_chess/ui/desktop_ui.py` + new `nav_rail.py`)
- Add a clean vertical icon rail on the left edge switching/triggering core modes via a right-side `QStackedWidget` (or contextual workspace drawer) so features feel native to the main window instead of disconnected popups:
  1. **Play** (OTB / vs Engine / Time Control / Position Setup)
  2. **Analyze** (toggles/focuses the docked Engine + Graph + Book + Variations workspace)
  3. **Puzzles** (docks `PuzzlePanel` from `otb_chess/ui/puzzle_panel.py` into the right workspace with category filters, hint/solution controls, and solved progress)
  4. **Bookmarks** (docks `BookmarkPanel` / `BookmarkTree` from `otb_chess/ui/bookmark_panel.py` as a sidebar drawer for one-click position/game restore)
  5. **Lichess** (dedicated Lichess workspace view—see Section 3.2 below)
  6. **Settings** (bottom-pinned, opens `SettingsActions` / engine difficulty / 3D & 2D board & piece themes / audio / `Help > About`)
  7. **Focus Mode** (bottom-pinned toggle, collapses rail/sidebars so `BoardWidget` fills the canvas for distraction-free 3D OTB play; `Esc` or `F11` restores).
- Keep the classic top menu bar toggleable (or retained as a slim File/Help menu) so keyboard shortcuts and `packaging_smoke.py` menu checks remain valid or are updated intentionally.

### 3.2 Lichess Integration in the Redesigned UI (`otb_chess/ui/lichess_dialog.py`, `lichess_controller.py`)
- **Rail Hub (`Lichess` View):** Clicking **Lichess** in the left rail opens an integrated Lichess panel in the right workspace (with a compact green/gray connection badge in the header/status bar) containing:
  - **Account & Auth Card:** Shows signed-in Lichess username, rating badges, and quick Sign In / Sign Out (`LichessLoginDialog` PKCE OAuth or token flow kept intact).
  - **Play / Challenge Card:** Embeds `LichessChallengeDialog` controls (Rated/Casual, Time Control, Color, Seek / Challenge Bot or User) directly in the panel instead of requiring a separate modal popup.
  - **Game History & Import:** Embeds `LichessHistoryDialog` so users can browse recent Lichess games and load any game straight into a **Multi-Game Tab** (Phase 5) or the **Analyze** dock for Stockfish review.
- **Live Lichess Game HUD & Docked Chat:**
  - When an online Lichess game is active (`LichessGameSession`), the top/bottom **player bars** (Phase 1.2) display opponent title/rating, connection status, and live synced clocks, while the action bar switches cleanly to online actions (Offer Draw, Propose Takeback, Resign, Abort).
  - Embed `LichessChatDialog` as a **Chat** tab in the right dock during live Lichess games so players can read/send chat without a floating chat window covering the 3D board.

### 3.3 Position Setup, Themes & Engine Settings (`position_setup.py`, `settings_dialogs.py`)
- **Position Setup (`PositionSetup`):** Triggered from **Play → Setup Position** or the board toolbar; keeps the dedicated square-palette dialog (since editing requires a 2D drag/click grid) and loads the resulting FEN straight into the active tab.
- **Scrollable 5-Tab Settings Panel with Live Preview & Visual Thumbnails (`SettingsActions`):**
  - Keep the live 3D/2D `BoardWidget` visible on the left so every change updates in real time.
  - Organize all options into a `QScrollArea` with 5 focused sub-tabs on the right:
    1. **Board & Colors:** `3D` / `2D` toggle, **Interface Theme**, **6 Board Types** (`classic`, `marble`, `rounded_wood`, `tournament`, `canvas`, `luxury`) rendered as **visual mini-board thumbnail cards**, **Board Color Theme** presets, **6 Custom Color Swatch pills** (Light/Dark squares, White/Black pieces, Frame, Background), and **Background** thumbnail cards + *Choose Image…* / *Solid Color…*.
    2. **Pieces & Feel:** **Visual thumbnail cards** for **3D Piece Sets** (Tournament Staunton, Sci-Fi) and all **9 Flat 2D Piece Sets** (`classic`, `textbook`, `chessnut`, `firi`, `fantasy`, `celtic`, `spatial`, `skulls`, `eyes`) generated once via `FlatPieceRenderer` / cached icons, plus **Blindfold Practice**, **Piece Movement Speed**, **Show Coordinates**, and **Fix Orientation**.
    3. **Engine & Book:** **Difficulty Presets**, **Rodent IV Personalities**, **Custom UCI Engine**, **Opening Book** (`books/lichess-*.bin`), and **Evaluation Bar / Static Eval** toggles.
    4. **Clock & Audio:** **Time Control**, **Clock Mode**, and **Sound** options.
    5. **About:** Version, Commercial Perpetual Installer info, **EULA**, **Open Source Licences**, and **GPLv3 Engine Notices**.

---

## Phase 4 — Docked Opening Book Explorer (`otb_chess/chess_backend/books.py`)

- Surface the already-bundled Polyglot books (`books/lichess-e4.bin`, `lichess-d4.bin`, `lichess-other.bin`) in the **Book** tab of the top-right card.
- For the current board position (`rules.Board`), query `books.open_reader(...)` and display candidate moves sorted by Polyglot weight with relative frequency bars (`48%`, `34%`, `11%`).
- Clicking a book move plays/previews it directly on the board.

---

## Phase 5 — Multi-Game Tab Bar

- Add a slim top tab bar (`QTabBar` / custom widget) allowing multiple open games, PGN reviews, or puzzle sessions side-by-side (`+` new board tab, close button `x` per tab).
- Store per-tab `DesktopGame` / document state snapshots (PGN/FEN, move cursor, clock state, analysis cache) and update `MainWindow` to swap the active tab cleanly without spawning duplicate Stockfish processes (share `EngineManager` across tabs, stopping active search on tab switch).

---

## Build, Packaging & Verification Checklist

Whenever UI modules are added or refactored under `otb_chess/ui/`:
1. **Native Cython Compilation:** New `.py` files under `otb_chess/ui/` are discovered automatically by `tools/compile_native_modules.py` (`discover_modules()`). Run `tools/compile_native_modules.py --clean` to verify zero Cython 3.3.2 typing/compile errors.
2. **Smoke & UI Tests:**
   - Update `otb_chess/packaging_smoke.py` if top-level menu bar structure changes (`menus[:2] == ["Game", "File"]`).
   - Run `tests.test_desktop_ui`, `tests.test_engine_analysis_ui`, `tests.test_frozen_smoke`, and `tools/audit_dist.py` after full `windows-folder.spec` rebuilds.
