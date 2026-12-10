"""Rebuild third_party_bom.json from source imports, installed Python 3.13 wheels, and retained notices.

Run from the project environment:
    .\\.venv-test\\Scripts\\python.exe tools/audit_dependencies.py
"""
import ast
import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = (
    "PySide6",
    "PySide6_Essentials",
    "PySide6_Addons",
    "shiboken6",
    "cozy-chess-py",
    "glfw",
    "PyOpenGL",
    "Pillow",
)
SOURCES = {
    "PySide6": "https://doc.qt.io/qtforpython-6/licenses.html",
    "PySide6_Essentials": "https://doc.qt.io/qtforpython-6/licenses.html",
    "PySide6_Addons": "https://doc.qt.io/qt-6/licensing.html",
    "shiboken6": "https://doc.qt.io/qtforpython-6/licenses.html",
    "cozy-chess-py": "https://pypi.org/project/cozy-chess-py/",
    "glfw": "https://github.com/FlorianRhiem/pyGLFW",
    "PyOpenGL": "https://github.com/mcfletch/pyopengl",
    "Pillow": "https://pillow.readthedocs.io/en/stable/about.html",
}
QT_PACKAGES = frozenset({"PySide6", "PySide6_Essentials", "PySide6_Addons", "shiboken6"})


def _file_evidence(rel_path: str, source: str | None = None) -> dict:
    full = ROOT / rel_path
    if not full.is_file():
        raise FileNotFoundError(f"Expected retained licence/notice file missing: {rel_path}")
    entry = {
        "path": rel_path,
        "sha256": hashlib.sha256(full.read_bytes()).hexdigest(),
    }
    if source:
        entry["source"] = source
    return entry


def _installed_version(name: str, fallback: str = "not installed") -> str:
    try:
        return metadata.distribution(name).version
    except metadata.PackageNotFoundError:
        return fallback


def audit():
    imports = []
    paths = [ROOT / "main.py"]
    for directory in ("otb_chess", "otb_chess_core", "tests", "tools"):
        paths.extend((ROOT / directory).rglob("*.py"))
    for path in sorted(paths):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            else:
                names = []
            for name in names:
                scope = (
                    "test"
                    if "tests" in path.parts
                    else "tool"
                    if "tools" in path.parts
                    else "runtime"
                )
                imports.append(
                    {
                        "file": path.relative_to(ROOT).as_posix(),
                        "line": node.lineno,
                        "module": name,
                        "scope": scope,
                    }
                )

    records = []
    for package in PACKAGES:
        dist = metadata.distribution(package)
        raw_license = (
            dist.metadata.get("License-Expression")
            or dist.metadata.get("License")
            or "see retained notice"
        )
        if package in QT_PACKAGES:
            apparent_license = f"LGPL-3.0-only (selected; upstream: {raw_license})"
        elif package == "PyOpenGL":
            apparent_license = "BSD-3-Clause (PyOpenGL 3.1.10)"
        else:
            apparent_license = raw_license

        copies = []
        seen_paths = set()
        for entry in dist.files or ():
            entry_str = str(entry)
            if ".dist-info/" not in entry_str or not any(
                word in entry_str.lower() for word in ("license", "copying", "notice")
            ):
                continue
            source_file = Path(dist.locate_file(entry))
            if not source_file.is_file():
                continue
            destination = ROOT / "licenses" / package / source_file.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_file, destination)
            rel = destination.relative_to(ROOT).as_posix()
            seen_paths.add(rel)
            copies.append(
                {
                    "path": rel,
                    "source": entry_str,
                    "sha256": hashlib.sha256(source_file.read_bytes()).hexdigest(),
                }
            )

        if package in QT_PACKAGES:
            lgpl = "licenses/Qt/LGPL-3.0.txt"
            if lgpl not in seen_paths:
                copies.append(_file_evidence(lgpl, "GNU LGPL version 3 text"))
        elif package == "PyOpenGL":
            pygl = "licenses/PyOpenGL/LICENSE.txt"
            if pygl not in seen_paths:
                copies.append(_file_evidence(pygl, SOURCES[package]))
        elif package == "cozy-chess-py":
            cozy_lic = "licenses/cozy-chess-py/LICENSE"
            if cozy_lic not in seen_paths:
                copies.append(_file_evidence(cozy_lic, SOURCES[package]))

        if package == "PySide6_Addons":
            redistribution = "Selected runtime files only (QtOpenGL, QtOpenGLWidgets); LGPLv3 dynamic onedir"
        elif package in QT_PACKAGES:
            redistribution = "LGPLv3 dynamic onedir (external DLL/.pyd replaceable per docs/licensing/BUILD_AND_REPLACE.md)"
        else:
            redistribution = "intended"

        records.append(
            {
                "name": package,
                "version": dist.version,
                "apparent_license": apparent_license,
                "category": "runtime",
                "redistribution": redistribution,
                "source": SOURCES[package],
                "evidence": "installed Python 3.13 distribution metadata and retained licence texts",
                "license_files": copies,
                "requires": list(dist.requires or ()),
            }
        )

    staunton_copy = ROOT / "licenses" / "assets" / "Staunton-MIT.txt"
    staunton_copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "assets/pieces/tournament/LICENSE", staunton_copy)

    extras = [
        {
            "name": "Qt runtime and plugins",
            "version": _installed_version("PySide6", "6.11.2"),
            "apparent_license": "LGPL-3.0-only (selected modules: QtCore, QtGui, QtWidgets, QtOpenGL, QtOpenGLWidgets)",
            "category": "runtime",
            "redistribution": "selected external DLLs/plugins only (qwindows.dll, qico.dll); dynamic onedir",
            "source": "https://doc.qt.io/qt-6/licensing.html",
            "license_files": [_file_evidence("licenses/Qt/LGPL-3.0.txt", "https://doc.qt.io/qt-6/licensing.html")],
        },
        {
            "name": "GLFW native library",
            "version": "3.4.0",
            "apparent_license": "Zlib",
            "category": "runtime",
            "redistribution": "intended (rebuilt from retained upstream source with MSVC2022)",
            "source": "https://www.glfw.org/license.html",
            "license_files": [_file_evidence("licenses/glfw/NATIVE-LICENSE.txt", "https://www.glfw.org/license.html")],
        },
        {
            "name": "CPython",
            "version": sys.version.split()[0],
            "apparent_license": "PSF-2.0 and bundled component licences",
            "category": "runtime",
            "redistribution": "intended (staging copies runtime LICENSE.txt to licenses/build/CPython-LICENSE.txt)",
            "source": "https://docs.python.org/3/license.html",
        },
        {
            "name": "Mesa / LLVM software OpenGL (opengl32sw.dll)",
            "version": "Mesa 11.2.2 / LLVM 3.6.2",
            "apparent_license": "MIT / NCSA",
            "category": "runtime",
            "redistribution": "intended (Qt software OpenGL fallback; notices retained in licenses/software-opengl/)",
            "source": "https://docs.mesa3d.org/license.html",
        },
        {
            "name": "Windows VC runtimes",
            "version": ">= 14.44.35211.0",
            "apparent_license": "Microsoft Visual C++ Redistributable terms",
            "category": "runtime",
            "redistribution": "not redistributed; external system prerequisite enforced by installer",
            "source": "https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files",
            "license_files": [_file_evidence("licenses/Microsoft/DISTRIBUTION.md")],
        },
        {
            "name": "Pillow native codecs",
            "version": _installed_version("Pillow", "12.3.0"),
            "apparent_license": "MIT-CMU / IJG / FTL / BSD / Zlib / Apache-2.0 (see retained codec notices)",
            "category": "runtime",
            "redistribution": "intended (exact Pillow wheel closure)",
            "source": "https://pillow.readthedocs.io/en/stable/installation/building-from-source.html",
            "license_files": [
                _file_evidence("licenses/Pillow/LICENSE"),
                _file_evidence("licenses/libyuv/LICENSE"),
            ],
        },
        {
            "name": "OpenGL/GLU system drivers",
            "version": "OS/vendor supplied",
            "apparent_license": "OS/vendor terms",
            "category": "runtime",
            "redistribution": "not redistributed",
            "source": "https://learn.microsoft.com/en-us/windows/win32/opengl/opengl",
        },
        {
            "name": "Staunton models",
            "version": "2014 source; converted meshes",
            "apparent_license": "MIT",
            "category": "artwork",
            "redistribution": "intended",
            "source": "https://github.com/clarkerubber/Staunton-Pieces",
            "license_files": [
                _file_evidence("assets/pieces/tournament/LICENSE", "https://github.com/clarkerubber/Staunton-Pieces"),
                _file_evidence("licenses/assets/Staunton-MIT.txt", "https://github.com/clarkerubber/Staunton-Pieces"),
            ],
        },
        {
            "name": "Sci-fi Vehicles chess models",
            "version": "retrieved 2026-09-17",
            "apparent_license": "CC0-1.0",
            "category": "artwork",
            "redistribution": "intended",
            "source": "https://opengameart.org/content/sci-fi-chess",
            "license_files": [_file_evidence("assets/pieces/scifi/LICENSE", "https://opengameart.org/content/sci-fi-chess")],
        },
        {
            "name": "Maurizio Monge 2D chess artwork",
            "version": "retrieved 2026-09-17",
            "apparent_license": "MIT",
            "category": "artwork",
            "redistribution": "intended",
            "source": "https://github.com/maurimo/chess-art",
            "license_files": [
                _file_evidence(f"assets/pieces_2d/{theme}/LICENSE", "https://github.com/maurimo/chess-art")
                for theme in ("fantasy", "celtic", "spatial", "skulls", "eyes")
            ],
        },
        {
            "name": "Textbook (Cburnett) 2D artwork",
            "version": "retrieved 2026-09-17",
            "apparent_license": "BSD-3-Clause",
            "category": "artwork",
            "redistribution": "intended",
            "source": "https://commons.wikimedia.org/wiki/File:Chess_nlt45.svg",
            "license_files": [_file_evidence("assets/pieces_2d/textbook/LICENSE", "https://commons.wikimedia.org/wiki/File:Chess_nlt45.svg")],
        },
        {
            "name": "Chessnut 2D artwork",
            "version": "retrieved 2026-09-17",
            "apparent_license": "Apache-2.0",
            "category": "artwork",
            "redistribution": "intended",
            "source": "https://github.com/LexLuengas/chessnut-pieces",
            "license_files": [_file_evidence("assets/pieces_2d/chessnut/LICENSE", "https://github.com/LexLuengas/chessnut-pieces")],
        },
        {
            "name": "Firi 2D artwork",
            "version": "retrieved 2026-09-17",
            "apparent_license": "CC-BY-4.0",
            "category": "artwork",
            "redistribution": "intended",
            "source": "https://github.com/jfaure/Firi-pieceset",
            "license_files": [_file_evidence("assets/pieces_2d/firi/LICENSE", "https://github.com/jfaure/Firi-pieceset")],
        },
        {
            "name": "ambientCG board maps",
            "version": "Marble012, Wood049, Fabric030; see assets/boards/sources.json",
            "apparent_license": "CC0-1.0",
            "category": "asset",
            "redistribution": "intended",
            "source": "https://docs.ambientcg.com/license/",
        },
        {
            "name": "Lichess opening data",
            "version": "lichess-org/chess-openings",
            "apparent_license": "CC0-1.0",
            "category": "asset",
            "redistribution": "intended (three generated Polyglot repertoires + TSV sources)",
            "source": "https://github.com/lichess-org/chess-openings",
            "license_files": [_file_evidence("books/sources/COPYING.txt", "https://github.com/lichess-org/chess-openings")],
        },
        {
            "name": "Lichess puzzle data",
            "version": "Lichess/chess-puzzles",
            "apparent_license": "CC0-1.0",
            "category": "asset",
            "redistribution": "intended (curated offline SQLite subset in assets/puzzles/puzzles.db)",
            "source": "https://database.lichess.org/#puzzles",
        },
        {
            "name": "Stockfish",
            "version": "19",
            "apparent_license": "GPL-3.0-or-later",
            "category": "engine",
            "redistribution": "standalone GPLv3 aggregate component in engines/stockfish-19 (subprocess UCI only; separate from OTBMaster3D EULA)",
            "source": "https://github.com/official-stockfish/Stockfish/tree/sf_19",
            "evidence": "docs/licensing/STOCKFISH_19.md",
            "license_files": [
                _file_evidence("licenses/Stockfish/Copying.txt"),
                _file_evidence("licenses/Stockfish/AUTHORS"),
                _file_evidence("engines/GPL_ENGINES_NOTICE.md"),
            ],
        },
        {
            "name": "Fairy-Stockfish",
            "version": "14",
            "apparent_license": "GPL-3.0-or-later",
            "category": "engine",
            "redistribution": "standalone GPLv3 aggregate component in engines/fairy-stockfish-14 (subprocess UCI only; separate from OTBMaster3D EULA)",
            "source": "https://github.com/fairy-stockfish/Fairy-Stockfish/tree/fairy_sf_14",
            "evidence": "docs/licensing/FAIRY_STOCKFISH.md",
            "license_files": [
                _file_evidence("licenses/Fairy-Stockfish/Copying.txt"),
                _file_evidence("licenses/Fairy-Stockfish/AUTHORS"),
                _file_evidence("engines/GPL_ENGINES_NOTICE.md"),
            ],
        },
        {
            "name": "Rodent IV",
            "version": "0.33 (e8d84c8c8c189a1cf4eb27c578fc573af3b916d2)",
            "apparent_license": "GPL-3.0-or-later",
            "category": "engine",
            "redistribution": "standalone GPLv3 aggregate component in engines/rodent-iv (subprocess UCI only; separate from OTBMaster3D EULA)",
            "source": "https://github.com/nescitus/rodent-iv/tree/e8d84c8c8c189a1cf4eb27c578fc573af3b916d2",
            "evidence": "docs/licensing/RODENT_IV.md",
            "license_files": [
                _file_evidence("licenses/Rodent-IV/LICENSE"),
                _file_evidence("licenses/Rodent-IV/UPSTREAM-README.md"),
                _file_evidence("engines/GPL_ENGINES_NOTICE.md"),
            ],
        },
        {
            "name": "PyInstaller",
            "version": _installed_version("pyinstaller", "6.22.3"),
            "apparent_license": "GPL-2.0-or-later WITH Bootloader-exception",
            "category": "build",
            "redistribution": "bootloader only (with GPL exception)",
            "source": "https://pyinstaller.org/en/stable/license.html",
        },
        {
            "name": "Inno Setup",
            "version": "6.4.3",
            "apparent_license": "Inno Setup License",
            "category": "build",
            "redistribution": "installer stub",
            "source": "https://jrsoftware.org/isinfo.php",
            "license_files": [_file_evidence("licenses/InnoSetup/LICENSE.txt", "https://jrsoftware.org/isinfo.php")],
        },
    ]
    records.extend(extras)

    known_runtime = {p.lower().replace("-", "_") for p in PACKAGES} | {"pyinstaller"}
    for dist in sorted(metadata.distributions(), key=lambda d: d.metadata["Name"].lower()):
        norm = dist.metadata["Name"].lower().replace("-", "_")
        if norm in known_runtime:
            continue
        records.append(
            {
                "name": dist.metadata["Name"],
                "version": dist.version,
                "apparent_license": (
                    dist.metadata.get("License-Expression")
                    or dist.metadata.get("License")
                    or "see package metadata"
                ),
                "category": "development environment",
                "redistribution": "no; build/dev tool only",
            }
        )

    result = {
        "schema_version": 2,
        "python": sys.version.split()[0],
        "status": "Python 3.13 commercial preparation inventory (zero python-chess; LGPLv3 dynamic Qt; standalone GPLv3 aggregate engines)",
        "components": records,
        "imports": imports,
        "qt_modules": sorted(
            {i["module"] for i in imports if i["module"].startswith("PySide6.") and i["scope"] == "runtime"}
        ),
    }
    (ROOT / "third_party_bom.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Audited {len(paths)} Python files, {len(records)} components (Python {result['python']})")


if __name__ == "__main__":
    audit()
