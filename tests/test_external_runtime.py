"""External runtime packaging rejects accidental redistribution without deletion."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import check_external_runtime as policy
from tools import native_runtime_policy


ROOT = Path(__file__).resolve().parents[1]


class ExternalRuntimeTests(unittest.TestCase):
    def test_runtime_names_and_bootstrappers_are_rejected(self):
        for name in ('VCRUNTIME140.dll', 'msvcp140_2.dll', 'msvcr120.dll',
                     'ucrtbase.dll', 'concrt140.dll', 'api-ms-win-crt-runtime-l1-1-0.dll',
                     'D3DCompiler_47.dll', 'vc_redist.x64.exe', 'vcredist_x64.exe'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / name
                path.write_bytes(b'fixture')
                with self.assertRaises(ValueError):
                    policy.validate_files([path])
                self.assertEqual(path.read_bytes(), b'fixture')

    def test_renamed_microsoft_binary_is_rejected_by_version_resource(self):
        table = SimpleNamespace(entries={b'CompanyName': b'Microsoft Corporation'})
        pe = SimpleNamespace(FileInfo=[[SimpleNamespace(StringTable=[table])]],
                             parse_data_directories=lambda **kwargs: None)
        with patch.object(policy.pefile, 'PE') as constructor:
            constructor.return_value.__enter__.return_value = pe
            with self.assertRaisesRegex(ValueError, 'renamed.exe'):
                policy.validate_files([Path('renamed.exe')])

    def test_third_party_binary_is_not_rejected_for_importing_runtime(self):
        table = SimpleNamespace(entries={b'CompanyName': b'The Qt Company Ltd.'})
        pe = SimpleNamespace(FileInfo=[[SimpleNamespace(StringTable=[table])]],
                             parse_data_directories=lambda **kwargs: None)
        with patch.object(policy.pefile, 'PE') as constructor:
            constructor.return_value.__enter__.return_value = pe
            policy.validate_files([Path('Qt6Core.dll')])

    def test_missing_payload_is_not_a_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                policy.check_folder(folder)

    def test_non_binary_notices_are_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Microsoft-terms.txt'
            path.write_text('Original licence text')
            policy.validate_files([path])
            self.assertEqual(path.read_text(), 'Original licence text')

    def test_is_windows_ucrt_apiset_only_matches_ucrt_and_core_forwarders(self):
        for name in ('api-ms-win-crt-filesystem-l1-1-0.dll',
                     'api-ms-win-core-synch-l1-2-0.dll',
                     r'C:\Windows Kits\10\api-ms-win-crt-runtime-l1-1-0.DLL'):
            with self.subTest(expected=True, name=name):
                self.assertTrue(native_runtime_policy.is_windows_ucrt_apiset(name))
        for name in ('ucrtbase.dll', 'vcruntime140.dll', 'msvcp140.dll',
                     'concrt140.dll', 'd3dcompiler_47.dll',
                     'ext-ms-win-ntuser-window-l1-1-0.dll'):
            with self.subTest(expected=False, name=name):
                self.assertFalse(native_runtime_policy.is_windows_ucrt_apiset(name))

    def test_sanitize_pyinstaller_path_strips_ucrt_stub_and_wpt_dirs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stub_dir = root / 'ucrt_stubs'
            normal_dir = root / 'normal_bin'
            stub_dir.mkdir()
            normal_dir.mkdir()
            (stub_dir / 'api-ms-win-crt-filesystem-l1-1-0.dll').write_bytes(b'stub')
            wpt_dir = r'C:\Program Files (x86)\Windows Kits\10\Windows Performance Toolkit'
            system32 = r'C:\Windows\System32'
            raw = ';'.join([str(stub_dir), str(normal_dir), wpt_dir, system32])
            sanitized, removed = native_runtime_policy.sanitize_pyinstaller_path(raw)
            kept = sanitized.split(';')
            self.assertEqual(removed, [str(stub_dir), wpt_dir])
            self.assertIn(str(normal_dir), kept)
            self.assertIn(system32, kept)
            self.assertNotIn(str(stub_dir), kept)
            self.assertNotIn(wpt_dir, kept)

    def test_spec_sanitizes_path_before_analysis_and_keeps_forbidden_check(self):
        spec = (ROOT / 'packaging/windows-folder.spec').read_text(encoding='utf-8')
        self.assertIn('sanitize_pyinstaller_path', spec)
        self.assertLess(spec.index('sanitize_pyinstaller_path('), spec.index('a = Analysis('))
        self.assertIn('forbidden_name(Path(destination).name) or forbidden_name(Path(source).name)', spec)
