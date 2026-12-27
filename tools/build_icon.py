"""Render the original vector app icon into PNG and Windows ICO sizes."""
import argparse
from pathlib import Path
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer


def is_up_to_date(folder: Path | None = None) -> bool:
    folder = folder or (Path(__file__).resolve().parents[1] / "assets")
    svg = folder / "app-icon.svg"
    png = folder / "app-icon.png"
    ico = folder / "app-icon.ico"
    return (
        svg.is_file()
        and png.is_file()
        and ico.is_file()
        and ico.stat().st_mtime >= svg.stat().st_mtime
    )


def build():
    folder = Path(__file__).resolve().parents[1] / "assets"
    renderer = QSvgRenderer(str(folder / "app-icon.svg"))
    if not renderer.isValid():
        raise ValueError("Invalid app icon SVG")
    image = QImage(1024, 1024, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    image.save(str(folder / "app-icon.png"))
    with Image.open(folder / "app-icon.png") as source:
        source.save(folder / "app-icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ensure", action="store_true", help="Reuse up-to-date icon files if already built")
    args = parser.parse_args()
    if args.ensure and is_up_to_date():
        print("App icon up to date (reusing assets/app-icon.ico)")
        raise SystemExit(0)
    build()
