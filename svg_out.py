"""SVG writer: layered, editable text, provenance attributes.

Every element carries an `id`; scientific elements also carry `data-node` /
`data-edge`, `data-source` and `data-source-locator` so a reviewer can go from a
box in the picture back to the sentence it came from.  Text is real `<text>`,
never outlined, so the file stays editable in Inkscape or Illustrator.
"""

from __future__ import annotations

import math
from xml.sax.saxutils import escape, quoteattr

from layout import LAYER_ORDER

LAYER_TITLES = {
    "canvas": "canvas",
    "bands": "compartments",
    "edges": "relations",
    "nodes": "entities",
    "labels": "relation-labels",
    "legend": "legend",
    "chrome": "title-and-panels",
}


def _n(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".") or "0"


def _paint(value) -> str:
    return "none" if value in (None, "", "none") else str(value)


def _stroke_attrs(prim) -> str:
    sw = prim.get("sw") or 0.0
    dash = prim.get("dash")
    out = f' stroke="{_paint(prim.get("stroke"))}" stroke-width="{_n(sw)}"'
    if dash:
        out += f' stroke-dasharray="{_n(dash[0])},{_n(dash[1])}"'
    out += ' stroke-linecap="round" stroke-linejoin="round"'
    return out


def _path_d(ops) -> str:
    parts = []
    for op in ops:
        kind = op[0]
        if kind == "M":
            parts.append(f"M {_n(op[1][0])},{_n(op[1][1])}")
        elif kind == "L":
            parts.append(f"L {_n(op[1][0])},{_n(op[1][1])}")
        elif kind == "Q":
            parts.append(f"Q {_n(op[1][0])},{_n(op[1][1])} {_n(op[2][0])},{_n(op[2][1])}")
        elif kind == "C":
            parts.append(
                "C "
                + " ".join(
                    f"{_n(p[0])},{_n(p[1])}" for p in (op[1], op[2], op[3])
                )
            )
        elif kind == "Z":
            parts.append("Z")
    return " ".join(parts)


def _meta_attrs(prim) -> str:
    meta = prim.get("meta") or {}
    out = ""
    if meta.get("node"):
        out += f' data-node="{escape(str(meta["node"]))}"'
    if meta.get("edge"):
        out += f' data-edge="{escape(str(meta["edge"]))}"'
    if meta.get("from") and meta.get("to"):
        out += f' data-from="{escape(str(meta["from"]))}" data-to="{escape(str(meta["to"]))}"'
    if meta.get("rel"):
        out += f' data-rel="{escape(str(meta["rel"]))}"'
    if meta.get("source"):
        out += f' data-source="{escape(str(meta["source"]))}"'
    if meta.get("locator"):
        out += f' data-source-locator="{escape(str(meta["locator"]))}"'
    return out


def _element(prim, style) -> str:
    kind = prim["t"]
    ident = prim.get("id") or "el"
    meta = _meta_attrs(prim)

    if kind == "rect":
        rx = prim.get("rx")
        out = (
            f'<rect id="{escape(ident)}" x="{_n(prim["x"])}" y="{_n(prim["y"])}"'
            f' width="{_n(prim["w"])}" height="{_n(prim["h"])}"'
            f' fill="{_paint(prim.get("fill"))}"'
            + _stroke_attrs(prim)
        )
        if rx:
            out += f' rx="{_n(rx)}" ry="{_n(rx)}"'
        return out + meta + "/>"

    if kind == "line":
        return (
            f'<line id="{escape(ident)}" x1="{_n(prim["x1"])}" y1="{_n(prim["y1"])}"'
            f' x2="{_n(prim["x2"])}" y2="{_n(prim["y2"])}"'
            + _stroke_attrs(prim)
            + meta
            + "/>"
        )

    if kind == "circle":
        return (
            f'<circle id="{escape(ident)}" cx="{_n(prim["cx"])}" cy="{_n(prim["cy"])}" r="{_n(prim["r"])}"'
            f' fill="{_paint(prim.get("fill"))}"'
            + _stroke_attrs(prim)
            + meta
            + "/>"
        )

    if kind == "poly":
        pts = " ".join(f"{_n(x)},{_n(y)}" for x, y in prim["pts"])
        return (
            f'<polygon id="{escape(ident)}" points="{pts}"'
            f' fill="{_paint(prim.get("fill"))}"'
            + _stroke_attrs(prim)
            + meta
            + "/>"
        )

    if kind == "path":
        return (
            f'<path id="{escape(ident)}" d="{_path_d(prim["ops"])}"'
            f' fill="{_paint(prim.get("fill"))}"'
            + _stroke_attrs(prim)
            + meta
            + "/>"
        )

    if kind == "text":
        text = escape(str(prim.get("s", "")))
        size = prim.get("size", style["base_font_pt"])
        anchor = prim.get("anchor", "start")
        weight = prim.get("weight", "normal")
        family = style.get("font_family", "DejaVu Sans")
        # CJK labels render as tofu in every editor if the declared family is
        # a Latin font: keep the declared family but put a CJK-capable one in
        # the stack so the same file opens correctly on machines with either.
        stack = [family, "DejaVu Sans", "Arial", "Helvetica", "sans-serif"]
        if "CJK" not in str(family).upper():
            stack.insert(1, "Noto Sans CJK SC")
        fam = ", ".join(stack)
        rotate = prim.get("rotate")
        transform = f' transform="rotate({_n(rotate)} {_n(prim["x"])} {_n(prim["y"])})"' if rotate else ""
        return (
            f'<text id="{escape(ident)}" x="{_n(prim["x"])}" y="{_n(prim["y"])}"'
            f' font-family="{escape(fam)}"'
            f' font-size="{_n(size)}" fill="{_paint(prim.get("fill"))}"'
            f' text-anchor="{anchor}" font-weight="{weight}"'
            + transform
            + meta
            + f">{text}</text>"
        )

    return f"<!-- unsupported primitive {escape(kind)} -->"


def write_svg(primitives, canvas, style, case_id="", extra_meta=None) -> str:
    width = canvas["width_mm"]
    height = canvas["height_mm"]
    by_layer: dict = {}
    for prim in primitives:
        by_layer.setdefault(prim.get("layer", "canvas"), []).append(prim)

    body = []
    for layer in LAYER_ORDER:
        # Every documented layer is emitted even when it is empty in this figure:
        # the layer list in SKILL.md must match what an editor actually shows,
        # and a stable set of layers is easier to script against.
        body.append(
            f'  <g inkscape:groupmode="layer" inkscape:label="{LAYER_TITLES.get(layer, layer)}"'
            f' id="layer-{layer}">'
        )
        for prim in by_layer.get(layer, []):
            body.append("    " + _element(prim, style))
        body.append("  </g>")

    meta_lines = []
    if case_id:
        meta_lines.append(f"    <dc:title>{escape(str(case_id))}</dc:title>")
    if extra_meta:
        for key, value in extra_meta.items():
            meta_lines.append(
                f'    <rdf:Description loom:{escape(str(key))}={quoteattr(str(value))}/>'
            )
    metadata = ""
    if meta_lines:
        metadata = (
            '  <metadata id="provenance">\n'
            "  <rdf:RDF>\n"
            + "\n".join(meta_lines)
            + "\n  </rdf:RDF>\n"
            "  </metadata>\n"
        )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"'
        ' xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"'
        ' xmlns:loom="https://schematic-loom.invalid/ns"'
        f' width="{_n(width)}mm" height="{_n(height)}mm" viewBox="0 0 {_n(width)} {_n(height)}">\n'
        + metadata
        + "\n".join(body)
        + "\n</svg>\n"
    )


def svg_stats(text: str) -> dict:
    import re

    layers = re.findall(r'inkscape:label="([^"]+)"', text)
    return {
        "bytes": len(text.encode("utf-8")),
        "layers": layers,
        "text_elements": len(re.findall(r"<text\b", text)),
        "paths": len(re.findall(r"<path\b", text)),
        "bound_elements": len(re.findall(r'data-source-locator="', text)),
    }
