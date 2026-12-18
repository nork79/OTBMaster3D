# Commercial & Closed-Source Release Roadmap

> Engineering handoff specification for transitioning OTBMaster3D from `GPL-3.0-only` (`v1.9.5`) to a closed-source, paid Windows product (`v2.x`).
> This is an engineering and packaging specification, not legal advice. Review final EULA, LGPLv3 compliance, and bundled engine distribution with software licensing counsel prior to sale.

### Current Readiness Snapshot (audited 2026-12-18, `v2.4.4` on `commercial/2.0-dev`)

| Area | Status | Notes |
|---|---|---|
| Repo isolation & branching | ✅ Done | Private repo `nork79/OTBMaster3D` (`commercial/2.0-dev` default); prior GPL `v1.0.0–v1.9.5` on `main` |
| Remove `python-chess` (Milestone 1) | ✅ Done | Stages 1A–1D complete; zero `chess` dependency |
| Licensing, EULA & notices (Milestone 2) | ✅ Done | Legal counsel review still required before sale; update stale `Evaluation / Unactivated` string in `licenses_dialog.py` |
| Native compilation & audits (Milestone 3.1–3.3) | ✅ Done | **72** native x64 `.pyd` modules, `audit_dist.py`, `packaging_smoke.py` |
| Pre-release hardening & obfuscation (Milestone 3.4) | ✅ Done | Default ON in build scripts: AST strip, Cython `mNNN.c` + path scrub, MSVC `/LTCG` + `/Zc:inline` + CFG, PyInstaller `-OO`, PE export/debug audit |
| UI overhaul (`feature/ui-overhaul` merged) | ✅ Implemented | DGT clocks + PGN/Lichess names, eval bar, `Moves \| Engine \| Graph \| Review` tabs, Option 1 slim header + Fix Orientation icon, right-drag arrows, Design 2 splash screen, Design 1 unified Game History, Master-Detail Bookmarks Studio |
| Clean-VM / no-dev-tools installer QA | ⏳ Pending | Manual QA prior to public sale |
| Authenticode signing & storefront (Milestone 4) | ⏳ Pending | No licensing/DRM modules (perpetual installer model) |

---

## 0. Branching & Repository Isolation Rules

1. **Branch & repository layout (`v2.x` commercial vs `v1.x` legacy) — Implemented:**
   - The `nork79/OTBMaster3D` repository (`https://github.com/nork79/OTBMaster3D.git`, private) uses `commercial/2.0-dev` as its default branch for closed-source `v2.x` development.
   - Prior open-source releases (`v1.0.0–v1.9.5`) remain permanently redistributable under `GPL-3.0-only` from their tagged commits.
2. **Branch & remote hygiene — Implemented:**
   - Closed-source `v2.x` development lives exclusively in the private repo `nork79/OTBMaster3D` (`https://github.com/nork79/OTBMaster3D.git`, default branch **`commercial/2.0-dev`**).
   - `feature/ui-overhaul` has been merged into `commercial/2.0-dev` (currently at version `2.4.4`).
   - Keep proprietary code, EULA changes, and closed-source features isolated to the private commercial repository/branches.
3. **Contributor IP check:** Verify that `nork79` owns copyright (or holds contributor assignments) for every file in the codebase prior to commercial sale.

---

## 1. Milestone 1 — Remove `python-chess` (`chess==1.11.2`, GPL-3.0-or-later) — Implemented

Production imports `chess` nowhere; `otb_chess/chess_backend/` is backed by `otb_chess_core` (`cozy-chess-py==0.1.1`, MIT) and owned implementations, enforced by `tests/test_chess_backend.py::test_third_party_imports_stay_inside_boundary`.

- **Stage 1A — `otb_chess/chess_backend/uci.py`:** ✅ Implemented (direct `subprocess.Popen` UCI protocol client, White-perspective normalization).
- **Stage 1B — `otb_chess/chess_backend/books.py`:** ✅ Implemented (Polyglot `.bin` reader + exact Zobrist hashing).
- **Stage 1C — `otb_chess/chess_backend/notation.py`:** ✅ Implemented (recursive-descent PGN reader/exporter, SAN formatter, `[%clk ...]` extractor).
- **Stage 1D — `otb_chess/chess_backend/rules.py` & remove `chess==1.11.2`:** ✅ Implemented (`chess==1.11.2` removed from `requirements.txt` and `.venv-test`; automatic draws preserved).

---

## 2. Milestone 2 — Third-Party Licensing, Notices & Installer Cleanup

1. **Bundled Engines (`engines/`) — Selected: Option B (Implemented):**
   - Stockfish 19, Fairy-Stockfish 14, and Rodent IV 0.33 are **GPLv3** standalone binaries (`subprocess`, not linked).
   - **Selected Option B:** Bundled as clearly separated standalone aggregate components in `engines/` (and as an independent optional Inno Setup `[Components]` entry `engines`), governed separately from the proprietary OTBMaster3D EULA:
     - `engines/GPL_ENGINES_NOTICE.md` documents GPLv3 Section 5 aggregate separation and GPLv3 Section 6 corresponding source paths/URLs/SHA-256 checksums for all three engines (surfaced offline in `Help > Open Source Licences`).
     - Notice mirrors retained in `licenses/Stockfish/`, `licenses/Fairy-Stockfish/`, and `licenses/Rodent-IV/`.
     - Unified build/staging verification gate `tools/verify_bundled_engines.py` wired into `packaging/windows-folder.spec` and `tools/prepare_installer_payload.py`.
2. **LGPLv3 Compliance for PySide6 / Qt 6 / Shiboken6 — Implemented** *(unless purchasing a Qt Commercial licence)*:
   - Kept PyInstaller `onedir` dynamic deployment (`packaging/windows-folder.spec`) with Qt DLLs/plugins/`.pyd` external to the app executable (enforced by `tests/test_lgpl_bom_compliance.py`).
   - Updated `tools/audit_dependencies.py` and regenerated `third_party_bom.json`, `THIRD_PARTY_NOTICES.md`, `THIRD_PARTY_LICENSES.md`, and `licenses/` for Python 3.13.12 without `python-chess` (covering `cozy-chess-py` MIT, PySide6/Shiboken6/Qt 6.11.2 LGPLv3, Pillow, PyOpenGL, GLFW, OpenJPEG, artwork, and the 3 standalone GPLv3 aggregate engines).
   - Updated `docs/licensing/BUILD_AND_REPLACE.md` for Python 3.13 / Qt 6.11.2 / PySide6 / Shiboken6 wheel versions and replacement instructions (and removed obsolete `python-chess`).
   - LGPLv3 Section 4(a) reverse-engineering carve-out for debugging user-modified LGPLv3 libraries is included in `EULA.txt`.
3. **Remove GPL Open-Source Packaging Artifacts — Implemented *(one minor text cleanup remaining)*:**
   - Replaced root `LICENSE` (GPL-3.0) with commercial EULA (`EULA.txt`, including LGPLv3 Section 4(a) debugging reverse-engineering carve-out and standalone GPLv3 aggregate engine carve-out) and updated `COPYRIGHT.md`, `otb_chess/__init__.py`, `otb_chess_core/__init__.py`, and `packaging/version-info.txt`.
   - Removed `SOURCE_ACCESS.md` and `source/OTBMaster3D-source.zip` generation/packaging from `packaging/windows-folder.spec`, `packaging/windows-installer.iss`, and `tools/prepare_installer_payload.py`.
   - Rewrote [otb_chess/ui/licenses_dialog.py](../otb_chess/ui/licenses_dialog.py) with proprietary copyright and EULA/Open Source Licences/GPLv3 Engine Notices buttons.
   - **Cleanup needed:** `otb_chess/ui/licenses_dialog.py:84` still defaults `status_text` to `'Evaluation / Unactivated'`. Change to `'Full Version (Perpetual Licence)'` (or remove the status line) to match Milestone 4's no-DRM perpetual installer model.

---

## 3. Milestone 3 — Code Protection (Closing the Source)

PyInstaller's default `PYZ` bundles easily reversible `.pyc` files. Before distributing a paid binary:
1. **Native compilation with Cython + MSVC 2022 — Implemented (3.1 & 3.4):**
   - `tools/compile_native_modules.py` compiles all **72** implementation modules under `otb_chess/` and `otb_chess_core/` into native x64 `.pyd` extension modules using Cython 3.3.2 (`Options.docstrings = False`, `Options.embed_pos_in_docstring = False`, `emit_code_comments = False`, `auto_pickle = False`, `nonecheck=False`, `initializedcheck=False`, `unraisable_tracebacks=False`, `embedsignature=False`, `optimize.use_switch=True`, `optimize.unpack_method_calls=True`, `optimize.inline_defnode_calls=True`) and MSVC 2022 (`/O2 /Ob3 /Oi /Ot /GL /Gy /Gw /GF /Zc:inline /guard:cf` + Cython fast-call macros + `/LTCG /OPT:REF /OPT:ICF=5 /DEBUG:NONE /PDBALTPATH:none /Brepro /DYNAMICBASE /HIGHENTROPYVA /NXCOMPAT /GUARD:CF`), leaving only thin `__init__.py` / `__main__.py` package markers.
   - `packaging/windows-folder.spec` runs with `optimize=2` (`-OO` bytecode & runtime), verifies `build/native-modules/native-manifest.json` (fail-closed when `OTB_REQUIRE_NATIVE=1`), removes all compiled module names from `a.pure` (`PYZ`), packages the `.pyd` files as `EXTENSION` entries, rejects `.pdb` debug symbols, and keeps `PySide6` / `shiboken6` / Qt 6.11.2 external for LGPLv3 dynamic replacement.
   - `tools/build_installer.ps1` runs `tools/compile_native_modules.py --clean --optimize --obfuscate` before PyInstaller with `OTB_REQUIRE_NATIVE=1`, `OTB_BUILD_OPTIMIZE=1`, and `OTB_BUILD_OBFUSCATE=1` enabled by default; build-only tools are pinned in `requirements-build.txt` and verified by `tests/test_native_compilation.py`.
2. **Strip non-runtime files & audit `dist/` — Implemented (3.2):**
   - `packaging/windows-folder.spec` excludes `tests`, `tools`, `Cython`, `pytest`, and `chess` from `Analysis`/`PYZ` and fails closed on any non-runtime directories (`tests/`, `tools/`, `docs/`, `.git/`, `source/`, `__pycache__/`) or debug/build artifacts (`.pdb`, `.ilk`, `.exp`, `.lib`, `.map`, `.pxd`, `.pyx`, `.pyc`, `.pyo`, `.pyi`).
   - `packaging/windows-installer.iss` adds defensive `Excludes:` guards against debug symbols and non-runtime directories; `tools/prepare_installer_payload.py` strips obsolete/non-runtime paths and omits raw local `working_tree_status` file paths from `build-info.json`.
   - `tools/audit_dist.py` (wired into `tools/build_installer.ps1` before Inno Setup and tested by `tests/test_dist_audit.py`) audits both the `dist/OTBMaster3D/` filesystem and `OTBMaster3D.exe`'s embedded `PYZ` archive to enforce zero proprietary `.py`/`.pyc` leaks, zero non-runtime/debug leaks, external LGPLv3 `PySide6`/`shiboken6`, valid native x64 `.pyd` modules, external CRT compliance, and standalone GPLv3 engine verification.
3. **Verify frozen execution — Implemented (3.3; clean-VM test deferred to manual release QA):**
   - Extended `otb_chess/packaging_smoke.py` (`--smoke-test`) to verify `%LOCALAPPDATA%\OTBMaster3D` isolation, 3D & 2D OpenGL framebuffers, commercial `EULA.txt` & `engines/GPL_ENGINES_NOTICE.md`, all 3 standalone GPLv3 engines (Stockfish 19, Fairy-Stockfish 14, Rodent IV), opening books, PGN roundtrip, puzzles DB + progress store, bookmarks persistence, offline Lichess PKCE + Windows DPAPI roundtrip, `waveOut` audio, native `.pyd` provenance, and external LGPLv3 `PySide6`/`shiboken6` module loading.
   - Added `tools/run_frozen_smoke.py` (wired into `tools/build_installer.ps1` before Inno Setup) and `tests/test_frozen_smoke.py`. Clean-VM / no-dev-tools installer QA remains manual prior to public release.
4. **Final pre-release hardening & obfuscation pass — Implemented (`v2.4.3`–`v2.4.4`, Milestone 3.4):**
   - Staging-only `_StripAndOptimizeAST` pass in `tools/compile_native_modules.py` strips docstrings, `assert` checks, and dead `__debug__`/`False` branches inside `build/native-modules-temp/src/` without mutating repository source files.
   - Cython opaque `mNNN.c` compilation units + `_scrub_c_source_paths` erase build-host filenames, `__pyx_f[]` path tables, and remaining `.py` path literals before compilation.
   - MSVC whole-program optimization & binary hardening (`/GL /Zc:inline /guard:cf` + `/LTCG /OPT:REF /OPT:ICF=5 /DEBUG:NONE /PDBALTPATH:none /Brepro /DYNAMICBASE /HIGHENTROPYVA /NXCOMPAT /GUARD:CF`) plus PyInstaller `-OO` runtime/bytecode optimization, verified post-build by `_check_pyd_hardening` (host paths, PDB debug directories, `PyInit_*`-only export tables), `tests/test_native_compilation.py`, `tests/test_dist_audit.py`, and `tests/test_frozen_smoke.py`.

---

## 4. Milestone 4 — Distribution, Code Signing & Commercial Ops

Commercial model: **One-time purchase, perpetual installer (`OTBMaster3D-<ver>-Setup.exe`) — no licensing modules, DRM, or online activation.** Once purchased, the customer receives the full unlocked installer for life.

1. **Payment & Digital Delivery (Merchant of Record / Storefront):**
   - Sell the full Windows installer as a one-time purchase via a Merchant of Record such as **Lemon Squeezy**, **Paddle**, **Gumroad**, **itch.io**, or **Microsoft Store** (handles global VAT/GST/sales tax, invoicing, refunds, and lifetime re-download links for buyers).
   - **No in-app licensing/activation module:** All features (MultiPV=2 post-game review, Evaluation Graph, Move Variations, Rodent IV personalities, custom themes/backgrounds) are unlocked out of the box with no `licensing.py`, licence keys, or telemetry.
2. **Windows Authenticode Code Signing:**
   - Sign both `OTBMaster3D.exe` and `OTBMaster3D-<ver>-Setup.exe` (e.g., via Azure Trusted Signing or an EV/OV Authenticode certificate + timestamp server) inside `tools/build_installer.ps1` so Windows SmartScreen does not block paid downloads.
3. **Final Release Build & QA:**
   - Latest installer built: `installer-output/OTBMaster3D-2.4.4-Setup.exe` (`201,428,610` bytes, SHA-256 `9D850DD2EE344AD4870D7F9AEE833053C01AD81B4953A6DDB6896B9EFAC7B38E`, published as GitHub Release `v2.4.4`). Fix the minor `Help > About` `status_text` string in a subsequent release if desired.
   - Run a clean-VM Windows 10/11 test (no Python, no VS Build Tools) covering install, first launch, splash screen, 3D/2D rendering, Stockfish/Fairy-Stockfish/Rodent IV, PGN/bookmarks/puzzles, Lichess login, and uninstall.
4. **Legal & Ops Checklist:**
   - Complete legal counsel review of `EULA.txt`, LGPLv3 compliance, and bundled GPLv3 engine aggregate distribution.
   - Publish hosted **EULA / Terms of Service** and **Privacy Policy** (covering storefront/payment processing and Lichess OAuth client usage).
   - Optionally add an in-app update check (`Help > Check for Updates…`) or customer portal link so existing buyers can download new releases.
