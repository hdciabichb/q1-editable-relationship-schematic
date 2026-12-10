"""Figure IR: vocabulary, loading, normalisation and validation.

The IR is the single contract between the agent's scientific judgement and the
renderer.  Everything the drawing needs is declared here, and every declaration
that carries a scientific claim must point at a locator in a declared source.

Design rules that differ from a free-form drawing spec:

* membership is declared once, on the group (``groups[].members``); a node never
  carries a second copy of its parent, so the two can never disagree;
* relation direction is semantic, not a rendering switch: ``forward`` means the
  material states from->to, ``reverse`` means it states to->from;
* an edge that claims a mechanism must name its evidence strength, which the
  renderer turns into a line style, so a hypothesis cannot look established.
"""

from __future__ import annotations

import hashlib
import json
import os

IR_VERSION = "1.1"

# Relation vocabulary.  `directed` decides which markers and directions are
# legal; `marker` is what the renderer draws at the semantic target end.
RELATIONS = {
    "activates": {"directed": True, "marker": "arrow", "color": "#0072B2"},
    "inhibits": {"directed": True, "marker": "bar", "color": "#D55E00"},
    "transports": {"directed": True, "marker": "open_arrow", "color": "#56B4E9"},
    "converts": {"directed": True, "marker": "arrow", "color": "#CC79A7"},
    "regulates": {"directed": True, "marker": "open_arrow", "color": "#555555"},
    "binds": {"directed": True, "marker": "dot", "color": "#009E73"},
    "causes": {"directed": True, "marker": "arrow", "color": "#333333"},
    "precedes": {"directed": True, "marker": "open_arrow", "color": "#E69F00"},
    "contains": {"directed": False, "marker": "none", "color": "#BBBBBB"},
    "part_of": {"directed": False, "marker": "none", "color": "#BBBBBB"},
    "associates": {"directed": False, "marker": "none", "color": "#999999"},
}

DIRECTIONS = ("forward", "reverse", "bidirectional", "none")
EVIDENCE = ("established", "proposed", "conflicting")
ROLES = {
    "protein": {"fill": "#E8F1F8", "stroke": "#0072B2"},
    "gene": {"fill": "#FDF1E1", "stroke": "#E69F00"},
    "metabolite": {"fill": "#E7F4EC", "stroke": "#009E73"},
    "complex": {"fill": "#F5EAF5", "stroke": "#CC79A7"},
    "cell": {"fill": "#FFFFFF", "stroke": "#555555"},
    "compartment": {"fill": "#FFFFFF", "stroke": "#BBBBBB"},
    "process": {"fill": "#F1F1F1", "stroke": "#666666"},
    "other": {"fill": "#EEEEEE", "stroke": "#777777"},
}
STATUS_VOCAB = ("success", "partial", "failed", "not_attempted")
UNSUPPORTED_EXPORTS = ("jpg", "jpeg")

RULES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules")

# Fonts that carry CJK glyphs, in preference order.  The SVG declares the first
# name; the Matplotlib backend uses the first name its font manager actually
# knows, because some containers register the same Noto .ttc under SC while
# others register it under JP.
CJK_FONT_CANDIDATES = (
    "Noto Sans CJK SC",
    "Noto Sans CJK JP",
    "Noto Sans CJK TC",
    "Noto Sans CJK HK",
    "Noto Sans SC",
    "Noto Sans TC",
    "Noto Serif CJK SC",
    "Noto Serif SC",
    "Source Han Sans SC",
    "Source Han Sans CN",
    "Source Han Serif SC",
    "Microsoft YaHei",
    "PingFang SC",
    "Hiragino Sans GB",
    "Heiti SC",
    "WenQuanYi Zen Hei",
    "WenQuanYi Micro Hei",
    "SimHei",
    "SimSun",
    "AR PL UMing CN",
    "AR PL KaitiM GB",
    "Arial Unicode MS",
)

# Two common ideographs are enough to tell a CJK-capable face from a Latin-only
# one; checking the real cmap beats guessing from the family name, because the
# same Noto file is registered as "Noto Sans CJK SC", "Noto Sans SC" or
# "Noto Sans JP" depending on the container.
_CJK_PROBE = "\u4e2d\u6587"

_cjk_font_cache: dict = {}


def _font_supports_cjk(path) -> bool:
    try:
        from matplotlib import ft2font

        face = ft2font.FT2Font(path)
        return all(face.get_char_index(ord(ch)) for ch in _CJK_PROBE)
    except Exception:
        return False


def _declared_font_supports_cjk(family: str) -> bool:
    try:
        from matplotlib import font_manager as fm

        path = fm.findfont(fm.FontProperties(family=[family]), fallback_to_default=False)
        return _font_supports_cjk(path)
    except Exception:
        return False


def font_weight_of(family: str):
    """Nominal weight of the face Matplotlib will actually use, if known.

    Some containers ship Noto Sans SC only as a variable font registered at a
    single light weight (100).  The raster backend then draws every label hair
    thin while the SVG (where the browser applies the default 400 instance)
    looks normal -- a preview/source mismatch that is worth correcting.
    """
    try:
        from matplotlib import font_manager as fm

        for face in fm.fontManager.ttflist:
            if face.name == family:
                return int(face.weight) if str(face.weight).isdigit() else None
    except Exception:
        return None
    return None


def pick_cjk_font() -> str | None:
    """First CJK-capable family the local Matplotlib actually has glyphs for.

    Name lists are a guess about the container; glyph coverage is not.  The
    preferred families are tried by name first (cheap), then every registered
    face is probed against the real cmap so a container that ships
    "Noto Sans SC", "SimSun" or "Microsoft YaHei" still gets Chinese labels
    instead of tofu boxes.
    """
    if "value" in _cjk_font_cache:
        return _cjk_font_cache["value"]
    chosen = None
    try:
        from matplotlib import font_manager as fm

        registered = list(fm.fontManager.ttflist)
        names = {f.name for f in registered}
        for cand in CJK_FONT_CANDIDATES:
            if cand in names:
                chosen = cand
                break
        if not chosen:
            by_name = {f.fname: f for f in registered if f.fname}
            pref = [n for n in CJK_FONT_CANDIDATES]
            ordered = sorted(
                by_name.values(),
                key=lambda f: (0 if f.name in pref else 1, f.name),
            )
            for face in ordered:
                if _font_supports_cjk(face.fname):
                    chosen = face.name
                    break
    except Exception:
        chosen = None
    _cjk_font_cache["value"] = chosen
    return chosen


def ensure_cjk_font(ir: dict) -> str | None:
    """Switch the style font to a CJK-capable family when the IR contains CJK.

    The declared family is kept when it really carries Chinese glyphs; otherwise
    the first face Matplotlib can resolve is chosen.  Returns the family in
    effect, or None when the figure has no CJK text to protect.
    """
    if not cjk_texts(ir):
        return None
    declared = str((ir.get("style") or {}).get("font_family") or "")
    if declared and _declared_font_supports_cjk(declared):
        return declared
    chosen = pick_cjk_font()
    if not chosen:
        return None
    ir.setdefault("style", {})["font_family"] = chosen
    return chosen


def _read_bundled(name, fallback):
    try:
        with open(os.path.join(RULES_DIR, name), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return fallback


def reset_vocabulary():
    """Reload the editable vocabulary from rules/relations.json.

    The dictionaries above are the in-code fallback, so the renderer still
    works if the file is absent.  The JSON copy is what other tools can read
    without importing Python, and what a user edits to change the legend.
    Resetting on every build keeps one figure's palette from leaking into the
    next one's.
    """
    data = _read_bundled("relations.json", None)
    if not data:
        return False
    if isinstance(data.get("relations"), dict):
        RELATIONS.clear()
        RELATIONS.update(data["relations"])
    if isinstance(data.get("roles"), dict):
        ROLES.clear()
        ROLES.update(data["roles"])
    return True


reset_vocabulary()


def apply_preset(ir: dict):
    """Apply a named palette / journal preset before normalisation.

    Only fields the IR did not state explicitly are filled, so a case contract
    always wins over a preset.  Returns the names actually applied, which the
    provenance record keeps.
    """
    reset_vocabulary()
    applied = []

    journal = ir.get("journal")
    if journal:
        data = _read_bundled("journals.json", {})
        preset = (data.get("journals") or {}).get(str(journal).strip().lower())
        if not preset:
            raise IRProblem(
                f"unknown journal preset {journal!r}; available: {sorted((data.get('journals') or {}).keys())}"
            )
        canvas = ir.setdefault("canvas", {})
        for key in ("width_mm", "height_mm", "dpi"):
            if key not in canvas and key in (preset.get("canvas") or {}):
                canvas[key] = preset["canvas"][key]
        style = ir.setdefault("style", {})
        for key in ("font_family", "base_font_pt", "min_font_pt", "line_width_pt"):
            if key not in style and key in (preset.get("style") or {}):
                style[key] = preset["style"][key]
        if not ir.get("exports") and preset.get("exports"):
            ir["exports"] = preset["exports"]
        applied.append(f"journal:{journal}")

    palette = (ir.get("style") or {}).get("palette")
    if palette:
        data = _read_bundled("palettes.json", {})
        spec = (data.get("palettes") or {}).get(str(palette).strip().lower())
        if not spec:
            raise IRProblem(f"unknown palette {palette!r}; available: {sorted((data.get('palettes') or {}).keys())}")
        for rel, colour in (spec.get("relations") or {}).items():
            if rel in RELATIONS:
                RELATIONS[rel]["color"] = colour
        for role, colours in (spec.get("roles") or {}).items():
            if role in ROLES:
                ROLES[role].update(colours)
        applied.append(f"palette:{palette}")

    return applied


class IRProblem(Exception):
    """Raised when the IR cannot be normalised at all (no panels, no canvas)."""


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def load_ir(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        try:
            return json.load(fh)
        except json.JSONDecodeError as exc:
            raise IRProblem(f"{path} is not valid JSON: {exc}") from exc


def canvas_of(ir: dict) -> dict:
    canvas = dict(ir.get("canvas") or {})
    canvas.setdefault("width_mm", 180.0)
    canvas.setdefault("height_mm", 110.0)
    canvas.setdefault("dpi", 300)
    canvas.setdefault("background", "#FFFFFF")
    canvas["width_mm"] = float(canvas["width_mm"])
    canvas["height_mm"] = float(canvas["height_mm"])
    canvas["dpi"] = int(canvas["dpi"])
    return canvas


def style_of(ir: dict) -> dict:
    style = dict(ir.get("style") or {})
    style.setdefault("font_family", "DejaVu Sans")
    style.setdefault("base_font_pt", 8.0)
    style.setdefault("min_font_pt", 5.0)
    style.setdefault("line_width_pt", 0.6)
    style.setdefault("color_space", "RGB")
    style.setdefault("title_pt", 9.5)
    style.setdefault("legend_pt", 6.5)
    style.setdefault("band_pt", 7.0)
    for key in ("base_font_pt", "min_font_pt", "line_width_pt", "title_pt", "legend_pt", "band_pt"):
        style[key] = float(style[key])
    return style


def cjk_texts(ir: dict) -> list[str]:
    """Every user-visible string in the IR that could carry CJK glyphs."""
    texts = [str(ir.get("title") or "")]
    for panel in _panels(ir):
        for node in panel.get("nodes") or []:
            texts.append(str(node.get("label") or node.get("id") or ""))
        for edge in panel.get("edges") or []:
            texts.append(str(edge.get("label") or ""))
        for group in panel.get("groups") or []:
            texts.append(str(group.get("label") or ""))
        data = panel.get("data") or {}
        texts.append(str(data.get("x_label") or ""))
        texts.append(str(data.get("y_label") or ""))
        for ser in data.get("series") or []:
            texts.append(str(ser.get("name") or ""))
    return [t for t in texts if t and any("\u4e00" <= ch <= "\u9fff" for ch in t)]


def export_targets(ir: dict) -> list[dict]:
    """Requested deliverables, normalised and de-duplicated (order preserved).

    When the IR declares no `exports`, the default set follows the canvas DPI
    instead of a hard-coded 300, so the raster writer and the export checker
    can never disagree about the pixel count.
    """
    raw = ir.get("exports")
    if not raw:
        raw = [
            {"format": "svg"},
            {"format": "png", "dpi": canvas_of(ir)["dpi"]},
            {"format": "pdf"},
        ]
    out, seen = [], set()
    for item in raw:
        if isinstance(item, str):
            item = {"format": item}
        fmt = str(item.get("format", "")).strip().lower().lstrip(".")
        if not fmt or fmt in seen:
            continue
        seen.add(fmt)
        entry = {"format": fmt}
        if fmt in ("png", "tiff", "jpg", "jpeg"):
            entry["dpi"] = int(item.get("dpi") or canvas_of(ir)["dpi"])
        out.append(entry)
    return out


def _panels(ir: dict) -> list[dict]:
    panels = ir.get("panels")
    if panels:
        need_label = any(p.get("label") for p in panels)
        out = []
        for idx, panel in enumerate(panels):
            p = dict(panel)
            p.setdefault("id", f"p{idx + 1}")
            if need_label:
                p.setdefault("label", chr(ord("a") + idx))
            p.setdefault("nodes", [])
            p.setdefault("edges", [])
            p.setdefault("groups", [])
            out.append(p)
        return out
    return [
        {
            "id": "p1",
            "label": "",
            "nodes": ir.get("nodes") or [],
            "edges": ir.get("edges") or [],
            "groups": ir.get("groups") or [],
            "legend": ir.get("legend") or {},
            "data": ir.get("data"),
        }
    ]


def group_membership(panel: dict) -> tuple[dict, list[str]]:
    """Map node_id -> group_id from groups[].members, plus problems found."""
    owner, problems = {}, []
    for group in panel.get("groups", []):
        gid = group.get("id")
        for member in group.get("members", []):
            if member in owner:
                problems.append(
                    f"node {member} is listed in both group '{owner[member]}' and '{gid}'"
                )
                continue
            owner[member] = gid
    return owner, problems


def validate(ir: dict, check_sources: bool = True) -> dict:
    """Return {"ok": bool, "errors": [...], "warnings": [...], "stats": {...}}."""
    errors: list[str] = []
    warnings: list[str] = []

    if not ir.get("case_id"):
        errors.append("case_id is required (copy it from /input/case.json)")
    if not ir.get("title"):
        warnings.append("title is empty; the figure will have no title band")

    canvas = canvas_of(ir)
    if canvas["width_mm"] < 20 or canvas["height_mm"] < 20:
        errors.append("canvas smaller than 20 mm on a side is not printable")

    style = style_of(ir)
    if style["base_font_pt"] < style["min_font_pt"]:
        errors.append("base_font_pt is below min_font_pt")
    if style["color_space"] not in ("RGB", "CMYK", "GRAY", "L"):
        errors.append(f"unsupported color_space {style['color_space']!r}")
    if str(style["color_space"]).upper() == "CMYK":
        warnings.append(
            "CMYK is only storable in TIFF/PDF; the PNG stays RGB and the export report says so"
        )

    sources = ir.get("sources") or []
    source_ids = set()
    for src in sources:
        sid = src.get("id")
        if not sid:
            errors.append("a declared source has no id")
            continue
        if sid in source_ids:
            errors.append(f"duplicate source id {sid!r}")
        source_ids.add(sid)
        path = src.get("path")
        if path and check_sources and not os.path.exists(path):
            warnings.append(f"source {sid!r} path not found on disk: {path}")

    for target in export_targets(ir):
        fmt = target["format"]
        if fmt in UNSUPPORTED_EXPORTS:
            warnings.append(
                f"export {fmt!r} is requested but this skill has no {fmt} writer; "
                "it will be reported as missing rather than faked"
            )
        elif fmt not in ("svg", "png", "pdf"):
            warnings.append(f"unknown export format {fmt!r} is ignored")

    total_nodes = 0
    for panel in _panels(ir):
        pid = panel.get("id", "p1")
        nodes = panel.get("nodes") or []
        edges = panel.get("edges") or []
        groups = panel.get("groups") or []
        total_nodes += len(nodes)
        node_ids = [n.get("id") for n in nodes]
        seen = set()
        for nid in node_ids:
            if not nid:
                errors.append(f"[{pid}] a node has no id")
            elif nid in seen:
                errors.append(f"[{pid}] duplicate node id {nid!r}")
            else:
                seen.add(nid)

        for node in nodes:
            nid = node.get("id", "?")
            if not node.get("label"):
                warnings.append(f"[{pid}] node {nid!r} has no label; using its id")
            if node.get("role") and node["role"] not in ROLES:
                warnings.append(f"[{pid}] node {nid!r} role {node['role']!r} unknown; drawn as 'other'")
            if node.get("value") is not None and not node.get("unit"):
                warnings.append(f"[{pid}] node {nid!r} has a value but no unit")
            if not node.get("locator"):
                errors.append(f"[{pid}] node {nid!r} has no locator; every drawn entity needs a source position")
            if node.get("source") and node["source"] not in source_ids:
                errors.append(f"[{pid}] node {nid!r} cites undeclared source {node['source']!r}")

        group_ids = set()
        for group in groups:
            gid = group.get("id")
            if not gid:
                errors.append(f"[{pid}] a group has no id")
                continue
            if gid in group_ids:
                errors.append(f"[{pid}] duplicate group id {gid!r}")
            group_ids.add(gid)

        owner, problems = group_membership(panel)
        errors.extend(f"[{pid}] {p}" for p in problems)
        for member in owner:
            if member not in seen:
                errors.append(f"[{pid}] group member {member!r} is not a declared node")

        for group in groups:
            parent = group.get("parent")
            if parent and parent not in group_ids:
                errors.append(f"[{pid}] group {group.get('id')!r} has unknown parent {parent!r}")

        # containment cycles
        parent_of = {g.get("id"): g.get("parent") for g in groups if g.get("id")}
        for gid in parent_of:
            seen_chain, cur = set(), gid
            while cur:
                if cur in seen_chain:
                    errors.append(f"[{pid}] group containment cycle at {gid!r}")
                    break
                seen_chain.add(cur)
                cur = parent_of.get(cur)

        edge_ids = set()
        for edge in edges:
            eid = edge.get("id") or f"{edge.get('from')}->{edge.get('to')}"
            if eid in edge_ids:
                errors.append(f"[{pid}] duplicate edge id {eid!r}")
            edge_ids.add(eid)
            rel = edge.get("rel")
            if rel not in RELATIONS:
                errors.append(f"[{pid}] edge {eid!r} relation {rel!r} is outside the vocabulary")
            if edge.get("from") not in seen or edge.get("to") not in seen:
                errors.append(f"[{pid}] edge {eid!r} references an undeclared endpoint")
            direction = edge.get("direction", "forward")
            if direction not in DIRECTIONS:
                errors.append(f"[{pid}] edge {eid!r} direction {direction!r} is invalid")
            elif rel in RELATIONS:
                directed = RELATIONS[rel]["directed"]
                if direction == "none" and directed:
                    warnings.append(f"[{pid}] edge {eid!r} states {rel} but is drawn undirected")
                if direction in ("forward", "reverse", "bidirectional") and not directed:
                    errors.append(
                        f"[{pid}] edge {eid!r} is a {rel} relation and cannot be directional"
                    )
            if edge.get("evidence", "established") not in EVIDENCE:
                errors.append(f"[{pid}] edge {eid!r} evidence {edge.get('evidence')!r} is invalid")
            if not edge.get("locator"):
                errors.append(f"[{pid}] edge {eid!r} has no locator; every drawn relation needs a source position")
            if edge.get("source") and edge["source"] not in source_ids:
                errors.append(f"[{pid}] edge {eid!r} cites undeclared source {edge['source']!r}")
            if edge.get("from") == edge.get("to"):
                warnings.append(f"[{pid}] edge {eid!r} is a self-loop and will be skipped")

        if not nodes and not panel.get("data"):
            errors.append(f"[{pid}] panel has no nodes and no data block; nothing can be drawn")

    if total_nodes == 0 and not any(p.get("data") for p in _panels(ir)):
        errors.append("no nodes and no data panel: there is nothing to draw")

    stats = {
        "panels": len(_panels(ir)),
        "nodes": total_nodes,
        "groups": sum(len(p.get("groups") or []) for p in _panels(ir)),
        "edges": sum(len(p.get("edges") or []) for p in _panels(ir)),
        "sources": len(sources),
        "exports": [t["format"] for t in export_targets(ir)],
    }
    return {"ok": not errors, "errors": errors, "warnings": warnings, "stats": stats}


def normalise(ir: dict) -> dict:
    """Fill defaults in place so downstream code never re-checks presence."""
    ir.setdefault("ir_version", IR_VERSION)
    ir["canvas"] = canvas_of(ir)
    ir["style"] = style_of(ir)
    ir["_panels"] = _panels(ir)
    for panel in ir["_panels"]:
        for node in panel.get("nodes") or []:
            node.setdefault("role", "other")
            node.setdefault("label", node.get("id", ""))
            node.setdefault("shape", "box")
        for edge in panel.get("edges") or []:
            edge.setdefault("direction", "forward")
            edge.setdefault("evidence", "established")
            edge.setdefault("key", edge.get("id") or f"{edge.get('from')}->{edge.get('to')}")
    ir["_sources"] = {s.get("id"): s for s in (ir.get("sources") or []) if s.get("id")}
    return ir


def apply_status_gate(status: str, validation: dict, export_report: dict, lint: dict) -> str:
    """Never report `success` while a check has failed."""
    if status == "failed":
        return "failed"
    blocking = []
    if not validation.get("ok"):
        blocking.append("validation")
    if export_report.get("overall") != "pass":
        blocking.append("export")
    if lint.get("errors"):
        blocking.append("geometry")
    if blocking:
        return "partial"
    return "success" if status != "not_attempted" else "not_attempted"
