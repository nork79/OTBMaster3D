# Build the application folder consumed by packaging/windows-installer.iss.
from pathlib import Path
from PyInstaller.utils.hooks import collect_dynamic_libs

root = Path(SPECPATH).parent
import os
import sys
sys.path.insert(0, str(root / 'tools'))
from verify_bundled_engines import verify_all as verify_bundled_engines
from native_runtime_policy import apply_policy, sanitize_pyinstaller_path
verify_bundled_engines(root)

build_profile = os.environ.get('OTB_BUILD_PROFILE', 'commercial').strip().lower()
if build_profile not in ('standard', 'commercial'):
    raise RuntimeError(f"Unsupported OTB_BUILD_PROFILE: {build_profile!r} (expected 'standard' or 'commercial')")
is_commercial = (build_profile == 'commercial')

_use_native_env = os.environ.get('OTB_USE_NATIVE')
if _use_native_env is None or not _use_native_env.strip():
    use_native = is_commercial
else:
    use_native = _use_native_env.strip().lower() not in ('0', 'false', 'no')

_default_flag = '1' if is_commercial else '0'
build_optimize = os.environ.get('OTB_BUILD_OPTIMIZE', _default_flag).strip().lower() not in ('0', 'false', 'no')
build_obfuscate = os.environ.get('OTB_BUILD_OBFUSCATE', _default_flag).strip().lower() not in ('0', 'false', 'no')
py_optimize_level = 2 if (build_optimize and build_obfuscate) else (1 if build_optimize else 0)
py_runtime_options = [('O', None, 'OPTION')] * py_optimize_level


qt_modules = {'QtCore','QtGui','QtWidgets','QtOpenGL','QtOpenGLWidgets'}
_orig_path = os.environ.get('PATH')
_sanitized_path, _removed_path_dirs = sanitize_pyinstaller_path(_orig_path)
if _removed_path_dirs:
    print(f'[INFO] Excluded UCRT API-set stub directories from PyInstaller PATH: {_removed_path_dirs}')
os.environ['PATH'] = _sanitized_path
try:
    a = Analysis(
        [str(root/'main.py')], pathex=[str(root)],
        datas=[(str(root/'assets'),'assets'), (str(root/'licenses'),'licenses'),
               *[(str(root/name),'.') for name in ('EULA.txt', 'COPYRIGHT.md', 'THIRD_PARTY_LICENSES.md')],
               (str(root/'THIRD_PARTY_NOTICES.md'),'.'), (str(root/'third_party_bom.json'),'.'),
               (str(root/'engines'/'stockfish-19'),'engines/stockfish-19'),
               (str(root/'engines'/'fairy-stockfish-14'),'engines/fairy-stockfish-14'),
               (str(root/'engines'/'rodent-iv'),'engines/rodent-iv'),
               (str(root/'engines'/'README.md'),'engines'),
               (str(root/'engines'/'GPL_ENGINES_NOTICE.md'),'engines'),
               (str(root/'books'/'sources'),'books/sources'),
               (str(root/'books'/'README.md'),'books'),
               *[(str(p),'books') for p in sorted((root/'books').glob('lichess-*.bin'))]],
        binaries=collect_dynamic_libs('glfw'), hiddenimports=['cozy_chess'],
        excludes=[
            'PySide6.QtTest', 'PySide6.QtNetwork', 'OpenGL.GLUT', 'OpenGL.GLE',
            'tests', 'tools', 'Cython', 'cython', 'pytest', 'chess',
        ],
        module_collection_mode={'PySide6':'py','shiboken6':'py'},
        optimize=py_optimize_level,
        noarchive=False,
    )
finally:
    if _orig_path is None:
        os.environ.pop('PATH', None)
    else:
        os.environ['PATH'] = _orig_path

# The stock hooks collect optional GL DLLs and Qt plugins not used by this app.
# Keep the Windows platform and ICO decoder; PNG support is in QtGui itself.
a.binaries = [entry for entry in a.binaries
              if not any(name in Path(entry[0]).name.lower() for name in ('freeglut', 'gle32', 'gle64'))
              # MSVCR100 was collected solely for optional gle64.vc10.dll.
              and Path(entry[0]).name.lower() != 'msvcr100.dll'
              # Dependencies of removed PDF/SVG and virtual-keyboard plugins.
              and Path(entry[0]).name.lower() not in (
                  'qt6pdf.dll', 'qt6svg.dll', 'qt6network.dll', 'qt6virtualkeyboard.dll',
                  'qt6quick.dll', 'qt6qml.dll', 'qt6qmlmeta.dll', 'qt6qmlmodels.dll',
                  'qt6qmlworkerscript.dll')
              and ('plugins/' not in entry[0].replace('\\','/').lower()
                   or Path(entry[0]).name.lower() in ('qwindows.dll', 'qico.dll'))]

# Fail closed on unexpected Qt payload. Do not copy the whole Addons wheel.
from check_external_runtime import forbidden_name

# Replace otb_chess / otb_chess_core Python modules in PYZ with compiled native x64 .pyd extensions.
native_root = root / 'build' / 'native-modules'
native_manifest_path = native_root / 'native-manifest.json'
require_native = os.environ.get('OTB_REQUIRE_NATIVE', '').strip().lower() in ('1', 'true', 'yes')
if require_native and not use_native:
    raise RuntimeError(
        'OTB_REQUIRE_NATIVE is set while OTB_USE_NATIVE is disabled. '
        'Use the commercial profile or unset OTB_REQUIRE_NATIVE.'
    )
if require_native and not native_manifest_path.is_file():
    raise RuntimeError(
        f'OTB_REQUIRE_NATIVE is set but native modules are missing: {native_manifest_path}. '
        'Run tools/compile_native_modules.py first.'
    )
if use_native and native_manifest_path.is_file():
    from compile_native_modules import verify_native_tree
    native_manifest = verify_native_tree(native_root, root)
    compiled_modules = native_manifest['modules']
    a.pure = [entry for entry in a.pure if entry[0] not in compiled_modules]
    existing_dests = {entry[0].replace('\\', '/').lower() for entry in a.binaries}
    for mod_name, info in sorted(compiled_modules.items()):
        dest = info['pyd']
        if dest.replace('\\', '/').lower() not in existing_dests:
            a.binaries.append((dest, str(native_root / dest), 'EXTENSION'))
    leaked_pure = [entry[0] for entry in a.pure if entry[0] in compiled_modules]
    if leaked_pure:
        raise RuntimeError(f'Compiled modules remained in PYZ archive: {leaked_pure[:10]}')

a.binaries = apply_policy(a.binaries, root)

for destination,source,kind in a.binaries:
    path = Path(destination.replace('\\','/'))
    name = path.name.lower()
    if name.startswith('qt6') and name.endswith('.dll'):
        module = 'Qt'+path.stem[3:]
        if module not in qt_modules:
            raise RuntimeError(f'Unreviewed Qt library: {destination}')
    if 'pyside6' in destination.lower() and name.startswith('qt') and name.endswith('.pyd'):
        if path.stem.split('.')[0] not in qt_modules:
            raise RuntimeError(f'Unreviewed Qt binding: {destination}')
    if 'plugins/' in destination.replace('\\','/').lower() and name.endswith('.dll'):
        if name not in ('qwindows.dll', 'qico.dll'):
            raise RuntimeError(f'Unreviewed plugin: {destination}')
    if 'freeglut' in name or name.startswith(('gle32', 'gle64')):
        raise RuntimeError(f'Unneeded optional OpenGL library: {destination}')

# Keep excluded resources, debug symbols, and non-runtime directories out even if a hook collects them.
_forbidden_top_dirs = {
    'tests', 'tools', 'docs', '.git', '.github', '.venv', '.venv-test',
    '.build-tools', 'source', 'build', 'installer-output', 'release-materials',
    '.pytest_cache', '.vscode', '.idea', '__pycache__',
}
_forbidden_exts = ('.pdb', '.ilk', '.exp', '.lib', '.map', '.dbg', '.dmp', '.pxd', '.pyx', '.pyc', '.pyo', '.pyi')
for collection in (a.binaries, a.datas):
    for destination, source, kind in collection:
        if forbidden_name(Path(destination).name) or forbidden_name(Path(source).name):
            raise RuntimeError(f'External Microsoft prerequisite must not be packaged: {destination}')
        normalized = destination.replace('\\', '/').lower()
        top_dir = normalized.split('/', 1)[0]
        if top_dir in _forbidden_top_dirs or '/__pycache__/' in f'/{normalized}/' or '/.git/' in f'/{normalized}/':
            raise RuntimeError(f'Non-runtime directory must not be packaged: {destination}')
        if normalized.endswith(_forbidden_exts):
            raise RuntimeError(f'Debug symbol or non-runtime build artifact must not be packaged: {destination}')
        if (normalized.endswith('.pb.gz')
                or Path(normalized).name in ('lc0.exe', 'libopenblas.dll')
                or 'mimalloc' in Path(normalized).name):
            raise RuntimeError(f'Unsupported engine payload: {destination}')

_forbidden_pyz_roots = {'tests', 'tools', 'Cython', 'cython', 'pytest', 'chess'}
for mod_name, _, _ in a.pure:
    if mod_name.split('.', 1)[0] in _forbidden_pyz_roots:
        raise RuntimeError(f'Non-runtime module must not enter PYZ archive: {mod_name}')

pyz = PYZ(a.pure)
exe = EXE(pyz,a.scripts,py_runtime_options,exclude_binaries=True,name='OTBMaster3D',
          console=False,upx=False,contents_directory='.',
          icon=str(root/'assets'/'app-icon.ico'),
          version=str(root/'packaging'/'version-info.txt'))
coll = COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='OTBMaster3D')
