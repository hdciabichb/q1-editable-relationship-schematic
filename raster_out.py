"""PNG and PDF writer.

Both formats are rasterised/vectorised from the *same* display list the SVG
writer consumes, so the three deliverables cannot drift apart.  Drawing twice
from one primitive list is deliberate: converting an SVG with an external
rasteriser was the fragile step in other toolchains (missing cairo, a renderer
that dislikes `width="180mm"`), and it silently produced a missing deliverable.

Exact pixel geometry: the figure size is derived from the requested pixel count,
not the other way round, so `round(mm / 25.4 * dpi)` pixels is hit exactly.
"""

from __future__ import annotations

import os

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.patches import Circle, PathPatch, Polygon, Rectangle
from matplotlib.path import Path as MplPath

import prims as P

MM_PER_INCH = 25.4


def _figsize_px(canvas, dpi):
    w_px = int(round(canvas["width_mm"] / MM_PER_INCH * dpi))
    h_px = int(round(canvas["height_mm"] / MM_PER_INCH * dpi))
    return w_px, h_px, (w_px / float(dpi), h_px / float(dpi))


def _mpl_path(ops):
    verts, codes = [], []
    cur = (0.0, 0.0)
    for op in ops:
        kind = op[0]
        if kind == "M":
            verts.append(op[1])
            codes.append(MplPath.MOVETO)
            cur = op[1]
        elif kind == "L":
            verts.append(op[1])
            codes.append(MplPath.LINETO)
            cur = op[1]
        elif kind == "Q":
            verts.extend([op[1], op[2]])
            codes.extend([MplPath.CURVE3, MplPath.CURVE3])
            cur = op[2]
        elif kind == "C":
            verts.extend([op[1], op[2], op[3]])
            codes.extend([MplPath.CURVE4, MplPath.CURVE4, MplPath.CURVE4])
            cur = op[3]
        elif kind == "Z":
            verts.append(cur)
            codes.append(MplPath.CLOSEPOLY)
    return MplPath(verts, codes)


def _draw(ax, primitives, style, bolder=False):
    lw_scale = 1.0 / P.PT_TO_MM  # primitive stroke width is mm, matplotlib wants pt
    for prim in primitives:
        kind = prim["t"]
        lw = (prim.get("sw") or 0.0) * lw_scale
        edge = prim.get("stroke")
        edge = "none" if edge in (None, "", "none") else edge
        face = prim.get("fill")
        face = "none" if face in (None, "", "none") else face
        dash = prim.get("dash")

        if kind == "rect":
            if prim.get("rx"):
                from matplotlib.patches import FancyBboxPatch

                patch = FancyBboxPatch(
                    (prim["x"], prim["y"]),
                    prim["w"],
                    prim["h"],
                    boxstyle="round,pad=0,rounding_size=%f" % prim["rx"],
                    facecolor=face,
                    edgecolor=edge,
                    linewidth=lw if edge != "none" else 0.0,
                    mutation_aspect=1.0,
                )
            else:
                patch = Rectangle(
                    (prim["x"], prim["y"]),
                    prim["w"],
                    prim["h"],
                    facecolor=face,
                    edgecolor=edge,
                    linewidth=lw if edge != "none" else 0.0,
                    joinstyle="round",
                )
            if dash and edge != "none":
                patch.set_linestyle((0, tuple(dash)))
            ax.add_patch(patch)

        elif kind == "line":
            ln, = ax.plot(
                [prim["x1"], prim["x2"]],
                [prim["y1"], prim["y2"]],
                color=edge,
                linewidth=lw,
                solid_capstyle="round",
                zorder=2,
            )
            if dash:
                ln.set_linestyle((0, tuple(dash)))

        elif kind == "circle":
            ax.add_patch(
                Circle(
                    (prim["cx"], prim["cy"]),
                    prim["r"],
                    facecolor=face,
                    edgecolor=edge,
                    linewidth=lw if edge != "none" else 0.0,
                )
            )

        elif kind == "poly":
            ax.add_patch(
                Polygon(
                    prim["pts"],
                    closed=True,
                    facecolor=face,
                    edgecolor=edge,
                    linewidth=lw if edge != "none" else 0.0,
                    joinstyle="miter",
                )
            )

        elif kind == "path":
            patch = PathPatch(
                _mpl_path(prim["ops"]),
                facecolor=face,
                edgecolor=edge,
                linewidth=lw if edge != "none" else 0.0,
                capstyle="round",
                joinstyle="round",
            )
            if dash:
                patch.set_linestyle((0, tuple(dash)))
            ax.add_patch(patch)

        elif kind == "text":
            text_color = face if face != "none" else "#000000"
            text_kwargs = {}
            if bolder:
                # Only the raster preview: the container's CJK face may be a
                # light variable font, and a hairline label at 300 dpi does not
                # match the weight the SVG shows in a browser.  PDF/EPS keep
                # plain text so the text layer stays selectable.
                import matplotlib.patheffects as pe

                text_kwargs["path_effects"] = [
                    pe.Stroke(
                        linewidth=max(0.25, prim.get("size", 8) * 0.045),
                        foreground=text_color,
                    ),
                    pe.Normal(),
                ]
            ax.text(
                prim["x"],
                prim["y"],
                str(prim.get("s", "")),
                fontsize=prim.get("size", style["base_font_pt"]),
                color=text_color,
                ha={"start": "left", "middle": "center", "end": "right"}.get(
                    prim.get("anchor", "start"), "left"
                ),
                va="baseline",
                family=style.get("font_family", "DejaVu Sans"),
                fontweight=prim.get("weight", "normal"),
                rotation=prim.get("rotate", 0) or 0,
                rotation_mode="anchor",
                zorder=5,
                **text_kwargs,
            )


def _new_figure(canvas, dpi):
    w_px, h_px, figsize = _figsize_px(canvas, dpi)
    fig = plt.figure(figsize=figsize, dpi=dpi)
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
    ax.set_xlim(0, canvas["width_mm"])
    ax.set_ylim(canvas["height_mm"], 0)
    ax.axis("off")
    ax.set_facecolor(canvas.get("background", "#FFFFFF"))
    fig.patch.set_facecolor(canvas.get("background", "#FFFFFF"))
    return fig, ax, w_px, h_px


def _canvas_image(primitives, canvas, style, dpi):
    """Rasterise the display list straight from the Agg canvas.

    Going through `savefig` and then reopening the file to fix its colour mode
    was fragile: on Windows the freshly written file stays locked, so the
    conversion failed with EINVAL and an RGBA TIFF shipped as if it were RGB.
    Reading the canvas buffer gives exact pixels and one clean write.
    """
    from PIL import Image
    import numpy as np

    fig, ax, w_px, h_px = _new_figure(canvas, dpi)
    _draw(ax, primitives, style, bolder=bool(style.get("thin_cjk_font")))
    fig.canvas.draw()
    buf = np.asarray(fig.canvas.buffer_rgba())
    plt.close(fig)
    img = Image.fromarray(buf[:, :, :4], mode="RGBA")
    if img.size != (w_px, h_px):  # the buffer follows the real canvas, not our wish
        img = img.resize((w_px, h_px), Image.LANCZOS)
    return img, w_px, h_px


def write_png(primitives, canvas, style, path, dpi=None) -> dict:
    dpi = int(dpi or canvas["dpi"])
    notes = []
    try:
        img, w_px, h_px = _canvas_image(primitives, canvas, style, dpi)
        mode = style.get("color_space", "RGB").upper()
        if mode == "GRAY":
            mode = "L"
        if mode in ("CMYK",):
            # PNG has no CMYK encoding; converting produced a file no reader
            # could open.  Keep RGB and say so instead of shipping a broken file.
            notes.append("PNG cannot store CMYK; the raster stayed RGB (request TIFF for print CMYK)")
            mode = "RGB"
        if mode in ("L", "RGB"):
            img = img.convert(mode)
        img.save(path, dpi=(dpi, dpi))
    except Exception as exc:
        # Last resort: matplotlib's own writer.  It cannot guarantee the colour
        # mode, so this is reported rather than hidden.
        notes.append(f"canvas-buffer path failed ({exc}); fell back to savefig")
        fig, ax, w_px, h_px = _new_figure(canvas, dpi)
        _draw(ax, primitives, style, bolder=bool(style.get("thin_cjk_font")))
        fig.savefig(path, dpi=dpi, facecolor=fig.get_facecolor(), edgecolor="none", pad_inches=0.0)
        plt.close(fig)
    return {"path": path, "pixels": [w_px, h_px], "dpi": dpi, "notes": notes}


def write_tiff(primitives, canvas, style, path, dpi=None) -> dict:
    """TIFF writer: the only raster in this skill that can honour CMYK."""
    dpi = int(dpi or canvas["dpi"])
    notes = []
    img = None
    try:
        img, w_px, h_px = _canvas_image(primitives, canvas, style, dpi)
        mode = style.get("color_space", "RGB").upper()
        if mode == "GRAY":
            mode = "L"
        if mode not in ("L", "RGB", "CMYK"):
            mode = "RGB"
        if mode in ("L", "RGB"):
            img = img.convert(mode)
        else:
            img = img.convert("CMYK")
            notes.append("TIFF stored as CMYK per the colour-space request")
        img.save(path, format="TIFF", dpi=(dpi, dpi))
    except Exception as exc:
        notes.append(f"canvas-buffer path failed ({exc}); fell back to savefig")
        fig, ax, w_px, h_px = _new_figure(canvas, dpi)
        _draw(ax, primitives, style, bolder=bool(style.get("thin_cjk_font")))
        fig.savefig(path, dpi=dpi, facecolor=fig.get_facecolor(), edgecolor="none", pad_inches=0.0)
        plt.close(fig)
    return {"path": path, "pixels": [w_px, h_px], "dpi": dpi, "notes": notes}


def write_pdf(primitives, canvas, style, path) -> dict:
    matplotlib.rcParams["pdf.fonttype"] = 42
    matplotlib.rcParams["ps.fonttype"] = 42
    dpi = 300
    fig, ax, w_px, h_px = _new_figure(canvas, dpi)
    _draw(ax, primitives, style)
    fig.savefig(path, format="pdf", facecolor=fig.get_facecolor(), edgecolor="none", pad_inches=0.0)
    plt.close(fig)
    return {"path": path, "page_mm": [canvas["width_mm"], canvas["height_mm"]]}


def write_eps(primitives, canvas, style, path) -> dict:
    """EPS writer: vector output with embedded Type 42 fonts, drawn from the
    same display list as every other format."""
    matplotlib.rcParams["pdf.fonttype"] = 42
    matplotlib.rcParams["ps.fonttype"] = 42
    fig, ax, w_px, h_px = _new_figure(canvas, 300)
    _draw(ax, primitives, style)
    fig.savefig(path, format="eps", facecolor=fig.get_facecolor(), edgecolor="none", pad_inches=0.0)
    plt.close(fig)
    return {"path": path, "page_mm": [canvas["width_mm"], canvas["height_mm"]]}
