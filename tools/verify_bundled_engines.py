"""Verify all bundled standalone GPLv3 chess engines, source archives, and notices."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import install_fairy_stockfish
import install_rodent
import install_stockfish

_REQUIRED_NOTICE_TERMS = (
    "Stockfish 19",
    "Fairy-Stockfish 14",
    "Rodent IV",
    "GPL",
    "aggregate",
)

_LICENSE_MIRRORS = (
    ("engines/stockfish-19/stockfish/Copying.txt", "licenses/Stockfish/Copying.txt"),
    ("engines/stockfish-19/stockfish/AUTHORS", "licenses/Stockfish/AUTHORS"),
    ("engines/fairy-stockfish-14/Copying.txt", "licenses/Fairy-Stockfish/Copying.txt"),
    ("engines/fairy-stockfish-14/AUTHORS", "licenses/Fairy-Stockfish/AUTHORS"),
    ("engines/rodent-iv/LICENSE", "licenses/Rodent-IV/LICENSE"),
    ("engines/rodent-iv/UPSTREAM-README.md", "licenses/Rodent-IV/UPSTREAM-README.md"),
)


def verify_all(root=ROOT, *, check_license_mirrors: bool = True) -> None:
    """Validate all three standalone GPLv3 engines and their aggregate notices."""
    base = Path(root)
    install_stockfish.verify_installation(base / "engines" / "stockfish-19")
    install_fairy_stockfish.verify_installation(base / "engines" / "fairy-stockfish-14")
    install_rodent.verify_installation(base / "engines" / "rodent-iv")

    notice_path = base / "engines" / "GPL_ENGINES_NOTICE.md"
    if not notice_path.is_file():
        raise RuntimeError(f"Missing standalone GPLv3 engines notice: {notice_path}")
    notice_text = notice_path.read_text(encoding="utf-8")
    for term in _REQUIRED_NOTICE_TERMS:
        if term not in notice_text:
            raise RuntimeError(f"engines/GPL_ENGINES_NOTICE.md missing required term: {term}")

    if check_license_mirrors:
        for engine_rel, mirror_rel in _LICENSE_MIRRORS:
            engine_file = base / engine_rel
            mirror_file = base / mirror_rel
            if not mirror_file.is_file():
                raise RuntimeError(f"Missing mirrored engine licence file: {mirror_rel}")
            if mirror_file.read_bytes() != engine_file.read_bytes():
                raise RuntimeError(f"Engine licence mirror out of sync: {mirror_rel}")


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    target = Path(args[0]) if args else ROOT
    check_mirrors = "--no-mirrors" not in args
    if args and args[0] == "--no-mirrors":
        target = ROOT
    verify_all(target, check_license_mirrors=check_mirrors)
    print(f"Verified all standalone GPLv3 bundled engines and notices in {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
