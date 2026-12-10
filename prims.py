"""Geometry kernel: millimetre rectangles, paths, text metrics.

One coordinate space serves every backend: millimetres, origin at the top-left
of the canvas, y increasing downwards.  The SVG writer emits these numbers
directly; the raster/PDF backend flips the axis once so both agree.

Nothing here imports a plotting library on purpose -- the layout engine and the
collision lint must be testable without a rendering stack.
"""

from __future__ import annotations

import math
import re
import unicodedata

PT_TO_MM = 25.4 / 72.0

# Characters in these Unicode ranges are drawn at roughly one em, not 0.6 em.
_WIDE_RANGES = (
    (0x1100, 0x115F),
    (0x2E80, 0xA4CF),
    (0xAC00, 0xD7A3),
    (0xF900, 0xFAFF),
    (0xFE30, 0xFE4F),
    (0xFF00, 0xFF60),
    (0xFFE0, 0xFFE6),
)


def is_wide(ch: str) -> bool:
    cp = ord(ch)
    for lo, hi in _WIDE_RANGES:
        if lo <= cp <= hi:
            return True
    return False


def text_width_mm(text: str, size_pt: float, weight: str = "normal") -> float:
    """Estimated advance width.

    Deliberately conservative (0.60 em for latin, 1.0 em for CJK): the layout
    reserves slightly more than the renderer needs, so box text does not spill.
    """
    if not text:
        return 0.0
    em = size_pt * PT_TO_MM
    units = 0.0
    for ch in text:
        if unicodedata.combining(ch):
            continue
        if is_wide(ch):
            units += 1.0
        elif ch in " .,:;'|!il":
            units += 0.30
        elif ch.isupper() or ch.isdigit():
            units += 0.66
        else:
            units += 0.56
    if weight == "bold":
        units *= 1.06
    return units * em


def text_height_mm(size_pt: float) -> float:
    return size_pt * PT_TO_MM


def is_cjk_text(text: str) -> bool:
    """True when the string contains any CJK ideograph (simplified/traditional)."""
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


_WRAP_TOKEN_RE = re.compile(r"(\s*)([\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]|[^\s\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]+)")


def wrap_lines(text: str, max_width_mm: float, size_pt: float, max_lines: int = 3, weight: str = "normal") -> list[str]:
    """Wrap `text` into at most `max_lines` lines that fit `max_width_mm`.

    Wrapping is script-aware: every CJK ideograph is its own break opportunity,
    while a Latin word ("EGFR", "DUSP6", "p-ERK") is never split down the middle
    -- "EGFR" must not become "EGF" + "R" just because a column is narrow.  A
    Latin word that is wider than the column is left whole and reported by the
    caller's overflow lint instead of being silently mangled.  Nothing is ever
    dropped: surplus lines are merged into the final line.
    """
    text = str(text)
    if not text:
        return []
    if text_width_mm(text, size_pt, weight) <= max_width_mm or max_lines < 1:
        return [text]

    tokens = []  # (token, separator that precedes it)
    for lead, tok in _WRAP_TOKEN_RE.findall(text):
        tokens.append((tok, " " if lead else ""))
    if not tokens:
        return [text]

    lines: list[str] = []
    current = ""
    for tok, sep in tokens:
        trial = f"{current}{sep}{tok}" if current else tok
        if not current:
            current = tok
        elif text_width_mm(trial, size_pt, weight) <= max_width_mm:
            current = trial
        else:
            lines.append(current)
            current = tok
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        head, tail = lines[: max_lines - 1], lines[max_lines - 1:]
        merged = tail[0]
        for part in tail[1:]:
            # Merging overflow must not glue "RAF" and "kinase" into "RAFkinase".
            glue = "" if (merged and part and is_wide(merged[-1]) and is_wide(part[0])) else " "
            merged = f"{merged}{glue}{part}"
        lines = head + [merged]
    return lines


class Rect:
    """Axis-aligned rectangle in millimetres, y down."""

    __slots__ = ("x", "y", "w", "h")

    def __init__(self, x: float, y: float, w: float, h: float) -> None:
        self.x = float(x)
        self.y = float(y)
        self.w = float(w)
        self.h = float(h)

    # -- edges ---------------------------------------------------------
    @property
    def l(self) -> float:
        return self.x

    @property
    def r(self) -> float:
        return self.x + self.w

    @property
    def t(self) -> float:
        return self.y

    @property
    def b(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.h / 2.0

    def inflate(self, d: float) -> "Rect":
        return Rect(self.x - d, self.y - d, self.w + 2 * d, self.h + 2 * d)

    def move(self, dx: float, dy: float) -> "Rect":
        return Rect(self.x + dx, self.y + dy, self.w, self.h)

    def contains_point(self, px: float, py: float, tol: float = 0.0) -> bool:
        return (
            self.l - tol <= px <= self.r + tol
            and self.t - tol <= py <= self.b + tol
        )

    def intersects(self, other: "Rect", tol: float = 0.0) -> bool:
        return not (
            self.r + tol <= other.l
            or other.r + tol <= self.l
            or self.b + tol <= other.t
            or other.b + tol <= self.t
        )

    def overlap_area(self, other: "Rect") -> float:
        dx = min(self.r, other.r) - max(self.l, other.l)
        dy = min(self.b, other.b) - max(self.t, other.t)
        if dx <= 0 or dy <= 0:
            return 0.0
        return dx * dy

    def corners(self):
        return [
            (self.l, self.t),
            (self.r, self.t),
            (self.r, self.b),
            (self.l, self.b),
        ]

    def as_list(self):
        return [round(self.x, 3), round(self.y, 3), round(self.w, 3), round(self.h, 3)]

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Rect({self.x:.2f},{self.y:.2f},{self.w:.2f},{self.h:.2f})"


def rect_union(rects):
    rects = [r for r in rects if r is not None]
    if not rects:
        return None
    x0 = min(r.l for r in rects)
    y0 = min(r.t for r in rects)
    x1 = max(r.r for r in rects)
    y1 = max(r.b for r in rects)
    return Rect(x0, y0, x1 - x0, y1 - y0)


def _slab_exit(rect: Rect, origin, direction):
    """Distance along `direction` from `origin` until it leaves `rect`."""
    ox, oy = origin
    dx, dy = direction
    best = None
    for delta, lo, hi in ((dx, rect.l, rect.r), (dy, rect.t, rect.b)):
        if abs(delta) < 1e-9:
            continue
        o = ox if delta is dx else oy
        t1 = (lo - o) / delta
        t2 = (hi - o) / delta
        t = max(t1, t2)
        best = t if best is None else min(best, t)
    return best if best is not None else 0.0


def boundary_point(rect: Rect, target) -> tuple[float, float]:
    """Point where the segment centre->target leaves `rect`, inset by nothing."""
    cx, cy = rect.cx, rect.cy
    dx, dy = target[0] - cx, target[1] - cy
    norm = math.hypot(dx, dy)
    if norm < 1e-9:
        return (cx, cy)
    t = _slab_exit(rect, (cx, cy), (dx, dy))
    return (cx + dx * t, cy + dy * t)


def anchor_pair(rect_a: Rect, rect_b: Rect, inset: float = 0.9):
    """Start/end points on the two box borders, pulled `inset` mm inside the gap.

    Anchoring on the border (instead of the box centre) is what keeps arrow
    heads visible: a centre-to-centre line disposes its marker underneath the
    node rectangle whenever the node layer paints after the edge layer.
    """
    p_start = boundary_point(rect_a, (rect_b.cx, rect_b.cy))
    p_end = boundary_point(rect_b, (rect_a.cx, rect_a.cy))
    dx = p_end[0] - p_start[0]
    dy = p_end[1] - p_start[1]
    norm = math.hypot(dx, dy)
    if norm < 1e-9:
        return p_start, p_end, (0.0, -1.0)
    ux, uy = dx / norm, dy / norm
    k = min(inset, norm * 0.4)
    return (p_start[0] + ux * k, p_start[1] + uy * k), (p_end[0] - ux * k, p_end[1] - uy * k), (ux, uy)


def normal_of(ux: float, uy: float) -> tuple[float, float]:
    return (-uy, ux)


def bezier2(p0, c, p1, t: float):
    mt = 1.0 - t
    x = mt * mt * p0[0] + 2 * mt * t * c[0] + t * t * p1[0]
    y = mt * mt * p0[1] + 2 * mt * t * c[1] + t * t * p1[1]
    return (x, y)


def bezier2_tangent(p0, c, p1, t: float):
    mt = 1.0 - t
    x = 2 * mt * (c[0] - p0[0]) + 2 * t * (p1[0] - c[0])
    y = 2 * mt * (c[1] - p0[1]) + 2 * t * (p1[1] - c[1])
    n = math.hypot(x, y)
    if n < 1e-9:
        return (0.0, -1.0)
    return (x / n, y / n)


def curve_control(p0, p1, bend: float, lane_offset: float = 0.0):
    """Control point for a quadratic curve bowed perpendicular to p0->p1.

    `bend` is the signed bow depth (mm) at the curve mid-point; a quadratic
    control point sits twice as far from the chord as the curve reaches.
    """
    mx = (p0[0] + p1[0]) / 2.0
    my = (p0[1] + p1[1]) / 2.0
    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]
    n = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / n, dx / n
    depth = (bend + lane_offset) * 2.0
    return (mx + nx * depth, my + ny * depth)


def sample_quad(p0, c, p1, steps: int = 24):
    return [bezier2(p0, c, p1, i / float(steps)) for i in range(steps + 1)]


def sample_path(ops, steps_per_seg: int = 16):
    """Flatten a path op list into points for collision tests."""
    pts = []
    cur = None
    for op in ops:
        kind = op[0]
        if kind == "M":
            cur = op[1]
            pts.append(cur)
        elif kind == "L":
            pts.append(op[1])
            cur = op[1]
        elif kind == "Q":
            _, c, p = op
            seg = sample_quad(cur, c, p, steps_per_seg)
            pts.extend(seg[1:])
            cur = p
        elif kind == "C":
            _, c1, c2, p = op
            for i in range(1, steps_per_seg + 1):
                t = i / float(steps_per_seg)
                mt = 1 - t
                x = (
                    mt**3 * cur[0]
                    + 3 * mt * mt * t * c1[0]
                    + 3 * mt * t * t * c2[0]
                    + t**3 * p[0]
                )
                y = (
                    mt**3 * cur[1]
                    + 3 * mt * mt * t * c1[1]
                    + 3 * mt * t * t * c2[1]
                    + t**3 * p[1]
                )
                pts.append((x, y))
            cur = p
        elif kind == "Z":
            if pts:
                pts.append(pts[0])
                cur = pts[0]
    return pts


def resample(points, step: float = 1.5):
    """Re-space a polyline at roughly `step` mm.

    Straight segments only carry their two endpoints, so anything that walks
    along a line looking for a free slot (label placement) has to densify it
    first -- otherwise every candidate collapses onto the same endpoint.
    """
    if len(points) < 2:
        return list(points)
    out = [points[0]]
    for a, b in zip(points, points[1:]):
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        if d < 1e-9:
            continue
        n = max(1, int(d / step))
        for i in range(1, n + 1):
            t = i / float(n)
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def path_segments(ops):
    """Yield (p0, p1) for every line-ish segment of a path (flattened)."""
    pts = sample_path(ops, steps_per_seg=8)
    for a, b in zip(pts, pts[1:]):
        yield a, b


def seg_intersects_rect(a, b, rect: Rect, tol: float = 0.0) -> bool:
    """True when segment a->b passes through `rect`."""
    r = rect.inflate(-tol) if tol else rect
    if r.w <= 0 or r.h <= 0:
        r = rect
    # quick reject
    if max(a[0], b[0]) < r.l or min(a[0], b[0]) > r.r:
        return False
    if max(a[1], b[1]) < r.t or min(a[1], b[1]) > r.b:
        return False
    if r.contains_point(a[0], a[1]) or r.contains_point(b[0], b[1]):
        return True
    # Liang-Barsky clip
    x0, y0 = a
    dx = b[0] - x0
    dy = b[1] - y0
    p = (-dx, dx, -dy, dy)
    q = (x0 - r.l, r.r - x0, y0 - r.t, r.b - y0)
    u0, u1 = 0.0, 1.0
    for pi, qi in zip(p, q):
        if abs(pi) < 1e-12:
            if qi < 0:
                return False
            continue
        u = qi / pi
        if pi < 0:
            if u > u1:
                return False
            if u > u0:
                u0 = u
        else:
            if u < u0:
                return False
            if u < u1:
                u1 = u
    return u0 <= u1


def path_hits_rect(ops, rect: Rect, shrink: float = 1.2) -> bool:
    inner = rect.inflate(-shrink)
    if inner.w <= 0.5 or inner.h <= 0.5:
        inner = rect
    for a, b in path_segments(ops):
        if seg_intersects_rect(a, b, inner):
            return True
    return False


def dist_point_seg(p, a, b) -> float:
    px, py = p
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom < 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def path_min_distance(ops, rect: Rect) -> float:
    """Smallest distance between a path and a rectangle boundary."""
    best = float("inf")
    pts = sample_path(ops, steps_per_seg=10)
    for p in pts:
        if rect.contains_point(p[0], p[1]):
            return 0.0
        cx = min(max(p[0], rect.l), rect.r)
        cy = min(max(p[1], rect.t), rect.b)
        best = min(best, math.hypot(p[0] - cx, p[1] - cy))
    return best


def text_box(x: float, y: float, text: str, size_pt: float, anchor: str = "start", weight: str = "normal") -> Rect:
    """Bounding box of a single-line label whose `y` is the text baseline."""
    w = text_width_mm(text, size_pt, weight)
    h = text_height_mm(size_pt)
    if anchor == "middle":
        x0 = x - w / 2.0
    elif anchor == "end":
        x0 = x - w
    else:
        x0 = x
    return Rect(x0, y - h * 0.80, w, h * 1.05)
