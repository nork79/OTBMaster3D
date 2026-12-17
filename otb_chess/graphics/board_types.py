"""Distinct board profiles with bundled CC0 surface materials."""

from dataclasses import dataclass
from functools import lru_cache
import math
from PIL import Image, ImageOps
from OpenGL import GL as gl
from otb_chess.services.settings import APP_DIR
from otb_chess.graphics.gl_primitives import material


@dataclass(frozen=True)
class BoardType:
    name: str
    texture: str | None
    depth: float
    radius: float
    gloss: int
    trim: bool = False


BOARD_TYPES = {
    "classic": BoardType("Classic",None,.28,.02,18),
    "marble": BoardType("Polished Marble","Marble012",.38,.16,100),
    "rounded_wood": BoardType("Rounded Oak","Wood049",.30,.32,45),
    "tournament": BoardType("Tournament Wood","Wood049",.18,.07,18,True),
    "canvas": BoardType("Canvas Roll-up","Fabric030",.055,.18,2),
    "luxury": BoardType("Marble & Brass","Marble012",.46,.22,100,True),
}


@lru_cache(maxsize=32)
def outline(half, radius):
    """Clockwise in X/Z, hence upward-facing in OpenGL coordinates."""
    points = []
    for x,z,start in ((half-radius,half-radius,0),(-half+radius,half-radius,90),
                      (-half+radius,-half+radius,180),(half-radius,-half+radius,270)):
        for step in range(9):
            angle = math.radians(start+step*90/8)
            points.append((x+radius*math.cos(angle),z+radius*math.sin(angle)))
    return tuple(reversed(points))


@lru_cache(maxsize=32)
def _outline_edges(half, radius):
    points = outline(half, radius)
    edges = []
    count = len(points)
    for idx in range(count):
        x, z = points[idx]
        xx, zz = points[(idx + 1) % count]
        length = math.hypot(xx - x, zz - z)
        if length < 1e-8:
            continue
        edges.append((x, z, xx, zz, -(zz - z) / length, (xx - x) / length))
    return tuple(edges)


class BoardSurfaceRenderer:
    def __init__(self):
        self.textures = {}
        self.failed = set()
        self._batch_state = None

    def texture(self, name):
        if name is None or name in self.failed:
            return None
        if name not in self.textures:
            try:
                with Image.open(APP_DIR/'assets'/'boards'/f'{name}.jpg') as source:
                    # Neutral luminance modulation preserves the user's colour theme.
                    image = ImageOps.autocontrast(source.convert('L')).point(
                        [int(140+i*115/255) for i in range(256)]).convert('RGB')
                    image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
                texture = gl.glGenTextures(1)
                gl.glBindTexture(gl.GL_TEXTURE_2D,texture)
                for parameter,value in ((gl.GL_TEXTURE_MIN_FILTER,gl.GL_LINEAR),
                                        (gl.GL_TEXTURE_MAG_FILTER,gl.GL_LINEAR),
                                        (gl.GL_TEXTURE_WRAP_S,gl.GL_REPEAT),
                                        (gl.GL_TEXTURE_WRAP_T,gl.GL_REPEAT)):
                    gl.glTexParameteri(gl.GL_TEXTURE_2D,parameter,value)
                gl.glTexImage2D(gl.GL_TEXTURE_2D,0,gl.GL_RGB,*image.size,0,
                                gl.GL_RGB,gl.GL_UNSIGNED_BYTE,image.tobytes())
                self.textures[name] = texture
            except (OSError,ValueError):
                self.failed.add(name)
                return None
        return self.textures[name]

    def slab(self, half, radius, top, bottom, color, texture, gloss):
        points = outline(half,radius)
        edges = _outline_edges(half,radius)
        inv_span = 1.0 / (2.0 * half)
        material(color,gloss,specular=0)
        if texture:
            gl.glEnable(gl.GL_TEXTURE_2D)
            gl.glBindTexture(gl.GL_TEXTURE_2D,texture)
        else:
            gl.glDisable(gl.GL_TEXTURE_2D)
        gl.glBegin(gl.GL_TRIANGLE_FAN)
        gl.glNormal3f(0,1,0)
        gl.glTexCoord2f(.5,.5)
        gl.glVertex3f(0,top,0)
        for x,z in points:
            gl.glTexCoord2f((x+half)*inv_span,(z+half)*inv_span)
            gl.glVertex3f(x,top,z)
        x0, z0 = points[0]
        gl.glTexCoord2f((x0+half)*inv_span,(z0+half)*inv_span)
        gl.glVertex3f(x0,top,z0)
        gl.glEnd()
        gl.glDisable(gl.GL_TEXTURE_2D)
        material(tuple(c*.72 for c in color),gloss,specular=0)
        gl.glBegin(gl.GL_QUADS)
        for x,z,xx,zz,nx,nz in edges:
            gl.glNormal3f(nx,0,nz)
            gl.glVertex3f(x,top,z)
            gl.glVertex3f(x,bottom,z)
            gl.glVertex3f(xx,bottom,zz)
            gl.glVertex3f(xx,top,zz)
        gl.glEnd()

    def frame(self, key, color, flat=False):
        spec = BOARD_TYPES[key]
        gl.glPushAttrib(gl.GL_ENABLE_BIT|gl.GL_LIGHTING_BIT|gl.GL_TEXTURE_BIT|gl.GL_CURRENT_BIT)
        try:
            texture = self.texture(spec.texture)
            self.slab(4.36,spec.radius,0,-spec.depth,color,texture,spec.gloss)
            if spec.trim and not flat:
                trim = (.66,.47,.20) if key == 'luxury' else tuple(min(1,c*1.6) for c in color)
                self.slab(4.35,spec.radius,.004,-.105,trim,None,90)
                self.slab(4.28,max(.02,spec.radius-.04),.008,-.06,color,texture,spec.gloss)
            if key == 'canvas':
                gl.glDisable(gl.GL_LIGHTING)
                gl.glColor3f(.65,.61,.51)
                gl.glBegin(gl.GL_LINES)
                for axis in (-1,1):
                    for step in range(64):
                        p = -4.12+step*.13
                        gl.glVertex3f(p,.012,axis*4.25)
                        gl.glVertex3f(p+.065,.012,axis*4.25)
                        gl.glVertex3f(axis*4.25,.012,p)
                        gl.glVertex3f(axis*4.25,.012,p+.065)
                gl.glEnd()
        finally:
            gl.glPopAttrib()

    def begin_squares(self, key, *, flat=False):
        spec = BOARD_TYPES[key]
        texture = self.texture(spec.texture)
        gl.glPushAttrib(gl.GL_ENABLE_BIT|gl.GL_LIGHTING_BIT|gl.GL_TEXTURE_BIT|gl.GL_CURRENT_BIT)
        if flat:
            gl.glDisable(gl.GL_LIGHTING)
        if texture:
            gl.glEnable(gl.GL_TEXTURE_2D)
            gl.glBindTexture(gl.GL_TEXTURE_2D,texture)
        else:
            gl.glDisable(gl.GL_TEXTURE_2D)
        self._batch_state = (key, spec.gloss, flat, 2 if key == 'canvas' else .3)

    def end_squares(self):
        if self._batch_state is not None:
            self._batch_state = None
            gl.glPopAttrib()

    def square(self, key, x, z, color, *, flat=False):
        batch = self._batch_state
        if batch is not None and batch[0] == key and batch[2] == flat:
            _, gloss, _, scale = batch
            if flat:
                gl.glColor3f(*color)
            else:
                material(color,gloss,specular=0)
            gl.glBegin(gl.GL_QUADS)
            gl.glNormal3f(0,1,0)
            for dx,dz in ((-.5,-.5),(-.5,.5),(.5,.5),(.5,-.5)):
                gl.glTexCoord2f((x+dx+4)*scale,(z+dz+4)*scale)
                gl.glVertex3f(x+dx,.019,z+dz)
            gl.glEnd()
            return
        spec = BOARD_TYPES[key]
        texture = self.texture(spec.texture)
        gl.glPushAttrib(gl.GL_ENABLE_BIT|gl.GL_LIGHTING_BIT|gl.GL_TEXTURE_BIT|gl.GL_CURRENT_BIT)
        try:
            # Keep square colours stable as the viewing direction changes.
            material(color,spec.gloss,specular=0)
            if flat:
                gl.glDisable(gl.GL_LIGHTING)
                gl.glColor3f(*color)
            if texture:
                gl.glEnable(gl.GL_TEXTURE_2D)
                gl.glBindTexture(gl.GL_TEXTURE_2D,texture)
            else:
                gl.glDisable(gl.GL_TEXTURE_2D)
            scale = 2 if key == 'canvas' else .3
            gl.glBegin(gl.GL_QUADS)
            gl.glNormal3f(0,1,0)
            for dx,dz in ((-.5,-.5),(-.5,.5),(.5,.5),(.5,-.5)):
                gl.glTexCoord2f((x+dx+4)*scale,(z+dz+4)*scale)
                gl.glVertex3f(x+dx,.019,z+dz)
            gl.glEnd()
        finally:
            gl.glPopAttrib()

    def close(self):
        if self.textures:
            gl.glDeleteTextures(list(self.textures.values()))
        self.textures.clear()
        self.failed.clear()
