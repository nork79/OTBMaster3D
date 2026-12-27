"""Board rendering and projection, shared by Qt and the legacy host."""

from otb_chess.chess_backend import values as chess
from otb_chess.chess_backend.position import ChessPosition
from otb_chess.core.influence import isolated_influence, INFLUENCE_COLORS

from otb_chess.graphics.blindfold import piece_hidden_by_blindfold
from otb_chess.graphics.board_2d import flat_square
from otb_chess.graphics.backgrounds import upload_background
import glfw
import math
import time
from otb_chess.services.settings import BOARD_Y, PREMOVE, SELECT, TURN_INDICATOR
from otb_chess.graphics.gl_primitives import draw_box, draw_disc, draw_glyph, draw_check_halo, draw_move_arrow
from OpenGL.GL import GL_COLOR_BUFFER_BIT, GL_CULL_FACE, GL_DEPTH_BUFFER_BIT, GL_DEPTH_TEST, GL_FALSE, GL_LIGHT0, GL_LIGHT1, GL_LIGHTING, GL_MODELVIEW, GL_MODELVIEW_MATRIX, GL_POSITION, GL_PROJECTION, GL_PROJECTION_MATRIX, GL_QUADS, GL_TEXTURE_2D, GL_TRUE, GL_VIEWPORT, glBegin, glBindTexture, glClear, glClearColor, glColor3f, glDepthMask, glDisable, glEnable, glEnd, glGetDoublev, glGetIntegerv, glLightfv, glLoadIdentity, glMatrixMode, glOrtho, glPopMatrix, glPushMatrix, glTexCoord2f, glTranslatef, glVertex2f
from OpenGL.GLU import gluLookAt, gluPerspective, gluUnProject


class BoardRendering:
    """Render controller state into the current host's OpenGL context."""

    def camera(self):
        aspect = self.width / max(1, self.height)
        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        if self.board_mode == "2D":
            half_x = 4.65 * self.two_d_scale * max(1, aspect)
            half_z = 4.65 * self.two_d_scale * max(1, 1 / aspect)
            glOrtho(-half_x, half_x, -half_z, half_z, 0.1, 80)
        else:
            gluPerspective(40, aspect, 0.1, 80)
        glMatrixMode(GL_MODELVIEW)
        glLoadIdentity()
        if self.board_mode == "2D":
            gluLookAt(0, 10, 0, 0, 0, 0, 0, 0, -1 if self.two_d_flipped else 1)
            return
        cp = math.cos(self.pitch)
        distance = self.distance * max(1, 1.48 / aspect)
        eye = (
            math.sin(self.yaw) * cp * distance,
            math.sin(self.pitch) * distance + self.target_y,
            -math.cos(self.yaw) * cp * distance,
        )
        gluLookAt(*eye, 0, self.target_y, 0, 0, 1, 0)
        glLightfv(GL_LIGHT0, GL_POSITION, (4, 9, -6, 1))
        glLightfv(GL_LIGHT1, GL_POSITION, (-5, 5, 5, 1))

    def draw_background(self):
        glClearColor(*self.background_color, 1)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        if not getattr(self, "preview_background_color", False) and not self.background_image_path:
            style = self.background_style
            if style == "solid":
                return
            key = (style, tuple(self.dark_square) if style == "match" else ())
            if self.background_preset_key != key:
                self.delete_background_texture()
                self.background_texture, self.background_texture_size = upload_background(style,self.dark_square)
                self.background_preset_key = key
        if (getattr(self, "preview_background_color", False)
                or self.background_texture is None or self.background_texture_size is None):
            return

        image_width, image_height = self.background_texture_size
        image_aspect = image_width / image_height
        viewport_aspect = self.width / max(1, self.height)
        u0, u1, v0, v1 = 0.0, 1.0, 0.0, 1.0
        if image_aspect > viewport_aspect:
            visible_width = viewport_aspect / image_aspect
            u0 = (1.0 - visible_width) / 2
            u1 = 1.0 - u0
        else:
            visible_height = image_aspect / viewport_aspect
            v0 = (1.0 - visible_height) / 2
            v1 = 1.0 - v0

        glDisable(GL_LIGHTING)
        glDisable(GL_DEPTH_TEST)
        glDisable(GL_CULL_FACE)
        glDepthMask(GL_FALSE)
        glMatrixMode(GL_PROJECTION)
        glPushMatrix()
        glLoadIdentity()
        glOrtho(-1, 1, -1, 1, -1, 1)
        glMatrixMode(GL_MODELVIEW)
        glPushMatrix()
        glLoadIdentity()
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, self.background_texture)
        glColor3f(1, 1, 1)
        glBegin(GL_QUADS)
        glTexCoord2f(u0, v0)
        glVertex2f(-1, -1)
        glTexCoord2f(u1, v0)
        glVertex2f(1, -1)
        glTexCoord2f(u1, v1)
        glVertex2f(1, 1)
        glTexCoord2f(u0, v1)
        glVertex2f(-1, 1)
        glEnd()
        glDisable(GL_TEXTURE_2D)
        glPopMatrix()
        glMatrixMode(GL_PROJECTION)
        glPopMatrix()
        glMatrixMode(GL_MODELVIEW)
        glDepthMask(GL_TRUE)
        glEnable(GL_CULL_FACE)
        glEnable(GL_DEPTH_TEST)
        glEnable(GL_LIGHTING)

    def draw_board(self):
        board = getattr(self, 'display_board', self.board)
        flat = self.board_mode == "2D"
        yaw = self.view_yaw()
        last_squares = set()
        board_moves = board.moves_tuple if hasattr(board, "moves_tuple") else board.move_stack
        if board_moves and self.move_animation is None:
            move = board_moves[-1]
            last_squares = {move.from_square, move.to_square}
        premove_squares = set()
        if getattr(self, "premove", None) is not None and getattr(self, "preview_board", None) is None:
            premove_squares = {self.premove[0], self.premove[1]}
        hint_squares = set(getattr(self, "hint_squares", ()) or ())
        is_premoving = bool(getattr(self, "human_can_premove", lambda: False)())
        active_select_color = PREMOVE if is_premoving else SELECT
        if self.board_type != "classic":
            self.board_surface_renderer.frame(self.board_type,self.frame_color,flat)
        elif flat:
            flat_square(0, 0, 8.72, 8.72, self.frame_color, y=0)
        else:
            draw_box(0, -0.14, 0, 8.72, 0.28, 8.72, self.frame_color, specular=0)
        if not getattr(self, "blindfold_remove_squares", False):
            hover_sq = getattr(self, "hover_square", None) if self.selected is not None else None
            use_surface_batch = (
                self.board_type != "classic"
                and hasattr(self.board_surface_renderer, "begin_squares")
            )
            if use_surface_batch:
                self.board_surface_renderer.begin_squares(self.board_type, flat=flat)
            try:
                for r in range(8):
                    for f in range(8):
                        sq = chess.square(f, r)
                        col = self.dark_square if (f + r) % 2 == 0 else self.light_square
                        if sq in last_squares:
                            col = tuple(base * 0.45 + tint * 0.55
                                        for base, tint in zip(col, (0.90, 0.76, 0.25)))
                        if sq in premove_squares:
                            col = tuple(base * 0.35 + tint * 0.65
                                        for base, tint in zip(col, PREMOVE))
                        if sq in hint_squares:
                            col = tuple(base * 0.25 + tint * 0.75
                                        for base, tint in zip(col, (0.20, 0.85, 0.85)))
                        if sq == hover_sq:
                            col = tuple(base * 0.4 + tint * 0.6
                                        for base, tint in zip(col, active_select_color))
                        if sq == self.selected:
                            col = active_select_color
                        if self.board_type != "classic":
                            self.board_surface_renderer.square(self.board_type,3.5-f,r-3.5,col,flat=flat)
                        elif flat:
                            flat_square(3.5 - f, r - 3.5, 1, 1, col)
                        else:
                            draw_box(3.5 - f, 0.005, r - 3.5, 0.995, 0.025, 0.995, col, specular=0)
            finally:
                if use_surface_batch:
                    self.board_surface_renderer.end_squares()

        if getattr(self, "show_energetic_overlay", False):
            pieces = tuple(sorted((sq, piece.piece_type, piece.color)
                                  for sq, piece in board.piece_map().items()))
            for sq, influence in enumerate(isolated_influence(pieces)):
                if influence:
                    # Keep shared influence prominent while retaining the board texture.
                    opacity = 0.60 if influence == 3 else 0.35
                    flat_square(3.5 - chess.square_file(sq), chess.square_rank(sq) - 3.5,
                                1, 1, INFLUENCE_COLORS[influence], y=0.025, opacity=opacity)

        if self.show_move_indicator:
            indicator_x = 4.17 if math.cos(yaw) >= 0 else -4.17
            indicator_z = -4.17 if board.turn == chess.WHITE else 4.17
            draw_disc(indicator_x, 0.04, indicator_z, 0.055, TURN_INDICATOR)

        if self.show_coordinates:
            # Screen-left is +X from White's initial view, so files are stored in
            # reverse world-X order. Keep them on the edge nearest the viewer so
            # White sees A..H and Black sees H..A after the board is flipped.
            file_label_z = -4.12 if math.cos(yaw) >= 0 else 4.12
            for f, ch in enumerate("HGFEDCBA"):
                draw_glyph(ch, f - 3.5, 0.035, file_label_z, yaw, 0.18)
            # Rank 1 belongs at the near-left corner and increases away from White.
            for r, ch in enumerate("12345678"):
                rank_label_x = -4.12 if flat and self.two_d_flipped else 4.12
                draw_glyph(ch, rank_label_x, 0.035, r - 3.5, yaw, 0.18)

    def animated_piece_positions(self):
        if getattr(self, 'preview_board', None) is not None:
            return {}
        animation = self.move_animation
        if animation is None:
            return {}
        board,fen,start,duration,origins = animation
        elapsed = time.perf_counter()-start
        if board is not self.board or fen != self.board.fen() or elapsed >= duration or not self.move_animation_ms:
            self.move_animation = None
            return {}
        progress = max(0,elapsed/duration)
        progress = progress*progress*(3-2*progress)
        return {dst:(3.5-(chess.square_file(src)*(1-progress)+chess.square_file(dst)*progress),
                     chess.square_rank(src)*(1-progress)+chess.square_rank(dst)*progress-3.5)
                for dst,src in origins.items()}

    @property
    def display_board(self):
        preview = getattr(self, 'preview_board', None)
        return preview if preview is not None else self.board

    def rendered_piece_map(self, board=None):
        """Return the board piece map with any active premove visually applied."""
        target_board = self.display_board if board is None else board
        pieces = dict(target_board.piece_map())
        premove = getattr(self, "premove", None)
        if premove is None or getattr(self, "preview_board", None) is not None:
            return pieces
        src, dst, promo = premove
        moving_piece = pieces.pop(src, None)
        if moving_piece is None:
            return pieces
        if promo is not None:
            moving_piece = type(moving_piece)(promo, moving_piece.color)
        elif (
            moving_piece.piece_type == chess.KING
            and abs(chess.square_file(dst) - chess.square_file(src)) == 2
            and chess.square_rank(dst) == chess.square_rank(src)
        ):
            rank = chess.square_rank(src)
            if chess.square_file(dst) == 6:
                rook_src, rook_dst = chess.square(7, rank), chess.square(5, rank)
            else:
                rook_src, rook_dst = chess.square(0, rank), chess.square(3, rank)
            rook_piece = pieces.get(rook_src)
            if rook_piece is not None and rook_piece.color == moving_piece.color and rook_piece.piece_type == chess.ROOK:
                pieces[rook_dst] = pieces.pop(rook_src)
        elif (
            moving_piece.piece_type == chess.PAWN
            and chess.square_file(dst) != chess.square_file(src)
            and dst not in pieces
        ):
            cap_sq = chess.square(chess.square_file(dst), chess.square_rank(src))
            cap_piece = pieces.get(cap_sq)
            if cap_piece is not None and cap_piece.color != moving_piece.color and cap_piece.piece_type == chess.PAWN:
                pieces.pop(cap_sq, None)
        pieces[dst] = moving_piece
        return pieces

    def draw(self):
        self.draw_background()
        self.camera()
        glPushMatrix()
        pan_x, pan_z = self.view_pan()
        glTranslatef(pan_x, 0, pan_z)
        positions = self.animated_piece_positions()
        self.draw_board()
        board = getattr(self, 'display_board', self.board)
        pos = ChessPosition.from_board(board)
        checked_king = pos.checked_king() if (not getattr(board, "hustler_mode", False) or pos.is_checkmate()) else None
        if checked_king is not None:
            x, z = positions.get(checked_king, (3.5-chess.square_file(checked_king), chess.square_rank(checked_king)-3.5))
            draw_check_halo(x, z)
        hint_squares = set(getattr(self, "hint_squares", ()) or ())
        for sq, p in self.rendered_piece_map(board).items():
            if self.drag_piece == sq and self.was_drag and self.drag_world:
                continue
            x,z = positions.get(sq,(3.5-chess.square_file(sq),chess.square_rank(sq)-3.5))
            self.draw_game_piece(
                p,
                x,
                z,
                sq == self.selected or sq in hint_squares,
            )
        if self.drag_piece is not None and self.was_drag and self.drag_world:
            p = board.piece_at(self.drag_piece)
            if p:
                x, _, z = self.drag_world
                self.draw_game_piece(
                    p,
                    max(-3.85, min(3.85, x - pan_x)),
                    max(-3.85, min(3.85, z - pan_z)),
                    True,
                )
        self.draw_legal_markers()
        self.draw_best_move_arrow()
        self.draw_user_arrows()
        self.draw_move_annotation()
        glPopMatrix()

    def draw_legal_markers(self):
        if not self.show_move_indicator:
            return
        # Occupied destinations are represented by their pieces, never dots.
        board = getattr(self, "display_board", self.board)
        targets = [sq for sq in self.legal_targets() if board.piece_at(sq) is None]
        if not targets:
            return
        glDisable(GL_DEPTH_TEST)
        glDepthMask(GL_FALSE)
        for sq in targets:
            f, r = chess.square_file(sq), chess.square_rank(sq)
            square_color = self.dark_square if (f + r) % 2 == 0 else self.light_square
            brightness = sum(c * weight for c,weight in zip(square_color,(0.2126,0.7152,0.0722)))
            shade = 0.62 if brightness > 0.5 else 0.74
            x, z = 3.5 - f, r - 3.5
            draw_disc(x,0.04,z,0.095,(shade,)*3)
        glDepthMask(GL_TRUE)
        glEnable(GL_DEPTH_TEST)

    def draw_best_move_arrow(self):
        if getattr(self, "preview_board", None) is not None:
            return
        arrow = getattr(self, "best_move_arrow", None)
        if not arrow or len(arrow) != 2:
            return
        src, dst = arrow
        if src is None or dst is None or src == dst:
            return
        x1, z1 = 3.5 - chess.square_file(src), chess.square_rank(src) - 3.5
        x2, z2 = 3.5 - chess.square_file(dst), chess.square_rank(dst) - 3.5
        draw_move_arrow(x1, z1, x2, z2)

    def draw_user_arrows(self):
        arrows = getattr(self, "user_arrows", ()) or ()
        for arrow in arrows:
            if not arrow or len(arrow) != 2:
                continue
            src, dst = arrow
            if src is None or dst is None or src == dst:
                continue
            x1, z1 = 3.5 - chess.square_file(src), chess.square_rank(src) - 3.5
            x2, z2 = 3.5 - chess.square_file(dst), chess.square_rank(dst) - 3.5
            draw_move_arrow(
                x1, z1, x2, z2,
                color=(1.0, 0.84, 0.08), alpha=0.84, y=0.068,
                shaft_half_w=0.10, head_half_w=0.20, head_len=0.39,
            )
        drag = getattr(self, "arrow_drag", None)
        if drag and len(drag) == 2:
            src, dst = drag
            if src is not None and dst is not None and src != dst and (src, dst) not in arrows:
                x1, z1 = 3.5 - chess.square_file(src), chess.square_rank(src) - 3.5
                x2, z2 = 3.5 - chess.square_file(dst), chess.square_rank(dst) - 3.5
                draw_move_arrow(
                    x1, z1, x2, z2,
                    color=(1.0, 0.84, 0.08), alpha=0.62, y=0.070,
                    shaft_half_w=0.10, head_half_w=0.20, head_len=0.39,
                )

    def draw_move_annotation(self):
        annotation = getattr(self, "move_annotation", None)
        if not annotation:
            return
        if len(annotation) == 3:
            sq, cls, expected_fen = annotation
        elif len(annotation) == 2:
            sq, cls = annotation
            expected_fen = None
        else:
            return
        if sq is None or cls is None:
            return
        if getattr(self, "move_animation", None) is not None:
            return
        if getattr(self, "drag_piece", None) == sq and getattr(self, "was_drag", False):
            return
        board = getattr(self, "display_board", self.board)
        if expected_fen is not None:
            if board.fen() != expected_fen:
                return
        elif getattr(self, "preview_board", None) is not None:
            return
        renderer = getattr(self, "annotation_badge_renderer", None)
        if renderer is None:
            return
        x = 3.5 - chess.square_file(sq)
        z = chess.square_rank(sq) - 3.5
        if self.board_mode == "2D":
            renderer.draw_2d(cls.symbol, cls.color, x, z, self.view_yaw())
            return
        piece = self.rendered_piece_map(board).get(sq)
        if piece is None:
            piece = board.piece_at(sq)
        lifted = sq == getattr(self, "selected", None) or sq in (getattr(self, "hint_squares", ()) or ())
        if piece is None or piece_hidden_by_blindfold(getattr(self, "blindfold_mode", "off"), piece):
            h = 0.30
        else:
            piece_renderer = getattr(self, "piece_renderer", None)
            if piece_renderer is not None and hasattr(piece_renderer, "piece_height"):
                h = piece_renderer.piece_height(self.colored_piece_set(), piece.piece_type)
            else:
                h = 1.0
        y = 0.045 + (0.20 if lifted else 0.0) + h * 0.88
        renderer.draw_3d(cls.symbol, cls.color, x, y, z, self.yaw, self.pitch)

    def draw_game_piece(self, piece, x, z, lifted=False):
        if piece_hidden_by_blindfold(getattr(self, "blindfold_mode", "off"), piece):
            return
        spec = self.colored_piece_set()
        if self.board_mode == "2D":
            tint = self.cfg.get("white_piece_color" if piece.color else "black_piece_color") is not None
            self.flat_piece_renderer.draw(spec, piece, x, z, self.view_yaw(), lifted, self.flat_piece_set, tint=tint)
        else:
            self.piece_renderer.draw(spec, piece, x, z, lifted)

    def make_context_current(self):
        if self.render_widget is not None:
            self.render_widget.makeCurrent()
        else:
            glfw.make_context_current(self.window)

    def view_pan(self):
        return (self.two_d_pan_x, self.two_d_pan_z) if self.board_mode == "2D" else (self.pan_x, self.pan_z)

    def view_yaw(self):
        if self.board_mode == "2D":
            return math.pi if self.two_d_flipped else 0
        return self.yaw

    def ray_to_board(self, mx, my):
        # Input positions are window coordinates; OpenGL uses framebuffer pixels.
        self.make_context_current()
        if self.render_widget is not None:
            window_width, window_height = self.render_widget.width(), self.render_widget.height()
        else:
            window_width, window_height = glfw.get_window_size(self.window)
        mx *= self.width / max(1, window_width)
        my *= self.height / max(1, window_height)
        self.camera()
        vp = glGetIntegerv(GL_VIEWPORT)
        model = glGetDoublev(GL_MODELVIEW_MATRIX)
        proj = glGetDoublev(GL_PROJECTION_MATRIX)
        near = gluUnProject(mx, vp[3] - my, 0, model, proj, vp)
        far = gluUnProject(mx, vp[3] - my, 1, model, proj, vp)
        dy = far[1] - near[1]
        if abs(dy) < 1e-8:
            return None
        t = (BOARD_Y - near[1]) / dy
        if t < 0:
            return None
        return (
            near[0] + t * (far[0] - near[0]),
            BOARD_Y,
            near[2] + t * (far[2] - near[2]),
        )

    def square_at_mouse(self, pos):
        p = self.ray_to_board(*pos)
        if not p:
            return None
        pan_x, pan_z = self.view_pan()
        f = 7 - int(math.floor((p[0] - pan_x) + 4))
        r = int(math.floor((p[2] - pan_z) + 4))
        return chess.square(f, r) if 0 <= f < 8 and 0 <= r < 8 else None

