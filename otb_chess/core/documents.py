"""Notation import/export and non-destructive move-history browsing."""

from otb_chess.document_state import History
from otb_chess.chess_backend import notation
from otb_chess.chess_backend.position import ChessPosition


def read_pgn(text):
    return ChessPosition.read_pgn(text)


def read_fen(text):
    return ChessPosition.from_fen(text).legacy_board


class GameDocuments:
    _review_live = None
    _pgn_document = None
    _declared_result = None
    _pgn_imported = False
    _pgn_user_edited = False

    def game_details(self):
        from otb_chess.services.pgn_details import defaults, FIELDS
        if self._pgn_document is None:
            return defaults(self)
        return {key: self._pgn_document.headers.get(key, '?') for key in FIELDS}

    def set_game_details(self, fields):
        from dataclasses import replace
        from otb_chess.services.pgn_details import validate
        fields = validate(fields)
        document = self._pgn_document or read_pgn(self.export_pgn())[0]
        self._pgn_document = replace(document, headers={**document.headers, **fields})

    def initialize_game_details(self):
        from dataclasses import replace
        from otb_chess.services.pgn_details import defaults
        fields = defaults(self, include_ratings=True)
        self.set_game_details(fields)
        ratings = {key: value for key, value in fields.items() if key in ('WhiteElo', 'BlackElo')}
        self._pgn_document = replace(self._pgn_document, headers={**self._pgn_document.headers, **ratings})
        self._pgn_imported = False
        self._pgn_user_edited = False

    @property
    def position(self):
        """Authoritative chess state for the currently displayed controller board."""
        return self._position

    @property
    def board(self):
        # TODO extraction: migrate legacy consumers, then remove native exposure.
        return self.position.legacy_board

    @board.setter
    def board(self, board):
        self._position = ChessPosition.from_board(board)

    def history_position(self):
        return ChessPosition.from_board(self.history_board())

    def history_board(self):
        return self._review_live if self._review_live is not None else self.board

    def return_to_live(self):
        if self._review_live is not None:
            self.board = self._review_live
            self._review_live = None
            self.selected = self.drag_piece = self.drag_world = None
            self.refresh_move_list()

    def navigate_to_ply(self, ply):
        if self.game_started and not self.game_over and not self.clock_paused and self.board.move_stack:
            return False
        live = self.history_board()
        if not 0 <= ply <= len(live.move_stack):
            return False
        if ply == len(live.move_stack):
            self.return_to_live()
        else:
            self._review_live = live
            self.board = self.history_position().at_ply(ply).legacy_board
            self.selected = self.drag_piece = self.drag_world = None
            self.result_text = "Reviewing moves — return to latest move to continue play"
            self.refresh_move_list()
        return True

    def load_document(self, board, document=None):
        doc_is_hustler = (
            document is not None
            and str(document.headers.get("Variant") or "").strip().lower() == "hustler"
        )
        active_hustler = doc_is_hustler or (
            self.effective_hustler_mode() if hasattr(self, "effective_hustler_mode") else False
        )
        if isinstance(board, History):
            board = ChessPosition.from_history(board, hustler_mode=active_hustler).legacy_board
        else:
            board = ChessPosition.from_board(board, copy=True).legacy_board
            if hasattr(board, "hustler_mode"):
                board.hustler_mode = bool(active_hustler)
        self.online_session = None
        headers = getattr(document, "headers", None) if document is not None else None
        site = str(headers.get("Site") or "").strip().lower() if isinstance(headers, dict) else ""
        self._lichess_loaded_game = "lichess.org" in site
        self._review_live = None
        self._pgn_document = document
        self._pgn_imported = document is not None
        self._pgn_user_edited = False
        self._declared_result = (document.headers.get('Result') if document is not None else None)
        if self._declared_result not in ('1-0', '0-1', '1/2-1/2'):
            self._declared_result = None
        self.board = board
        self.game_started = self.game_over = False
        self._ranked_game_active = False
        self.clock_paused = True
        self.awaiting_clock_press = False
        self.awaiting_clock_color = None
        self.active_clock_color = self.board.turn
        self.clock_history.clear()
        extracted_clocks = notation.extract_ply_clocks(document)
        self.ply_clocks = extracted_clocks
        if extracted_clocks:
            self.clocks_disabled = False
            self.white_time, self.black_time = extracted_clocks[-1]
        self.pending_engine_move = self.pending_engine_position = None
        self.last_engine_search = None
        self.selected = self.drag_piece = self.drag_world = None
        self.result_text = "Loaded game/position — clocks stopped"
        ending = self.position.termination()
        if ending is not None:
            self.game_over = True
            self.result_text = ending.reason
        elif self._declared_result is not None:
            self.game_over = True
            self.result_text = 'Imported result - ' + self._declared_result
        self._local_elo_recorded = bool(self.game_over)
        self.refresh_move_list()

    def export_pgn(self):
        position = self.history_position()
        result = self._declared_result if self.game_over else None
        ending = position.termination() if self.game_over else None
        if ending is not None:
            result = ending.result
        return position.export_pgn(self._pgn_document, result)
