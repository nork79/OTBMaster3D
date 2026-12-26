"""Ephemeral in-memory move tree for post-game analysis variations.

Variations recorded here are strictly session-scoped and are never exported to
PGN, saved to SessionStore, or persisted to GameHistoryStore.
"""

from __future__ import annotations

from otb_chess.chess_backend import rules as chess
from otb_chess.chess_backend.position import ChessPosition


class AnalysisNode:
    """Single position node in an in-memory mainline + variation move tree."""

    __slots__ = (
        "id",
        "parent",
        "move",
        "san",
        "ply",
        "fullmove_number",
        "mover",
        "is_mainline",
        "children",
    )

    def __init__(
        self,
        node_id: int,
        parent: AnalysisNode | None,
        move,
        san: str,
        ply: int,
        fullmove_number: int,
        mover: bool | None,
        is_mainline: bool,
    ):
        self.id = node_id
        self.parent = parent
        self.move = move
        self.san = san
        self.ply = ply
        self.fullmove_number = fullmove_number
        self.mover = mover
        self.is_mainline = is_mainline
        self.children: list[AnalysisNode] = []

    def path_moves(self) -> tuple:
        """Return tuple of moves from the root node to this node."""
        moves = []
        node: AnalysisNode | None = self
        while node is not None and node.move is not None:
            moves.append(node.move)
            node = node.parent
        moves.reverse()
        return tuple(moves)

    def variation_branch_anchor_ply(self) -> int:
        """Return the ply of the nearest mainline ancestor."""
        node: AnalysisNode | None = self
        while node is not None and not node.is_mainline:
            node = node.parent
        return node.ply if node is not None else 0


class AnalysisVariationTree:
    """In-memory move tree anchored to a game's mainline spine."""

    def __init__(self):
        self._next_id = 1
        self._nodes: dict[int, AnalysisNode] = {}
        self._mainline_sig: tuple[str, tuple, bool] | None = None
        self.root = self._create_node(None, None, "", 0, 1, None, True)
        self.mainline: list[AnalysisNode] = [self.root]
        self.current: AnalysisNode = self.root
        self._forward: dict[int, int] = {}
        self._variation_count = 0
        self.structure_version = 0

    def _create_node(
        self,
        parent: AnalysisNode | None,
        move,
        san: str,
        ply: int,
        fullmove_number: int,
        mover: bool | None,
        is_mainline: bool,
    ) -> AnalysisNode:
        node_id = self._next_id
        self._next_id += 1
        node = AnalysisNode(
            node_id=node_id,
            parent=parent,
            move=move,
            san=san,
            ply=ply,
            fullmove_number=fullmove_number,
            mover=mover,
            is_mainline=is_mainline,
        )
        self._nodes[node_id] = node
        if parent is not None:
            parent.children.append(node)
        return node

    @property
    def has_variations(self) -> bool:
        return self._variation_count > 0

    def clear(self) -> None:
        had_content = self._variation_count > 0 or len(self.mainline) > 1 or self._mainline_sig is not None
        self._nodes.clear()
        self._next_id = 1
        self._mainline_sig = None
        self.root = self._create_node(None, None, "", 0, 1, None, True)
        self.mainline = [self.root]
        self.current = self.root
        self._forward.clear()
        self._variation_count = 0
        if had_content:
            self.structure_version += 1

    def sync_mainline(
        self,
        root_fen: str,
        mainline_moves: tuple,
        *,
        hustler_mode: bool = False,
    ) -> None:
        sig = (root_fen, mainline_moves, bool(hustler_mode))
        if sig == self._mainline_sig:
            return
        self._nodes.clear()
        self._next_id = 1
        pos = ChessPosition(root_fen, hustler_mode=bool(hustler_mode))
        self.root = self._create_node(None, None, "", 0, pos.fullmove_number, None, True)
        self.mainline = [self.root]
        parent = self.root
        for ply, raw_mv in enumerate(mainline_moves, 1):
            mv = chess.owned_move(raw_mv)
            san = pos.san(mv)
            fullmove = pos.fullmove_number
            mover = pos.turn
            pos.apply(mv)
            parent = self._create_node(parent, mv, san, ply, fullmove, mover, True)
            self.mainline.append(parent)
        self.current = self.mainline[-1]
        self._forward.clear()
        self._variation_count = 0
        self._mainline_sig = sig
        self.structure_version += 1

    def align_to_moves(self, moves: tuple) -> AnalysisNode | None:
        node = self.root
        for raw_mv in moves:
            mv = chess.owned_move(raw_mv)
            match = None
            for child in node.children:
                if child.move == mv:
                    match = child
                    break
            if match is None:
                return None
            node = match
        self.current = node
        return node

    def record_move(
        self,
        move,
        san: str,
        fullmove_number: int,
        mover: bool,
    ) -> AnalysisNode:
        mv = chess.owned_move(move)
        for child in self.current.children:
            if child.move == mv:
                self.current = child
                self._forward.clear()
                return child
        node = self._create_node(
            self.current,
            mv,
            san,
            self.current.ply + 1,
            fullmove_number,
            mover,
            False,
        )
        self._variation_count += 1
        self.structure_version += 1
        self.current = node
        self._forward.clear()
        return node

    def select_mainline_ply(self, ply: int) -> AnalysisNode | None:
        if 0 <= ply < len(self.mainline):
            self.current = self.mainline[ply]
            self._forward.clear()
            return self.current
        return None

    def select_node(self, node_id: int) -> AnalysisNode | None:
        node = self._nodes.get(node_id)
        if node is None:
            return None
        self.current = node
        self._forward.clear()
        return node

    def next_node(self, node: AnalysisNode | None = None) -> AnalysisNode | None:
        node = self.current if node is None else node
        preferred_id = self._forward.get(node.id)
        if preferred_id is not None:
            preferred = self._nodes.get(preferred_id)
            if preferred is not None and preferred.parent is node:
                return preferred
        if node.is_mainline:
            if node.children and node.children[0].is_mainline:
                return node.children[0]
            return None
        return node.children[0] if node.children else None

    def can_step_back(self) -> bool:
        return self.current.parent is not None

    def can_step_first(self) -> bool:
        return self.current.parent is not None or bool(self._forward)

    def can_step_forward(self) -> bool:
        return self.next_node(self.current) is not None

    def step(self, direction: str) -> AnalysisNode:
        if direction == "<":
            parent = self.current.parent
            if parent is None:
                return self.current
            if not self.current.is_mainline:
                self._forward[parent.id] = self.current.id
            else:
                self._forward.clear()
            self.current = parent
            return self.current
        if direction == ">":
            nxt = self.next_node(self.current)
            if nxt is not None:
                self.current = nxt
            return self.current
        if direction == "<<":
            if not self.current.is_mainline:
                node = self.current
                while node.parent is not None and not node.is_mainline:
                    self._forward[node.parent.id] = node.id
                    node = node.parent
                self.current = node
            else:
                self._forward.clear()
                self.current = self.root
            return self.current
        if direction == ">>":
            node = self.current
            while (nxt := self.next_node(node)) is not None:
                node = nxt
            self.current = node
            return self.current
        raise ValueError(f"Unknown navigation direction: {direction!r}")

    def variations_by_anchor_ply(self) -> dict[int, list[AnalysisNode]]:
        result: dict[int, list[AnalysisNode]] = {}
        for node in self.mainline:
            vars_here = [child for child in node.children if not child.is_mainline]
            if vars_here:
                result[node.ply] = vars_here
        return result
