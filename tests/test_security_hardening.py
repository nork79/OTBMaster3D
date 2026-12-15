"""Security hardening regression tests for entry points, URLs, PGN/FEN limits, engine paths, and native buffers."""

import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from types import SimpleNamespace
import urllib.error
import urllib.request
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from otb_chess.chess_backend import notation
from otb_chess.chess_backend import uci
from otb_chess.chess_backend import rules as chess
from otb_chess.core.appearance import AppearanceSettings
from otb_chess.services import engine as engine_service
from otb_chess.services import lichess
from otb_chess.services import personalities
from otb_chess.services import puzzles
from otb_chess.services import settings
from otb_chess.services import wave_audio
from otb_chess.ui.desktop_widgets import ClockCard


class SecurityHardeningTests(unittest.TestCase):
    def test_oauth_callback_escapes_html_and_sets_security_headers(self):
        server = lichess._OAuthCallbackServer(("127.0.0.1", 0), lichess._OAuthCallbackHandler)
        thread = threading.Thread(target=server.handle_request, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            url = (
                f"http://127.0.0.1:{port}/callback"
                "?error=access_denied&error_description=%3Cscript%3Ealert(1)%3C%2Fscript%3E"
            )
            with urllib.request.urlopen(url, timeout=5) as resp:
                body = resp.read().decode("utf-8")
                self.assertEqual(resp.headers.get("Content-Security-Policy"),
                                 "default-src 'none'; style-src 'unsafe-inline'")
                self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertNotIn("<script>", body)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)
        finally:
            server.server_close()
            thread.join(timeout=2)

    def test_bot_asset_urls_block_ssrf_svg_and_traversal(self):
        account = lichess.LichessAccount(
            user_id="malbot",
            username="MalBot",
            flair="../../etc/passwd",
            country="../US",
            image_url="http://127.0.0.1:9999/secret.png",
            bio="Avatar: http://169.254.169.254/latest/meta-data.png and https://evil.example/evil.svg",
            links="https://github.com/csslab/maia-chess",
        )
        urls = account.asset_urls()
        self.assertNotIn("flair", urls)
        self.assertNotIn("flag", urls)
        self.assertEqual(urls.get("avatar"), "https://github.com/csslab.png?size=128")

        svg_account = lichess.LichessAccount(
            user_id="svgbot",
            username="SvgBot",
            image_url="https://lichess1.org/assets/avatar.svg",
        )
        self.assertNotIn("avatar", svg_account.asset_urls())

        valid_account = lichess.LichessAccount(
            user_id="goodbot",
            username="GoodBot",
            flair="smileys.robot",
            country="CA",
        )
        valid_urls = valid_account.asset_urls()
        self.assertEqual(valid_urls["flair"], "https://lichess1.org/assets/flair/img/smileys.robot.webp")
        self.assertEqual(valid_urls["flag"], "https://lichess1.org/assets/images/flags/CA.png")

    def test_url_and_identifier_validation_blocks_injection_and_cleartext(self):
        for bad in (
            "file:///C:/Windows/win.ini",
            "javascript:alert(1)",
            "http://lichess.org",
            "https://user:pass@lichess.org",
            "https://lichess.org/path\r\nInjected: yes",
        ):
            self.assertIsNone(lichess.sanitize_external_url(bad, allow_localhost_http=True))
            with self.assertRaises(ValueError):
                lichess.LichessLoginParameters(server_url=bad).normalized_url()

        self.assertEqual(
            lichess.LichessLoginParameters(server_url="https://lichess.org/").normalized_url(),
            "https://lichess.org",
        )
        self.assertEqual(
            lichess.LichessLoginParameters(server_url="http://127.0.0.1:8080/").normalized_url(),
            "http://127.0.0.1:8080",
        )

        for bad_user in ("", "a", "user name", "user/../../etc", "bad\r\nheader", "x" * 31):
            with self.assertRaises(ValueError):
                lichess.validate_lichess_username(bad_user)

        for bad_gid in ("", "ab", "game/../id", "bad game"):
            with self.assertRaises(ValueError):
                lichess.validate_game_id(bad_gid)

        with self.assertRaises(ValueError):
            lichess.LichessLoginParameters(client_id="bad\nid").normalized_client_id()
        with self.assertRaises(ValueError):
            lichess.LichessLoginParameters(token="lip_abc\r\ndef").normalized_token()

    def test_restore_saved_session_sanitizes_stored_server_url(self):
        class _StaticProtector(lichess.CredentialProtector):
            scheme = "dpapi"

            def protect(self, plaintext: str) -> str:
                return plaintext

            def unprotect(self, protected: str) -> str:
                return protected

        with tempfile.TemporaryDirectory() as folder:
            auth_path = Path(folder) / "lichess_auth.json"
            auth_path.write_text(json.dumps({
                "version": 2,
                "token_scheme": "dpapi",
                "encrypted_token": "lip_saved_token",
                "server_url": "file:///C:/evil",
                "client_id": "test-client",
                "account": {"username": "nork79", "user_id": "nork79"},
            }), encoding="utf-8")
            client = lichess.LichessClient()
            acct = client.restore_saved_session(auth_path, protector=_StaticProtector())
            self.assertIsNotNone(acct)
            self.assertEqual(client.server_url, lichess.settings.DEFAULT_LICHESS_URL)

    def test_ply_count_handles_deeply_nested_variations_linearly(self):
        nested = "(" * 2500 + "1. d4 d5" + ")" * 2500
        summary = lichess.LichessGameSummary(
            game_id="nest1234",
            pgn=f'[Event "Nested"]\n1. e4 {nested} e5 {{comment (nested)}} 2. Nf3 1-0',
        )
        self.assertEqual(summary.ply_count, 3)

    def test_read_bounded_and_dpapi_limit(self):
        oversized = io.BytesIO(b"x" * 20)
        with self.assertRaisesRegex(ValueError, "safety limit"):
            lichess._read_bounded(oversized, 10)

        protector = lichess.WindowsDPAPIProtector()
        with self.assertRaises(lichess.CredentialProtectionError):
            protector.unprotect("A" * (lichess.MAX_PROTECTED_TOKEN_CHARS + 1))

    def test_pgn_size_and_game_count_limits(self):
        with self.assertRaisesRegex(ValueError, "10 MB size limit"):
            notation.read_pgn("a" * (notation.MAX_PGN_BYTES + 1))
        three_games = "1. e4 *\n\n1. d4 *\n\n1. c4 *\n"
        with self.assertRaisesRegex(ValueError, "maximum supported 2 games"):
            notation.read_pgn(three_games, max_games=2)

    def test_engine_restore_blocks_external_executables_before_spawn(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as eng_dir:
            evil_exe = Path(folder) / "evil.exe"
            evil_exe.write_bytes(b"not a chess engine")
            manager = engine_service.EngineManager(type("App", (), {"cfg": {}})())
            with patch.object(engine_service, "uci", wraps=uci), \
                    patch("otb_chess.services.settings.ENGINE_DIR", Path(eng_dir)), \
                    patch.object(uci.Engine, "open") as open_mock:
                ok, message = manager.restore_configuration({
                    "engine_id": "fairy-stockfish",
                    "executable": str(evil_exe),
                    "settings": {},
                })
            self.assertFalse(ok)
            self.assertIn("outside the engines directory", message)
            open_mock.assert_not_called()

    def test_wave_device_pump_guards_buffer_length_before_memmove(self):
        device = object.__new__(wave_audio.WaveDevice)
        header = wave_audio._Header(data=1, length=4, flags=0)
        buf = wave_audio.c.create_string_buffer(4)
        device.buffers = [(header, buf)]
        mixer = Mock()
        mixer.render.return_value = b"\x00" * 8
        with patch.object(wave_audio.c, "memmove") as memmove_mock:
            with self.assertRaisesRegex(ValueError, "exceeds allocated wave buffer"):
                device.pump(mixer)
            memmove_mock.assert_not_called()

    def test_engine_load_and_config_block_external_and_unc_paths(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as eng_dir:
            evil_exe = Path(folder) / "evil.exe"
            evil_exe.write_bytes(b"not a chess engine")
            manager = engine_service.EngineManager(SimpleNamespace(cfg={}))
            with patch("otb_chess.services.settings.ENGINE_DIR", Path(eng_dir)), \
                    patch.object(uci.Engine, "open") as open_mock:
                ok_ext, msg_ext = manager.load(str(evil_exe))
                ok_unc, msg_unc = manager.load(r"\\attacker\share\evil.exe")
            self.assertFalse(ok_ext)
            self.assertIn("engines folder", msg_ext)
            self.assertFalse(ok_unc)
            self.assertIn("UNC", msg_unc)
            open_mock.assert_not_called()

            cfg_path = Path(folder) / "config.json"
            cfg_path.write_text(json.dumps({
                "engine_path": str(evil_exe),
                "engine_difficulty": "custom",
            }), encoding="utf-8")
            with patch("otb_chess.services.settings.CONFIG_PATH", cfg_path), \
                    patch("otb_chess.services.settings.ENGINE_DIR", Path(eng_dir)):
                loaded = settings.load_config()
            self.assertEqual(loaded["engine_path"], "")

    def test_safe_redirect_handler_strips_auth_and_blocks_downgrades_and_unsafe_assets(self):
        api_handler = lichess._SafeRedirectHandler(asset_mode=False)
        req = urllib.request.Request(
            "https://lichess.org/api/account",
            headers={"Authorization": "Bearer lip_secret_123", "User-Agent": "test"},
            method="GET",
        )
        # Cross-origin redirect strips Authorization header
        cross_req = api_handler.redirect_request(
            req, None, 302, "Found", {}, "https://cdn.example.com/target"
        )
        self.assertIsNotNone(cross_req)
        self.assertNotIn("Authorization", cross_req.headers)
        self.assertNotIn("authorization", {k.lower() for k in cross_req.headers})

        # Same-origin redirect keeps Authorization
        same_req = api_handler.redirect_request(
            req, None, 302, "Found", {}, "https://lichess.org/api/account/v2"
        )
        self.assertEqual(same_req.headers.get("Authorization"), "Bearer lip_secret_123")

        # HTTPS -> HTTP downgrade is blocked
        with self.assertRaises(urllib.error.HTTPError):
            api_handler.redirect_request(req, None, 302, "Found", {}, "http://lichess.org/api/account")

        # Asset handler blocks non-allowlisted hosts, localhost HTTP, and .svg redirects
        asset_handler = lichess._SafeRedirectHandler(asset_mode=True)
        asset_req = urllib.request.Request("https://github.com/org.png", method="GET")
        for unsafe_target in (
            "https://evil.example/payload.png",
            "http://127.0.0.1:8080/internal.png",
            "https://lichess1.org/assets/avatar.svg",
        ):
            with self.assertRaises(urllib.error.HTTPError):
                asset_handler.redirect_request(asset_req, None, 302, "Found", {}, unsafe_target)

    def test_saved_auth_binds_server_url_and_fails_closed_on_tampering(self):
        class _StaticProtector(lichess.CredentialProtector):
            scheme = "dpapi"

            def protect(self, plaintext: str) -> str:
                return plaintext

            def unprotect(self, protected: str) -> str:
                return protected

        with tempfile.TemporaryDirectory() as folder:
            auth_path = Path(folder) / "lichess_auth.json"
            acct = lichess.LichessAccount(user_id="nork79", username="nork79")
            self.assertTrue(
                lichess.save_stored_auth(
                    "lip_bound_token",
                    account=acct,
                    server_url="https://lichess.org",
                    path=auth_path,
                    protector=_StaticProtector(),
                )
            )
            loaded = lichess.load_stored_auth(auth_path, protector=_StaticProtector())
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["token"], "lip_bound_token")
            self.assertEqual(loaded["server_url"], "https://lichess.org")

            # Tampering outer server_url must fail closed
            raw = json.loads(auth_path.read_text(encoding="utf-8"))
            raw["server_url"] = "https://attacker.example"
            auth_path.write_text(json.dumps(raw), encoding="utf-8")
            self.assertIsNone(lichess.load_stored_auth(auth_path, protector=_StaticProtector()))

    def test_iter_bounded_lines_rejects_oversized_stream_lines(self):
        oversized = io.BytesIO(b"x" * (lichess.MAX_STREAM_LINE_BYTES + 10) + b"\n")
        with self.assertRaisesRegex(ValueError, "safety limit"):
            list(lichess._iter_bounded_lines(oversized))

    def test_puzzle_zst_stream_rejects_untrusted_url_schemes_and_hosts(self):
        repo = puzzles.PuzzleRepository(Path(tempfile.gettempdir()) / "unused_puzzles.db")
        for bad_url in (
            "file:///C:/Windows/win.ini",
            "http://database.lichess.org/lichess_db_puzzle.csv.zst",
            "https://evil.example/puzzles.csv.zst",
        ):
            with self.assertRaisesRegex(ValueError, "Untrusted puzzle archive URL"):
                repo.import_lichess_zst_stream(bad_url)

    def test_rodent_configure_rejects_external_personality_and_book_paths(self):
        with tempfile.TemporaryDirectory() as eng_dir, tempfile.TemporaryDirectory() as outside:
            eng_root = Path(eng_dir)
            pers_dir = eng_root / "rodent-iv" / "personalities"
            books_dir = eng_root / "rodent-iv" / "books"
            pers_dir.mkdir(parents=True)
            books_dir.mkdir(parents=True)
            (pers_dir / "tal.txt").write_text("setoption name OwnAttack value 100\n", encoding="utf-8")
            valid_book = books_dir / "guide.bin"
            valid_book.write_bytes(b"\x00" * 16)

            outside_pers = Path(outside) / "tal.txt"
            outside_pers.write_text("setoption name OwnAttack value 100\n", encoding="utf-8")
            outside_book = Path(outside) / "evil.bin"
            outside_book.write_bytes(b"\x00" * 16)

            fake_engine = Mock()
            with patch("otb_chess.services.settings.ENGINE_DIR", eng_root):
                with self.assertRaisesRegex(ValueError, "personality is unavailable"):
                    personalities.configure(
                        fake_engine,
                        {
                            "personality": "tal",
                            "personality_file": str(outside_pers),
                            "book_mode": "personality",
                            "book_resources": [str(valid_book)],
                        },
                        1500,
                    )
                with self.assertRaisesRegex(ValueError, "repertoire is unavailable"):
                    personalities.configure(
                        fake_engine,
                        {
                            "personality": "tal",
                            "personality_file": str(pers_dir / "tal.txt"),
                            "book_mode": "personality",
                            "book_resources": [str(outside_book)],
                        },
                        1500,
                    )
                fake_engine.restore_options.assert_not_called()

    def test_oauth_callback_server_survives_favicon_probe_before_callback(self):
        server = lichess._OAuthCallbackServer(("127.0.0.1", 0), lichess._OAuthCallbackHandler)
        thread = threading.Thread(target=server.serve_until_callback, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            with self.assertRaises(urllib.error.HTTPError) as fav_err:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/favicon.ico", timeout=5)
            self.assertEqual(fav_err.exception.code, 404)

            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/callback?code=auth123&state=ok_state", timeout=5
            ) as cb_resp:
                self.assertEqual(cb_resp.status, 200)
            self.assertTrue(server.received_event.wait(timeout=2))
            self.assertEqual(server.oauth_result.get("code"), "auth123")
            self.assertEqual(server.oauth_result.get("state"), "ok_state")
        finally:
            server._stopped = True
            server.server_close()
            thread.join(timeout=2)

    def test_uci_wait_ready_times_out_and_terminates_stalled_engine(self):
        unblock = threading.Event()
        killed = threading.Event()

        class _StalledStdout:
            def readline(self):
                unblock.wait(timeout=5.0)
                return ""

        class _StalledProc:
            def __init__(self):
                self.stdin = io.StringIO()
                self.stdout = _StalledStdout()

            def kill(self):
                killed.set()
                unblock.set()

        transport = uci.UciTransport(_StalledProc(), {"name": "Mock"}, {})
        with self.assertRaisesRegex(TimeoutError, "timed out waiting for readyok"):
            transport._wait_ready(timeout=0.05)
        self.assertTrue(killed.is_set())

    def test_clock_card_labels_use_plain_text_and_background_rejects_oversized_pixels(self):
        _app = QApplication.instance() or QApplication([])
        owner = SimpleNamespace(game=SimpleNamespace(clocks_editable=lambda: False), edit_clock=lambda c: None, hit_clock=lambda c: None)
        card = ClockCard("White", chess.WHITE, owner)
        for lbl in (card.engine_label, card.detail_label, card.digits, card.state):
            self.assertEqual(lbl.textFormat(), Qt.TextFormat.PlainText)

        class _Host(AppearanceSettings):
            pass

        class _FakeOversizedImage:
            width = 8000
            height = 5000

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        host = _Host()
        with tempfile.TemporaryDirectory() as folder:
            img_path = Path(folder) / "huge.png"
            img_path.write_bytes(b"png")
            errors = []
            with patch("otb_chess.core.appearance.Image.open", return_value=_FakeOversizedImage()), \
                    patch("otb_chess.core.appearance.messagebox.showerror", side_effect=lambda t, m: errors.append(m)):
                ok = host.load_background_image(str(img_path), show_error=True)
            self.assertFalse(ok)
            self.assertTrue(any("dimensions exceed safety limit" in err for err in errors))


if __name__ == "__main__":
    unittest.main()
