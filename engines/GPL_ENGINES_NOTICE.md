# Standalone GPLv3 Chess Engines — Aggregate Component Notice

## Separate Licensing & Mere Aggregation (GNU GPLv3 Section 5)

This installation may include the following independent, third-party UCI chess engines inside the `engines/` directory:

- **Stockfish 19** (`engines/stockfish-19/`)
- **Fairy-Stockfish 14** (`engines/fairy-stockfish-14/`)
- **Rodent IV 0.33** (`engines/rodent-iv/`)

These chess engines are **separate, standalone programs** distributed alongside OTBMaster3D solely as an aggregate compilation (GNU GPLv3 Section 5). OTBMaster3D launches them exclusively as external child processes over standard I/O pipes using the open text-based Universal Chess Interface (UCI) protocol. No engine source code, object code, or library is linked into, compiled with, or imported by OTBMaster3D.

- **Each engine is licensed independently under the GNU General Public License, version 3 (or later)** (`GPL-3.0-or-later`), **separately from** the OTBMaster3D application licence / End User License Agreement (EULA).
- Nothing in any OTBMaster3D EULA restricts the rights granted to you under the GNU GPLv3 with respect to Stockfish, Fairy-Stockfish, or Rodent IV.
- You are free to run, inspect, copy, modify, redistribute, and replace the executables in `engines/` under the terms of the GNU GPLv3. You may also install OTBMaster3D without these engines or point OTBMaster3D at any other UCI-compatible engine via **Engine → Engine Settings**.

---

## Corresponding Source & Integrity Manifest (GNU GPLv3 Section 6)

Full GPLv3 licence texts, upstream credits, build instructions, and corresponding source code are retained offline beside each installed engine directory and mirrored under `licenses/`:

### 1. Stockfish 19
- **Licence:** GNU GPLv3 (`GPL-3.0-or-later`)
  - Local text: `engines/stockfish-19/stockfish/Copying.txt` and `licenses/Stockfish/Copying.txt`
  - Authors & credits: `engines/stockfish-19/stockfish/AUTHORS` and `licenses/Stockfish/AUTHORS`
- **Executable:** `engines/stockfish-19/stockfish/stockfish-windows-x86-64-universal.exe`
  - SHA-256: `45bc8e4969147db9c2eb533810637994619bff0eacc81ccfd9854394901bcbd0`
- **Offline Corresponding Source:** `engines/stockfish-19/stockfish/src/` (complete C++ source, `Makefile`, `evaluate.h`, and `scripts/net.sh`; default NNUE network identifier `nn-1a298aa575a0.nnue`, retrievable via `scripts/net.sh` from `https://github.com/official-stockfish/networks/raw/master/nn-1a298aa575a0.nnue`)
- **Pinned Upstream Release & Source Tree:**
  - Release archive: `https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-windows-x86-64-universal.zip` (SHA-256: `3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7`)
  - Source repository tag: `https://github.com/official-stockfish/Stockfish/tree/sf_19`

### 2. Fairy-Stockfish 14
- **Licence:** GNU GPLv3 (`GPL-3.0-or-later`)
  - Local text: `engines/fairy-stockfish-14/Copying.txt` and `licenses/Fairy-Stockfish/Copying.txt`
  - Authors & credits: `engines/fairy-stockfish-14/AUTHORS` and `licenses/Fairy-Stockfish/AUTHORS`
- **Executable:** `engines/fairy-stockfish-14/fairy-stockfish_x86-64.exe` (standard chess mode, `Use NNUE=false`, no external model files)
  - SHA-256: `28d5c18fd7352d66800d13e1fdd57ba7d64d95c38d93642fd12cbd89e9d0ed73`
- **Offline Corresponding Source:** `engines/fairy-stockfish-14/fairy-stockfish-14.zip`
  - SHA-256: `ba21ae5681cfa365293abe34301e7e645f3ce6a49db00d42cf2830585879e2d8`
- **Pinned Upstream Release & Source Archive:**
  - Release: `https://github.com/fairy-stockfish/Fairy-Stockfish/releases/tag/fairy_sf_14`
  - Source archive: `https://codeload.github.com/fairy-stockfish/Fairy-Stockfish/zip/refs/tags/fairy_sf_14`

### 3. Rodent IV 0.33
- **Licence:** GNU GPLv3 (`GPL-3.0-or-later`)
  - Local text: `engines/rodent-iv/LICENSE` and `licenses/Rodent-IV/LICENSE`
  - Authors & credits: Pawel Koziol, Bernhard C. Maerz, Pablo Vazquez (Sungorus), and opening-book contributors (`engines/rodent-iv/UPSTREAM-README.md`, `licenses/Rodent-IV/UPSTREAM-README.md`, `engines/rodent-iv/books/#readme.txt`)
- **Executable:** `engines/rodent-iv/rodent-iv.exe` (SHA-256 and compiler flags recorded in `engines/rodent-iv/manifest.json`)
- **Offline Corresponding Source & Build Recipe:**
  - Source archive: `engines/rodent-iv/rodent-iv-source.zip` (SHA-256: `5d35c65bfccd58fe74a73b58434ec1542f4aabc45b343163b277870c681f7773`)
  - Build script & manifest: `engines/rodent-iv/install_rodent.py`, `engines/rodent-iv/manifest.json`
- **Pinned Upstream Revision:**
  - Source tree: `https://github.com/nescitus/rodent-iv/tree/e8d84c8c8c189a1cf4eb27c578fc573af3b916d2`
  - Source archive: `https://codeload.github.com/nescitus/rodent-iv/zip/e8d84c8c8c189a1cf4eb27c578fc573af3b916d2`
