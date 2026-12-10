"""Export inspection: does the delivered file actually meet the brief?

Each requested format is inspected on its own terms instead of being trusted:

* SVG -- physical size in mm, viewBox, named layers, live text, provenance links,
  minimum font size;
* PNG -- exact pixel count implied by mm + dpi, DPI metadata, colour mode, and a
  blank-canvas test (a white page with the right size is still a missing figure);
* PDF -- MediaBox in mm, embedded font programmes, and a count of text-showing
  operators (a PDF whose glyphs were flattened into paths has no text layer);
* TIFF -- pixel count, DPI metadata, colour mode (the only raster that can
  actually store CMYK);
* EPS -- PostScript header, %%BoundingBox size, embedded font resources.

A format the skill cannot write (JPG) is reported missing, never faked.
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
import zlib

MM_PER_INCH = 25.4
SVG_NS = "{http://www.w3.org/2000/svg}"


def _tol(actual, expected, rel=0.004, floor=0.25):
    return abs(actual - expected) <= max(floor, abs(expected) * rel)


def check_svg(path, canvas, style):
    failures, details = [], {}
    if not os.path.exists(path):
        return {"ok": False, "failures": ["file missing"], "details": {}}
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        return {"ok": False, "failures": [f"not well-formed XML: {exc}"], "details": {}}

    width_attr = root.get("width", "")
    height_attr = root.get("height", "")
    details["declared_size"] = [width_attr, height_attr]
    w_mm = _mm_of(width_attr)
    h_mm = _mm_of(height_attr)
    if w_mm is None or not _tol(w_mm, canvas["width_mm"]):
        failures.append(f"width {width_attr!r} is not the requested {canvas['width_mm']} mm")
    if h_mm is None or not _tol(h_mm, canvas["height_mm"]):
        failures.append(f"height {height_attr!r} is not the requested {canvas['height_mm']} mm")

    view = root.get("viewBox")
    details["viewBox"] = view
    if not view:
        failures.append("viewBox is missing; the file cannot scale predictably")
    else:
        nums = [float(x) for x in re.split(r"[,\s]+", view.strip()) if x]
        if len(nums) == 4 and not (_tol(nums[2], canvas["width_mm"], floor=0.5) and _tol(nums[3], canvas["height_mm"], floor=0.5)):
            failures.append(f"viewBox {view!r} does not match the canvas in user units")

    layers = [el.get("{http://www.inkscape.org/namespaces/inkscape}label") for el in root.iter()]
    layers = [l for l in layers if l]
    details["layers"] = layers
    if len(layers) < 3:
        failures.append(f"only {len(layers)} named layer(s); an editable figure needs at least three")

    texts = [el for el in root.iter() if el.tag == SVG_NS + "text"]
    details["text_elements"] = len(texts)
    if not texts:
        failures.append("no live <text> elements; labels were outlined and are no longer editable")

    min_size = None
    for el in texts:
        try:
            size = float(el.get("font-size", "0"))
        except ValueError:
            continue
        min_size = size if min_size is None else min(min_size, size)
    details["min_font_pt"] = min_size
    if min_size is not None and min_size < style["min_font_pt"] - 1e-6:
        failures.append(f"smallest label is {min_size:.1f} pt, below the {style['min_font_pt']} pt floor")

    bound = [el for el in root.iter() if el.get("data-source-locator")]
    details["source_bound_elements"] = len(bound)
    if not bound:
        failures.append("no element carries data-source-locator; the picture is not traceable")

    return {"ok": not failures, "failures": failures, "details": details}


def _mm_of(value):
    if not value:
        return None
    m = re.match(r"\s*(-?[\d.]+)\s*(mm|cm|in|pt|px)?\s*$", value)
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2) or "px"
    if unit == "mm":
        return num
    if unit == "cm":
        return num * 10.0
    if unit == "in":
        return num * MM_PER_INCH
    if unit == "pt":
        return num * MM_PER_INCH / 72.0
    return num * MM_PER_INCH / 96.0


def check_png(path, canvas, dpi, color_space="RGB"):
    failures, details = [], {}
    if not os.path.exists(path):
        return {"ok": False, "failures": ["file missing"], "details": {}}
    try:
        from PIL import Image
    except Exception as exc:  # pragma: no cover
        return {"ok": False, "failures": [f"Pillow unavailable: {exc}"], "details": {}}

    try:
        img = Image.open(path)
    except Exception as exc:
        return {"ok": False, "failures": [f"the PNG cannot be opened: {exc}"], "details": {}}

    with img:
        details["pixels"] = list(img.size)
        details["mode"] = img.mode
        info_dpi = img.info.get("dpi")
        details["dpi_metadata"] = list(info_dpi) if info_dpi else None
        want = (
            int(round(canvas["width_mm"] / MM_PER_INCH * dpi)),
            int(round(canvas["height_mm"] / MM_PER_INCH * dpi)),
        )
        if tuple(img.size) != want:
            failures.append(f"pixels {img.size} but the brief implies {want} at {dpi} dpi")
        if not info_dpi:
            failures.append("no DPI metadata")
        elif not (_tol(info_dpi[0], dpi, rel=0.01, floor=1.0)):
            failures.append(f"DPI metadata is {info_dpi[0]:.1f}, expected {dpi}")
        want_mode = {"RGB": "RGB", "L": "L", "GRAY": "L", "CMYK": "CMYK"}.get(
            str(color_space).upper(), "RGB"
        )
        if want_mode == "CMYK":
            want_mode = "RGB"
            details["color_space_note"] = "PNG has no CMYK encoding; RGB is the only valid raster here"
        if img.mode != want_mode:
            failures.append(f"colour mode {img.mode}, expected {want_mode}")

        grey = img.convert("L")
        hist = grey.histogram()
        total = float(sum(hist)) or 1.0
        ink = 1.0 - (hist[-1] / total)
        details["ink_ratio"] = round(ink, 4)
        if ink < 0.002:
            failures.append("the canvas looks blank (less than 0.2% non-white pixels)")

    return {"ok": not failures, "failures": failures, "details": details}


def check_pdf(path, canvas):
    failures, details = [], {}
    if not os.path.exists(path):
        return {"ok": False, "failures": ["file missing"], "details": {}}
    with open(path, "rb") as fh:
        raw = fh.read()
    details["bytes"] = len(raw)

    m = re.search(rb"/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", raw)
    if not m:
        failures.append("no /MediaBox found; the page size cannot be verified")
    else:
        x0, y0, x1, y1 = (float(m.group(i)) for i in range(1, 5))
        w_mm = (x1 - x0) * MM_PER_INCH / 72.0
        h_mm = (y1 - y0) * MM_PER_INCH / 72.0
        details["page_mm"] = [round(w_mm, 2), round(h_mm, 2)]
        if not _tol(w_mm, canvas["width_mm"], floor=0.4) or not _tol(h_mm, canvas["height_mm"], floor=0.4):
            failures.append(
                f"page is {w_mm:.1f} x {h_mm:.1f} mm, expected {canvas['width_mm']} x {canvas['height_mm']} mm"
            )

    fonts = len(re.findall(rb"/FontFile2?\b", raw))
    details["embedded_fonts"] = fonts
    if fonts == 0:
        failures.append("no embedded font programme; the PDF depends on system fonts")

    text_ops = 0
    for chunk in re.findall(rb"stream\r?\n(.*?)endstream", raw, flags=re.S):
        try:
            data = zlib.decompress(chunk.strip(b"\r\n"))
        except zlib.error:
            continue
        text_ops += len(re.findall(rb"\bTj\b|\bTJ\b", data))
    details["text_operators"] = text_ops
    if text_ops == 0:
        failures.append("no text-showing operators; the PDF has no selectable text layer")

    return {"ok": not failures, "failures": failures, "details": details}


def check_tiff(path, canvas, dpi, color_space="RGB"):
    failures, details = [], {}
    if not os.path.exists(path):
        return {"ok": False, "failures": ["file missing"], "details": {}}
    try:
        from PIL import Image
    except Exception as exc:  # pragma: no cover
        return {"ok": False, "failures": [f"Pillow unavailable: {exc}"], "details": {}}
    try:
        img = Image.open(path)
    except Exception as exc:
        return {"ok": False, "failures": [f"the TIFF cannot be opened: {exc}"], "details": {}}

    with img:
        details["pixels"] = list(img.size)
        details["mode"] = img.mode
        want = (
            int(round(canvas["width_mm"] / MM_PER_INCH * dpi)),
            int(round(canvas["height_mm"] / MM_PER_INCH * dpi)),
        )
        if tuple(img.size) != want:
            failures.append(f"pixels {img.size} but the brief implies {want} at {dpi} dpi")
        info_dpi = img.info.get("dpi")
        try:
            dpi_vals = [float(x) for x in info_dpi] if info_dpi else None
        except (TypeError, ValueError):
            dpi_vals = None
        details["dpi_metadata"] = dpi_vals
        if not info_dpi:
            failures.append("no DPI metadata")
        elif not _tol(dpi_vals[0], dpi, rel=0.01, floor=1.0):
            failures.append(f"DPI metadata is {dpi_vals[0]:.1f}, expected {dpi}")
        want_mode = {"RGB": "RGB", "L": "L", "GRAY": "L", "CMYK": "CMYK"}.get(
            str(color_space).upper(), "RGB"
        )
        if img.mode != want_mode:
            failures.append(f"colour mode {img.mode}, expected {want_mode}")

        grey = img.convert("L")
        hist = grey.histogram()
        total = float(sum(hist)) or 1.0
        ink = 1.0 - (hist[-1] / total)
        details["ink_ratio"] = round(ink, 4)
        if ink < 0.002:
            failures.append("the canvas looks blank (less than 0.2% non-white pixels)")

    return {"ok": not failures, "failures": failures, "details": details}


def check_eps(path, canvas):
    failures, details = [], {}
    if not os.path.exists(path):
        return {"ok": False, "failures": ["file missing"], "details": {}}
    with open(path, "rb") as fh:
        raw = fh.read()
    details["bytes"] = len(raw)
    if not raw.startswith(b"%!PS-Adobe"):
        failures.append("the file is not a PostScript document")
    m = re.search(rb"%%BoundingBox:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", raw)
    if not m:
        failures.append("no %%BoundingBox; the page size cannot be verified")
    else:
        x0, y0, x1, y1 = (float(m.group(i)) for i in range(1, 5))
        details["bbox_pt"] = [x0, y0, x1, y1]
        w_mm = (x1 - x0) * MM_PER_INCH / 72.0
        h_mm = (y1 - y0) * MM_PER_INCH / 72.0
        details["page_mm"] = [round(w_mm, 2), round(h_mm, 2)]
        if not _tol(w_mm, canvas["width_mm"], floor=0.4) or not _tol(h_mm, canvas["height_mm"], floor=0.4):
            failures.append(
                f"page is {w_mm:.1f} x {h_mm:.1f} mm, expected {canvas['width_mm']} x {canvas['height_mm']} mm"
            )
    fonts = len(re.findall(rb"/FontType|%%BeginResource.*?font", raw, flags=re.S))
    details["font_resources"] = fonts
    if fonts == 0:
        failures.append("no embedded font resources; the EPS depends on system fonts")
    return {"ok": not failures, "failures": failures, "details": details}


def run(ir, artifacts, out_dir):
    canvas = ir["canvas"]
    style = ir["style"]
    targets = ir["_exports"]
    per_format = {}
    for target in targets:
        fmt = target["format"]
        if fmt == "svg":
            res = check_svg(artifacts.get("svg", {}).get("path", ""), canvas, style)
        elif fmt == "png":
            res = check_png(
                artifacts.get("png", {}).get("path", ""),
                canvas,
                target.get("dpi", canvas["dpi"]),
                style.get("color_space", "RGB"),
            )
        elif fmt == "pdf":
            res = check_pdf(artifacts.get("pdf", {}).get("path", ""), canvas)
        elif fmt == "tiff":
            res = check_tiff(
                artifacts.get("tiff", {}).get("path", ""),
                canvas,
                target.get("dpi", canvas["dpi"]),
                style.get("color_space", "RGB"),
            )
        elif fmt == "eps":
            res = check_eps(artifacts.get("eps", {}).get("path", ""), canvas)
        else:
            res = {
                "ok": False,
                "failures": [f"format {fmt!r} is not supported by this skill"],
                "details": {},
            }
        per_format[fmt] = {
            "requested": True,
            "status": "pass" if res["ok"] else "fail",
            "failures": res["failures"],
            "details": res["details"],
        }

    overall = "pass" if per_format and all(v["status"] == "pass" for v in per_format.values()) else "fail"
    return {"overall": overall, "formats": per_format, "format_count": len(per_format)}
