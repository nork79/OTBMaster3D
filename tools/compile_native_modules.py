"""Compile otb_chess/ and otb_chess_core/ Python modules into native x64 .pyd binaries via Cython + MSVC 2022.

PySide6 and shiboken6 remain external LGPLv3 libraries. Package __init__.py files and
otb_chess/__main__.py remain lightweight package markers while all implementation
modules are compiled to native x64 extension modules with no debug symbols (.pdb).
"""
from __future__ import annotations

import argparse
import ast
from concurrent.futures import ThreadPoolExecutor, as_completed
import getpass
import hashlib
import importlib.machinery
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import sysconfig

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "build" / "native-modules"
DEFAULT_TEMP = ROOT / "build" / "native-modules-temp"
PACKAGES = ("otb_chess", "otb_chess_core")
VS_DEFAULT = Path(os.environ.get("OTB_VS_ROOT", "C:/Program Files/Microsoft Visual Studio/2022/Community"))

# Keep package initializers and the 3-line __main__ trampoline as thin .py markers.
KEEP_AS_PY = frozenset({"__init__.py", "__main__.py"})


def discover_modules(root: Path = ROOT) -> tuple[list[tuple[str, Path]], list[Path]]:
    """Return (compiled_targets, kept_marker_files) under otb_chess/ and otb_chess_core/."""
    compiled: list[tuple[str, Path]] = []
    kept: list[Path] = []
    for pkg in PACKAGES:
        base = root / pkg
        for path in sorted(base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            rel = path.relative_to(root)
            if path.name in KEEP_AS_PY:
                kept.append(rel)
            else:
                mod_name = ".".join(rel.with_suffix("").parts)
                compiled.append((mod_name, path))
    return compiled, kept


def _ext_suffix() -> str:
    return sysconfig.get_config_var("EXT_SUFFIX") or importlib.machinery.EXTENSION_SUFFIXES[0]


def _compiler_env(vs_root: Path = VS_DEFAULT) -> tuple[dict[str, str], dict[str, str]]:
    """Load MSVC 2022 x64 developer environment via vcvars64.bat."""
    if shutil.which("cl.exe") and shutil.which("link.exe"):
        env = dict(os.environ)
        return env, {"cl.exe": shutil.which("cl.exe"), "link.exe": shutil.which("link.exe")}

    vcvars = vs_root / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
    if not vcvars.is_file():
        raise RuntimeError(
            f"MSVC 2022 vcvars64.bat not found at {vcvars}. Set OTB_VS_ROOT to your Visual Studio 2022 path."
        )
    result = subprocess.run(
        f'cmd.exe /d /s /c "call "{vcvars}" >nul && set"',
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"vcvars64.bat failed:\n{result.stdout}\n{result.stderr}")

    env = {k.upper(): v for k, v in os.environ.items()}
    for line in result.stdout.splitlines():
        if "=" in line and not line.startswith("="):
            key, value = line.split("=", 1)
            env[key.upper()] = value

    tools = {
        name: shutil.which(name, path=env.get("PATH", ""))
        for name in ("cl.exe", "link.exe")
    }
    missing = [k for k, v in tools.items() if not v]
    if missing:
        raise RuntimeError(f"MSVC build tools missing after vcvars64.bat: {', '.join(missing)}")
    return env, tools


def _python_build_paths() -> tuple[Path, Path]:
    include_dir = Path(sysconfig.get_path("include"))
    base_prefix = Path(sys.base_prefix)
    libs_dir = base_prefix / "libs"
    if not include_dir.is_dir():
        raise RuntimeError(f"Python C headers not found: {include_dir}")
    if not libs_dir.is_dir():
        raise RuntimeError(f"Python link libraries not found: {libs_dir}")
    return include_dir, libs_dir


def _is_docstring_stmt(stmt: ast.stmt) -> bool:
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and isinstance(stmt.value.value, str)
    )


class _StripAndOptimizeAST(ast.NodeTransformer):
    """Remove docstrings, asserts, and dead __debug__/False branches before Cythonization."""

    def _clean_body(self, body: list[ast.stmt], *, strip_docstring: bool = False) -> list[ast.stmt]:
        stmts = list(body)
        if strip_docstring and stmts and _is_docstring_stmt(stmts[0]):
            stmts.pop(0)
        cleaned: list[ast.stmt] = []
        for stmt in stmts:
            if isinstance(stmt, ast.Assert):
                continue
            if isinstance(stmt, ast.If):
                is_debug_branch = isinstance(stmt.test, ast.Name) and stmt.test.id == "__debug__"
                is_false_branch = isinstance(stmt.test, ast.Constant) and stmt.test.value is False
                is_not_debug_branch = (
                    isinstance(stmt.test, ast.UnaryOp)
                    and isinstance(stmt.test.op, ast.Not)
                    and isinstance(stmt.test.operand, ast.Name)
                    and stmt.test.operand.id == "__debug__"
                )
                if is_debug_branch or is_false_branch:
                    for alt in stmt.orelse:
                        visited = self.visit(alt)
                        if isinstance(visited, list):
                            cleaned.extend(visited)
                        elif visited is not None:
                            cleaned.append(visited)
                    continue
                if is_not_debug_branch:
                    for keep in stmt.body:
                        visited = self.visit(keep)
                        if isinstance(visited, list):
                            cleaned.extend(visited)
                        elif visited is not None:
                            cleaned.append(visited)
                    continue
            visited = self.visit(stmt)
            if isinstance(visited, list):
                cleaned.extend(visited)
            elif visited is not None:
                cleaned.append(visited)
        return cleaned or [ast.Pass()]

    def visit_Module(self, node: ast.Module) -> ast.Module:
        node.body = self._clean_body(node.body, strip_docstring=True)
        return node

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.ClassDef:
        node.body = self._clean_body(node.body, strip_docstring=True)
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.FunctionDef:
        node.body = self._clean_body(node.body, strip_docstring=True)
        return node

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AsyncFunctionDef:
        node.body = self._clean_body(node.body, strip_docstring=True)
        return node


def _stage_obfuscated_source(src_path: Path, dst_path: Path) -> Path:
    source_text = src_path.read_text(encoding="utf-8")
    tree = ast.parse(source_text, filename=str(src_path))
    stripped = _StripAndOptimizeAST().visit(tree)
    ast.fix_missing_locations(stripped)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    dst_path.write_text(ast.unparse(stripped) + "\n", encoding="utf-8")
    return dst_path


_PYX_FILE_TABLE_RE = re.compile(
    r"(static\s+const\s+char\s*\*\s*const\s+__pyx_f\[\]\s*=\s*\{)(.*?)(\};)",
    re.DOTALL,
)
_SOURCE_PATH_LITERAL_RE = re.compile(
    r'"(?:[^"\\]*(?:otb_chess_core|otb_chess)[\\/][^"\\]*\.py)"'
)


def _scrub_c_source_paths(c_path: Path, opaque_id: str) -> None:
    text = c_path.read_text(encoding="utf-8", errors="replace")

    def _replace_table(match: re.Match[str]) -> str:
        inner = re.sub(r'"[^"]*"', f'"{opaque_id}"', match.group(2))
        return match.group(1) + inner + match.group(3)

    scrubbed = _PYX_FILE_TABLE_RE.sub(_replace_table, text)
    scrubbed = _SOURCE_PATH_LITERAL_RE.sub(f'"{opaque_id}"', scrubbed)
    if scrubbed != text:
        c_path.write_text(scrubbed, encoding="utf-8")


def _cythonize_one(
    mod_name: str,
    src_path: Path,
    c_dir: Path,
    *,
    stage_dir: Path | None = None,
    opaque_id: str | None = None,
    optimize: bool = True,
    obfuscate: bool = True,
) -> Path:
    from Cython.Compiler import Options
    from Cython.Compiler.Main import CompilationOptions, compile as cython_compile

    Options.docstrings = not obfuscate
    Options.embed_pos_in_docstring = False

    compile_src = src_path
    if obfuscate and stage_dir is not None:
        staged = stage_dir / src_path.relative_to(ROOT)
        compile_src = _stage_obfuscated_source(src_path, staged)

    c_stem = (opaque_id if obfuscate else None) or mod_name.replace(".", "_")
    c_path = c_dir / f"{c_stem}.c"
    c_path.parent.mkdir(parents=True, exist_ok=True)
    directives = {
        "language_level": "3",
        "binding": True,
        "always_allow_keywords": True,
        "annotation_typing": False,
        "emit_code_comments": not obfuscate,
        "embedsignature": False,
        "auto_pickle": False,
        "profile": False,
        "linetrace": False,
        "nonecheck": not optimize,
        "initializedcheck": not optimize,
        "unraisable_tracebacks": not obfuscate,
        "type_version_tag": optimize,
        "optimize.use_switch": optimize,
        "optimize.unpack_method_calls": optimize,
        "optimize.unpack_method_calls_in_pyinit": optimize,
        "optimize.inline_defnode_calls": optimize,
    }
    options = CompilationOptions(
        output_file=str(c_path),
        language_level=3,
        emit_linenums=not obfuscate,
        compiler_directives=directives,
        include_path=[str(stage_dir)] if (obfuscate and stage_dir is not None) else [str(ROOT)],
    )
    result = cython_compile(str(compile_src), options=options, full_module_name=mod_name)
    if result.num_errors:
        raise RuntimeError(f"Cython failed on {mod_name} ({src_path}) with {result.num_errors} error(s)")
    if not c_path.is_file():
        raise RuntimeError(f"Cython did not generate C file for {mod_name}: {c_path}")
    if obfuscate and opaque_id is not None:
        _scrub_c_source_paths(c_path, opaque_id)
    return c_path


def _compile_c_to_pyd(
    mod_name: str,
    c_path: Path,
    out_root: Path,
    obj_dir: Path,
    include_dir: Path,
    libs_dir: Path,
    env: dict[str, str],
    tools: dict[str, str],
    ext_suffix: str,
    *,
    optimize: bool = True,
    obfuscate: bool = True,
) -> Path:
    rel_parts = mod_name.split(".")
    pyd_path = out_root.joinpath(*rel_parts[:-1], rel_parts[-1] + ext_suffix)
    pyd_path.parent.mkdir(parents=True, exist_ok=True)

    stem = c_path.stem
    obj_path = obj_dir / f"{stem}.obj"
    obj_path.parent.mkdir(parents=True, exist_ok=True)
    # Place linker intermediates (.lib/.exp) strictly in obj_dir so out_root stays spotless.
    implib_path = obj_dir / f"{stem}.lib"

    cmd = [tools["cl.exe"], "/nologo", "/c"]
    if optimize:
        cmd.extend([
            "/O2",
            "/Ob3",
            "/Oi",
            "/Ot",
            "/GL",
            "/Gy",
            "/Gw",
            "/GF",
            "/Zc:inline",
            "/DNDEBUG",
            "/DCYTHON_WITHOUT_ASSERTIONS",
            "/DCYTHON_USE_TYPE_SLOTS=1",
            "/DCYTHON_FAST_PYCALL=1",
            "/DCYTHON_USE_DICT_VERSIONS=1",
            "/DCYTHON_FAST_GIL=1",
            "/DCYTHON_ASSUME_SAFE_MACROS=1",
        ])
    else:
        cmd.extend(["/Od", "/DNDEBUG"])
    if obfuscate:
        cmd.extend([
            "/DCYTHON_CLINE_IN_TRACEBACK=0",
            "/guard:cf",
        ])
    cmd.extend([
        "/MD",
        "/W1",
        "/utf-8",
        f"/I{include_dir}",
        c_path.name,
        f"/Fo{obj_path}",
    ])
    res = subprocess.run(cmd, cwd=c_path.parent, env=env, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"cl.exe failed for {mod_name}:\n{res.stdout}\n{res.stderr}")

    link_cmd = [
        tools["link.exe"],
        "/nologo",
        "/DLL",
        "/MACHINE:X64",
    ]
    if optimize:
        link_cmd.extend(["/LTCG", "/OPT:REF", "/OPT:ICF=5"])
    if obfuscate:
        link_cmd.extend([
            "/DEBUG:NONE",
            "/PDBALTPATH:none",
            "/Brepro",
            "/DYNAMICBASE",
            "/HIGHENTROPYVA",
            "/NXCOMPAT",
            "/GUARD:CF",
        ])
    link_cmd.extend([
        f"/LIBPATH:{libs_dir}",
        f"/OUT:{pyd_path}",
        f"/IMPLIB:{implib_path}",
        str(obj_path),
    ])
    res = subprocess.run(link_cmd, env=env, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"link.exe failed for {mod_name}:\n{res.stdout}\n{res.stderr}")
    return pyd_path


def _check_pyd_hardening(pyd_path: Path, repo_root: Path, mod_name: str | None = None) -> None:
    """Ensure no build-machine paths, debug directory, or extra exports leaked into compiled binaries."""
    data = pyd_path.read_bytes()
    needles = []
    repo_marker = repo_root.name.encode("ascii", errors="ignore")
    if len(repo_marker) >= 4:
        needles.append(repo_marker)
    try:
        user_marker = getpass.getuser().encode("ascii", errors="ignore")
        if len(user_marker) >= 4:
            needles.append(user_marker)
    except Exception:
        pass
    low = data.lower()
    for needle in needles:
        if needle.lower() in low:
            raise RuntimeError(f"Build-host path/identity marker {needle!r} leaked into {pyd_path.name}")

    import pefile

    pe = pefile.PE(data=data, fast_load=True)
    try:
        pe.parse_data_directories(
            directories=[
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"],
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DEBUG"],
            ]
        )
        if hasattr(pe, "DIRECTORY_ENTRY_DEBUG") and pe.DIRECTORY_ENTRY_DEBUG:
            for dbg in pe.DIRECTORY_ENTRY_DEBUG:
                if getattr(dbg, "entry", None) is not None and getattr(dbg.entry, "PdbFileName", None):
                    raise RuntimeError(f"PDB debug path leaked into {pyd_path.name}")
        if mod_name is not None and hasattr(pe, "DIRECTORY_ENTRY_EXPORT"):
            expected_export = f"PyInit_{mod_name.rsplit('.', 1)[-1]}"
            exports = [
                sym.name.decode("ascii", errors="replace")
                for sym in pe.DIRECTORY_ENTRY_EXPORT.symbols
                if sym.name
            ]
            unexpected = [name for name in exports if name != expected_export]
            if unexpected:
                raise RuntimeError(f"Unexpected PE exports in {pyd_path.name}: {unexpected[:5]}")
    finally:
        pe.close()


def verify_native_tree(out_root: Path = DEFAULT_OUTPUT, repo_root: Path = ROOT) -> dict:
    """Verify every compiled module exists as a valid x64 .pyd with no stray .py/.pdb files."""
    manifest_path = out_root / "native-manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError(f"Missing native build manifest: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    compiled_targets, kept_markers = discover_modules(repo_root)
    expected_mods = {mod_name for mod_name, _ in compiled_targets}
    manifest_mods = manifest.get("modules", {})
    missing = sorted(expected_mods - set(manifest_mods))
    if missing:
        raise RuntimeError(f"Native build missing compiled modules: {', '.join(missing[:10])}")

    import pefile

    for mod_name in sorted(expected_mods):
        info = manifest_mods[mod_name]
        pyd_path = out_root / info["pyd"]
        if not pyd_path.is_file():
            raise RuntimeError(f"Missing compiled .pyd for {mod_name}: {pyd_path}")
        digest = hashlib.sha256(pyd_path.read_bytes()).hexdigest()
        if digest != info["sha256"]:
            raise RuntimeError(f"SHA-256 mismatch for compiled module {mod_name}")
        pe = pefile.PE(str(pyd_path), fast_load=True)
        try:
            if pe.FILE_HEADER.Machine != 0x8664:
                raise RuntimeError(f"Non-x64 compiled module {pyd_path}: 0x{pe.FILE_HEADER.Machine:x}")
        finally:
            pe.close()

    for rel in kept_markers:
        if not (out_root / rel).is_file():
            raise RuntimeError(f"Missing package marker in native tree: {rel}")

    forbidden_exts = {".pdb", ".c", ".obj", ".lib", ".exp"}
    for path in out_root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() in forbidden_exts:
            raise RuntimeError(f"Disallowed build artifact in native output: {path}")
        if path.suffix.lower() == ".py" and path.name not in KEEP_AS_PY:
            raise RuntimeError(f"Uncompiled .py implementation found in native output: {path}")

    return manifest


def compile_all(
    *,
    out_root: Path = DEFAULT_OUTPUT,
    temp_root: Path = DEFAULT_TEMP,
    clean: bool = False,
    jobs: int | None = None,
    vs_root: Path = VS_DEFAULT,
    optimize: bool = True,
    obfuscate: bool = True,
) -> dict:
    """Compile all otb_chess and otb_chess_core implementation modules to native x64 .pyd."""
    import Cython

    if clean:
        for folder in (out_root, temp_root):
            if folder.exists():
                shutil.rmtree(folder)

    out_root.mkdir(parents=True, exist_ok=True)
    stage_dir = temp_root / "src"
    c_dir = temp_root / "c"
    obj_dir = temp_root / "obj"
    stage_dir.mkdir(parents=True, exist_ok=True)
    c_dir.mkdir(parents=True, exist_ok=True)
    obj_dir.mkdir(parents=True, exist_ok=True)

    env, tools = _compiler_env(vs_root)
    include_dir, libs_dir = _python_build_paths()
    ext_suffix = _ext_suffix()
    compiled_targets, kept_markers = discover_modules(ROOT)

    # Copy thin __init__.py and __main__.py package markers (and stage them for Cython include resolution).
    for rel in kept_markers:
        for dst_root in (out_root, stage_dir):
            dst = dst_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, dst)

    mode_label = (
        f"optimize={'ON' if optimize else 'OFF'}, obfuscate={'ON' if obfuscate else 'OFF'}"
    )
    print(f"Staging & Cythonizing {len(compiled_targets)} modules with Cython {Cython.__version__} ({mode_label})...", flush=True)
    c_files: list[tuple[str, Path]] = []
    for index, (mod_name, src_path) in enumerate(compiled_targets):
        c_path = _cythonize_one(
            mod_name,
            src_path,
            c_dir,
            stage_dir=stage_dir,
            opaque_id=f"m{index:03d}",
            optimize=optimize,
            obfuscate=obfuscate,
        )
        c_files.append((mod_name, c_path))

    worker_count = max(1, jobs if jobs is not None else min(8, os.cpu_count() or 4))
    opt_desc = "/O2+/Ob3+/GL+/Zc:inline+/LTCG+/OPT:ICF=5" if optimize else "/Od"
    obf_desc = "+AST-strip+path-scrub+CFG+/DEBUG:NONE" if obfuscate else ""
    print(f"Compiling {len(c_files)} native x64 .pyd modules with MSVC 2022 {opt_desc}{obf_desc} ({worker_count} workers)...", flush=True)
    modules_manifest: dict[str, dict[str, str]] = {}
    errors: list[str] = []

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        future_map = {
            pool.submit(
                _compile_c_to_pyd,
                mod_name,
                c_path,
                out_root,
                obj_dir,
                include_dir,
                libs_dir,
                env,
                tools,
                ext_suffix,
                optimize=optimize,
                obfuscate=obfuscate,
            ): mod_name
            for mod_name, c_path in c_files
        }
        completed = 0
        for future in as_completed(future_map):
            mod_name = future_map[future]
            try:
                pyd_path = future.result()
                if obfuscate:
                    _check_pyd_hardening(pyd_path, ROOT, mod_name)
                completed += 1
                modules_manifest[mod_name] = {
                    "pyd": pyd_path.relative_to(out_root).as_posix(),
                    "sha256": hashlib.sha256(pyd_path.read_bytes()).hexdigest(),
                }
            except Exception as exc:
                errors.append(f"{mod_name}: {exc}")

    if errors:
        raise RuntimeError(f"{len(errors)} module(s) failed to compile:\n" + "\n".join(errors[:5]))

    manifest = {
        "python": sys.version.split()[0],
        "cython": Cython.__version__,
        "vc_toolset": env.get("VCTOOLSVERSION", "unknown"),
        "optimize": optimize,
        "obfuscate": obfuscate,
        "optimization": f"{opt_desc}{obf_desc}",
        "ext_suffix": ext_suffix,
        "module_count": len(modules_manifest),
        "kept_markers": [rel.as_posix() for rel in kept_markers],
        "modules": dict(sorted(modules_manifest.items())),
    }
    (out_root / "native-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    verify_native_tree(out_root, ROOT)
    print(f"Compiled and verified {len(modules_manifest)} native x64 .pyd modules in {out_root}", flush=True)
    return manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--temp", type=Path, default=DEFAULT_TEMP)
    parser.add_argument("--clean", action="store_true")
    parser.add_argument("--jobs", type=int, default=None)
    parser.add_argument("--optimize", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--obfuscate", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args(argv)

    if args.verify_only:
        manifest = verify_native_tree(args.output, ROOT)
        print(f"Verified {manifest['module_count']} native x64 .pyd modules in {args.output}")
        return 0

    compile_all(
        out_root=args.output,
        temp_root=args.temp,
        clean=args.clean,
        jobs=args.jobs,
        optimize=args.optimize,
        obfuscate=args.obfuscate,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
