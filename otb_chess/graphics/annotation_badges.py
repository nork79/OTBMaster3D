"""Antialiased OpenGL move-classification badges rendered next to pieces."""

import math
from PIL import Image, ImageDraw
from OpenGL import GL as gl


def _parse_hex_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6:
        return (128, 128, 128)
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def _contrast_ink(hex_color: str) -> tuple[int, int, int, int]:
    r, g, b = _parse_hex_rgb(hex_color)
    luminance = (0.2126 * (r / 255.0)) + (0.7152 * (g / 255.0)) + (0.0722 * (b / 255.0))
    return (22, 26, 32, 255) if luminance > 0.52 else (255, 255, 255, 255)


def _draw_circle(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill):
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill)


def _draw_thick_polyline(draw: ImageDraw.ImageDraw, points, width: float, fill):
    if len(points) < 2:
        return
    w = max(1, round(width))
    draw.line(points, fill=fill, width=w, joint="curve")
    r = width / 2.0
    for px, py in points:
        _draw_circle(draw, px, py, r, fill)


def _draw_bang(draw: ImageDraw.ImageDraw, cx: float, cy: float, scale: float, fill):
    top_y = cy - 52.0 * scale
    bot_y = cy + 16.0 * scale
    top_hw = 12.5 * scale
    bot_hw = 7.5 * scale
    draw.polygon(
        [
            (cx - top_hw, top_y),
            (cx + top_hw, top_y),
            (cx + bot_hw, bot_y),
            (cx - bot_hw, bot_y),
        ],
        fill=fill,
    )
    _draw_circle(draw, cx, top_y, top_hw, fill)
    _draw_circle(draw, cx, bot_y, bot_hw, fill)
    _draw_circle(draw, cx, cy + 44.0 * scale, 11.0 * scale, fill)


def _draw_question(draw: ImageDraw.ImageDraw, cx: float, cy: float, scale: float, fill):
    stroke = 18.0 * scale
    pts = []
    # Upper hook arc sweeping clockwise from ~205° to ~35° (PIL Y-down coords)
    arc_cx = cx + 1.0 * scale
    arc_cy = cy - 30.0 * scale
    arc_rx = 22.0 * scale
    arc_ry = 20.0 * scale
    steps = 18
    start_deg = 200.0
    end_deg = 400.0
    for i in range(steps + 1):
        t = i / steps
        ang = math.radians(start_deg + (end_deg - start_deg) * t)
        pts.append((arc_cx + arc_rx * math.cos(ang), arc_cy + arc_ry * math.sin(ang)))
    # Smooth neck down to stem
    p0 = pts[-1]
    p1 = (cx + 12.0 * scale, cy - 2.0 * scale)
    p2 = (cx, cy + 2.0 * scale)
    p3 = (cx, cy + 18.0 * scale)
    for i in range(1, 13):
        t = i / 12.0
        mt = 1.0 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    _draw_thick_polyline(draw, pts, stroke, fill)
    _draw_circle(draw, cx, cy + 44.0 * scale, 10.5 * scale, fill)


def _draw_star(draw: ImageDraw.ImageDraw, cx: float, cy: float, outer_r: float, inner_r: float, fill):
    pts = []
    for i in range(10):
        ang = math.radians(-90.0 + i * 36.0)
        r = outer_r if i % 2 == 0 else inner_r
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    draw.polygon(pts, fill=fill)


def _draw_cross(draw: ImageDraw.ImageDraw, fill):
    w = 24.0
    r = w / 2.0
    for a, b in (((88.0, 88.0), (168.0, 168.0)), ((168.0, 88.0), (88.0, 168.0))):
        draw.line([a, b], fill=fill, width=round(w))
        _draw_circle(draw, a[0], a[1], r, fill)
        _draw_circle(draw, b[0], b[1], r, fill)


def _draw_bk(draw: ImageDraw.ImageDraw, fill):
    stroke = 14.0
    # "B" on left side
    bx = 78.0
    b_top = 86.0
    b_mid = 126.0
    b_bot = 168.0
    _draw_thick_polyline(draw, [(bx, b_top), (bx, b_bot)], stroke, fill)
    # Upper bowl
    upper = [(bx, b_top), (bx + 20.0, b_top)]
    for i in range(11):
        ang = math.radians(-90.0 + i * 18.0)
        upper.append((bx + 20.0 + 18.0 * math.cos(ang), (b_top + b_mid) / 2.0 + 20.0 * math.sin(ang)))
    upper.append((bx, b_mid))
    _draw_thick_polyline(draw, upper, stroke * 0.85, fill)
    # Lower bowl
    lower = [(bx, b_mid), (bx + 22.0, b_mid)]
    for i in range(11):
        ang = math.radians(-90.0 + i * 18.0)
        lower.append((bx + 22.0 + 20.0 * math.cos(ang), (b_mid + b_bot) / 2.0 + 21.0 * math.sin(ang)))
    lower.append((bx, b_bot))
    _draw_thick_polyline(draw, lower, stroke * 0.85, fill)

    # "k" on right side
    kx = 146.0
    _draw_thick_polyline(draw, [(kx, 86.0), (kx, 168.0)], stroke, fill)
    _draw_thick_polyline(draw, [(kx + 34.0, 114.0), (kx + 2.0, 144.0)], stroke * 0.9, fill)
    _draw_thick_polyline(draw, [(kx + 12.0, 134.0), (kx + 36.0, 168.0)], stroke * 0.9, fill)


def badge_image(symbol: str, color_hex: str) -> Image.Image:
    """Render a 128x128 RGBA annotation badge with drop shadow and crisp vector glyph."""
    size = 256
    cx = cy = 128.0
    rgb = _parse_hex_rgb(color_hex)
    ink = _contrast_ink(color_hex)

    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # Soft drop shadow
    _draw_circle(draw, cx + 4.0, cy + 6.0, 112.0, (0, 0, 0, 42))
    _draw_circle(draw, cx + 4.0, cy + 6.0, 104.0, (0, 0, 0, 82))
    # Main colored badge circle
    _draw_circle(draw, cx, cy, 104.0, (*rgb, 255))

    if symbol == "!":
        _draw_bang(draw, cx, cy, 1.0, ink)
    elif symbol == "!!":
        _draw_bang(draw, 98.0, cy, 0.88, ink)
        _draw_bang(draw, 158.0, cy, 0.88, ink)
    elif symbol == "?":
        _draw_question(draw, cx, cy, 1.0, ink)
    elif symbol == "??":
        _draw_question(draw, 92.0, cy + 2.0, 0.78, ink)
        _draw_question(draw, 164.0, cy + 2.0, 0.78, ink)
    elif symbol == "?!":
        _draw_question(draw, 98.0, cy + 2.0, 0.82, ink)
        _draw_bang(draw, 160.0, cy + 2.0, 0.82, ink)
    elif symbol == "★":
        _draw_star(draw, cx, 130.0, 60.0, 25.0, ink)
    elif symbol == "✖":
        _draw_cross(draw, ink)
    elif symbol == "Bk":
        _draw_bk(draw, ink)
    else:
        _draw_bang(draw, cx, cy, 1.0, ink)

    return image.resize((128, 128), Image.Resampling.LANCZOS)


class AnnotationBadgeRenderer:
    """Caches and renders OpenGL textured move-annotation badges in 2D and 3D views."""

    def __init__(self):
        self.textures: dict[tuple[str, str], int] = {}

    def _texture(self, symbol: str, color_hex: str) -> int:
        key = (symbol, color_hex)
        tex = self.textures.get(key)
        if tex is None:
            image = badge_image(symbol, color_hex)
            tex = gl.glGenTextures(1)
            gl.glBindTexture(gl.GL_TEXTURE_2D, tex)
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER, gl.GL_LINEAR)
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MAG_FILTER, gl.GL_LINEAR)
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_S, gl.GL_CLAMP_TO_EDGE)
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_T, gl.GL_CLAMP_TO_EDGE)
            gl.glTexImage2D(
                gl.GL_TEXTURE_2D,
                0,
                gl.GL_RGBA,
                image.width,
                image.height,
                0,
                gl.GL_RGBA,
                gl.GL_UNSIGNED_BYTE,
                image.tobytes(),
            )
            self.textures[key] = tex
        return tex

    def draw_2d(self, symbol: str, color_hex: str, x: float, z: float, yaw: float):
        tex = self._texture(symbol, color_hex)
        gl.glPushAttrib(
            gl.GL_ENABLE_BIT
            | gl.GL_COLOR_BUFFER_BIT
            | gl.GL_DEPTH_BUFFER_BIT
            | gl.GL_TEXTURE_BIT
            | gl.GL_CURRENT_BIT
        )
        gl.glDisable(gl.GL_LIGHTING)
        gl.glDisable(gl.GL_CULL_FACE)
        gl.glDisable(gl.GL_DEPTH_TEST)
        gl.glEnable(gl.GL_BLEND)
        gl.glBlendFunc(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA)
        gl.glEnable(gl.GL_TEXTURE_2D)
        gl.glBindTexture(gl.GL_TEXTURE_2D, tex)
        gl.glDepthMask(gl.GL_FALSE)
        gl.glColor4f(1.0, 1.0, 1.0, 1.0)
        gl.glPushMatrix()
        gl.glTranslatef(x, 0.08, z)
        gl.glRotatef(-math.degrees(yaw), 0.0, 1.0, 0.0)
        cx, cz = -0.34, 0.34
        radius = 0.21
        gl.glBegin(gl.GL_QUADS)
        for u, v, px, pz in (
            (0.0, 0.0, cx + radius, cz + radius),
            (1.0, 0.0, cx - radius, cz + radius),
            (1.0, 1.0, cx - radius, cz - radius),
            (0.0, 1.0, cx + radius, cz - radius),
        ):
            gl.glTexCoord2f(u, v)
            gl.glVertex3f(px, 0.0, pz)
        gl.glEnd()
        gl.glPopMatrix()
        gl.glPopAttrib()

    def draw_3d(
        self,
        symbol: str,
        color_hex: str,
        x: float,
        y: float,
        z: float,
        yaw: float,
        pitch: float,
    ):
        tex = self._texture(symbol, color_hex)
        gl.glPushAttrib(
            gl.GL_ENABLE_BIT
            | gl.GL_COLOR_BUFFER_BIT
            | gl.GL_DEPTH_BUFFER_BIT
            | gl.GL_TEXTURE_BIT
            | gl.GL_CURRENT_BIT
        )
        gl.glDisable(gl.GL_LIGHTING)
        gl.glDisable(gl.GL_CULL_FACE)
        gl.glDisable(gl.GL_DEPTH_TEST)
        gl.glEnable(gl.GL_BLEND)
        gl.glBlendFunc(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA)
        gl.glEnable(gl.GL_TEXTURE_2D)
        gl.glBindTexture(gl.GL_TEXTURE_2D, tex)
        gl.glDepthMask(gl.GL_FALSE)
        gl.glColor4f(1.0, 1.0, 1.0, 1.0)

        rx, ry, rz = -math.cos(yaw), 0.0, -math.sin(yaw)
        ux = -math.sin(yaw) * math.sin(pitch)
        uy = math.cos(pitch)
        uz = math.cos(yaw) * math.sin(pitch)

        cx = x + rx * 0.32 + ux * 0.10
        cy = y + ry * 0.32 + uy * 0.10
        cz = z + rz * 0.32 + uz * 0.10
        r = 0.21

        gl.glBegin(gl.GL_QUADS)
        for u, v, sr, su in (
            (0.0, 0.0, -1.0, 1.0),
            (1.0, 0.0, 1.0, 1.0),
            (1.0, 1.0, 1.0, -1.0),
            (0.0, 1.0, -1.0, -1.0),
        ):
            gl.glTexCoord2f(u, v)
            gl.glVertex3f(
                cx + rx * (sr * r) + ux * (su * r),
                cy + ry * (sr * r) + uy * (su * r),
                cz + rz * (sr * r) + uz * (su * r),
            )
        gl.glEnd()
        gl.glPopAttrib()

    def close(self):
        if self.textures:
            gl.glDeleteTextures(list(self.textures.values()))
        self.textures.clear()
