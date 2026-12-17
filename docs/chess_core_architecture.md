# Chess Core Architecture (`v2.4.4`)

## Production Boundary

Physical decoupling and provider replacement are complete. Production execution flows cleanly through `otb_chess/chess_backend` and the MIT-licensed `otb_chess_core` adapter (`cozy-chess-py==0.1.1`), with **zero `python-chess` imports** anywhere in the codebase or frozen distribution:

```text
Qt UI / 2D & 3D OpenGL Rendering
    -> Chess3D and controller mixins
    -> otb_chess.chess_backend.position.ChessPosition
    -> otb_chess.chess_backend (rules / notation / uci / books / values)
    -> otb_chess_core (MIT bitboard rules engine via cozy-chess-py)
```

Compatibility shims on `ChessPosition` (`legacy_board` aliasing and draft setup editing) remain intentionally supported so setup dialogs, rendering, and legacy tests interoperate smoothly without maintaining two mutable game states.

## Responsibilities and Ownership

`ChessPosition` exposes legal moves/targets, move validation and execution, undo, promotion handling, capture/castling metadata, owned piece values, check/checkmate/stalemate/insufficient-material status, castling and en-passant state, SAN/UCI formatting, FEN validation, and variation/comment-preserving PGN import/export. It also supplies independent variation preview positions and captured-material accounting.

`termination()` delegates to `otb_chess/chess_backend/rules.py` policy: automatic endings in priority order for **King captured** (when Experimental Hustler Mode is enabled), **Checkmate**, **Stalemate**, **Draw - insufficient material**, **Draw - fifty-move rule**, and **Draw - threefold repetition**. Draws depend strictly on the position reached on the board. `loss_outcome()` centralizes timeout/resignation material adjudication (`Draw - timeout/resignation with insufficient material` vs `White`/`Black wins`), while `GameActions` and `Chess3D` own match state fields (`game_started`, `game_over`, `_declared_result`, `result_text`). `otb_chess_core.Board` and `rules.Board` maintain per-version caches (`fen`, `root_fen`, `legal_moves`, `moves_tuple`, `piece_map`, `is_check`) invalidated atomically on every state mutation.

`GameDocuments.position` holds the facade for the displayed controller board. Its `board` property aliases `position.legacy_board`; `from_board(copy=False)` borrows an existing board without duplicating mutable history. During move review, `_review_live` preserves the authoritative live board while the controller displays an earlier ply (`history_position()` always exports from the authoritative line).

## FEN and Transfer Contracts

- **Engine Play & Analysis:** Uses `history()` with normalized FEN where en-passant targets appear only when a legal EP capture exists (`en_passant='legal'`), preserving `root_fen` and every move for repetition awareness.
- **Bookmarks & Position Recovery:** Uses `history(raw_ep=True)` and `from_history(..., raw_ep=True)` so raw FEN en-passant targets (`en_passant='fen'`), castling rights, and halfmove/fullmove counters roundtrip cleanly; missing or invalid optional move history falls back cleanly to the authoritative stored FEN.
- **PGN & Session Recovery:** Preserves annotated game trees, `[%clk ...]` clock comments, headers, nonstandard FEN roots, and results via `otb_chess/chess_backend/notation.py`.

## Dependency Rules & Module Ownership

`otb_chess_core` imports only standard library helpers and `cozy_chess_py`. Direct third-party chess package imports (`cozy_chess_py` / `otb_chess_core`) remain strictly isolated behind `otb_chess/chess_backend/` and are banned from UI, graphics, services, and core modules — enforced automatically by `tests/test_chess_backend.py` and `tests/test_otb_chess_core.py`.

| Module | Ownership & Role |
| --- | --- |
| `otb_chess_core/` | Active MIT-licensed bitboard rules engine (`Board`, `Move`, `Piece`) wrapping `cozy-chess-py==0.1.1` |
| `otb_chess/chess_backend/values.py` | Owned color, piece type, and square indexing constants |
| `otb_chess/chess_backend/rules.py` | Production `Board`, draft setup editing, repetition & 50-move tracking, material/mate/stalemate adjudication, and `termination_reason()` |
| `otb_chess/chess_backend/notation.py` | Clean-room PGN lexer, recursive variation parser/serializer, SAN parser/formatter, and `[%clk]` extractor |
| `otb_chess/chess_backend/uci.py` | Standalone subprocess UCI engine client (`UciTransport` + 15s readiness watchdog) and MultiPV evaluation normalization |
| `otb_chess/chess_backend/books.py` | Polyglot `.bin` opening book binary reader and Zobrist hashing |
| `otb_chess/chess_backend/position.py` | `ChessPosition` facade, `History` snapshots, `Termination`, and normalized/raw FEN boundary contracts |

## Verification

- **Architecture & Import Boundary:** `tests/test_chess_backend.py`, `tests/test_otb_chess_core.py`, `tests/test_chess_position.py`, and `tests/test_notation_boundary.py`.
- **Chess Correctness & Documents:** `tests/test_chess_correctness.py` and `tests/test_documents.py`.
- **CI Execution:** Verified continuously on Python 3.13 (`windows-latest`) in `.github/workflows/windows-ci.yml` without `python-chess` installed.
