# Replacing `python-chess` — Migration Record (Complete)

**Status: Complete (`v2.0`–`v2.4.3`).** All four migration stages finished in Milestone 1 of the commercial transition. `python-chess` (`chess==1.11.2`) has been completely removed from `requirements.txt`, runtime imports, test environments, and frozen Windows distributions.

## Completed State

All production chess functionality runs through application-owned modules in `otb_chess/chess_backend/` backed by `otb_chess_core` (`cozy-chess-py==0.1.1`, MIT licence) on **64-bit Python 3.13 (Windows x64)**.
Architectural boundaries are enforced continuously by `tests/test_chess_backend.py::test_no_python_chess_imports_in_production` and `tests/test_chess_backend.py::test_third_party_imports_stay_inside_boundary`.

| Boundary Module (`otb_chess/chess_backend/`) | Replaced Component | Current Implementation |
| --- | --- | --- |
| `values.py` | Constants & square coordinates | Application-owned piece types, colors (`WHITE`/`BLACK`), square constants, and helpers (zero third-party deps) |
| `uci.py` *(Stage 1A)* | `chess.engine` | Direct `subprocess.Popen` UCI protocol client, White-perspective score normalization, MultiPV parsing, and 15s readiness watchdog |
| `books.py` *(Stage 1B)* | `chess.polyglot` | Clean-room Polyglot `.bin` binary reader and Zobrist key hasher |
| `notation.py` *(Stage 1C)* | `chess.pgn` / SAN formatting | Owned PGN lexer, recursive variation parser/serializer, SAN formatter/parser, and `[%clk ...]` extractor |
| `rules.py` *(Stage 1D)* | `chess.Board` / `Move` / `Piece` | Owned `Board`, draft setup editing, repetition/halfmove counters, check/mate/stalemate/material draws, backed by `otb_chess_core` (`cozy-chess-py`) |
| `position.py` | Direct controller coupling | Immutable transfer `History`, `ChessPosition` domain facade, `Termination`, `loss_outcome()`, normalized vs raw EP FEN contracts |

## Verification

- **Import & Dependency Isolation:** `tests/test_chess_backend.py` verifies zero `chess` (`python-chess`) imports in production code and confines `otb_chess_core` imports cleanly inside `otb_chess/chess_backend/`.
- **Bitboard & Rules Correctness:** `tests/test_otb_chess_core.py`, `tests/test_chess_correctness.py`, and `tests/test_chess_position.py` cover perft legal move counts, pinned/en-passant legality, castling through check, all underpromotions, repetition tracking, 50-move counters, material draws, and push/undo consistency.
- **Notation & Engine Contracts:** `tests/test_notation_boundary.py`, `tests/test_documents.py`, and `tests/test_engine_features.py` verify SAN/PGN variation roundtrips, Polyglot books, and UCI engine protocol behavior.
- **Clean Environment Gate:** CI runs in a dedicated Python 3.13 environment without `python-chess` installed.

## Commercial Distribution Licensing

Removing `python-chess` eliminated its GPL-3.0 copyleft obligation from the Python chess rules layer while keeping third-party dependencies cleanly audited (`tools/audit_dependencies.py`):

- **OTBMaster3D Application:** Proprietary commercial software ([EULA.txt](../EULA.txt), [COPYRIGHT.md](../COPYRIGHT.md)).
- **`otb_chess_core` (`cozy-chess-py`):** Permissive MIT licence ([THIRD_PARTY_LICENSES.md](../THIRD_PARTY_LICENSES.md)).
- **UI Framework (`PySide6` / `Shiboken6` / `Qt 6.11.2`):** Deployed dynamically (`onedir`) under `LGPL-3.0-only` ([docs/licensing/BUILD_AND_REPLACE.md](licensing/BUILD_AND_REPLACE.md)).
- **Bundled Engines (`engines/`):** Stockfish 19, Fairy-Stockfish 14, and Rodent IV 0.33 ship as separate standalone GPLv3 aggregate binaries ([engines/GPL_ENGINES_NOTICE.md](../engines/GPL_ENGINES_NOTICE.md)).
