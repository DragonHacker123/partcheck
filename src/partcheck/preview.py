"""Pictures of a part with some of its faces picked out.

Drawn in memory with NumPy, so that it works without a display or a GPU.
"""

import io
import math
from collections.abc import Collection

import numpy as np
from PIL import Image, ImageDraw

from .geometry import Part
from .mesh import Floats, Ints

_SIZE = 480  # pixels, for each of the two views
_MARGIN = 28
_CAPTION = 20
_MAX_TRIANGLES = 60_000
_PLAIN = (188, 194, 200)
_PICKED = (240, 110, 20)
_LINE = (45, 50, 56)
# Together these two views show every side of the bounding box.
_VIEWS = (
    ("from the front, right and top", (1.0, -1.0, 0.8)),
    ("from the back, left and bottom", (-1.0, 1.0, -0.8)),
)


def draw_faces(part: Part, picked: Collection[int]) -> bytes | None:
    """A PNG of the part from two opposite corners, with the picked faces in orange.

    None if the part has too much detail to draw in a reasonable time.
    """
    points, triangles, face_of = _triangles(part)
    if len(triangles) > _MAX_TRIANGLES:
        return None
    colours = np.array([_PICKED if i in picked else _PLAIN for i in range(len(part.faces))], dtype=float)
    image = Image.new("RGB", (2 * _SIZE, _SIZE + _CAPTION), "white")
    draw = ImageDraw.Draw(image)
    for number, (caption, towards_viewer) in enumerate(_VIEWS):
        view = _draw(points, triangles, face_of, colours, np.array(towards_viewer))
        image.paste(Image.fromarray(view), (number * _SIZE, _CAPTION))
        draw.text((number * _SIZE + 8, 5), caption, fill="black")
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def _triangles(part: Part) -> tuple[Floats, Ints, Ints]:
    """The surface as points, triangles and the face that each triangle is on."""
    points: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, ...]] = []
    face_of: list[int] = []
    # Radians between neighbouring facets. With many faces, each is small in the picture.
    angle = 0.3 if len(part.faces) < 200 else 0.9
    for index, face in enumerate(part.faces):
        vertices, on_face = face.tessellate(0.002 * part.diagonal, angle)
        start = len(points)
        points += [(v.X, v.Y, v.Z) for v in vertices]
        triangles += [tuple(start + corner for corner in triangle) for triangle in on_face]
        face_of += [index] * len(on_face)
    return np.array(points), np.array(triangles, dtype=np.int64), np.array(face_of, dtype=np.int64)


def _draw(points: Floats, triangles: Ints, face_of: Ints, colours: Floats, towards: Floats) -> Ints:
    """Draw one view. For each pixel, keep the triangle that is nearest to the viewer."""
    towards = towards / np.linalg.norm(towards)
    right = np.cross((0.0, 0.0, 1.0), towards)
    right /= np.linalg.norm(right)
    up = np.cross(towards, right)

    flat = points @ np.array([right, up, towards]).T
    low, high = flat[:, :2].min(axis=0), flat[:, :2].max(axis=0)
    scale = (_SIZE - 2 * _MARGIN) / (high - low).max()
    x = (flat[:, 0] - (low[0] + high[0]) / 2) * scale + _SIZE / 2
    y = _SIZE / 2 - (flat[:, 1] - (low[1] + high[1]) / 2) * scale

    normals = np.cross(
        points[triangles[:, 1]] - points[triangles[:, 0]], points[triangles[:, 2]] - points[triangles[:, 0]]
    )
    lengths = np.linalg.norm(normals, axis=1)
    light = 0.55 + 0.45 * np.abs(normals @ (towards + 0.4 * up)) / np.maximum(lengths, 1e-300) / 1.08

    depth = np.full((_SIZE, _SIZE), -np.inf)
    nearest = np.full((_SIZE, _SIZE), -1, dtype=np.int64)
    columns, rows = np.arange(_SIZE), np.arange(_SIZE)[:, None]
    xs, ys, zs = x.tolist(), y.tolist(), flat[:, 2].tolist()
    for number, (a, b, c) in enumerate(triangles.tolist()):
        xa, ya, za = xs[a], ys[a], zs[a]
        xb, yb, xc, yc = xs[b] - xa, ys[b] - ya, xs[c] - xa, ys[c] - ya
        area = xb * yc - xc * yb
        x0, x1 = math.ceil(xa + min(0, xb, xc)), math.floor(xa + max(0, xb, xc)) + 1
        y0, y1 = math.ceil(ya + min(0, yb, yc)), math.floor(ya + max(0, yb, yc)) + 1
        if x0 >= x1 or y0 >= y1 or abs(area) < 1e-9:  # between pixels, or seen edge on
            continue
        px, py = columns[x0:x1] - xa, rows[y0:y1] - ya
        wb = (px * yc - xc * py) / area
        wc = (xb * py - px * yb) / area
        z = za + wb * (zs[b] - za) + wc * (zs[c] - za)
        window = depth[y0:y1, x0:x1]
        shown = (wb >= -1e-6) & (wc >= -1e-6) & (wb + wc <= 1 + 1e-6) & (z > window)
        window[shown] = z[shown]
        nearest[y0:y1, x0:x1][shown] = number

    picture = np.full((_SIZE, _SIZE, 3), 255, dtype=np.uint8)
    drawn = nearest >= 0
    picture[drawn] = colours[face_of[nearest[drawn]]] * np.minimum(light[nearest[drawn]], 1)[:, None]
    # A line wherever one face gives way to another, or to the background.
    face = np.where(drawn, face_of[nearest], -1)
    lines = np.zeros_like(drawn)
    lines[:, 1:] |= face[:, 1:] != face[:, :-1]
    lines[1:, :] |= face[1:, :] != face[:-1, :]
    picture[lines] = _LINE
    return picture  # type: ignore[return-value]
