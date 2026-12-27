"""Execute frozen OTBMaster3D.exe --smoke-test and validate the resulting JSON report."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run_frozen_smoke(dist_dir: Path = ROOT / "dist" / "OTBMaster3D", *, timeout: int = 120) -> dict:
    """Launch dist/OTBMaster3D/OTBMaster3D.exe --smoke-test and return the parsed JSON report."""
    dist_dir = Path(dist_dir)
    exe_path = dist_dir / "OTBMaster3D.exe"
    if not exe_path.is_file():
        raise RuntimeError(f"Frozen executable not found: {exe_path}")

    with tempfile.TemporaryDirectory(prefix="otb-frozen-smoke-") as tmp:
        report_path = Path(tmp) / "smoke-report.json"
        proc = subprocess.run(
            [str(exe_path), "--smoke-test", str(report_path)],
            cwd=str(dist_dir),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if not report_path.is_file():
            raise RuntimeError(
                f"Smoke test exited with code {proc.returncode} without writing report.\n"
                f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
            )
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if proc.returncode != 0 or not report.get("ok"):
            raise RuntimeError(
                f"Frozen smoke test failed (exit {proc.returncode}):\n"
                f"{report.get('error') or json.dumps(report, indent=2)}"
            )
        return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=ROOT / "dist" / "OTBMaster3D")
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args(argv)
    report = run_frozen_smoke(args.folder, timeout=args.timeout)
    print(
        f"PASS: Frozen smoke test passed for v{report.get('version')} "
        f"[{report.get('build_profile', 'commercial')}] "
        f"(native .pyd: {report.get('native_pyd_count')}, "
        f"3D={report.get('framebuffer_3d')}, 2D={report.get('framebuffer_2d')}, "
        f"puzzles={report.get('puzzles_total')}, "
        f"engines={sorted((report.get('engines') or {}).keys())})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
