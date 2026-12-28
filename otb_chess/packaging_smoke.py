"""Opt-in installed-build verification; writes a report and uses temporary state."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback


def run(report_path):
    from otb_chess.services import settings

    frozen = bool(getattr(sys, "frozen", False))
    default_user_data_dir = settings.USER_DATA_DIR
    if frozen:
        expected_local = (
            Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "OTBMaster3D"
        ).resolve()
        assert default_user_data_dir.resolve() == expected_local, (
            f"Frozen USER_DATA_DIR must target %LOCALAPPDATA%\\OTBMaster3D, got {default_user_data_dir}"
        )
        assert default_user_data_dir.resolve() != settings.APP_DIR.resolve(), (
            "Frozen USER_DATA_DIR must be isolated from APP_DIR"
        )

    with tempfile.TemporaryDirectory(prefix="otb-smoke-") as temporary:
        temp_dir = Path(temporary)
        settings.USER_DATA_DIR = temp_dir
        settings.CONFIG_PATH = temp_dir / "config.json"
        settings.LICHESS_AUTH_PATH = temp_dir / "lichess_auth.json"
        settings.SOUND_DIR = temp_dir / "sounds"

        from PySide6.QtCore import Qt, QTimer, qVersion
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QApplication, QStyle
        from OpenGL.GL import glGetError, GL_NO_ERROR
        from otb_chess.ui.desktop_ui import MainWindow, configure_graphics
        from otb_chess.ui.licenses_dialog import licence_documents
        from otb_chess.chess_backend import books, uci
        from otb_chess.services.bookmarks import BookmarkStore
        from otb_chess.services.bookmark_actions import BookmarkActions
        from otb_chess.services.lichess import (
            clear_stored_auth,
            generate_pkce_pair,
            load_stored_auth,
            save_stored_auth,
        )
        from otb_chess.services.puzzles import PuzzleProgressStore, PuzzleRepository
        from otb_chess.version import __version__

        configure_graphics()
        app = QApplication([])
        app.setWindowIcon(QIcon(str(settings.APP_DIR / "assets" / "app-icon.ico")))
        window = MainWindow()
        # Analysis is an opt-in preference; request it explicitly for verification.
        window.game.analysis_enabled = True
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        window.show()
        started = time.monotonic()
        build_profile = "commercial"
        if frozen:
            build_info_path = settings.APP_DIR / "build-info.json"
            if build_info_path.is_file():
                try:
                    build_info = json.loads(build_info_path.read_text(encoding="utf-8"))
                except Exception:
                    build_info = {}
                declared = build_info.get("build_profile")
                if declared in ("standard", "commercial"):
                    build_profile = declared
                elif build_info.get("distribution_mode") == "standard-fast":
                    build_profile = "standard"
        require_native_pyd = frozen and (build_profile == "commercial")

        report = {
            "version": __version__,
            "python": sys.version,
            "qt": qVersion(),
            "frozen": frozen,
            "build_profile": build_profile,
            "default_user_data_dir": str(default_user_data_dir),
            "ok": False,
        }

        def verify():
            game = window.game
            if game.engine_loading or game.engine_output is None:
                if time.monotonic() - started < 25:
                    QTimer.singleShot(150, verify)
                    return
            try:
                assert window.board_widget.isValid(), "OpenGL context unavailable"
                frame_3d = window.board_widget.grabFramebuffer()
                assert not frame_3d.isNull(), "Empty 3D framebuffer"
                window.board_widget.makeCurrent()
                assert glGetError() == GL_NO_ERROR, "OpenGL 3D error"

                window.set_mode("2D")
                app.processEvents()
                frame_2d = window.board_widget.grabFramebuffer()
                assert not frame_2d.isNull(), "Empty 2D framebuffer"
                window.board_widget.makeCurrent()
                assert glGetError() == GL_NO_ERROR, "OpenGL 2D error"
                window.set_mode("3D")
                app.processEvents()

                menus = [action.text() for action in window.menuBar().actions()]
                assert menus[:2] == ["File", "Game"], menus
                assert not app.windowIcon().isNull(), "Application icon missing"
                assert app.style().styleHint(QStyle.StyleHint.SH_EtchDisabledText) == 0, (
                    "Disabled text etching must be suppressed to avoid doubled fonts"
                )

                # Commercial EULA & standalone GPLv3 engine notices.
                assert (settings.APP_DIR / "EULA.txt").is_file(), "EULA.txt missing"
                assert (settings.APP_DIR / "engines" / "GPL_ENGINES_NOTICE.md").is_file(), "GPL_ENGINES_NOTICE.md missing"
                assert not (settings.APP_DIR / "LICENSE").exists(), "Legacy root LICENSE must not exist"
                assert not (settings.APP_DIR / "SOURCE_ACCESS.md").exists(), "Legacy SOURCE_ACCESS.md must not exist"
                doc_rels = {p.relative_to(settings.APP_DIR).as_posix() for p in licence_documents(settings.APP_DIR)}
                assert "EULA.txt" in doc_rels and "engines/GPL_ENGINES_NOTICE.md" in doc_rels, "Licence documents incomplete"

                # Stockfish 19 (active game engine) + Fairy-Stockfish 14 + Rodent IV subprocesses.
                assert game.engine_manager.engine is not None, "Bundled Stockfish did not load"
                assert game.engine_output, "Evaluation missing"
                info = game.engine_output[1]
                evaluations = info if isinstance(info, (tuple, list)) else (info,)
                assert evaluations and evaluations[0] is not None and evaluations[0].score is not None, "Evaluation missing"

                engine_probes = {"stockfish-19": game.engine_manager.path}
                for key, exe_path in (
                    ("fairy-stockfish-14", settings.ENGINE_DIR / "fairy-stockfish-14" / "fairy-stockfish_x86-64.exe"),
                    ("rodent-iv", settings.ENGINE_DIR / "rodent-iv" / "rodent-iv.exe"),
                ):
                    assert exe_path.is_file(), f"Missing bundled engine executable: {exe_path}"
                    eng = uci.Engine.open([str(exe_path)])
                    try:
                        snap = eng.configuration_snapshot()
                        assert snap.get("name"), f"Engine {key} did not report UCI id name"
                        engine_probes[key] = snap["name"]
                    finally:
                        eng.quit()

                # Opening books.
                expected_books = {
                    "lichess-all.bin",
                    "lichess-d4.bin",
                    "lichess-e4.bin",
                    "lichess-gambits.bin",
                    "lichess-unorthodox.bin",
                }
                book_counts = {}
                for path in settings.BOOK_DIR.glob("lichess-*.bin"):
                    with books.open_reader(path) as book:
                        book_counts[path.name] = len(list(book.find_all(game.board)))
                assert set(book_counts) == expected_books and all(book_counts.values()), (
                    f"Opening books mismatch: {sorted(book_counts)}"
                )

                # PGN save/load roundtrip.
                from otb_chess.core.documents import read_pgn
                document_path = temp_dir / "roundtrip.pgn"
                document_path.write_text(game.export_pgn(), encoding="utf-8")
                document = read_pgn(document_path.read_text(encoding="utf-8"))[0]
                assert document.history.final_fen == game.board.fen(), "Saved PGN position changed"

                # Puzzles DB & isolated progress store.
                assert settings.PUZZLE_DB_PATH.is_file(), f"Missing puzzles DB: {settings.PUZZLE_DB_PATH}"
                puzzle_repo = PuzzleRepository(settings.PUZZLE_DB_PATH)
                puzzle_counts = puzzle_repo.count_by_category()
                assert sum(puzzle_counts.values()) > 0, "Puzzles DB is empty"
                sample_puzzles = puzzle_repo.list_puzzles(limit=1)
                assert sample_puzzles, "Could not load sample puzzle"
                progress = PuzzleProgressStore(temp_dir / "puzzle_progress.json")
                progress.mark_solved(sample_puzzles[0].puzzle_id)
                assert progress.save(), "Puzzle progress save failed"
                assert sample_puzzles[0].puzzle_id in PuzzleProgressStore(temp_dir / "puzzle_progress.json").load()

                # Bookmarks isolated persistence.
                bm_path = temp_dir / "bookmarks.json"
                bm_actions = BookmarkActions(BookmarkStore(bm_path))
                folder_id = bm_actions.create_folder()
                bm_id = bm_actions.create_bookmark(game, selected=folder_id)
                reloaded_bm = BookmarkStore(bm_path).load()
                assert reloaded_bm.get(bm_id)["type"] == "bookmark", "Bookmark roundtrip failed"
                assert not (settings.APP_DIR / "bookmarks.json").exists(), "Bookmarks leaked into APP_DIR"

                # Lichess OAuth PKCE & DPAPI-protected auth persistence (offline).
                verifier, challenge = generate_pkce_pair()
                assert verifier and challenge and verifier != challenge, "PKCE generation failed"
                auth_path = temp_dir / "lichess_auth.json"
                save_stored_auth("lip_smoke_test_token_12345", path=auth_path)
                loaded_auth = load_stored_auth(path=auth_path)
                assert loaded_auth and loaded_auth.get("token") == "lip_smoke_test_token_12345", "Lichess DPAPI auth roundtrip failed"
                assert clear_stored_auth(path=auth_path), "Lichess auth cleanup failed"
                assert not (settings.APP_DIR / "lichess_auth.json").exists(), "Lichess auth leaked into APP_DIR"

                # Audio output.
                from otb_chess.services import audio
                from otb_chess.services.wave_audio import read_clip, RATE
                sound = audio.ensure_sounds()["move"]
                assert sound.is_file(), "Move sound missing"
                audio.play_sound(sound)
                time.sleep(len(read_clip(sound)) / RATE + 0.1)
                assert audio._player is not None and audio._player.error is None, "Audio output failed"
                assert audio._player.thread.is_alive(), "Audio worker stopped"
                with audio._player.mixer.lock:
                    assert not audio._player.mixer.voices, "Sound was not consumed"

                # Native .pyd module verification when frozen.
                native_modules = []
                for mod_name, mod in sorted(sys.modules.items()):
                    if not (mod_name.startswith("otb_chess.") or mod_name.startswith("otb_chess_core.")):
                        continue
                    mod_file = getattr(mod, "__file__", None)
                    if not mod_file:
                        continue
                    fname = Path(mod_file).name
                    if fname in ("__init__.py", "__main__.py") or fname.startswith(("__init__.py", "__main__.py")):
                        continue
                    if require_native_pyd:
                        assert Path(mod_file).suffix.lower() == ".pyd", (
                            f"Frozen module {mod_name} did not load from .pyd: {mod_file}"
                        )
                        native_modules.append(mod_name)
                    elif frozen and Path(mod_file).suffix.lower() == ".pyd":
                        native_modules.append(mod_name)

                # Loaded Windows DLL/PYD modules (including external LGPLv3 PySide6/shiboken6).
                import ctypes
                from ctypes import wintypes
                modules = (wintypes.HMODULE * 1024)()
                needed = wintypes.DWORD()
                process = ctypes.windll.kernel32.GetCurrentProcess()
                psapi = ctypes.WinDLL("psapi")
                psapi.EnumProcessModules.argtypes = [
                    wintypes.HANDLE,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                    ctypes.POINTER(wintypes.DWORD),
                ]
                psapi.GetModuleFileNameExW.argtypes = [
                    wintypes.HANDLE,
                    wintypes.HMODULE,
                    wintypes.LPWSTR,
                    wintypes.DWORD,
                ]
                assert psapi.EnumProcessModules(process, modules, ctypes.sizeof(modules), ctypes.byref(needed))
                loaded = []
                for module in modules[: needed.value // ctypes.sizeof(wintypes.HMODULE)]:
                    name = ctypes.create_unicode_buffer(32768)
                    assert psapi.GetModuleFileNameExW(process, module, name, len(name))
                    loaded.append(name.value)

                if frozen:
                    loaded_lower = [item.lower() for item in loaded]
                    assert any("pyside6" in item and item.endswith((".dll", ".pyd")) for item in loaded_lower), (
                        "External PySide6 LGPLv3 libraries not detected in loaded modules"
                    )

                report.update(
                    ok=True,
                    menus=menus,
                    engine=game.engine_manager.path,
                    engines=engine_probes,
                    evaluation=window.engine_metrics.text(),
                    books=book_counts,
                    puzzles_total=sum(puzzle_counts.values()),
                    bookmarks_verified=True,
                    lichess_dpapi_verified=True,
                    native_pyd_count=len(native_modules),
                    framebuffer_3d=[frame_3d.width(), frame_3d.height()],
                    framebuffer_2d=[frame_2d.width(), frame_2d.height()],
                    framebuffer=[frame_3d.width(), frame_3d.height()],
                    save_load="PGN file roundtrip passed",
                    sound="Buffered waveOut API passed; audibility unverified",
                    loaded_modules=loaded,
                )
            except Exception:
                report["error"] = traceback.format_exc()
            finally:
                Path(report_path).write_text(json.dumps(report, indent=2), encoding="utf-8")
                window.close()
                app.exit(0 if report["ok"] else 1)

        QTimer.singleShot(1000, verify)
        result = app.exec()
        report["event_loop_exit"] = result
        report["window_closed"] = not window.isVisible()
        Path(report_path).write_text(json.dumps(report, indent=2), encoding="utf-8")
    raise SystemExit(result)
