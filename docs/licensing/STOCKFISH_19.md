# Stockfish 19

Stockfish 19 provides the high-strength built-in difficulty presets (1600–2500 and Full strength) and post-game / live position analysis.

## Standalone Aggregate Boundary (GNU GPLv3 Section 5)

Stockfish 19 is distributed as a **separate, standalone aggregate executable** under `engines/stockfish-19/`, independently of OTBMaster3D's application licence / EULA. OTBMaster3D communicates with it strictly over standard I/O pipes using the open UCI protocol and does not link against or import any Stockfish code. See `engines/GPL_ENGINES_NOTICE.md`.

## Retained Materials (GNU GPLv3 Section 6)

- **Official release:** https://github.com/official-stockfish/Stockfish/releases/tag/sf_19
- **Release archive:** `https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-windows-x86-64-universal.zip`
  - Archive SHA-256: `3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7`
- **Executable:** `engines/stockfish-19/stockfish/stockfish-windows-x86-64-universal.exe`
  - Executable SHA-256: `45bc8e4969147db9c2eb533810637994619bff0eacc81ccfd9854394901bcbd0`
- **Source tree:** https://github.com/official-stockfish/Stockfish/tree/sf_19
- **Offline corresponding source & notices:**
  - Complete C++ source, `Makefile`, `evaluate.h`, and `scripts/net.sh` retained inside `engines/stockfish-19/stockfish/src/` and `engines/stockfish-19/stockfish/scripts/`.
  - Default embedded NNUE network identifier in `src/evaluate.h`: `nn-1a298aa575a0.nnue` (retrievable via `scripts/net.sh` from `https://github.com/official-stockfish/networks/raw/master/nn-1a298aa575a0.nnue`).
  - Original GPL-3.0-or-later licence text (`Copying.txt`), `AUTHORS`, and `README.md` are retained in both `engines/stockfish-19/stockfish/` and `licenses/Stockfish/`.

## Verification

`tools/install_stockfish.py` pins and verifies the official release archive and executable SHA-256, mirrors notices to `licenses/Stockfish/`, and verifies required GPLv3 notice and source files. `tools/verify_bundled_engines.py` enforces this check alongside Fairy-Stockfish 14, Rodent IV 0.33, and `engines/GPL_ENGINES_NOTICE.md` prior to PyInstaller and installer staging.
