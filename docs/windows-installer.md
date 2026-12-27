# Windows Installer & Native Build Guide (`v2.4.5`)

The commercial Windows installer targets **Windows 10 or later (x64)** and is built with **Python 3.13**, **Cython 3.3.2**, **MSVC 2022 (`cl` / `link` with `/LTCG` + Control Flow Guard)**, **PyInstaller 6.22.3 (`-OO`)**, and **Inno Setup 6.4.3**.
Users do not need Python or build tools installed separately.

- **Latest installer release:** [`OTBMaster3D-2.4.5-Setup.exe`](https://github.com/nork79/OTBMaster3D/releases/tag/v2.4.5) (`201,742,034` bytes)
- **SHA-256:** `08001605E01A5695FC8170DC62C82F3216443140847086774829C428A215BC21`

Version-specific installer assets and validation belong to their matching GitHub release on [OTBMaster3D Releases](https://github.com/nork79/OTBMaster3D/releases); always verify clean-VM installation/upgrade/uninstall before shipping a release externally.

## Runtime Prerequisites & Install Layout

- **Hardware / OS:** Windows 10/11 x64 with a GPU driver supporting **OpenGL 2.1+**.
- **Microsoft Visual C++ x64 Redistributable (`14.44.35211.0+`):** Required separately from Microsoft (not bundled inside the installer payload). Setup checks for it at launch (including silent installs) and opens Microsoft's official download page if missing; see [Microsoft remediation](licensing/MICROSOFT_RUNTIME_REMEDIATION.md).
- **Per-User Install Paths:** Installs under `%LOCALAPPDATA%\Programs\OTBMaster3D`, creates a Start menu shortcut (plus an optional desktop shortcut), and isolates user settings (`config.json`), session recovery (`session.json`), SQLite game history (`games_history.db`), bookmarks (`bookmarks.json`), Lichess DPAPI credentials (`lichess_auth.json`), and puzzle progress under `%LOCALAPPDATA%\OTBMaster3D`. Uninstalling removes program files and shortcuts while preserving user data.
- **Separated Installer Components:** Core proprietary application (`main`) and optional **Standalone GPLv3 Chess Engines** (`engines`: Stockfish 19, Fairy-Stockfish 14, and Rodent IV 0.33 with personalities and books).

## Build Pipeline (`tools/build_installer.ps1`)

Create the dedicated Python 3.13 environment and install runtime + build dependencies:

```powershell
powershell -NoProfile -File tools/setup_test_env.ps1 -Python C:\path\to\Python313\python.exe
.\.venv-test\Scripts\python.exe -m pip install -r requirements-build.txt pyinstaller==6.22.3
```

Native build prerequisites:
- Licensed **Visual Studio 2022 C++ toolchain & Windows SDK** (`OTB_VS_ROOT` / `OTB_CRT_ROOT` supported for custom paths).
- **Inno Setup 6.4.3+** (`ISCC.exe`).
- **MinGW-w64 `g++`** (needed only when building Rodent IV on a fresh checkout; already-verified `engines/rodent-iv` installations are reused after `tools/verify_bundled_engines.py` passes).

Run a **standard** (default, fast recompilation) build from the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\build_installer.ps1 -Version 2.5.4
```

Run a **commercial** (obfuscated, optimized, hardened native Cython release) build by passing `-Commercial` (or `-Profile commercial`):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\build_installer.ps1 -Version 2.5.4 -Commercial
```

Or specify explicit Python / Inno Setup paths:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\build_installer.ps1 -Version 2.5.4 -Python .\.venv-test\Scripts\python.exe -Compiler 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
```

### Build Profiles

| Profile | Flag | Purpose | Pipeline Differences |
|---|---|---|---|
| **Standard** *(default)* | *(none)*, `-Standard`, or `-Profile standard` | Fast local recompilation & iteration | Reuses verified GLFW 3.4 & icon (`--ensure`), skips Cython native compilation (pure-Python `PYZ`, `optimize=0`), caches PyInstaller work dir across consecutive standard builds, Inno Setup `Compression=zip/1` (`SolidCompression=no`). |
| **Commercial** | `-Commercial` or `-Profile commercial` | Obfuscated, optimized, hardened release | Rebuilds GLFW 3.4 & icon, runs full Cython AST-strip + opaque `mNNN.c` + path-scrub + MSVC `/O2 /Ob3 /GL /LTCG /guard:cf`, PyInstaller `--clean` (`optimize=2` / `-OO`), fail-closed `.pyd` & `PYZ` leak audit, Inno Setup `Compression=lzma2` (`SolidCompression=yes`). |

In the `commercial` profile, optimization and obfuscation are enabled by default (pass `-NoOptimize` or `-NoObfuscate` only for local diagnostics). Add `-DryRun` to validate version parsing and display output paths without modifying files or compiling binaries. When `-Version` is omitted, `tools/build_installer.ps1` reads the version from `otb_chess/version.py` and keeps `packaging/version-info.txt` and `packaging/windows-installer.iss` synchronized.

### Pipeline Stages

1. **Pre-flight & Compliance Checks:** Runs syntax checks, unit tests (without `python-chess`), `tools/audit_dependencies.py`, and `tools/verify_bundled_engines.py`.
2. **AST Optimization & Native Cython Compilation (`tools/compile_native_modules.py --clean --optimize --obfuscate`):**
   - Stages AST-stripped source copies in `build/native-modules-temp/src/` (stripping docstrings, `assert` checks, and dead `__debug__`/`False` branches without touching git-tracked source files).
   - Compiles all **76** implementation modules under `otb_chess/` and `otb_chess_core/` using Cython 3.3.2 (`nonecheck=False`, `initializedcheck=False`, `unraisable_tracebacks=False`, `embedsignature=False`, `auto_pickle=False`, `optimize.use_switch=True`, `optimize.unpack_method_calls=True`, `optimize.inline_defnode_calls=True`) into opaque `mNNN.c` compilation units with `__pyx_f[]` and `.py` literal path scrubbing.
   - Compiles and links both `.pyd` extensions and GLFW 3.4 with MSVC 2022 `/O2 /Ob3 /Oi /Ot /GL /Gy /Gw /GF /Zc:inline /guard:cf` (+ Cython fast-call/dict-version/GIL macros) and `/LTCG /OPT:REF /OPT:ICF=5 /DEBUG:NONE /PDBALTPATH:none /Brepro /DYNAMICBASE /HIGHENTROPYVA /NXCOMPAT /GUARD:CF`, then runs `_check_pyd_hardening` to verify zero host path/username leaks, zero PDB debug directories, and strict `PyInit_*`-only PE export tables.
3. **PyInstaller `onedir` Bundle (`packaging/windows-folder.spec`):**
   - Builds with `optimize=2` (`-OO` bytecode and runtime flags) and `OTB_REQUIRE_NATIVE=1` using `build/native-modules/native-manifest.json`.
   - Excludes all compiled proprietary module names from `a.pure` (`PYZ`) and packages the 76 `.pyd` extensions directly.
   - Keeps `PySide6`, `shiboken6`, and Qt 6.11.2 DLLs external (`onedir`) under `LGPL-3.0-only`, and excludes tests, tools, source files, `.pyc`, and `.pdb` symbols.
4. **Distribution Audit (`tools/audit_dist.py`):** Inspects both `dist/OTBMaster3D/` and `OTBMaster3D.exe`'s embedded `PYZ` archive to fail closed on any proprietary `.py`/`.pyc`, debug artifacts, non-runtime folders, or missing LGPLv3/GPLv3 notices.
5. **Frozen Smoke Test (`tools/run_frozen_smoke.py` -> `OTBMaster3D.exe --smoke-test`):** Exercises frozen startup, `%LOCALAPPDATA%\OTBMaster3D` isolation, 3D & 2D OpenGL framebuffers, offline notices (`EULA.txt`, `engines/GPL_ENGINES_NOTICE.md`), Stockfish 19 / Fairy-Stockfish 14 / Rodent IV execution, Polyglot books, PGN roundtrip, puzzles DB, bookmarks, Windows DPAPI roundtrip, `waveOut` audio, native `.pyd` loading, and external Qt replacement verification.
6. **Installer Packaging (`packaging/windows-installer.iss`):** Builds `installer-output/OTBMaster3D-<version>-Setup.exe` with Inno Setup (`[Components]` separating `main` from optional `engines`).

## Licensing Payload & Notes

- **Commercial Application Licence:** Packages [EULA.txt](../EULA.txt) (including LGPLv3 Section 4(a) user debugging carve-out and GPLv3 aggregate engine carve-out) and [COPYRIGHT.md](../COPYRIGHT.md).
- **Third-Party Notices:** Includes [THIRD_PARTY_LICENSES.md](../THIRD_PARTY_LICENSES.md), [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md), [third_party_bom.json](../third_party_bom.json), [licenses/Qt/LGPL-3.0.txt](../licenses/Qt/LGPL-3.0.txt), and [engines/GPL_ENGINES_NOTICE.md](../engines/GPL_ENGINES_NOTICE.md).
- **Closed-Source Packaging:** No application source zip or `SOURCE_ACCESS.md` is shipped; `python-chess` is not used or bundled anywhere. Retained corresponding source archives apply solely to external open-source aggregate components (`engines/` and bundled libraries) per `engines/GPL_ENGINES_NOTICE.md` and `docs/licensing/BUILD_AND_REPLACE.md`.
- **Signing Status:** Installers are not yet Authenticode-signed in `tools/build_installer.ps1` (scheduled under Milestone 4 before public commercial release).
