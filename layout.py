"""Layout engine: containment bands, rank columns, obstacle-aware routing.

The engine produces a backend-neutral display list (millimetres, y down).  Two
decisions shape everything below:

1. **Anchoring on borders.**  An edge starts and ends on a node border, never at
   the centre, and every marker is drawn as an explicit polygon.  A centre-to-
   centre line hides its own arrow head under the node rectangle as soon as the
   node layer paints later than the edge layer -- a defect that survives every
   file-level export check, because the files are valid and the picture is wrong.

2. **Routing and labelling are scored, not assumed.**  Candidate routes are
   tested against the real node rectangles; candidate label slots are tested
   against nodes, band frames, other labels and the curve itself.  When nothing
   scores clean the layout says so in the lint report instead of shipping an
   overlap silently.
"""

from __future__ import annotations

import math

import prims as P
from ir import RELATIONS, ROLES, _panels, canvas_of, style_of

Rect = P.Rect

LAYER_ORDER = ("canvas", "bands", "edges", "nodes", "labels", "legend", "chrome")

MARKER_LEN = 2.3
MARKER_HALF = 0.85


class Scene:
    """Primitive accumulator plus the bookkeeping the lint needs."""

    def __init__(self):
        self.prims = []
        self.node_boxes = {}      # (panel, node_id) -> Rect
        self.panel_rects = {}     # panel id -> Rect (content area of that panel)
        self.band_rects = []      # list of (panel, group_id, Rect, label)
        self.edge_paths = []      # list of dicts: panel, edge, points
        self.label_boxes = []     # list of (text, Rect, kind, owner)
        self.node_band = {}       # (panel, node_id) -> group id or None
        self.lint_errors = []
        self.lint_warnings = []
        self.notes = []

    def add(self, prim, layer):
        prim["layer"] = layer
        self.prims.append(prim)
        return prim

    def error(self, code, detail):
        self.lint_errors.append({"code": code, "detail": detail})

    def warn(self, code, detail):
        self.lint_warnings.append({"code": code, "detail": detail})


# --------------------------------------------------------------------------
# graph helpers
# --------------------------------------------------------------------------

def _relation_arcs(edges):
    """(src, dst) pairs implied by semantic direction, plus adjacency."""
    arcs = []
    for edge in edges:
        rel = RELATIONS.get(edge.get("rel"))
        if not rel or not rel["directed"]:
            continue
        direction = edge.get("direction", "forward")
        if direction == "forward":
            arcs.append((edge["from"], edge["to"], edge))
        elif direction == "reverse":
            arcs.append((edge["to"], edge["from"], edge))
        elif direction == "bidirectional":
            arcs.append((edge["from"], edge["to"], edge))
            arcs.append((edge["to"], edge["from"], edge))
    return arcs


def _ranks(nodes, edges, scene, panel_id):
    ids = [n["id"] for n in nodes]
    adj = {nid: set() for nid in ids}
    for src, dst, _edge in _relation_arcs(edges):
        if src == dst or src not in adj or dst not in adj:
            continue
        adj[src].add(dst)

    # Break back edges so the ranking graph is a DAG.  The edge still renders;
    # only its contribution to the rank is dropped.
    colour = {nid: 0 for nid in ids}
    keep = {nid: set() for nid in ids}
    dropped = []

    def visit(nid, stack):
        colour[nid] = 1
        for nxt in sorted(adj[nid]):
            if colour[nxt] == 0:
                keep[nid].add(nxt)
                visit(nxt, stack + [nid])
            elif colour[nxt] == 1:
                dropped.append((nid, nxt))
            else:
                keep[nid].add(nxt)
        colour[nid] = 2

    for nid in ids:
        if colour[nid] == 0:
            visit(nid, [])
    if dropped:
        scene.warn(
            "cycle_broken",
            f"[{panel_id}] ranking ignored back edge(s) {dropped}; the arrow is still drawn",
        )

    indeg = {nid: 0 for nid in ids}
    for src in keep:
        for dst in keep[src]:
            indeg[dst] += 1
    rank = {nid: 0 for nid in ids}
    queue = [nid for nid in ids if indeg[nid] == 0]
    order = []
    while queue:
        queue.sort()
        cur = queue.pop(0)
        order.append(cur)
        for nxt in sorted(keep[cur]):
            rank[nxt] = max(rank[nxt], rank[cur] + 1)
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    return rank


def _group_tree(groups):
    ids = {g["id"] for g in groups}
    parent = {}
    for group in groups:
        p = group.get("parent")
        parent[group["id"]] = p if p in ids else None
    children = {gid: [] for gid in ids}
    for gid, p in parent.items():
        if p:
            children[p].append(gid)
    return parent, children


def _descendant_members(gid, groups_by_id, children, cache):
    if gid in cache:
        return cache[gid]
    own = list(groups_by_id[gid].get("members") or [])
    for child in children.get(gid, []):
        own.extend(_descendant_members(child, groups_by_id, children, cache))
    cache[gid] = own
    return own


def _feedback_lanes(edges, band, rank):
    """How many bottom lanes a band needs for same-band long-range edges.

    A feedback arrow that spans several columns has to pass the boxes in its own
    row; giving it a reserved lane below the row is what stops it from being
    drawn straight through them.
    """
    members = set(band["members"])
    lanes = 0
    for edge in edges:
        if edge["from"] in members and edge["to"] in members:
            if abs(rank.get(edge["from"], 0) - rank.get(edge["to"], 0)) >= 2:
                lanes += 1
    return min(lanes, 2)


# --------------------------------------------------------------------------
# node sizing
# --------------------------------------------------------------------------

def _node_size(node, style, max_w=None, size=None):
    """Box size plus the wrapped label lines, and the font size that was used.

    Long labels (Chinese text, long gene names) wrap onto up to three lines
    instead of silently spilling out of the box; the box grows downwards to
    hold them.  Anything that still does not fit is reported by the overflow
    lint rather than truncated.  `max_w` caps the box width, e.g. to the final
    column budget after a horizontal squeeze; `size` lets a narrow column step
    the label down towards `min_font_pt` instead of letting boxes overlap.
    """
    size = float(size or style["base_font_pt"])
    label = str(node.get("label") or node.get("id"))
    cap = 42.0 if max_w is None else min(max_w, 42.0)
    pad_x = min(5.4, max(1.6, cap * 0.32))
    lines = P.wrap_lines(label, max(4.0, cap - pad_x), size, max_lines=3)
    w = max(P.text_width_mm(line, size, "normal") for line in lines) + pad_x
    w = max(min(11.0, cap), min(w, cap))
    line_h = size * P.PT_TO_MM * 1.15
    h = max(6.0, 8.4 - (8.0 - size) * 0.35) + max(0, len(lines) - 1) * line_h
    if node.get("value") is not None:
        h += 2.8
    return w, h, lines, size


# --------------------------------------------------------------------------
# panels
# --------------------------------------------------------------------------

def _panel_grid(count, rect, gap, weights=None):
    if count <= 1:
        return [(rect, "")]
    # Two panels stack vertically when the canvas is tall enough to give each
    # one real width: a schematic next to a data chart in two columns compresses
    # both, stacked rows keep each panel full-width.
    cols = 1 if (count == 2 and rect.h >= rect.w * 0.62) else (2 if rect.w >= 110 else 1)
    rows = int(math.ceil(count / float(cols)))
    cw = (rect.w - gap * (cols - 1)) / cols
    ch = (rect.h - gap * (rows - 1)) / rows
    if cols == 1 and rows > 1 and weights and len(weights) >= count and all(w > 0 for w in weights[:count]):
        # A schematic with one row of nodes does not need the same height as a
        # chart: give each row its declared share so panel (a) is not a mostly
        # empty half-page.
        usable = rect.h - gap * (rows - 1)
        total = float(sum(weights[:count]))
        cells, y = [], rect.y
        for i in range(count):
            h = usable * weights[i] / total
            cells.append(Rect(rect.x, y, cw, h))
            y += h + gap
        return cells
    cells = []
    for i in range(count):
        r, c = divmod(i, cols)
        cells.append(Rect(rect.x + c * (cw + gap), rect.y + r * (ch + gap), cw, ch))
    return cells


def _wrap_title(text, width_mm, pt, min_pt=6.5, max_lines=3):
    """Fit the title to the free width by wrapping, then by shrinking.

    `P.wrap_lines` wraps on spaces for Latin text and on characters for CJK, so
    a Chinese title no longer counts as one unbreakable word.
    """
    while pt >= min_pt:
        lines = P.wrap_lines(text, width_mm, pt, max_lines, "bold")
        if len(lines) <= max_lines and all(P.text_width_mm(l, pt, "bold") <= width_mm for l in lines):
            return lines, pt
        pt -= 0.4
    return P.wrap_lines(text, width_mm, min_pt, max_lines, "bold")[:max_lines], max(pt, min_pt)


def layout(ir: dict) -> dict:
    scene = Scene()
    canvas = canvas_of(ir)
    style = style_of(ir)
    W, H = canvas["width_mm"], canvas["height_mm"]

    scene.add(
        {
            "t": "rect",
            "x": 0.0,
            "y": 0.0,
            "w": W,
            "h": H,
            "fill": canvas.get("background", "#FFFFFF"),
            "stroke": "none",
            "sw": 0.0,
            "id": "canvas_bg",
        },
        "canvas",
    )

    margin = 6.0
    panels = _panels(ir)
    legend_entries = _legend_entries(panels)
    legend_needed = bool(legend_entries)
    legend_w = 0.0
    if legend_needed:
        legend_w = min(max(30.0, 0.17 * W), 44.0)

    title = (ir.get("title") or "").strip()
    title_h = 0.0
    if title:
        lines, title_pt = _wrap_title(title, W - 2 * margin - legend_w, style["title_pt"])
        line_h = title_pt * P.PT_TO_MM * 1.30
        title_h = line_h * len(lines) + 2.6
        for idx, line in enumerate(lines):
            baseline = margin + title_pt * P.PT_TO_MM * 0.82 + idx * line_h
            scene.add(
                {
                    "t": "text",
                    "x": margin,
                    "y": baseline,
                    "s": line,
                    "size": title_pt,
                    "anchor": "start",
                    "fill": "#1A1A1A",
                    "weight": "bold",
                    "id": "figure_title" if idx == 0 else f"figure_title_{idx}",
                },
                "chrome",
            )
            scene.label_boxes.append(
                (
                    line,
                    P.text_box(margin, baseline, line, title_pt, "start", "bold"),
                    "chrome",
                    "figure",
                )
            )
        if title_pt < style["title_pt"] - 0.05:
            scene.warn("title_shrunk", f"title reduced to {title_pt:.1f} pt to fit the canvas width")

    content = Rect(
        margin,
        margin + title_h,
        W - 2 * margin - legend_w,
        H - 2 * margin - title_h,
    )
    if legend_needed:
        legend_rect = Rect(W - margin - legend_w, margin + title_h, legend_w, H - 2 * margin - title_h)
        _draw_legend(scene, legend_entries=legend_entries, rect=legend_rect, style=style)

    if len(panels) > 1:
        weights = [p.get("height_weight") for p in panels if isinstance(p, dict)]
        if len(weights) != len(panels) or not all(
            isinstance(w, (int, float)) and w > 0 for w in weights
        ):
            weights = None
        cells = _panel_grid(len(panels), content, gap=4.0, weights=weights)
    else:
        cells = [content]

    for panel, cell in zip(panels, cells):
        _layout_panel(scene, panel, cell, style, len(panels) > 1)

    return {
        "scene": scene,
        "primitives": scene.prims,
        "lint": {
            "errors": scene.lint_errors,
            "warnings": scene.lint_warnings,
            "checks": {
                "node_overlap": len([e for e in scene.lint_errors if e["code"] == "node_overlap"]),
                "edge_through_node": len([e for e in scene.lint_errors if e["code"] == "edge_through_node"]),
                "label_collisions": len([e for e in scene.lint_warnings if e["code"] == "label_forced"]),
                "out_of_canvas": len([e for e in scene.lint_errors if e["code"] == "out_of_canvas"]),
            },
        },
        "notes": scene.notes,
    }


def _legend_entries(panels):
    """Legend rows, in first-use order: relations, roles, then data series."""
    from chart import DEFAULT_SERIES_COLOURS

    entries = []
    seen_rel, seen_role = [], []
    for panel in panels:
        for edge in panel.get("edges") or []:
            rel = edge.get("rel")
            if rel in RELATIONS and rel not in seen_rel:
                seen_rel.append(rel)
                entries.append(("rel", rel))
        for node in panel.get("nodes") or []:
            role = node.get("role", "other")
            if role not in seen_role:
                seen_role.append(role)
                entries.append(("role", role))
        data = panel.get("data") or {}
        for idx, ser in enumerate(data.get("series") or []):
            name = ser.get("name") or ser.get("column") or f"series {idx + 1}"
            colour = ser.get("color") or DEFAULT_SERIES_COLOURS[idx % len(DEFAULT_SERIES_COLOURS)]
            entries.append(("data", name, colour))
    return entries


def _draw_legend(scene, legend_entries, rect, style):
    size = style["legend_pt"]
    x = rect.x + 1.2
    y = rect.y + size * P.PT_TO_MM * 1.4
    scene.add(
        {
            "t": "text",
            "x": x,
            "y": y,
            "s": "Legend",
            "size": size + 1.0,
            "anchor": "start",
            "fill": "#1A1A1A",
            "weight": "bold",
            "id": "legend_title",
        },
        "legend",
    )
    y += size * P.PT_TO_MM * 1.9

    rel_entries = [e for e in legend_entries if e[0] == "rel"]
    role_entries = [e for e in legend_entries if e[0] == "role"]
    data_entries = [e for e in legend_entries if e[0] == "data"]

    if rel_entries:
        scene.add(
            {"t": "text", "x": x, "y": y, "s": "Relations", "size": size, "anchor": "start", "fill": "#444444", "weight": "bold", "id": "legend_rel_h"},
            "legend",
        )
        y += size * P.PT_TO_MM * 1.75
        for _, rel in rel_entries:
            spec = RELATIONS[rel]
            scene.add({"t": "line", "x1": x, "y1": y - size * P.PT_TO_MM * 0.3, "x2": x + 9.0, "y2": y - size * P.PT_TO_MM * 0.3, "stroke": spec["color"], "sw": style["line_width_pt"] * P.PT_TO_MM, "dash": None, "id": f"legend_rel_{rel}"}, "legend")
            _marker(scene, spec["marker"], (x + 9.0, y - size * P.PT_TO_MM * 0.3), (1.0, 0.0), spec["color"], style, f"legend_mk_{rel}", "legend")
            scene.add({"t": "text", "x": x + 11.4, "y": y, "s": rel, "size": size, "anchor": "start", "fill": "#222222", "id": f"legend_txt_{rel}"}, "legend")
            y += size * P.PT_TO_MM * 1.75

    if role_entries:
        y += 1.2
        scene.add({"t": "text", "x": x, "y": y, "s": "Entities", "size": size, "anchor": "start", "fill": "#444444", "weight": "bold", "id": "legend_role_h"}, "legend")
        y += size * P.PT_TO_MM * 1.75
        for _, role in role_entries:
            spec = ROLES.get(role, ROLES["other"])
            scene.add({"t": "rect", "x": x, "y": y - 2.1, "w": 5.4, "h": 3.4, "fill": spec["fill"], "stroke": spec["stroke"], "sw": style["line_width_pt"] * P.PT_TO_MM, "id": f"legend_role_{role}"}, "legend")
            scene.add({"t": "text", "x": x + 7.2, "y": y, "s": role, "size": size, "anchor": "start", "fill": "#222222", "id": f"legend_rolectx_{role}"}, "legend")
            y += size * P.PT_TO_MM * 1.75

    if data_entries:
        y += 1.2
        scene.add({"t": "text", "x": x, "y": y, "s": "Series", "size": size, "anchor": "start", "fill": "#444444", "weight": "bold", "id": "legend_series_h"}, "legend")
        y += size * P.PT_TO_MM * 1.75
        for _, name, colour in data_entries:
            scene.add({"t": "rect", "x": x, "y": y - 2.1, "w": 4.4, "h": 3.0, "fill": colour, "stroke": "none", "sw": 0.0, "id": "legend_series_swatch"}, "legend")
            scene.add({"t": "text", "x": x + 6.2, "y": y, "s": name, "size": size, "anchor": "start", "fill": "#222222", "id": "legend_series_txt"}, "legend")
            y += size * P.PT_TO_MM * 1.75

    y += 1.0
    if any(e[0] == "rel" for e in legend_entries):
        scene.add({"t": "text", "x": x, "y": y, "s": "line style = evidence", "size": size - 0.6, "anchor": "start", "fill": "#666666", "id": "legend_ev_h"}, "legend")
        y += size * P.PT_TO_MM * 1.5
        for label, dash in (("established", None), ("proposed", (3.0, 2.0)), ("conflicting", (1.2, 1.4))):
            scene.add({"t": "line", "x1": x, "y1": y - size * P.PT_TO_MM * 0.3, "x2": x + 9.0, "y2": y - size * P.PT_TO_MM * 0.3, "stroke": "#666666", "sw": style["line_width_pt"] * P.PT_TO_MM, "dash": dash, "id": f"legend_ev_{label}"}, "legend")
            scene.add({"t": "text", "x": x + 11.4, "y": y, "s": label, "size": size - 0.5, "anchor": "start", "fill": "#444444", "id": f"legend_evtx_{label}"}, "legend")
            y += size * P.PT_TO_MM * 1.6

    if y > rect.b:
        scene.warn("legend_overflow", f"legend stack ends at {y:.1f} mm, panel bottom is {rect.b:.1f} mm")


def _marker(scene, kind, tip, direction, colour, style, ident, layer):
    """Draw a terminator as explicit geometry (never an SVG marker)."""
    if kind == "none":
        return
    ux, uy = direction
    nx, ny = -uy, ux
    bx, by = tip[0] - ux * MARKER_LEN, tip[1] - uy * MARKER_LEN
    sw = style["line_width_pt"] * P.PT_TO_MM
    if kind == "arrow":
        pts = [tip, (bx + nx * MARKER_HALF, by + ny * MARKER_HALF), (bx - nx * MARKER_HALF, by - ny * MARKER_HALF)]
        scene.add({"t": "poly", "pts": pts, "fill": colour, "stroke": colour, "sw": sw * 0.5, "id": ident}, layer)
    elif kind == "open_arrow":
        scene.add({"t": "line", "x1": tip[0], "y1": tip[1], "x2": bx + nx * MARKER_HALF, "y2": by + ny * MARKER_HALF, "stroke": colour, "sw": sw, "dash": None, "id": ident + "_1"}, layer)
        scene.add({"t": "line", "x1": tip[0], "y1": tip[1], "x2": bx - nx * MARKER_HALF, "y2": by - ny * MARKER_HALF, "stroke": colour, "sw": sw, "dash": None, "id": ident + "_2"}, layer)
    elif kind == "bar":
        c = (bx + ux * MARKER_HALF * 0.4, by + uy * MARKER_HALF * 0.4)
        scene.add({"t": "line", "x1": c[0] + nx * (MARKER_LEN * 0.62), "y1": c[1] + ny * (MARKER_LEN * 0.62), "x2": c[0] - nx * (MARKER_LEN * 0.62), "y2": c[1] - ny * (MARKER_LEN * 0.62), "stroke": colour, "sw": sw * 1.5, "dash": None, "id": ident}, layer)
    elif kind == "dot":
        scene.add({"t": "circle", "cx": bx, "cy": by, "r": 0.75, "fill": colour, "stroke": colour, "sw": sw * 0.5, "id": ident}, layer)


def _style_for(edge):
    ev = edge.get("evidence", "established")
    if ev == "proposed":
        return (3.0, 2.0)
    if ev == "conflicting":
        return (1.2, 1.4)
    return None


def _layout_panel(scene, panel, cell, style, multi):
    pid = panel.get("id", "p1")
    nodes = [n for n in (panel.get("nodes") or []) if n.get("id")]
    edges = [e for e in (panel.get("edges") or []) if e.get("from") and e.get("to")]
    groups = [g for g in (panel.get("groups") or []) if g.get("id")]
    scene.panel_rects[pid] = cell

    top = cell.y
    if multi and panel.get("label"):
        lab = f"({panel['label']})"
        scene.add({"t": "text", "x": cell.x, "y": cell.y + style["band_pt"] * P.PT_TO_MM, "s": lab, "size": style["band_pt"], "anchor": "start", "fill": "#1A1A1A", "weight": "bold", "id": f"panel_label_{pid}"}, "chrome")
        top = cell.y + style["band_pt"] * P.PT_TO_MM + 1.6
        scene.label_boxes.append((lab, P.text_box(cell.x, cell.y + style["band_pt"] * P.PT_TO_MM, lab, style["band_pt"], "start", "bold"), "chrome", pid))

    area = Rect(cell.x, top, cell.w, cell.b - top)

    if not nodes:
        if panel.get("data"):
            import chart

            chart.render_panel(scene, panel["data"], panel, style, area, pid)
        return

    rank = _ranks(nodes, edges, scene, pid)
    groups_by_id = {g["id"]: g for g in groups}
    parent, children = _group_tree(groups)
    member_cache: dict = {}
    owner = {}
    for group in groups:
        for member in group.get("members") or []:
            owner.setdefault(member, group["id"])

    node_size = {n["id"]: _node_size(n, style) for n in nodes}
    vgap = 3.2
    min_h = 6.4

    # ---- bands -----------------------------------------------------------
    bands = []
    top_level = [g for g in groups if parent.get(g["id"]) is None]
    ungrouped = [n for n in nodes if n["id"] not in owner]
    for group in top_level:
        members = [m for m in _descendant_members(group["id"], groups_by_id, children, member_cache) if m in node_size]
        if not members:
            scene.warn("empty_group", f"[{pid}] group {group['id']!r} has no drawable members")
            continue
        bands.append({"gid": group["id"], "label": group.get("label", group["id"]), "members": members, "rect": None})
    if ungrouped:
        # An unassigned node is a finding, not a layout accident: it gets a named
        # strip so the gap reads as "the material never said where this sits".
        label = (style.get("unassigned_label") or "Location not stated") if top_level else ""
        bands.append({"gid": None, "label": label, "members": [n["id"] for n in ungrouped], "rect": None})

    if not bands:
        bands.append({"gid": None, "label": "", "members": [n["id"] for n in nodes], "rect": None})

    for band in bands:
        ranks = [rank.get(m, 0) for m in band["members"]]
        band["mean_rank"] = sum(ranks) / len(ranks)
    bands.sort(key=lambda b: b["mean_rank"])

    # ---- columns ---------------------------------------------------------
    all_ranks = sorted({rank.get(n["id"], 0) for n in nodes})
    col_w = {}
    for r in all_ranks:
        widths = [node_size[n["id"]][0] for n in nodes if rank.get(n["id"], 0) == r]
        col_w[r] = (max(widths) if widths else 11.0) + 9.0
    total_w = sum(col_w.values())
    if total_w > area.w:
        squeeze = area.w / total_w
        if squeeze < 0.55:
            scene.error(
                "canvas_overflow",
                f"[{pid}] {len(all_ranks)} rank columns need {total_w:.1f} mm but only {area.w:.1f} mm is free; "
                "reduce the rank depth or split into panels",
            )
        col_w = {r: w * squeeze for r, w in col_w.items()}
        scene.warn("horizontal_squeeze", f"[{pid}] columns compressed to {squeeze:.2f}x to fit the canvas")
    col_x = {}
    cursor = area.x
    for r in all_ranks:
        col_x[r] = (cursor, col_w[r])
        cursor += col_w[r]

    # Second sizing pass: labels that cannot keep their natural box width are
    # re-wrapped against the *final* column budget, so a squeezed column reads
    # as wrapped text instead of overlapping boxes.
    for n in nodes:
        r = rank.get(n["id"], 0)
        # Reserve a gap for the arrow, but scale it with the column: a fixed
        # 9 mm gap eats an 11 mm column and forces the label out of its box.
        gap = min(9.0, max(3.0, col_w[r] * 0.35))
        budget = max(4.0, col_w[r] - gap)
        if node_size[n["id"]][0] > budget + 0.5:
            # Shrink the label until the *text* fits, not just until the box is
            # capped: a capped box at the original font size still overflows.
            size = style["base_font_pt"]
            best = _node_size(n, style, max_w=budget, size=size)
            while size > style["min_font_pt"] + 1e-9 and max(
                P.text_width_mm(line, size) for line in best[2]
            ) > best[0] - 1.6:
                size = max(style["min_font_pt"], size - 0.5)
                best = _node_size(n, style, max_w=budget, size=size)
            node_size[n["id"]] = best

    # ---- band heights ----------------------------------------------------
    header_h = style["band_pt"] * P.PT_TO_MM + 2.4
    pad = 1.8
    for band in bands:
        rows = {}
        for nid in band["members"]:
            rows.setdefault(rank.get(nid, 0), []).append(nid)
        band["rows"] = rows
        nrows = max(len(v) for v in rows.values()) if rows else 1
        band["nrows"] = nrows
        node_h = max(node_size[m][1] for m in band["members"])
        band["node_h"] = node_h
        band["header_h"] = header_h if band["label"] else 0.0
        band["lane_h"] = _feedback_lanes(edges, band, rank) * 5.0
        band["h"] = band["header_h"] + 2 * pad + nrows * node_h + (nrows - 1) * vgap + band["lane_h"]

    natural = sum(b["h"] for b in bands)
    gaps = 2.0 * (len(bands) - 1)
    slack = area.h - gaps - natural
    if slack > 0:
        # A compartment box should hug its contents.  Growing it to 1.4x left
        # tall empty frames around one row of nodes -- worst in multi-panel
        # figures, where the schematic panel became mostly white.  A little
        # breathing room, then the stack is centred in the remaining space.
        grow = min(slack / max(natural, 1.0), 0.18)
        for band in bands:
            band["h"] *= 1.0 + grow
        scene.warn(
            "vertical_slack_distributed",
            f"[{pid}] bands grew {grow:.2f}x, the stack is centred in the {area.h:.0f} mm panel",
        )
        natural = sum(b["h"] for b in bands)
    total_h = natural + gaps
    if total_h > area.h:
        scale = (area.h - gaps) / max(natural, 0.01)
        for band in bands:
            band["h"] *= scale
        scene.warn(
            "vertical_compression",
            f"[{pid}] band stack needed {total_h:.1f} mm in {area.h:.1f} mm; compressed to {scale:.2f}x",
        )

    used = sum(b["h"] for b in bands) + 2.0 * (len(bands) - 1)
    y = area.y + max(0.0, (area.h - used) / 2.0)
    for band in bands:
        band["rect"] = Rect(area.x, y, area.w, band["h"])
        y += band["h"] + 2.0

    # ---- nodes -----------------------------------------------------------
    for band in bands:
        rect = band["rect"]
        band_key = band["gid"] or "unassigned"
        if band["label"]:
            scene.add(
                {
                    "t": "rect",
                    "x": rect.x,
                    "y": rect.y,
                    "w": rect.w,
                    "h": rect.h,
                    "fill": "#FBFBFB",
                    "stroke": "#C9C9C9",
                    "sw": style["line_width_pt"] * P.PT_TO_MM * 0.8,
                    "dash": (2.6, 1.8),
                    "id": f"band_{band_key}",
                },
                "bands",
            )
            scene.add(
                {
                    "t": "text",
                    "x": rect.x + 2.0,
                    "y": rect.y + band["header_h"] - 1.2,
                    "s": band["label"],
                    "size": style["band_pt"],
                    "anchor": "start",
                    "fill": "#3A3A3A",
                    "weight": "bold",
                    "id": f"band_label_{band_key}",
                },
                "bands",
            )
            scene.label_boxes.append((band["label"], P.text_box(rect.x + 2.0, rect.y + band["header_h"] - 1.2, band["label"], style["band_pt"], "start", "bold"), "band", band["gid"]))
        else:
            band["header_h"] = 0.0
        scene.band_rects.append((pid, band["gid"], rect, band["label"]))

        content_h = band["nrows"] * band["node_h"] + (band["nrows"] - 1) * vgap
        free = band["h"] - band["header_h"] - band["lane_h"] - content_h
        content_top = rect.y + band["header_h"] + max(pad, free / 2.0)

        for r, members in band["rows"].items():
            members = sorted(members)
            for row, nid in enumerate(members):
                w, h, label_lines, size = node_size[nid]
                cx = col_x[r][0] + col_w[r] / 2.0
                ny = content_top + row * (band["node_h"] + vgap) + (band["node_h"] - h) / 2.0
                nx = cx - w / 2.0
                box = Rect(nx, ny, w, h)
                scene.node_boxes[(pid, nid)] = box
                scene.node_band[(pid, nid)] = band["gid"]
                node = next(n for n in nodes if n["id"] == nid)
                role = node.get("role", "other")
                spec = ROLES.get(role, ROLES["other"])
                scene.add(
                    {
                        "t": "rect",
                        "x": box.x,
                        "y": box.y,
                        "w": box.w,
                        "h": box.h,
                        "fill": spec["fill"],
                        "stroke": spec["stroke"],
                        "sw": style["line_width_pt"] * P.PT_TO_MM,
                        "rx": 1.2,
                        "id": f"node_{nid}",
                        "meta": {"node": nid, "role": role, "source": node.get("source"), "locator": node.get("locator")},
                    },
                    "nodes",
                )
                label = str(node.get("label") or nid)
                line_h = size * P.PT_TO_MM * 1.15
                if node.get("value") is None:
                    first_y = box.cy + size * P.PT_TO_MM * 0.34 - (len(label_lines) - 1) * line_h / 2.0
                else:
                    first_y = box.cy - 0.1 - (len(label_lines) - 1) * line_h
                for idx, line in enumerate(label_lines):
                    scene.add(
                        {
                            "t": "text",
                            "x": box.cx,
                            "y": first_y + idx * line_h,
                            "s": line,
                            "size": size,
                            "anchor": "middle",
                            "fill": "#111111",
                            "id": f"label_{nid}" if idx == 0 else f"label_{nid}_{idx}",
                            "meta": {"node": nid, "source": node.get("source"), "locator": node.get("locator")},
                        },
                        "nodes",
                    )
                if node.get("value") is not None:
                    unit = node.get("unit") or ""
                    val = f"{node['value']} {unit}".strip()
                    scene.add(
                        {
                            "t": "text",
                            "x": box.cx,
                            "y": box.b - 1.4,
                            "s": val,
                            "size": max(style["min_font_pt"], style["base_font_pt"] - 1.4),
                            "anchor": "middle",
                            "fill": "#333333",
                            "id": f"value_{nid}",
                            "meta": {"node": nid, "source": node.get("source"), "locator": node.get("locator")},
                        },
                        "nodes",
                    )
                for line in label_lines:
                    if P.text_width_mm(line, size) > box.w - 1.6:
                        scene.error("text_overflow", f"[{pid}] node {nid!r} label line {line!r} does not fit its box")

    # nested child group frames
    for gid in children:
        if parent.get(gid) is None:
            continue
        members = [m for m in _descendant_members(gid, groups_by_id, children, member_cache) if (pid, m) in scene.node_boxes]
        if len(members) < 1:
            continue
        boxes = [scene.node_boxes[(pid, m)] for m in members]
        bb = P.rect_union(boxes)
        frame = bb.inflate(2.2)
        scene.add(
            {
                "t": "rect",
                "x": frame.x,
                "y": frame.y,
                "w": frame.w,
                "h": frame.h,
                "fill": "none",
                "stroke": "#9A9A9A",
                "sw": style["line_width_pt"] * P.PT_TO_MM * 0.8,
                "dash": (1.4, 1.4),
                "id": f"subgroup_{gid}",
            },
            "bands",
        )
        scene.add(
            {
                "t": "text",
                "x": frame.x + 0.8,
                "y": frame.y - 0.8,
                "s": groups_by_id[gid].get("label", gid),
                "size": max(style["min_font_pt"], style["band_pt"] - 1.2),
                "anchor": "start",
                "fill": "#666666",
                "id": f"subgroup_label_{gid}",
            },
            "bands",
        )

    # ---- edges -----------------------------------------------------------
    _route_edges(scene, pid, panel, nodes, edges, style, area)

    # ---- data panel ------------------------------------------------------
    if panel.get("data"):
        import chart

        chart.render_panel(scene, panel["data"], panel, style, area, pid)


def _route_edges(scene, pid, panel, nodes, edges, style, area):
    node_rect = {nid: box for (p, nid), box in scene.node_boxes.items() if p == pid}
    if not node_rect:
        return
    band_of = {nid: scene.node_band.get((pid, nid)) for nid in node_rect}

    pair_lanes: dict = {}
    for edge in edges:
        key = tuple(sorted((edge["from"], edge["to"])))
        pair_lanes.setdefault(key, []).append(edge)

    lane_cursor: dict = {}
    rank = _ranks(nodes, edges, Scene(), pid)

    for edge in edges:
        a, b = edge["from"], edge["to"]
        if a == b:
            scene.warn("self_loop_skipped", f"[{pid}] edge {edge.get('key')} connects a node to itself")
            continue
        if a not in node_rect or b not in node_rect:
            continue
        direction = edge.get("direction", "forward")
        src, dst = (b, a) if direction == "reverse" else (a, b)
        rel = RELATIONS.get(edge.get("rel"), RELATIONS["regulates"])
        key = tuple(sorted((a, b)))
        lane_list = pair_lanes[key]
        lane_idx = lane_list.index(edge)
        lane_offset = (lane_idx - (len(lane_list) - 1) / 2.0) * 2.6

        p0, p1, u = P.anchor_pair(node_rect[src], node_rect[dst], inset=1.0)
        nx, ny = P.normal_of(*u)
        p0 = (p0[0] + nx * lane_offset, p0[1] + ny * lane_offset)
        p1 = (p1[0] + nx * lane_offset, p1[1] + ny * lane_offset)

        lane_y = None
        same_band = band_of.get(a) is not None and band_of.get(a) == band_of.get(b)
        if same_band and abs(rank.get(a, 0) - rank.get(b, 0)) >= 2:
            gid = band_of[a]
            band_rect = next((r for (p, g, r, _l) in scene.band_rects if p == pid and g == gid), None)
            if band_rect is not None:
                used = lane_cursor.get(gid, 0)
                lane_cursor[gid] = used + 1
                lane_y = band_rect.b - 3.0 - used * 4.6

        ops = _pick_route(
            p0,
            p1,
            u,
            node_rect,
            src,
            dst,
            lane_offset,
            lane_y,
            area,
            scene,
            pid,
            edge,
        )
        points = P.sample_path(ops, steps_per_seg=18)
        start, end = points[0], points[-1]
        scene.edge_paths.append({"panel": pid, "edge": edge, "points": points, "ops": ops})

        colour = rel["color"]
        dash = _style_for(edge)
        sw = style["line_width_pt"] * P.PT_TO_MM
        scene.add(
            {
                "t": "path",
                "ops": ops,
                "stroke": colour,
                "fill": "none",
                "sw": sw,
                "dash": dash,
                "id": f"edge_{edge.get('key')}",
                "meta": {
                    "from": a,
                    "to": b,
                    "rel": edge.get("rel"),
                    "direction": direction,
                    "evidence": edge.get("evidence", "established"),
                    "source": edge.get("source"),
                    "locator": edge.get("locator"),
                },
            },
            "edges",
        )

        if direction != "none":
            _marker(scene, rel["marker"], end, _tangent(points, at_end=True), colour, style, f"mk_{edge.get('key')}", "edges")
            if direction == "bidirectional":
                t0 = _tangent(points, at_end=False)
                _marker(scene, rel["marker"], start, (-t0[0], -t0[1]), colour, style, f"mk2_{edge.get('key')}", "edges")

        label = edge.get("label")
        if label:
            _place_edge_label(scene, pid, label, edge, points, node_rect, style)


def _tangent(points, at_end=True):
    if len(points) < 2:
        return (0.0, -1.0)
    if at_end:
        a, b = points[-2], points[-1]
    else:
        a, b = points[0], points[1]
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = math.hypot(dx, dy) or 1.0
    return (dx / n, dy / n)


def _hits(points, rect, skip=1.2):
    inner = rect.inflate(-skip)
    if inner.w <= 1.0 or inner.h <= 1.0:
        inner = rect
    for a, b in zip(points, points[1:]):
        if P.seg_intersects_rect(a, b, inner):
            return True
    return False


def _pick_route(p0, p1, u, node_rect, src, dst, lane_offset, lane_y, area, scene, pid, edge):
    """Score candidate routes against the real node rectangles and keep the best."""
    src_rect, dst_rect = node_rect[src], node_rect[dst]
    candidates = [("straight", [("M", p0), ("L", p1)], 0.0)]

    for bend in (4.5, 7.5, 11.0, 15.0, -4.5, -7.5, -11.0, -15.0):
        c = P.curve_control(p0, p1, bend, lane_offset * 0.2)
        candidates.append((f"bow{bend:+.1f}", [("M", p0), ("Q", c, p1)], abs(bend) * 0.5))

    if lane_y is not None:
        q0 = (src_rect.cx, src_rect.b)
        q1 = (dst_rect.cx, dst_rect.b)
        mid = (src_rect.cx + dst_rect.cx) / 2.0
        bend_c = P.curve_control(q0, q1, 0.0, 0.0)
        candidates.append(
            (
                "feedback_lane",
                [
                    ("M", q0),
                    ("L", (q0[0], lane_y + 1.2)),
                    ("Q", (mid, lane_y - 1.2), (q1[0], lane_y + 1.2)),
                    ("L", q1),
                ],
                2.0,
            )
        )

    left = min(r.l for r in node_rect.values())
    right = max(r.r for r in node_rect.values())
    for name, bx in (("bypass_right", min(right + 3.2, area.r - 0.8)), ("bypass_left", max(left - 3.2, area.l + 0.8))):
        q0 = (src_rect.r, src_rect.cy) if name == "bypass_right" else (src_rect.l, src_rect.cy)
        q1 = (dst_rect.r, dst_rect.cy) if name == "bypass_right" else (dst_rect.l, dst_rect.cy)
        candidates.append(
            (
                name,
                [("M", q0), ("L", (bx, q0[1])), ("L", (bx, q1[1])), ("L", q1)],
                9.0,
            )
        )

    mid_x, mid_y = (p0[0] + p1[0]) / 2.0, (p0[1] + p1[1]) / 2.0
    if abs(p0[1] - p1[1]) > 6.0 and abs(p0[0] - p1[0]) > 6.0:
        candidates.append(
            (
                "dogleg",
                [("M", p0), ("L", (p0[0], mid_y)), ("L", (p1[0], mid_y)), ("L", p1)],
                6.0,
            )
        )

    others = [(nid, rect) for nid, rect in node_rect.items() if nid not in (src, dst)]
    best = None
    for name, ops, penalty in candidates:
        pts = P.sample_path(ops, steps_per_seg=16)
        # Same tolerance the geometry lint uses: a route that grazes a box by a
        # millimetre here would be reported as a crossing there.
        hits = sum(1 for _nid, rect in others if _hits(pts, rect, skip=1.0))
        length = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        # Prefer routes with breathing room over ones that squeeze past a box.
        clearance = min((P.path_min_distance(ops, rect) for _nid, rect in others), default=99.0)
        tight = max(0.0, 1.6 - clearance) * 35.0
        score = hits * 100.0 + penalty + length * 0.02 + tight
        if best is None or score < best[0]:
            best = (score, name, ops, hits)

    if best[3] > 0:
        scene.warn(
            "route_with_obstacle",
            f"[{pid}] edge {edge.get('key')} had to cross {best[3]} node(s); best route was {best[1]!r}",
        )
    return best[2]


def _place_edge_label(scene, pid, text, edge, points, node_rect, style):
    size = max(style["min_font_pt"], style["base_font_pt"] - 1.2)
    band_rects = [r for (p, _g, r, _l) in scene.band_rects if p == pid]
    points = P.resample(points, 1.5)
    best = None
    n = len(points) - 1
    candidates = []
    for t in (0.5, 0.42, 0.58, 0.33, 0.67, 0.25, 0.75, 0.18, 0.82):
        idx = max(1, min(n - 1, int(round(t * n))))
        p = points[idx]
        q = points[min(idx + 1, n)]
        dx, dy = q[0] - p[0], q[1] - p[1]
        norm = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / norm, dx / norm
        for off in (0.0, 2.6, -2.6, 4.4, -4.4, 6.4, -6.4, 8.6, -8.6, 11.0, -11.0):
            candidates.append((p[0] + nx * off, p[1] + ny * off, off, t))
    for cx, cy, off, t in candidates:
        box = P.text_box(cx, cy, text, size, "middle")
        penalty = 0.0
        for nid, rect in node_rect.items():
            if box.intersects(rect, tol=0.2):
                penalty += 100.0
        for label_text, other, kind, owner in scene.label_boxes:
            if box.intersects(other, tol=0.5):
                penalty += 60.0
        # A label that straddles a compartment border reads as a strikethrough,
        # so crossing one costs almost as much as touching a box.
        for rect in band_rects:
            crosses = (box.t < rect.t < box.b) or (box.t < rect.b < box.b)
            if crosses and box.r > rect.l and box.l < rect.r:
                penalty += 45.0
        for a, b in zip(points, points[1:]):
            if P.seg_intersects_rect(a, b, box, tol=0.35):
                penalty += 40.0
                break
        penalty += abs(off) * 0.35
        if best is None or penalty < best[0]:
            best = (penalty, cx, cy, box)
    penalty, cx, cy, box = best
    if penalty >= 40.0:
        scene.warn(
            "label_forced",
            f"[{pid}] label {text!r} on edge {edge.get('key')} could not find a clean slot (cost {penalty:.0f})",
        )
    scene.add(
        {
            "t": "text",
            "x": cx,
            "y": cy + size * P.PT_TO_MM * 0.34,
            "s": text,
            "size": size,
            "anchor": "middle",
            "fill": RELATIONS.get(edge.get("rel"), RELATIONS["regulates"])["color"],
            "id": f"edge_label_{edge.get('key')}",
            "meta": {"edge": edge.get("key"), "source": edge.get("source"), "locator": edge.get("locator")},
        },
        "labels",
    )
    scene.label_boxes.append((text, box, "edge_label", edge.get("key")))


def lint_scene(scene, canvas):
    """Independent geometry pass over the finished display list.

    This is the check the file-level export report cannot make: a PNG can have
    the right size, DPI and colour mode while an arrow head sits under a box.
    """
    errors, warnings = [], []
    node_items = list(scene.node_boxes.items())
    band_index = {(b[0], b[1]): b[2] for b in scene.band_rects if b[1]}

    for i in range(len(node_items)):
        for j in range(i + 1, len(node_items)):
            (p1, n1), r1 = node_items[i]
            (p2, n2), r2 = node_items[j]
            if p1 != p2:
                continue
            if r1.intersects(r2, tol=0.15):
                errors.append({"code": "node_overlap", "detail": f"[{p1}] {n1} overlaps {n2}"})

    for (pid, nid), rect in node_items:
        gid = scene.node_band.get((pid, nid))
        band_rect = band_index.get((pid, gid))
        if band_rect is None:
            continue
        inside = (
            rect.l >= band_rect.l - 0.6
            and rect.r <= band_rect.r + 0.6
            and rect.t >= band_rect.t - 0.6
            and rect.b <= band_rect.b + 0.6
        )
        if not inside:
            errors.append(
                {"code": "node_outside_band", "detail": f"[{pid}] {nid} leaves its compartment frame"}
            )

    for (pid, nid), rect in node_items:
        if rect.l < 0 or rect.t < 0 or rect.r > canvas["width_mm"] or rect.b > canvas["height_mm"]:
            errors.append({"code": "out_of_canvas", "detail": f"[{pid}] node {nid} falls outside the canvas"})

    for entry in scene.edge_paths:
        src = entry["edge"]["from"]
        dst = entry["edge"]["to"]
        for nid, rect in ((k[1], v) for k, v in node_items if k[0] == entry["panel"]):
            if nid in (src, dst):
                continue
            if _hits(entry["points"], rect, skip=1.0):
                errors.append(
                    {
                        "code": "edge_through_node",
                        "detail": f"[{entry['panel']}] edge {entry['edge'].get('key')} crosses node {nid}",
                    }
                )

    for text, box, kind, owner in scene.label_boxes:
        if kind == "band":
            continue
        for (pid, nid), rect in node_items:
            if box.intersects(rect, tol=0.2):
                warnings.append({"code": "label_on_node", "detail": f"label {text!r} touches node {nid}"})
        for entry in scene.edge_paths:
            if any(P.seg_intersects_rect(a, b, box, tol=0.35) for a, b in zip(entry["points"], entry["points"][1:])):
                warnings.append(
                    {
                        "code": "label_on_edge",
                        "detail": f"label {text!r} is crossed by edge {entry['edge'].get('key')}",
                    }
                )
        for (pid, gid), rect in band_index.items():
            crosses = (box.t < rect.t < box.b) or (box.t < rect.b < box.b)
            if crosses and box.r > rect.l and box.l < rect.r:
                warnings.append(
                    {"code": "label_on_band_border", "detail": f"label {text!r} crosses the {gid} frame border"}
                )

    return {"errors": errors, "warnings": warnings}
