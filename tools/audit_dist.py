"""Fail-closed audit for dist/OTBMaster3D commercial release payloads (Milestone 3.2).

Verifies that non-runtime repository files (tests/, tools/, docs/, .git/),
debug symbols (.pdb), compiler intermediates, uncompiled proprietary .py/.pyc
implementation modules, and legacy GPL artifacts are completely absent from
dist/OTBMaster3D and OTBMaster3D.exe's embedded PYZ archive, while preserving
external LGPLv3 PySide6/shiboken6 libraries and standalone GPLv3 engines.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import pefile

ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import check_external_runtime as ext_runtime
import compile_native_modules as cnm
import verify_bundled_engines as bundled_engines

FORBIDDEN_TOP_LEVEL_DIRS = frozenset({
    "tests",
    "tools",
    "docs",
    ".git",
    ".github",
    ".venv",
    ".venv-test",
    ".build-tools",
    "source",
    "build",
    "installer-output",
    "release-materials",
    ".pytest_cache",
    ".vscode",
    ".idea",
    "__pycache__",
})

FORBIDDEN_ANYWHERE_DIRS = frozenset({
    ".git",
    ".github",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    ".venv-test",
    ".build-tools",
    ".vscode",
    ".idea",
})

FORBIDDEN_ROOT_FILES = frozenset({
    "license",
    "source_access.md",
    "readme.md",
    "requirements.txt",
    "requirements-build.txt",
    "pyproject.toml",
    "pytest.ini",
    ".gitignore",
    ".gitattributes",
})

FORBIDDEN_ANYWHERE_FILENAMES = frozenset({
    "otbmaster3d-source.zip",
    "commercial-release-roadmap.md",
})

FORBIDDEN_GLOBAL_EXTS = frozenset({
    ".pdb",
    ".ilk",
    ".exp",
    ".lib",
    ".map",
    ".dbg",
    ".dmp",
    ".pxd",
    ".pyx",
    ".pyc",
    ".pyo",
    ".pyi",
})

# C/C++ source files are disallowed outside standalone GPLv3 engines/ and licenses/.
FORBIDDEN_APP_SOURCE_EXTS = frozenset({".c", ".cpp", ".cc", ".h", ".hpp"})

FORBIDDEN_PYZ_ROOT_MODULES = frozenset({
    "tests",
    "tools",
    "Cython",
    "cython",
    "pytest",
    "chess",
})

REQUIRED_FILES = (
    "OTBMaster3D.exe",
    "EULA.txt",
    "COPYRIGHT.md",
    "THIRD_PARTY_LICENSES.md",
    "THIRD_PARTY_NOTICES.md",
    "third_party_bom.json",
    "assets/app-icon.ico",
    "licenses/notice-index.json",
    "build-info.json",
)


def inspect_pyz_modules(exe_path: Path) -> set[str]:
    """Return all Python module names embedded inside a PyInstaller executable's PYZ archive."""
    from PyInstaller.archive.readers import CArchiveReader

    pkg = CArchiveReader(str(exe_path))
    pyz_entries = [name for name in pkg.toc if name.endswith(".pyz")]
    if not pyz_entries:
        raise RuntimeError(f"No embedded PYZ archive found in {exe_path}")
    modules: set[str] = set()
    for pyz_name in pyz_entries:
        pyz = pkg.open_embedded_archive(pyz_name)
        modules.update(pyz.toc.keys())
    return modules


def _verify_x64_pe(path: Path) -> str | None:
    try:
        pe = pefile.PE(str(path), fast_load=True)
        try:
            if pe.FILE_HEADER.Machine != 0x8664:
                return f"Non-x64 compiled module {path.name}: 0x{pe.FILE_HEADER.Machine:x}"
        finally:
            pe.close()
    except Exception as exc:
        return f"Invalid PE binary {path.name}: {exc}"
    return None


def audit_dist_folder(
    dist_dir: Path,
    repo_root: Path = ROOT,
    *,
    profile: str | None = None,
    require_native_modules: bool | None = None,
    require_pyz: bool = True,
    verify_external_runtime: bool = True,
    verify_engines: bool = True,
) -> dict:
    """Audit a frozen dist/OTBMaster3D directory and raise RuntimeError on any violation."""
    dist_dir = Path(dist_dir)
    if not dist_dir.is_dir():
        raise RuntimeError(f"Distribution directory does not exist: {dist_dir}")

    violations: list[str] = []

    for rel in REQUIRED_FILES:
        if not (dist_dir / rel).is_file():
            violations.append(f"Missing required release file: {rel}")

    build_info: dict | None = None
    build_info_path = dist_dir / "build-info.json"
    if build_info_path.is_file():
        try:
            build_info = json.loads(build_info_path.read_text(encoding="utf-8"))
        except Exception as exc:
            violations.append(f"Unreadable build-info.json: {exc}")

    if profile in ("standard", "commercial"):
        effective_profile = profile
    elif profile == "auto":
        if build_info and build_info.get("build_profile") in ("standard", "commercial"):
            effective_profile = build_info["build_profile"]
        elif build_info and build_info.get("distribution_mode") == "standard-fast":
            effective_profile = "standard"
        else:
            effective_profile = "commercial"
    elif profile is None:
        effective_profile = "standard" if require_native_modules is False else "commercial"
    else:
        raise ValueError(f"Unsupported profile: {profile!r} (expected 'auto', 'standard', or 'commercial')")

    if build_info is not None:
        expected_mode = "commercial-closed-source" if effective_profile == "commercial" else "standard-fast"
        if build_info.get("distribution_mode") != expected_mode:
            violations.append(
                f"Unexpected distribution_mode in build-info.json for {effective_profile} profile: "
                f"{build_info.get('distribution_mode')!r} (expected {expected_mode!r})"
            )
        declared_profile = build_info.get("build_profile")
        if declared_profile is not None and declared_profile != effective_profile:
            violations.append(
                f"Unexpected build_profile in build-info.json: {declared_profile!r} (expected {effective_profile!r})"
            )
        if "working_tree_status" in build_info:
            violations.append("build-info.json leaks raw local working_tree_status file paths")

    check_native = (effective_profile == "commercial") if require_native_modules is None else require_native_modules

    files_scanned = 0
    for entry in sorted(dist_dir.rglob("*")):
        rel = entry.relative_to(dist_dir)
        parts = rel.parts
        lower_parts = [p.lower() for p in parts]
        top = lower_parts[0]
        rel_posix = rel.as_posix()

        if entry.is_dir():
            if len(parts) == 1 and top in FORBIDDEN_TOP_LEVEL_DIRS:
                violations.append(f"Forbidden non-runtime directory in dist: {rel_posix}/")
            elif lower_parts[-1] in FORBIDDEN_ANYWHERE_DIRS:
                violations.append(f"Forbidden build/VCS directory in dist: {rel_posix}/")
            continue

        files_scanned += 1
        name_lower = entry.name.lower()
        suffix_lower = entry.suffix.lower()

        if top in FORBIDDEN_TOP_LEVEL_DIRS:
            violations.append(f"File inside forbidden top-level directory: {rel_posix}")
            continue
        if any(part in FORBIDDEN_ANYWHERE_DIRS for part in lower_parts[:-1]):
            violations.append(f"File inside forbidden directory: {rel_posix}")
            continue
        if len(parts) == 1 and name_lower in FORBIDDEN_ROOT_FILES:
            violations.append(f"Forbidden root repository/legacy file in dist: {rel_posix}")
        if name_lower in FORBIDDEN_ANYWHERE_FILENAMES:
            violations.append(f"Forbidden non-runtime archive/doc in dist: {rel_posix}")
        if suffix_lower in FORBIDDEN_GLOBAL_EXTS:
            violations.append(f"Forbidden debug/build/bytecode artifact in dist: {rel_posix}")
        if top not in ("engines", "licenses") and suffix_lower in FORBIDDEN_APP_SOURCE_EXTS:
            violations.append(f"Forbidden C/C++ source/header outside engines/: {rel_posix}")
        if top != "assets" and suffix_lower == ".obj":
            violations.append(f"Forbidden compiler .obj artifact outside assets/: {rel_posix}")
        if top in ("otb_chess", "otb_chess_core") and suffix_lower != ".pyd":
            violations.append(f"Uncompiled or non-.pyd file inside proprietary package: {rel_posix}")

    # Verify external LGPLv3 Qt / PySide6 / shiboken6 dynamic libraries are present.
    for lgpl_pkg in ("PySide6", "shiboken6"):
        pkg_dir = dist_dir / lgpl_pkg
        if not pkg_dir.is_dir():
            violations.append(f"Missing external LGPLv3 library directory: {lgpl_pkg}/")
        elif not any(pkg_dir.rglob("*.pyd")) and not any(pkg_dir.rglob("*.dll")):
            violations.append(f"External LGPLv3 directory has no dynamic libraries: {lgpl_pkg}/")

    compiled_targets, _ = cnm.discover_modules(repo_root)
    compiled_mod_names = {mod_name for mod_name, _ in compiled_targets}
    ext_suffix = cnm._ext_suffix()
    native_pyd_count = 0

    if check_native:
        for mod_name in sorted(compiled_mod_names):
            parts = mod_name.split(".")
            pyd_rel = Path(*parts[:-1], parts[-1] + ext_suffix)
            pyd_path = dist_dir / pyd_rel
            if not pyd_path.is_file():
                violations.append(f"Missing compiled native module in dist: {pyd_rel.as_posix()}")
            else:
                native_pyd_count += 1
                err = _verify_x64_pe(pyd_path)
                if err:
                    violations.append(f"{pyd_rel.as_posix()}: {err}")

    pyz_module_count = 0
    if require_pyz:
        exe_path = dist_dir / "OTBMaster3D.exe"
        if exe_path.is_file():
            try:
                pyz_mods = inspect_pyz_modules(exe_path)
            except Exception as exc:
                violations.append(f"Failed to inspect embedded PYZ archive: {exc}")
            else:
                pyz_module_count = len(pyz_mods)
                if check_native:
                    leaked_app = sorted(pyz_mods & compiled_mod_names)
                    if leaked_app:
                        violations.append(
                            f"Proprietary compiled modules leaked into PYZ bytecode ({len(leaked_app)}): "
                            + ", ".join(leaked_app[:10])
                        )
                elif not (pyz_mods & compiled_mod_names):
                    violations.append(
                        "Standard profile build is missing application modules in PYZ archive"
                    )
                for forbidden_root in sorted(FORBIDDEN_PYZ_ROOT_MODULES):
                    leaked_dev = sorted(
                        m for m in pyz_mods if m == forbidden_root or m.startswith(forbidden_root + ".")
                    )
                    if leaked_dev:
                        violations.append(
                            f"Forbidden non-runtime module '{forbidden_root}' in PYZ: "
                            + ", ".join(leaked_dev[:10])
                        )

    if verify_external_runtime and (dist_dir / "OTBMaster3D.exe").is_file():
        try:
            ext_runtime.check_folder(dist_dir)
        except Exception as exc:
            violations.append(f"External runtime check failed: {exc}")

    if verify_engines and (dist_dir / "engines").is_dir():
        try:
            bundled_engines.verify_all(dist_dir, check_license_mirrors=False)
        except Exception as exc:
            violations.append(f"Bundled GPLv3 engines check failed: {exc}")

    if violations:
        details = "\n  - ".join(violations[:25])
        suffix = f"\n  ... and {len(violations) - 25} more" if len(violations) > 25 else ""
        raise RuntimeError(f"Distribution audit failed with {len(violations)} violation(s):\n  - {details}{suffix}")

    return {
        "dist_dir": str(dist_dir),
        "build_profile": effective_profile,
        "files_scanned": files_scanned,
        "native_pyd_count": native_pyd_count,
        "pyz_module_count": pyz_module_count,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=ROOT / "dist" / "OTBMaster3D")
    parser.add_argument("--profile", choices=("auto", "standard", "commercial"), default="auto")
    parser.add_argument("--no-engines", action="store_true", help="Skip bundled engine verification")
    args = parser.parse_args(argv)
    summary = audit_dist_folder(args.folder, ROOT, profile=args.profile, verify_engines=not args.no_engines)
    print(
        f"PASS: Audited {summary['files_scanned']} files in {summary['dist_dir']} "
        f"[{summary['build_profile']}] "
        f"({summary['native_pyd_count']} native x64 .pyd modules, {summary['pyz_module_count']} PYZ entries, "
        "0 non-runtime/debug/source leaks)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
