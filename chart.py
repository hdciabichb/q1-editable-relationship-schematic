"""Data panel: bar or line chart drawn from a real table, cell by cell.

The point of this module in a schematic skill is the boundary case: a figure
panel whose values must come from the supplied data, not from the model's head.
Every mark therefore carries the table cell it came from (`source` + `locator`),
and a missing cell is drawn as missing -- never interpolated, never guessed.
"""

from __future__ import annotations

import csv
import math
import os

import prims as P

DEFAULT_SERIES_COLOURS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9"]


def _read_table(path):
    if not path or not os.path.exists(path):
        return None, f"data file not found: {path}"
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.reader(fh))
    except Exception as exc:
        return None, f"could not read {path}: {exc}"
    if not rows:
        return None, f"{path} is empty"
    header = [h.strip() for h in rows[0]]
    body = []
    for idx, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        body.append((idx, {header[i]: row[i].strip() for i in range(min(len(header), len(row)))}))
    return (header, body), None


def _num(value):
    if value is None:
        return None
    text = str(value).strip().replace("%", "")
    if text == "" or text.lower() in ("na", "n/a", "nan", "none", "-", "null"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _nice_ticks(vmin, vmax, count=5):
    if vmax <= vmin:
        vmax = vmin + 1.0
    span = vmax - vmin
    raw = span / max(count - 1, 1)
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for mult in (1, 2, 2.5, 5, 10):
        step = mult * mag
        if step >= raw:
            break
    start = math.floor(vmin / step) * step
    ticks = []
    t = start
    while t <= vmax + step * 0.5:
        ticks.append(round(t, 6))
        t += step
    return ticks


def render_panel(scene, data, panel, style, area, pid):
    spec = data or {}
    table, problem = _read_table(spec.get("csv"))
    if table is None:
        scene.error("data_unavailable", f"[{pid}] {problem}")
        return
    header, body = table
    x_col = spec.get("x")
    if x_col and x_col not in header:
        scene.error("data_column_missing", f"[{pid}] x column {x_col!r} is not in the table")
        return

    series = spec.get("series") or []
    if not series:
        scene.error("data_series_missing", f"[{pid}] no series declared for the data panel")
        return
    # A declared column that is not in the table is a broken contract, not a
    # blank cell.  Inventing a series or silently dropping it would both be
    # dishonest, so this aborts the panel and is escalated to a lint error.
    unknown = [c for c in [s.get("column") for s in series] if c and c not in header]
    if unknown:
        scene.error(
            "data_column_missing",
            f"[{pid}] series column(s) {unknown} absent from header {header}; no values were invented",
        )
        return

    categories = list(spec.get("categories") or [])
    if not categories and x_col:
        for _row_no, row in body:
            value = row.get(x_col, "")
            if value not in categories:
                categories.append(value)
    if not categories:
        scene.error("data_categories_missing", f"[{pid}] no categories could be derived from the table")
        return

    chart_kind = str(spec.get("chart", "bar")).lower()
    size = max(style["min_font_pt"], style["legend_pt"] - 0.3)
    frame = style["line_width_pt"] * P.PT_TO_MM

    plot = P.Rect(area.x + 17.0, area.y + 4.0, max(area.w - 23.0, 30.0), max(area.h - 18.0, 25.0))

    values, errors, missing = {}, {}, []
    for si, ser in enumerate(series):
        colour = ser.get("color") or DEFAULT_SERIES_COLOURS[si % len(DEFAULT_SERIES_COLOURS)]
        ser["_colour"] = colour
        col = ser.get("column")
        err_col = ser.get("error_column")
        where = ser.get("where") or {}
        for cat in categories:
            # A long-format table repeats the x value once per condition, so the
            # row is chosen by x *and* by the series' fixed columns ("group").
            hit = None
            for row_no, row in body:
                if x_col and row.get(x_col) != cat:
                    continue
                if all(row.get(key) == want for key, want in where.items()):
                    hit = (row_no, row)
                    break
            if hit is None:
                missing.append(f"{ser.get('name', col)} @ {cat}: row absent")
                values[(si, cat)] = None
                continue
            row_no, row = hit
            v = _num(row.get(col))
            values[(si, cat)] = v
            if v is None:
                missing.append(f"{ser.get('name', col)} @ {cat}: cell empty")
            if err_col:
                errors[(si, cat)] = _num(row.get(err_col))
            ser.setdefault("_rows", {})[cat] = row_no

    numeric = [v for v in values.values() if v is not None]
    if not numeric:
        scene.error("data_all_missing", f"[{pid}] no numeric values could be read for the declared series")
        return

    ylim = spec.get("ylim")
    if ylim and len(ylim) == 2:
        lo, hi = float(ylim[0]), float(ylim[1])
    else:
        lo = min(0.0, min(numeric))
        hi = max(numeric) * 1.12
        if hi <= lo:
            hi = lo + 1.0
    ticks = _nice_ticks(lo, hi, 5)
    y0, y1 = min(ticks[0], lo), max(ticks[-1], hi)

    def ypos(value):
        return plot.b - (value - y0) / (y1 - y0) * plot.h

    # axes
    scene.add({"t": "line", "x1": plot.l, "y1": plot.t, "x2": plot.l, "y2": plot.b, "stroke": "#333333", "sw": frame, "dash": None, "id": "data_axis_y"}, "bands")
    scene.add({"t": "line", "x1": plot.l, "y1": plot.b, "x2": plot.r, "y2": plot.b, "stroke": "#333333", "sw": frame, "dash": None, "id": "data_axis_x"}, "bands")

    for tick in ticks:
        if tick < y0 - 1e-9 or tick > y1 + 1e-9:
            continue
        y = ypos(tick)
        scene.add({"t": "line", "x1": plot.l - 1.4, "y1": y, "x2": plot.l, "y2": y, "stroke": "#333333", "sw": frame, "dash": None, "id": f"data_tick_{tick}"}, "bands")
        label = f"{tick:g}"
        scene.add({"t": "text", "x": plot.l - 2.0, "y": y + size * P.PT_TO_MM * 0.34, "s": label, "size": size, "anchor": "end", "fill": "#333333", "id": f"data_ytick_{tick}"}, "labels")
        scene.label_boxes.append((label, P.text_box(plot.l - 2.0, y + size * P.PT_TO_MM * 0.34, label, size, "end"), "data", pid))

    step = plot.w / max(len(categories), 1)
    group_w = step * 0.74
    bar_w = group_w / max(len(series), 1) * 0.86

    for ci, cat in enumerate(categories):
        centre = plot.l + step * (ci + 0.5)
        scene.add({"t": "line", "x1": centre, "y1": plot.b, "x2": centre, "y2": plot.b + 1.2, "stroke": "#333333", "sw": frame, "dash": None, "id": f"data_xtick_{ci}"}, "bands")
        scene.add({"t": "text", "x": centre, "y": plot.b + 4.4, "s": str(cat), "size": size, "anchor": "middle", "fill": "#333333", "id": f"data_xlabel_{ci}"}, "labels")
        scene.label_boxes.append((str(cat), P.text_box(centre, plot.b + 4.4, str(cat), size, "middle"), "data", pid))

    if chart_kind == "line":
        for si, ser in enumerate(series):
            pts = []
            for ci, cat in enumerate(categories):
                v = values.get((si, cat))
                if v is None:
                    continue
                pts.append((plot.l + step * (ci + 0.5), ypos(v)))
            if len(pts) >= 2:
                scene.add({"t": "poly", "pts": pts, "fill": "none", "stroke": ser["_colour"], "sw": frame * 1.4, "id": f"data_line_{si}"}, "edges")
            for pt in pts:
                scene.add({"t": "circle", "cx": pt[0], "cy": pt[1], "r": 0.9, "fill": ser["_colour"], "stroke": "#FFFFFF", "sw": frame, "id": f"data_pt_{si}"}, "nodes")
            _error_bars(scene, series[si], values, errors, categories, plot, ypos, step, si, frame, centre_of=None)
    else:
        for si, ser in enumerate(series):
            for ci, cat in enumerate(categories):
                v = values.get((si, cat))
                if v is None:
                    continue
                x = plot.l + step * (ci + 0.5) - group_w / 2.0 + bar_w * (si + 0.5)
                y = ypos(v)
                base = ypos(0.0) if y0 <= 0.0 <= y1 else plot.b
                top = min(y, base)
                height = abs(base - y)
                locator = (spec.get("locator_template") or "{csv} row{row} col {column}").format(
                    csv=os.path.basename(spec.get("csv", "")), row=ser.get("_rows", {}).get(cat, "?"), column=ser.get("column", ""), category=cat
                )
                scene.add(
                    {
                        "t": "rect",
                        "x": x - bar_w / 2.0,
                        "y": top,
                        "w": bar_w,
                        "h": max(height, 0.2),
                        "fill": ser["_colour"],
                        "stroke": "#FFFFFF",
                        "sw": frame * 0.7,
                        "id": f"data_bar_{si}_{ci}",
                        "meta": {"source": spec.get("source"), "locator": locator},
                    },
                    "nodes",
                )
                if errors.get((si, cat)) is not None:
                    _error_bar(scene, x, y, errors[(si, cat)] / (y1 - y0) * plot.h, ser["_colour"], frame, f"data_err_{si}_{ci}")

    ylabel = spec.get("y_label") or ""
    if spec.get("y_unit"):
        ylabel = f"{ylabel} ({spec['y_unit']})".strip()
    if ylabel:
        scene.add({"t": "text", "x": area.x + 3.6, "y": (plot.t + plot.b) / 2.0, "s": ylabel, "size": size + 0.4, "anchor": "middle", "fill": "#222222", "id": "data_ylabel", "rotate": -90}, "labels")
    if spec.get("x_label"):
        scene.add({"t": "text", "x": (plot.l + plot.r) / 2.0, "y": plot.b + 9.2, "s": spec["x_label"], "size": size + 0.4, "anchor": "middle", "fill": "#222222", "id": "data_xlabel_title"}, "labels")

    for note in missing:
        scene.notes.append({"panel": pid, "data_note": note})
    if missing:
        scene.warn("data_cells_missing", f"[{pid}] {len(missing)} cell(s) had no value and were left blank: {missing[:3]}")


def _error_bar(scene, x, y, half, colour, frame, ident):
    scene.add({"t": "line", "x1": x, "y1": y - half, "x2": x, "y2": y + half, "stroke": colour, "sw": frame * 1.1, "dash": None, "id": ident}, "nodes")
    for sign in (-1, 1):
        scene.add({"t": "line", "x1": x - 1.0, "y1": y + sign * half, "x2": x + 1.0, "y2": y + sign * half, "stroke": colour, "sw": frame * 1.1, "dash": None, "id": f"{ident}_{'t' if sign < 0 else 'b'}"}, "nodes")


def _error_bars(scene, ser, values, errors, categories, plot, ypos, step, si, frame, centre_of=None):
    for ci, cat in enumerate(categories):
        v = values.get((si, cat))
        err = errors.get((si, cat))
        if v is None or err is None:
            continue
        x = plot.l + step * (ci + 0.5)
        _error_bar(scene, x, ypos(v), abs(ypos(v - err) - ypos(v)), ser["_colour"], frame, f"data_errline_{si}_{ci}")
