"""Standalone PGN/SAN parser, serializer, and clock extractor on otb_chess_core."""

from dataclasses import dataclass, field

from otb_chess_core import Board, Move
from otb_chess.chess_backend.values import (
    BISHOP,
    BLACK,
    KING,
    KNIGHT,
    PAWN,
    QUEEN,
    ROOK,
    WHITE,
    square_file,
    square_rank,
)
from otb_chess.document_state import Document, History


MAX_PGN_BYTES = 10 * 1024 * 1024
MAX_PGN_GAMES = 500
MAX_VARIATION_DEPTH = 64

_STARTING_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
_STR_HEADERS = (
    ("Event", "?"),
    ("Site", "?"),
    ("Date", "????.??.??"),
    ("Round", "?"),
    ("White", "?"),
    ("Black", "?"),
    ("Result", "*"),
)
_TERMINATIONS = ("1-0", "0-1", "1/2-1/2", "*")

_PIECE_LETTER = {
    KNIGHT: "N",
    BISHOP: "B",
    ROOK: "R",
    QUEEN: "Q",
    KING: "K",
}
_PIECE_FROM_CHAR = {
    "N": KNIGHT,
    "B": BISHOP,
    "R": ROOK,
    "Q": QUEEN,
    "K": KING,
}
_PROMO_FROM_CHAR = {
    "N": KNIGHT,
    "B": BISHOP,
    "R": ROOK,
    "Q": QUEEN,
}
_GLYPHS = (
    ("!!", 3),
    ("??", 4),
    ("!?", 5),
    ("?!", 6),
    ("!", 1),
    ("?", 2),
)
_DELIMITERS = frozenset("(){}[];$*")


def _owned_move(move) -> Move:
    if isinstance(move, Move):
        return move
    return Move(move.from_square, move.to_square, getattr(move, "promotion", None))


def _sq_name(sq: int) -> str:
    return chr(ord("a") + square_file(sq)) + str(square_rank(sq) + 1)


def _normalize_fen(fen: str) -> str:
    fields = fen.strip().split()
    if len(fields) == 4:
        return " ".join(fields + ["0", "1"])
    return fen.strip()


def _make_board(fen: str | None = None, *, hustler_mode: bool = False):
    if hustler_mode:
        from . import rules
        return rules.Board(fen if fen is not None else _STARTING_FEN, hustler_mode=True)
    return Board(fen) if fen is not None else Board()


def _is_hustler_headers(headers: dict[str, str] | None) -> bool:
    if not headers:
        return False
    return str(headers.get("Variant") or "").strip().lower() == "hustler"


def format_san(board: Board, move: Move) -> str:
    """Format a legal Move on ``board`` into Standard Algebraic Notation."""
    owned = _owned_move(move)
    legal = board.legal_moves() if callable(board.legal_moves) else tuple(board.legal_moves)
    if owned not in legal:
        raise ValueError(f"Illegal move for SAN formatting: {owned.uci()}")

    if board.is_castling(owned):
        base = "O-O" if owned.to_square > owned.from_square else "O-O-O"
    else:
        piece = board.piece_at(owned.from_square)
        if piece is None:
            raise ValueError(f"No piece at source square for move: {owned.uci()}")
        dst = _sq_name(owned.to_square)
        capture = board.is_capture(owned)
        if piece.piece_type == PAWN:
            prefix = f"{chr(ord('a') + square_file(owned.from_square))}x" if capture else ""
            promo = f"={_PIECE_LETTER[owned.promotion]}" if owned.promotion is not None else ""
            base = f"{prefix}{dst}{promo}"
        else:
            from_file = square_file(owned.from_square)
            from_rank = square_rank(owned.from_square)
            others = [
                m
                for m in legal
                if m.to_square == owned.to_square
                and m.from_square != owned.from_square
                and board.piece_at(m.from_square) == piece
            ]
            disambig = ""
            if others:
                same_file = any(square_file(m.from_square) == from_file for m in others)
                same_rank = any(square_rank(m.from_square) == from_rank for m in others)
                if not same_file:
                    disambig = chr(ord("a") + from_file)
                elif not same_rank:
                    disambig = str(from_rank + 1)
                else:
                    disambig = _sq_name(owned.from_square)
            cap = "x" if capture else ""
            base = f"{_PIECE_LETTER[piece.piece_type]}{disambig}{cap}{dst}"

    board.push(owned)
    try:
        if board.is_checkmate():
            suffix = "#"
        elif board.is_check():
            suffix = "+"
        else:
            suffix = ""
    finally:
        board.pop()
    return base + suffix


def san(fen: str, move: Move, *, hustler_mode: bool = False) -> str:
    """Return SAN for ``move`` in the position given by ``fen``."""
    norm = _normalize_fen(fen)
    if hustler_mode:
        return format_san(_make_board(norm, hustler_mode=True), move)
    try:
        return format_san(Board(norm), move)
    except ValueError:
        return format_san(_make_board(norm, hustler_mode=True), move)


def parse_san(board: Board, token: str) -> Move:
    """Parse a SAN move string against ``board`` and return an owned Move."""
    clean = token.strip()
    while clean.endswith(("+", "#")):
        clean = clean[:-1]
    if not clean:
        raise ValueError(f"Empty SAN move token: {token!r}")

    legal = board.legal_moves() if callable(board.legal_moves) else tuple(board.legal_moves)
    if clean in ("O-O", "0-0"):
        matches = [m for m in legal if board.is_castling(m) and m.to_square > m.from_square]
        if len(matches) == 1:
            return matches[0]
        raise ValueError(f"Illegal kingside castling SAN: {token!r}")
    if clean in ("O-O-O", "0-0-0"):
        matches = [m for m in legal if board.is_castling(m) and m.to_square < m.from_square]
        if len(matches) == 1:
            return matches[0]
        raise ValueError(f"Illegal queenside castling SAN: {token!r}")

    promotion = None
    core = clean
    if len(core) >= 4 and core[-2] == "=" and core[-1].upper() in _PROMO_FROM_CHAR:
        promotion = _PROMO_FROM_CHAR[core[-1].upper()]
        core = core[:-2]
    elif (
        len(core) >= 3
        and core[-1].upper() in _PROMO_FROM_CHAR
        and core[-2] in ("1", "8")
        and "a" <= core[-3] <= "h"
    ):
        promotion = _PROMO_FROM_CHAR[core[-1].upper()]
        core = core[:-1]

    if len(core) < 2 or not ("a" <= core[-2] <= "h" and "1" <= core[-1] <= "8"):
        raise ValueError(f"Invalid SAN destination square in {token!r}")

    dst_file = ord(core[-2]) - ord("a")
    dst_rank = int(core[-1]) - 1
    dst_sq = dst_rank * 8 + dst_file
    prefix = core[:-2]

    if prefix and prefix[0] in _PIECE_FROM_CHAR:
        piece_type = _PIECE_FROM_CHAR[prefix[0]]
        prefix = prefix[1:]
    else:
        piece_type = PAWN

    is_cap = False
    if prefix.endswith("x"):
        is_cap = True
        prefix = prefix[:-1]

    from_file = None
    from_rank = None
    if len(prefix) == 1:
        if "a" <= prefix <= "h":
            from_file = ord(prefix) - ord("a")
        elif "1" <= prefix <= "8":
            from_rank = int(prefix) - 1
        else:
            raise ValueError(f"Invalid SAN disambiguation in {token!r}")
    elif len(prefix) == 2:
        if "a" <= prefix[0] <= "h" and "1" <= prefix[1] <= "8":
            from_file = ord(prefix[0]) - ord("a")
            from_rank = int(prefix[1]) - 1
        else:
            raise ValueError(f"Invalid SAN square disambiguation in {token!r}")
    elif len(prefix) > 2:
        raise ValueError(f"Invalid SAN prefix in {token!r}")

    if piece_type == PAWN:
        if from_rank is not None or (is_cap and from_file is None):
            raise ValueError(f"Invalid pawn SAN in {token!r}")

    matches: list[Move] = []
    for candidate in legal:
        if candidate.to_square != dst_sq or candidate.promotion != promotion:
            continue
        piece = board.piece_at(candidate.from_square)
        if piece is None or piece.piece_type != piece_type:
            continue
        if is_cap and not board.is_capture(candidate):
            continue
        if from_file is not None and square_file(candidate.from_square) != from_file:
            continue
        if from_rank is not None and square_rank(candidate.from_square) != from_rank:
            continue
        if piece_type == PAWN and from_file is None and square_file(candidate.from_square) != dst_file:
            continue
        matches.append(candidate)

    if len(matches) != 1:
        raise ValueError(f"Illegal or ambiguous SAN {token!r}")
    return matches[0]


class _Lexer:
    """Linear single-pass tokenizer for PGN headers and movetext."""

    def __init__(self, text: str):
        self._text = text
        self._len = len(text)
        self._pos = 0
        self._pushed: list[tuple[str, object]] = []

    def push_back(self, token: tuple[str, object]) -> None:
        self._pushed.append(token)

    def _skip_ignored(self) -> None:
        text = self._text
        n = self._len
        while self._pos < n:
            ch = text[self._pos]
            if ch.isspace():
                self._pos += 1
            elif ch == "%" and (self._pos == 0 or text[self._pos - 1] == "\n"):
                nl = text.find("\n", self._pos)
                self._pos = n if nl == -1 else nl + 1
            else:
                break

    def _read_tag(self) -> tuple[str, tuple[str, str]]:
        text = self._text
        n = self._len
        self._pos += 1  # consume '['
        while self._pos < n and text[self._pos].isspace():
            self._pos += 1
        name_start = self._pos
        while self._pos < n and not text[self._pos].isspace() and text[self._pos] not in '"[]':
            self._pos += 1
        name = text[name_start:self._pos]
        if not name:
            raise ValueError("Empty PGN header tag name.")
        while self._pos < n and text[self._pos].isspace():
            self._pos += 1
        if self._pos >= n or text[self._pos] != '"':
            raise ValueError(f"Malformed PGN header tag [{name}].")
        self._pos += 1  # consume opening '"'

        value_chars: list[str] = []
        closed = False
        while self._pos < n:
            ch = text[self._pos]
            if ch == "\\":
                self._pos += 1
                if self._pos >= n:
                    raise ValueError("Unterminated escape in PGN header tag value.")
                value_chars.append(text[self._pos])
                self._pos += 1
            elif ch == '"':
                self._pos += 1
                closed = True
                break
            else:
                value_chars.append(ch)
                self._pos += 1
        if not closed:
            raise ValueError(f"Unterminated string in PGN header tag [{name}].")
        while self._pos < n and text[self._pos].isspace():
            self._pos += 1
        if self._pos >= n or text[self._pos] != "]":
            raise ValueError(f"Unclosed PGN header tag [{name}].")
        self._pos += 1
        return ("TAG", (name, "".join(value_chars)))

    def next_token(self) -> tuple[str, object] | None:
        if self._pushed:
            return self._pushed.pop()
        self._skip_ignored()
        if self._pos >= self._len:
            return None

        text = self._text
        n = self._len
        ch = text[self._pos]

        if ch == "[":
            return self._read_tag()
        if ch == "]":
            raise ValueError("Unexpected ']' outside PGN header tag.")
        if ch == "(":
            self._pos += 1
            return ("LPAREN", "(")
        if ch == ")":
            self._pos += 1
            return ("RPAREN", ")")
        if ch == "*":
            self._pos += 1
            return ("RESULT", "*")
        if ch == "{":
            end = text.find("}", self._pos + 1)
            if end == -1:
                raise ValueError("Unterminated PGN brace comment.")
            raw = text[self._pos + 1:end]
            self._pos = end + 1
            cleaned = raw.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").strip()
            return ("COMMENT", cleaned)
        if ch == ";":
            end = text.find("\n", self._pos + 1)
            raw = text[self._pos + 1:] if end == -1 else text[self._pos + 1:end]
            self._pos = n if end == -1 else end + 1
            return ("COMMENT", raw.replace("\r", "").strip())
        if ch == "$":
            self._pos += 1
            start = self._pos
            while self._pos < n and text[self._pos].isdigit():
                self._pos += 1
            if self._pos == start:
                raise ValueError("Invalid numeric annotation glyph '$'.")
            return ("NAG", int(text[start:self._pos]))
        if ch == ".":
            start = self._pos
            while self._pos < n and text[self._pos] == ".":
                self._pos += 1
            return ("MOVE_NUM", text[start:self._pos])

        if ch.isdigit():
            # Scan the full delimiter-bounded atom to classify results, 0-0 castling, or move numbers.
            atom_end = self._pos
            while atom_end < n and not text[atom_end].isspace() and text[atom_end] not in _DELIMITERS:
                atom_end += 1
            atom = text[self._pos:atom_end]
            if atom in ("1-0", "0-1", "1/2-1/2"):
                self._pos = atom_end
                return ("RESULT", atom)
            if atom.startswith("0-0-0") or atom.startswith("0-0"):
                self._pos = atom_end
                return ("SAN", atom)

            num_end = self._pos
            while num_end < n and text[num_end].isdigit():
                num_end += 1
            if num_end < n and text[num_end] == ".":
                dot_end = num_end
                while dot_end < n and text[dot_end] == ".":
                    dot_end += 1
                tok = text[self._pos:dot_end]
                self._pos = dot_end
                return ("MOVE_NUM", tok)
            if num_end == atom_end:
                self._pos = atom_end
                return ("MOVE_NUM", atom)
            self._pos = atom_end
            return ("SAN", atom)

        start = self._pos
        while self._pos < n and not text[self._pos].isspace() and text[self._pos] not in _DELIMITERS:
            self._pos += 1
        word = text[start:self._pos]
        for glyph, code in _GLYPHS:
            if word == glyph:
                return ("NAG", code)
        return ("SAN", word)


@dataclass
class _GameNode:
    move: Move | None = None
    comment: str = ""
    starting_comment: str = ""
    nags: list[int] = field(default_factory=list)
    variations: list["_GameNode"] = field(default_factory=list)


@dataclass
class _Game:
    headers: dict[str, str]
    root: _GameNode
    root_fen: str


def _split_san_and_glyphs(word: str) -> tuple[str, list[int]]:
    nags: list[int] = []
    rest = word
    while True:
        matched = False
        for glyph, code in _GLYPHS:
            if rest.endswith(glyph):
                nags.append(code)
                rest = rest[:-len(glyph)]
                matched = True
                break
        if not matched:
            break
    nags.reverse()
    return rest, nags


def _build_headers(parsed_tags: list[tuple[str, str]]) -> dict[str, str]:
    headers: dict[str, str] = {key: default for key, default in _STR_HEADERS}
    for key, value in parsed_tags:
        headers[key] = value
    return headers


def _order_headers(raw_headers: dict[str, str]) -> dict[str, str]:
    ordered: dict[str, str] = {
        key: raw_headers.get(key, default) for key, default in _STR_HEADERS
    }
    for key, value in raw_headers.items():
        if key not in ordered:
            ordered[key] = value
    return ordered


def _parse_game(lexer: _Lexer) -> _Game | None:
    parsed_tags: list[tuple[str, str]] = []
    explicit_result = False
    first_movetext: tuple[str, object] | None = None

    while (tok := lexer.next_token()) is not None:
        kind, payload = tok
        if kind == "TAG":
            name, value = payload  # type: ignore[misc]
            parsed_tags.append((name, value))
            if name == "Result":
                explicit_result = True
        else:
            first_movetext = tok
            break

    if not parsed_tags and first_movetext is None:
        return None

    headers = _build_headers(parsed_tags)
    fen_tag = headers.get("FEN")
    is_hustler = _is_hustler_headers(headers)
    try:
        board = _make_board(_normalize_fen(fen_tag) if fen_tag else None, hustler_mode=is_hustler)
    except ValueError as exc:
        raise ValueError("The PGN contains an invalid position or illegal moves.") from exc
    root_fen = board.fen()

    root = _GameNode()
    node = root
    parent: _GameNode | None = None
    var_stack: list[tuple[_GameNode, _GameNode | None, Board]] = []
    in_variation_head = False
    pending_starting_comment = ""

    tok = first_movetext
    while tok is not None:
        kind, payload = tok
        if kind == "TAG":
            if var_stack:
                raise ValueError("The PGN contains an invalid position or illegal moves.")
            lexer.push_back(tok)
            break
        if kind == "RESULT":
            if var_stack:
                raise ValueError("The PGN contains an invalid position or illegal moves.")
            if not explicit_result:
                headers["Result"] = str(payload)
            break
        if kind == "MOVE_NUM":
            pass
        elif kind == "COMMENT":
            text = str(payload)
            if text:
                if in_variation_head:
                    pending_starting_comment = (
                        f"{pending_starting_comment} {text}" if pending_starting_comment else text
                    )
                else:
                    node.comment = f"{node.comment} {text}" if node.comment else text
        elif kind == "NAG":
            node.nags.append(int(payload))  # type: ignore[arg-type]
        elif kind == "LPAREN":
            if parent is None or len(var_stack) >= MAX_VARIATION_DEPTH:
                raise ValueError("The PGN contains an invalid position or illegal moves.")
            var_stack.append((node, parent, board.copy()))
            board.pop()
            node = parent
            parent = None
            in_variation_head = True
            pending_starting_comment = ""
        elif kind == "RPAREN":
            if not var_stack:
                raise ValueError("The PGN contains an invalid position or illegal moves.")
            node, parent, board = var_stack.pop()
            in_variation_head = False
            pending_starting_comment = ""
        elif kind == "SAN":
            san_part, inline_nags = _split_san_and_glyphs(str(payload))
            if not san_part:
                raise ValueError("The PGN contains an invalid position or illegal moves.")
            try:
                mv = parse_san(board, san_part)
            except ValueError as exc:
                raise ValueError("The PGN contains an invalid position or illegal moves.") from exc
            child = _GameNode(
                move=mv,
                starting_comment=pending_starting_comment,
                nags=inline_nags,
            )
            pending_starting_comment = ""
            node.variations.append(child)
            parent = node
            node = child
            board.push(mv)
            in_variation_head = False

        tok = lexer.next_token()

    if var_stack:
        raise ValueError("The PGN contains an invalid position or illegal moves.")

    return _Game(headers=headers, root=root, root_fen=root_fen)


def _format_comment(comment: str) -> str:
    safe = comment.replace("}", "").strip()
    return f"{{ {safe} }}"


def _emit_line_tokens(root: _GameNode, board: Board, tokens: list[str], *, force_move_num: bool) -> None:
    if root.starting_comment:
        tokens.append(_format_comment(root.starting_comment))

    cur = root
    need_num = force_move_num
    first_node = cur.move is not None
    pushed_count = 0

    try:
        while True:
            if first_node:
                first_node = False
                # Emit NAGs/comments/siblings attached directly to this child node? No:
                # parent emitted the move before pushing or entering; so cur.move was handled by caller.
            if not cur.variations:
                break
            main_child = cur.variations[0]
            assert main_child.move is not None
            if board.turn == WHITE:
                tokens.append(f"{board.fullmove_number}.")
            elif need_num:
                tokens.append(f"{board.fullmove_number}...")
            tokens.append(format_san(board, main_child.move))
            need_num = False

            for nag in main_child.nags:
                tokens.append(f"${nag}")
            if main_child.comment:
                tokens.append(_format_comment(main_child.comment))
                need_num = True

            for side in cur.variations[1:]:
                assert side.move is not None
                tokens.append("(")
                if side.starting_comment:
                    tokens.append(_format_comment(side.starting_comment))
                side_board = board.copy()
                if side_board.turn == WHITE:
                    tokens.append(f"{side_board.fullmove_number}.")
                else:
                    tokens.append(f"{side_board.fullmove_number}...")
                tokens.append(format_san(side_board, side.move))
                for nag in side.nags:
                    tokens.append(f"${nag}")
                side_force = False
                if side.comment:
                    tokens.append(_format_comment(side.comment))
                    side_force = True
                side_board.push(side.move)
                _emit_line_tokens(side, side_board, tokens, force_move_num=side_force)
                tokens.append(")")
                need_num = True

            board.push(main_child.move)
            pushed_count += 1
            cur = main_child
    finally:
        for _ in range(pushed_count):
            board.pop()


def _wrap_tokens(tokens: list[str], width: int = 80) -> str:
    if not tokens:
        return ""
    lines: list[str] = []
    current: list[str] = []
    col = 0
    for token in tokens:
        extra = len(token) if not current else len(token) + 1
        if current and col + extra > width:
            lines.append(" ".join(current))
            current = [token]
            col = len(token)
        else:
            current.append(token)
            col += extra
    if current:
        lines.append(" ".join(current))
    return "\n".join(lines)


def _escape_tag_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _serialize_game(game: _Game) -> str:
    headers = _order_headers(game.headers)
    header_lines = [
        f'[{key} "{_escape_tag_value(str(value))}"]'
        for key, value in headers.items()
    ]

    tokens: list[str] = []
    if game.root.comment:
        tokens.append(_format_comment(game.root.comment))
    board = _make_board(game.root_fen, hustler_mode=_is_hustler_headers(headers))
    _emit_line_tokens(game.root, board, tokens, force_move_num=True)

    result = headers.get("Result", "*")
    if result not in _TERMINATIONS:
        result = "*"
    tokens.append(result)

    movetext = _wrap_tokens(tokens, width=80)
    return "\n".join(header_lines) + "\n\n" + movetext + "\n"


def _mainline_history(game: _Game) -> History:
    board = _make_board(game.root_fen, hustler_mode=_is_hustler_headers(game.headers))
    moves: list[Move] = []
    node = game.root
    while node.variations:
        child = node.variations[0]
        assert child.move is not None
        board.push(child.move)
        moves.append(child.move)
        node = child
    return History(game.root_fen, tuple(moves), board.fen())


def read_pgn(text, *, max_games: int = MAX_PGN_GAMES) -> list[Document]:
    """Parse one or more PGN games into owned Document snapshots."""
    if len(text) > MAX_PGN_BYTES:
        raise ValueError("PGN content exceeds the 10 MB size limit.")
    lexer = _Lexer(text.lstrip("\ufeff"))
    documents: list[Document] = []
    while (game := _parse_game(lexer)) is not None:
        if len(documents) >= max_games:
            raise ValueError(f"PGN exceeds the maximum supported {max_games} games per file.")
        documents.append(Document(dict(game.headers), _mainline_history(game), _serialize_game(game)))
    if not documents:
        raise ValueError("No PGN games found.")
    return documents


def export_pgn(history: History, original: Document | None = None, result=None, *, hustler_mode: bool = False) -> str:
    """Export ``history`` to PGN, preserving ``original`` annotations when mainline matches."""
    if (
        original is not None
        and original.history.root_fen == history.root_fen
        and original.history.moves == history.moves
    ):
        game = _parse_game(_Lexer(original.annotated_pgn))
        if game is None:
            raise ValueError("Original annotated PGN is empty.")
        game.headers = _order_headers(original.headers)
        if hustler_mode:
            game.headers["Variant"] = "Hustler"
    else:
        use_hustler = bool(hustler_mode or (original is not None and _is_hustler_headers(original.headers)))
        board = _make_board(_normalize_fen(history.root_fen), hustler_mode=use_hustler)
        root_fen = board.fen()
        root = _GameNode()
        cur = root
        for raw_move in history.moves:
            owned = _owned_move(raw_move)
            board.push(owned)
            child = _GameNode(move=owned)
            cur.variations.append(child)
            cur = child
        if board.fen() != history.final_fen:
            raise ValueError("History does not match its final position")

        headers: dict[str, str] = {key: default for key, default in _STR_HEADERS}
        if original is not None:
            for key, value in original.headers.items():
                if key not in ("FEN", "SetUp", "Result"):
                    headers[key] = value
        if use_hustler:
            headers["Variant"] = "Hustler"
        if root_fen != _STARTING_FEN:
            headers["SetUp"] = "1"
            headers["FEN"] = root_fen
        game = _Game(headers=headers, root=root, root_fen=root_fen)

    if result is not None:
        game.headers["Result"] = result
    return _serialize_game(game)


def _parse_time_control_initial(header_value: str) -> float | None:
    raw = (header_value or "").strip()
    if not raw or raw in ("-", "?"):
        return None
    first_stage = raw.split(":", 1)[0].strip()
    if "/" in first_stage:
        first_stage = first_stage.split("/", 1)[1].strip()
    base_str = first_stage.split("+", 1)[0].strip()
    try:
        val = float(base_str)
        return val if 0.0 <= val < float("inf") else None
    except ValueError:
        return None


def _parse_clock_comment(comment: str) -> float | None:
    if not comment:
        return None
    idx = comment.find("[%clk")
    if idx == -1:
        return None
    end = comment.find("]", idx + 5)
    if end == -1:
        return None
    body = comment[idx + 5:end].strip()
    if not body:
        return None
    parts = body.split(":")
    if len(parts) > 3:
        return None
    try:
        total = 0.0
        for part in parts:
            val = float(part)
            if not (0.0 <= val < float("inf")):
                return None
            total = total * 60.0 + val
        return total
    except ValueError:
        return None


def extract_ply_clocks(document: Document | None) -> list[tuple[float, float]]:
    """Extract (white_seconds, black_seconds) per ply from PGN [%clk] comments and TimeControl."""
    if document is None or not document.annotated_pgn:
        return []
    game = _parse_game(_Lexer(document.annotated_pgn))
    if game is None:
        return []
    initial = _parse_time_control_initial(document.headers.get("TimeControl", ""))
    board = _make_board(game.root_fen, hustler_mode=_is_hustler_headers(document.headers))
    node = game.root
    raw_entries: list[tuple[bool, float | None]] = []
    first_white: float | None = None
    first_black: float | None = None
    while node.variations:
        next_node = node.variations[0]
        assert next_node.move is not None
        mover = board.turn
        clk = _parse_clock_comment(next_node.comment)
        if clk is not None:
            if mover == WHITE and first_white is None:
                first_white = clk
            elif mover == BLACK and first_black is None:
                first_black = clk
        raw_entries.append((mover, clk))
        board.push(next_node.move)
        node = next_node
    if first_white is None and first_black is None:
        return []
    w_cur = initial if initial is not None else (first_white if first_white is not None else (first_black or 0.0))
    b_cur = initial if initial is not None else (first_black if first_black is not None else (first_white or 0.0))
    ply_clocks: list[tuple[float, float]] = [(w_cur, b_cur)]
    for mover, clk in raw_entries:
        if clk is not None:
            if mover == WHITE:
                w_cur = clk
            else:
                b_cur = clk
        ply_clocks.append((w_cur, b_cur))
    return ply_clocks
