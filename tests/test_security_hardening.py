"""Security hardening regression tests for entry points, URLs, PGN/FEN limits, engine paths, and native buffers."""

import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.request
from unittest.mock import Mock, patch

from otb_chess.chess_backend import notation
from otb_chess.chess_backend import uci
from otb_chess.services import engine as engine_service
from otb_chess.services import lichess
from otb_chess.services import wave_audio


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


if __name__ == "__main__":
    unittest.main()
