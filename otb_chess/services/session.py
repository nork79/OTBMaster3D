"""Atomic, local recovery snapshots. Restored games always have paused clocks."""
import json
import math
import os
import time

from otb_chess.services import settings
from otb_chess.core.documents import read_pgn
from otb_chess.chess_backend.position import ChessPosition


FIELDS = ('white_time','black_time','increment','active_clock_color',
          'game_started','game_over','awaiting_clock_press','awaiting_clock_color',
          'clock_mode','clock_binding','clock_history','result_text')


class SessionStore:
    def __init__(self):
        self.path = settings.CONFIG_PATH.with_name('session.json')
        self.backup = self.path.with_suffix('.backup.json')
        self.last_save = 0
        self.last_payload = None
        self._last_state_key = None
        self._cached_pgn_key = None
        self._cached_pgn = None
        self.error = None

    @staticmethod
    def _pgn_cache_key(game):
        hist_board = game.history_board()
        hist_ver = getattr(hist_board, '_version', None)
        if hist_ver is None:
            return None
        doc = getattr(game, '_pgn_document', None)
        doc_headers = (
            tuple(doc.headers.items())
            if doc is not None and getattr(doc, 'headers', None) is not None
            else None
        )
        return (
            id(hist_board),
            hist_ver,
            bool(getattr(hist_board, 'hustler_mode', False)),
            id(doc),
            doc_headers,
            bool(game.game_over),
            getattr(game, '_declared_result', None),
        )

    def save(self, game, force=False):
        now = time.perf_counter()
        if not force and now-self.last_save < 1:
            return
        self.last_save = now
        try:
            review_ply = self._review_ply(game)
            pgn_key = self._pgn_cache_key(game)
            state_values = {key: getattr(game, key) for key in FIELDS}
            state_key = None
            if pgn_key is not None:
                clock_hist = state_values['clock_history']
                state_key = (
                    pgn_key,
                    bool(game.clocks_disabled),
                    bool(getattr(game, '_ranked_game_active', False)),
                    review_ply,
                    tuple(
                        tuple(tuple(row) for row in clock_hist)
                        if key == 'clock_history'
                        else state_values[key]
                        for key in FIELDS
                    ),
                )
                if state_key == self._last_state_key and self.last_payload is not None:
                    return
            if pgn_key is not None and pgn_key == self._cached_pgn_key and self._cached_pgn is not None:
                pgn_text = self._cached_pgn
            else:
                pgn_text = game.export_pgn()
                if pgn_key is not None:
                    self._cached_pgn_key = pgn_key
                    self._cached_pgn = pgn_text
            data = {'version':1,'pgn':pgn_text,
                    'clocks_disabled': game.clocks_disabled,
                    'ranked_game_active': bool(getattr(game, '_ranked_game_active', False)),
                    'review_ply':review_ply,
                    'state':state_values}
            payload = json.dumps(data,allow_nan=False)
            if payload == self.last_payload:
                self._last_state_key = state_key
                return
            temporary = self.path.with_suffix('.tmp')
            with temporary.open('w',encoding='utf-8') as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            if self.path.exists():
                # Only rotate a valid previous snapshot into the backup.
                already_verified = False
                if self.last_payload is not None:
                    try:
                        already_verified = (self.path.read_text(encoding='utf-8') == self.last_payload)
                    except OSError:
                        already_verified = False
                if already_verified:
                    os.replace(self.path,self.backup)
                else:
                    try:
                        self.decode(self.path)
                    except (ValueError,KeyError,TypeError,AttributeError):
                        pass
                    else:
                        os.replace(self.path,self.backup)
            os.replace(temporary,self.path)
            self.last_payload = payload
            self._last_state_key = state_key
            self.error = None
        except (OSError,ValueError) as exc:
            self.error = 'Session could not be saved: '+str(exc)

    @staticmethod
    def _review_ply(game):
        hist_moves = game.history_position().moves
        cur_moves = game.position.moves
        if len(cur_moves) <= len(hist_moves) and hist_moves[:len(cur_moves)] == cur_moves:
            return len(cur_moves)
        return len(hist_moves)

    @staticmethod
    def decode(path):
        data = json.loads(path.read_text(encoding='utf-8'))
        if data['version'] != 1:
            raise ValueError('Unsupported session version')
        if type(data.get('clocks_disabled', False)) is not bool:
            raise ValueError('Invalid clocks disabled flag')
        document = read_pgn(data['pgn'])[0]
        board = document.history
        state = data['state']
        for key in FIELDS:
            state[key]
        for key in ('white_time','black_time','increment'):
            if not isinstance(state[key],(int,float)) or not math.isfinite(state[key]) or state[key]<0:
                raise ValueError('Invalid clock')
        for key in ('game_started','game_over','awaiting_clock_press','active_clock_color'):
            if type(state[key]) is not bool:
                raise ValueError('Invalid game state')
        if state['awaiting_clock_color'] is not None and type(state['awaiting_clock_color']) is not bool:
            raise ValueError('Invalid clock colour')
        if state['clock_mode'] not in ('Online','OTB') or not isinstance(state['result_text'],str):
            raise ValueError('Invalid clock mode or result')
        if not isinstance(state['clock_binding'],str) or not isinstance(state['clock_history'],list):
            raise ValueError('Invalid clock history')
        for row in state['clock_history']:
            if not isinstance(row,list) or len(row)!=3 or type(row[2]) is not bool:
                raise ValueError('Invalid clock history entry')
            if any(not isinstance(v,(int,float)) or not math.isfinite(v) or v<0 for v in row[:2]):
                raise ValueError('Invalid historical clock')
        if type(data['review_ply']) is not int or not 0<=data['review_ply']<=len(board.moves):
            raise ValueError('Invalid review position')
        return data,document,board

    def restore(self, game):
        damaged = False
        for path in (self.path,self.backup):
            if not path.exists():
                continue
            try:
                data,document,board = self.decode(path)
            except (OSError,ValueError,KeyError,TypeError,AttributeError,IndexError):
                damaged = True
                continue
            game.load_document(board,document,preserve_ranked=True)
            game.clocks_disabled = data.get('clocks_disabled', False)
            game._ranked_game_active = bool(data.get('ranked_game_active', False))
            for key in FIELDS:
                setattr(game,key,data['state'][key])
            ending = ChessPosition.from_board(game.board).termination()
            reason = ending.reason if ending else None
            if reason is None and game._declared_result is not None:
                reason = game.result_text if game.game_over else 'Imported result - ' + game._declared_result
            if reason is not None:
                game.game_over = True
                game.game_started = False
                game.awaiting_clock_press = False
                game.awaiting_clock_color = None
                game.result_text = reason
            if not game.game_over:
                game._ranked_game_active = False
                game.ranked_play = False
            game.clock_paused = True
            game._local_elo_recorded = bool(game.game_over)
            game.last_clock_tick = time.perf_counter()
            game.clock_mode_var.set(game.clock_mode)
            game.clock_binding_var.set(game.clock_binding)
            game.navigate_to_ply(data['review_ply'])
            result = game.result_text if game.game_over else ''
            game.result_text = ('Recovered backup session' if path==self.backup else 'Restored session')+' — clocks paused'+(' · '+result if result else '')
            return True
        if damaged:
            game.result_text = 'Saved session could not be recovered; opened a fresh board.'
        return False
