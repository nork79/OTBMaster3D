"""Install and verify the pinned official Windows x64 Stockfish 19 release and source."""
import hashlib
from pathlib import Path
import shutil
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "19"
URL = "https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-windows-x86-64-universal.zip"
SHA256 = "3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7"
EXE_RELPATH = "stockfish/stockfish-windows-x86-64-universal.exe"
EXE_SHA256 = "45bc8e4969147db9c2eb533810637994619bff0eacc81ccfd9854394901bcbd0"
NOTICE_FILES = ("Copying.txt", "AUTHORS", "README.md")
REQUIRED_SOURCE_FILES = (
    "stockfish/Copying.txt",
    "stockfish/AUTHORS",
    "stockfish/README.md",
    "stockfish/src/Makefile",
    "stockfish/src/evaluate.h",
    "stockfish/scripts/net.sh",
)


def sync_notices(target=None, notices_dir=None):
    """Mirror Stockfish 19 GPLv3 licence and author texts into licenses/Stockfish/."""
    target = Path(target) if target is not None else ROOT / "engines" / "stockfish-19"
    notices_dir = Path(notices_dir) if notices_dir is not None else ROOT / "licenses" / "Stockfish"
    notices_dir.mkdir(parents=True, exist_ok=True)
    for name in NOTICE_FILES:
        src = target / "stockfish" / name
        if not src.is_file():
            raise RuntimeError(f"Missing Stockfish notice file: {src}")
        shutil.copy2(src, notices_dir / name)


def verify_installation(target=None):
    """Verify the pinned Stockfish 19 executable, GPLv3 notices, and retained source tree."""
    target = Path(target) if target is not None else ROOT / "engines" / "stockfish-19"
    executable = target / EXE_RELPATH
    if not executable.is_file() or hashlib.sha256(executable.read_bytes()).hexdigest() != EXE_SHA256:
        raise RuntimeError("Missing or changed Stockfish 19 executable; run tools/install_stockfish.py")
    for rel in REQUIRED_SOURCE_FILES:
        path = target / rel
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"Missing Stockfish 19 GPLv3/source file: {rel}")
    copying = (target / "stockfish" / "Copying.txt").read_text(encoding="utf-8", errors="replace")
    if "GNU GENERAL PUBLIC LICENSE" not in copying or "Version 3" not in copying:
        raise RuntimeError("Stockfish 19 Copying.txt does not contain GNU GPLv3 text")


def install():
    destination = ROOT / "engines" / "stockfish-19"
    executable = destination / EXE_RELPATH
    if executable.is_file() and hashlib.sha256(executable.read_bytes()).hexdigest() == EXE_SHA256:
        sync_notices(destination)
        verify_installation(destination)
        print(f"Stockfish 19 is ready: {executable}")
        return
    print("Downloading the official Stockfish 19 Windows x64 release...")
    with tempfile.TemporaryDirectory(prefix="otb-stockfish-") as temporary:
        archive = Path(temporary) / "stockfish.zip"
        with urllib.request.urlopen(URL, timeout=120) as response, archive.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
            raise ValueError("Stockfish archive checksum mismatch; nothing was installed")
        with zipfile.ZipFile(archive) as package:
            for entry in package.infolist():
                target = (destination / entry.filename).resolve()
                if not target.is_relative_to(destination.resolve()):
                    raise ValueError("Unsafe archive path")
            package.extractall(destination)
    sync_notices(destination)
    verify_installation(destination)
    print(f"Installed Stockfish 19: {executable}")


if __name__ == "__main__":
    install()
