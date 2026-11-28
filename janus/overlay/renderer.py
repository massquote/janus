"""Draws the cube shader off-screen and hands back a premultiplied QImage.

Rendering to an off-screen framebuffer and painting the image on a translucent
QWidget is the most reliable way to get per-pixel transparency on Windows.
"""

import ctypes
import logging
from pathlib import Path

logging.getLogger("OpenGL").setLevel(logging.ERROR)  # quiet "numpy not installed" notice

from OpenGL import GL  # noqa: E402
from PySide6.QtCore import QSize
from PySide6.QtGui import QImage, QOffscreenSurface, QOpenGLContext, QSurfaceFormat
from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat

log = logging.getLogger("janus.renderer")

VERT = """#version 120
attribute vec2 a;
void main(){ gl_Position = vec4(a, 0.0, 1.0); }
"""
FRAG = (Path(__file__).with_name("cube.frag")).read_text(encoding="utf-8")


def _compile(kind, src: str) -> int:
    sh = GL.glCreateShader(kind)
    GL.glShaderSource(sh, src)
    GL.glCompileShader(sh)
    if not GL.glGetShaderiv(sh, GL.GL_COMPILE_STATUS):
        raise RuntimeError(GL.glGetShaderInfoLog(sh).decode(errors="replace"))
    return sh


class CubeRenderer:
    def __init__(self, px: int) -> None:
        fmt = QSurfaceFormat()
        fmt.setAlphaBufferSize(8)
        self.ctx = QOpenGLContext()
        self.ctx.setFormat(fmt)
        if not self.ctx.create():
            raise RuntimeError("Could not create an OpenGL context")
        self.surface = QOffscreenSurface()
        self.surface.setFormat(self.ctx.format())
        self.surface.create()
        self.ctx.makeCurrent(self.surface)

        self.px = px
        ff = QOpenGLFramebufferObjectFormat()
        ff.setInternalTextureFormat(GL.GL_RGBA8)
        self.fbo = QOpenGLFramebufferObject(QSize(px, px), ff)

        self.prog = GL.glCreateProgram()
        GL.glAttachShader(self.prog, _compile(GL.GL_VERTEX_SHADER, VERT))
        GL.glAttachShader(self.prog, _compile(GL.GL_FRAGMENT_SHADER, FRAG))
        GL.glBindAttribLocation(self.prog, 0, "a")
        GL.glLinkProgram(self.prog)
        if not GL.glGetProgramiv(self.prog, GL.GL_LINK_STATUS):
            raise RuntimeError(GL.glGetProgramInfoLog(self.prog).decode(errors="replace"))
        self.u = {
            n: GL.glGetUniformLocation(self.prog, n)
            for n in ("uRes", "uTime", "uR", "uInt", "uBolt", "uBoltT", "uCol",
                      "uMix", "uHue", "uSpread", "uSat", "uWhite")
        }

        tri = (ctypes.c_float * 6)(-1, -1, 3, -1, -1, 3)  # one triangle covering the screen
        self.vbo = GL.glGenBuffers(1)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, ctypes.sizeof(tri), tri, GL.GL_STATIC_DRAW)
        log.info("Cube renderer ready (%s)", GL.glGetString(GL.GL_RENDERER).decode(errors="replace"))
        self.ctx.doneCurrent()

    def render(self, *, time: float, orient: list[list[float]], intensity: float, bolt: float,
               bolt_t: float, color: tuple[float, float, float], colours: float = 0.0,
               hue: float = 0.0, spread: float = 1.6, sat: float = 1.0, white: float = .22) -> QImage:
        """`orient` is the cube's rotation as 3 rows. The shader needs its inverse
        (the transpose); in GL's column-major order that is exactly the rows, flattened.
        `colours` 0..1 = how much the swirls inside take random colours (from `hue`, spread over
        `spread` of the colour wheel); 0 draws the plain one-colour cube."""
        self.ctx.makeCurrent(self.surface)
        self.fbo.bind()
        GL.glViewport(0, 0, self.px, self.px)
        GL.glClearColor(0, 0, 0, 0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        GL.glUseProgram(self.prog)
        GL.glUniform2f(self.u["uRes"], self.px, self.px)
        GL.glUniform1f(self.u["uTime"], time)
        GL.glUniformMatrix3fv(self.u["uR"], 1, GL.GL_FALSE,
                              (ctypes.c_float * 9)(*(v for row in orient for v in row)))
        GL.glUniform1f(self.u["uInt"], intensity)
        GL.glUniform1f(self.u["uBolt"], bolt)
        GL.glUniform1f(self.u["uBoltT"], bolt_t)
        GL.glUniform3f(self.u["uCol"], *color)
        for name, value in (("uMix", colours), ("uHue", hue), ("uSpread", spread), ("uSat", sat),
                            ("uWhite", white)):
            GL.glUniform1f(self.u[name], value)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 2, GL.GL_FLOAT, GL.GL_FALSE, 0, None)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        self.fbo.release()
        img = self.fbo.toImage()  # premultiplied ARGB, already flipped upright
        self.ctx.doneCurrent()
        return img
