# Bundled opening repertoires

Source: https://github.com/lichess-org/chess-openings (downloaded 2026-09-18).
Original TSV files and CC0 dedication are preserved in `sources/`.

- `lichess-all.bin`: 7,991 position/move entries from all 3,810 named lines.
- `lichess-e4.bin`: 4,108 entries from lines beginning 1.e4.
- `lichess-d4.bin`: 2,724 entries from lines beginning 1.d4.
- `lichess-unorthodox.bin`: 674 entries from ECO A00 / non-standard White first moves and unusual Black replies to 1.e4/1.d4/1.c4/1.Nf3 (excluding standard White first moves at the root position).
- `lichess-gambits.bin`: 3,389 entries from named gambit lines across all ECO codes.

Built with `python tools/build_opening_books.py`. The converter includes up to
24 plies per line, merges transpositions, and writes sorted Polyglot records.
Weights count named lines, not popularity, wins, or engine evaluations. Some
named gambits are intentionally unsound; these books are for opening variety.
The app falls back to its selected engine when a position is outside the book.

The data is public domain / CC0, credited to the Lichess opening-data contributors.
Generated books retain that dedication.

## Optional community Polyglot books

These additional `.bin` files were downloaded for local variety and offbeat play.
Unlike the CC0 Lichess books above, they are community-compiled books with
separate or unverified commercial redistribution terms — review provenance
before including them in any commercial release.

From [jromang/picochess](https://github.com/jromang/picochess) (`master/books/`):
- `picochess-fun.bin`: 4,046 entries (originally `g-fun.bin`) — fun/offbeat lines across all 20 first moves.
- `picochess-flank.bin`: 17,930 entries (originally `b-flank.bin`) — flank and fianchetto openings.
- `picochess-varied.bin`: 92,229 entries (originally `h-varied.bin`) — broad high-variety repertoire.
- `picochess-larsen.bin`: 63,368 entries (originally `n-larsen.bin`) — Bent Larsen's offbeat systems.

From [ChrisWhittington/polyglot-books](https://github.com/ChrisWhittington/polyglot-books) (`v1.0` release):
- `daring.bin`: 19,152 entries (from `Daring.zip`) — sharp and speculative lines.
- `variety.bin`: 11,387 entries (from `Variety.zip`) — high-branching variety book.
