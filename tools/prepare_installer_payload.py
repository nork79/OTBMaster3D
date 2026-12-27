"""Stage commercial EULA, third-party notices, engine verification, and build metadata into dist/."""
import argparse
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = (
    "EULA.txt",
    "COPYRIGHT.md",
    "THIRD_PARTY_LICENSES.md",
    "THIRD_PARTY_NOTICES.md",
    "third_party_bom.json",
)


def stage_notices(target: Path) -> None:
    """Keep upstream third-party licence bytes with short installed paths for Windows installers."""
    destination = target / "licenses"
    if destination.resolve().parent != target.resolve():
        raise ValueError("Notice destination escapes payload")
    if destination.exists():
        shutil.rmtree(destination)
    (destination / "documents").mkdir(parents=True)
    index = []
    for path in sorted((ROOT / "licenses").rglob("*")):
        if not path.is_file():
            continue
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        name = digest + ".txt"
        (destination / "documents" / name).write_bytes(content)
        index.append(
            {
                "original": path.relative_to(ROOT).as_posix(),
                "installed": "licenses/documents/" + name,
                "sha256": digest,
            }
        )
    (destination / "notice-index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")


def _git_revision() -> tuple[str, list[str]]:
    if not (ROOT / ".git").exists():
        return "unknown", []
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
    status = subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=all"], cwd=ROOT
    ).decode().splitlines()
    return revision, status


def prepare(profile: str | None = None) -> None:
    resolved_profile = (profile or os.environ.get("OTB_BUILD_PROFILE") or "commercial").strip().lower()
    if resolved_profile not in ("standard", "commercial"):
        raise ValueError(f"Unsupported build profile: {resolved_profile!r} (expected 'standard' or 'commercial')")
    is_commercial = resolved_profile == "commercial"

    target = ROOT / "dist" / "OTBMaster3D"
    if not (target / "OTBMaster3D.exe").is_file():
        raise RuntimeError("Build the application with PyInstaller first")

    from verify_bundled_engines import verify_all as verify_bundled_engines
    verify_bundled_engines(target, check_license_mirrors=False)

    from check_external_runtime import check_folder
    check_folder(target)

    # Commercial builds must never ship application source archives, legacy GPL files, or dev dirs.
    for obsolete in ("LICENSE", "SOURCE_ACCESS.md"):
        obsolete_path = target / obsolete
        if obsolete_path.is_file():
            obsolete_path.unlink()
    for non_runtime_dir in ("source", "tests", "tools", "docs", ".git", "__pycache__"):
        non_runtime_path = target / non_runtime_dir
        if non_runtime_path.exists():
            shutil.rmtree(non_runtime_path)

    for name in DOCUMENTS:
        shutil.copy2(ROOT / name, target / name)
    stage_notices(target)

    versions = {}
    for name in (
        "PySide6",
        "PySide6_Essentials",
        "PySide6_Addons",
        "shiboken6",
        "cozy-chess-py",
        "glfw",
        "PyOpenGL",
        "Pillow",
        "pyinstaller",
    ):
        distribution = metadata.distribution(name)
        versions[name] = distribution.version
        for entry in distribution.files or ():
            if ".dist-info/" in str(entry) and any(
                word in entry.name.lower() for word in ("license", "licence", "copying", "notice")
            ):
                destination = target / "licenses" / "build" / name / str(entry).split(".dist-info/", 1)[1]
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(distribution.locate_file(entry), destination)

    python_licence = Path(sys.base_prefix) / "LICENSE.txt"
    if python_licence.is_file():
        (target / "licenses" / "build").mkdir(parents=True, exist_ok=True)
        shutil.copy2(python_licence, target / "licenses" / "build" / "CPython-LICENSE.txt")

    version_scope = {}
    exec((ROOT / "otb_chess" / "version.py").read_text(encoding="utf-8"), version_scope)
    revision, status = _git_revision()
    native_build = None
    if is_commercial:
        native_manifest_path = ROOT / "build" / "native-modules" / "native-manifest.json"
        if native_manifest_path.is_file():
            native_meta = json.loads(native_manifest_path.read_text(encoding="utf-8"))
            native_build = {
                "optimize": native_meta.get("optimize", True),
                "obfuscate": native_meta.get("obfuscate", True),
                "optimization": native_meta.get("optimization"),
                "cython": native_meta.get("cython"),
                "vc_toolset": native_meta.get("vc_toolset"),
                "module_count": native_meta.get("module_count"),
            }
    manifest = {
        "version": version_scope["__version__"],
        "build_profile": resolved_profile,
        "distribution_mode": "commercial-closed-source" if is_commercial else "standard-fast",
        "eula": "EULA.txt",
        "python": sys.version,
        "packages": versions,
        "native_build": native_build,
        "commit": revision,
        "working_tree_clean": len(status) == 0,
        "bundled_engines_notice": "engines/GPL_ENGINES_NOTICE.md",
    }
    (target / "build-info.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("standard", "commercial"), default=None)
    args = parser.parse_args()
    prepare(profile=args.profile)
