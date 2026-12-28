"""Build Polyglot repertoire books from the CC0 Lichess opening TSV files."""
from collections import Counter
import csv
from pathlib import Path
import struct

from otb_chess.chess_backend.books import encode_move, zobrist_hash
from otb_chess.chess_backend.notation import read_pgn
from otb_chess_core import Board


_STANDARD_WHITE_FIRST = {"e2e4", "d2d4", "c2c4", "g1f3"}
_STANDARD_BLACK_REPLIES = {
    "e2e4": {"e7e5", "c7c5", "e7e6", "c7c6", "d7d6", "g7g6", "d7d5", "g8f6"},
    "d2d4": {"d7d5", "g8f6", "e7e6", "d7d6", "g7g6", "c7c5", "f7f5"},
    "c2c4": {"e7e5", "c7c5", "g8f6", "e7e6", "c7c6", "g7g6", "d7d5", "d7d6", "b7b6"},
    "g1f3": {"d7d5", "g8f6", "c7c5", "e7e6", "g7g6", "d7d6", "c7c6", "b7b6"},
}


def build(folder):
    entries = {name: Counter() for name in ("all", "e4", "d4", "unorthodox", "gambits")}
    lines = 0
    for source in sorted((folder / "sources").glob("*.tsv")):
        for row in csv.DictReader(source.open(encoding="utf-8"), delimiter="\t"):
            doc = read_pgn(row["pgn"] + " *\n")[0]
            moves = doc.history.moves
            if not moves:
                continue
            first_uci = moves[0].uci()
            second_uci = moves[1].uci() if len(moves) > 1 else ""
            group = {"e2e4": "e4", "d2d4": "d4"}.get(first_uci)
            is_unorthodox_white = (row["eco"] == "A00") or (first_uci not in _STANDARD_WHITE_FIRST)
            is_unorthodox_black = (
                (not is_unorthodox_white)
                and bool(second_uci)
                and (first_uci in _STANDARD_BLACK_REPLIES)
                and (second_uci not in _STANDARD_BLACK_REPLIES[first_uci])
            )
            is_gambit = "gambit" in row["name"].lower()
            board = Board(doc.history.root_fen)
            for ply, move in enumerate(moves[:24]):
                raw = encode_move(board, move)
                key = (zobrist_hash(board), raw)
                entries["all"][key] += 1
                if group:
                    entries[group][key] += 1
                if is_gambit:
                    entries["gambits"][key] += 1
                if is_unorthodox_white or (is_unorthodox_black and ply >= 1):
                    entries["unorthodox"][key] += 1
                board.push(move)
            lines += 1
    for name, counts in entries.items():
        path = folder / f"lichess-{name}.bin"
        with path.open("wb") as stream:
            for (key, raw), count in sorted(counts.items()):
                stream.write(struct.pack(">QHHI", key, raw, min(count, 65535), 0))
        print(f"{path.name}: {len(counts)} entries")
    print(f"Source: {lines} opening lines")


if __name__ == "__main__":
    build(Path(__file__).resolve().parents[1] / "books")
