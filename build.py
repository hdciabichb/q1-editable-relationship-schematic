"""One-command pipeline: validate -> layout -> render -> inspect -> result.json.

    python build.py --ir figure_ir.json --input /input --out /app/output

The order matters as much as the steps.  Geometry is linted *before* the files
are written, and the export report is produced by reading the written files back
from disk -- never from what the renderer believed it did.  The final status is
gated on both, so `success` cannot be asserted over a failed check.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import sys

import check
import ir as irmod
import layout as layoutmod
import prims as P
import raster_out
import svg_out

SKILL_NAME = "schematic-loom"
SKILL_VERSION = "1.3.0"


def _now():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json(path, payload):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")


def _merge_contract(payload, contract):
    """Copy the case contract into a payload without ever crashing on its type.

    The platform's `output_contract` is a dict in the published examples, but a
    list or string must not be able to destroy an otherwise finished run: the
    whole contract is preserved verbatim either way, under its own key when it
    is not a dict of fields.
    """
    if isinstance(contract, dict):
        payload.update(contract)
    else:
        payload["output_contract"] = contract
    return payload


FILENAME_RE = re.compile(
    r"(?<![A-Za-z0-9_.\-])[A-Za-z0-9_.\-]{1,80}\.(svg|png|pdf|tiff|eps|jpg|jpeg)(?![A-Za-z0-9_.\-])",
    re.I,
)


def _contract_filenames(contract):
    """Collect target filenames stated anywhere in the case contract.

    A contract that names deliverables ("figure03.svg", {"file": "fig2.png"})
    is honoured per format (first occurrence wins); the figure is then written
    under the exact name the contract asks for instead of the default figure.*.
    Paths are flattened to basenames so the output directory stays flat.
    """
    wanted = {}
    seen = []

    def walk(node):
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str):
            for m in FILENAME_RE.finditer(node):
                raw = m.group(0).strip()
                name = os.path.basename(raw)
                fmt = m.group(1).lower()
                if fmt in ("jpg", "jpeg"):
                    continue  # never written; the export report says so
                seen.append((fmt, name))
                wanted.setdefault(fmt, name)

    walk(contract)
    return wanted, seen


def _artifact_names(contract):
    """Map each writable format to its output filename (default figure.*)."""
    wanted, seen = _contract_filenames(contract)
    names = {
        "svg": wanted.get("svg", "figure.svg"),
        "png": wanted.get("png", "figure.png"),
        "pdf": wanted.get("pdf", "figure.pdf"),
        "tiff": wanted.get("tiff", "figure.tiff"),
        "eps": wanted.get("eps", "figure.eps"),
    }
    return names, seen


def verify_locators(ir, input_dir=None):
    """Try to reopen each locator in its source file.

    A locator nobody can check is decoration.  Where the source file is present
    and the locator is a line/row number, the referenced line is re-read and the
    label or relation name must actually appear near it.  `input_dir` is the
    materials directory passed by the runner, so a relative source path still
    resolves when the renderer is invoked from a different working directory.
    """
    sources = ir.get("_sources") or {}
    report = {"checked": 0, "matched": 0, "mismatched": [], "unverifiable": []}

    # An edge is checked against what the material actually prints -- the node
    # *label*.  Auto-drafted nodes carry synthetic ids ("ZH1"), and probing for
    # those reported a false mismatch on every Chinese sentence.
    label_of = {}
    for panel in ir.get("_panels") or []:
        for node in panel.get("nodes") or []:
            label_of[node.get("id")] = node.get("label") or node.get("id")

    def lines_of(src):
        path = src.get("path")
        if not path:
            return None
        candidates = [path]
        if not os.path.isabs(path):
            for base in (input_dir, ir.get("_input_dir"), os.getcwd()):
                if base:
                    candidates.append(os.path.join(base, path))
        for candidate in candidates:
            if candidate and os.path.exists(candidate):
                try:
                    with open(candidate, "r", encoding="utf-8", errors="replace") as fh:
                        return fh.read().splitlines()
                except OSError:
                    return None
        return None

    def check_one(kind, ident, needle, src_id, locator, all_needles=None):
        src = sources.get(src_id)
        if not src:
            report["unverifiable"].append(f"{kind} {ident}: source {src_id!r} is not declared")
            return
        content = lines_of(src)
        if content is None:
            report["unverifiable"].append(f"{kind} {ident}: source file missing")
            return
        m = re.search(r"(?:L|line|row)\s*(\d+)", str(locator), re.I) or re.search(r"(\d+)", str(locator))
        if not m:
            report["unverifiable"].append(f"{kind} {ident}: locator {locator!r} has no line/row number")
            return
        report["checked"] += 1
        idx = int(m.group(1))
        if idx < 1 or idx > len(content):
            report["mismatched"].append(
                f"{kind} {ident}: locator {locator} points outside the {len(content)}-line source file"
            )
            return
        exact = content[idx - 1].lower()
        near = " ".join(content[max(0, idx - 2): idx + 1]).lower()
        whole = " ".join(content).lower()
        probes = [str(p).lower() for p in (all_needles or []) if p]

        if probes:
            # A relation is traceable when the cited line mentions BOTH of its
            # endpoints.  Whether those endpoints are linked by activation,
            # inhibition or transport is a scientific judgement, which the
            # renderer explicitly does not make; a human-readable edge label
            # such as "nuclear import" need not appear verbatim in the source.
            label = " + ".join(probes)
            if all(p in exact for p in probes):
                report["matched"] += 1
            elif all(p in near for p in probes):
                report["matched"] += 1
                report["unverifiable"].append(
                    f"{kind} {ident}: endpoints {label} found adjacent to, not at, {locator}"
                )
            else:
                report["mismatched"].append(f"{kind} {ident}: endpoints {label} not found near {locator}")
            return

        probe = str(needle).lower().strip()
        if probe and probe in exact:
            report["matched"] += 1
        elif probe and probe in near:
            report["matched"] += 1
            report["unverifiable"].append(f"{kind} {ident}: {probe!r} found adjacent to, not at, {locator}")
        elif probe and probe in whole:
            report["matched"] += 1
            report["unverifiable"].append(f"{kind} {ident}: {probe!r} exists in the file but not at {locator}")
        else:
            report["mismatched"].append(f"{kind} {ident}: {probe!r} not found near {locator}")

    for panel in ir["_panels"]:
        for node in panel.get("nodes") or []:
            check_one("node", node.get("id"), node.get("label") or node.get("id"), node.get("source"), node.get("locator"))
        for edge in panel.get("edges") or []:
            check_one(
                "edge", edge.get("key"), edge.get("label") or edge.get("rel"),
                edge.get("source"), edge.get("locator"),
                all_needles=[
                    label_of.get(edge.get("from"), edge.get("from")),
                    label_of.get(edge.get("to"), edge.get("to")),
                ],
            )
    return report


def _map_contract(contract, artifacts):
    """Preserve every contract field; point it at a real file when one fits.

    A non-dict contract is returned empty: its verbatim value is kept elsewhere
    in `result.json` under `output_contract`, and it must never crash the run.
    """
    if not isinstance(contract, dict):
        return {}
    mapped = {}
    written = {a.get("file", "").lower(): a.get("file") for a in artifacts.values()}

    def _artifact_from_value(value):
        """A contract value that literally names a delivered file wins."""
        if isinstance(value, str):
            base = os.path.basename(value.strip().split("?")[0]).lower()
            if base in written:
                return written[base]
        return None

    for key, value in contract.items():
        low = key.lower()
        # A provenance field literally named "sources" is not a request for the
        # SVG source file; exact-name match only.
        if low in ("sources", "source"):
            mapped[key] = value
            continue
        hit = _artifact_from_value(value)
        if hit:
            mapped[key] = hit
            continue
        # Format tokens are checked before the generic words: "vector_export"
        # means the PDF, not export_report.json.
        if "pdf" in low:
            hit = artifacts.get("pdf", {}).get("file")
        elif "png" in low or "raster" in low or "preview" in low or "thumbnail" in low:
            hit = artifacts.get("png", {}).get("file")
        elif "tiff" in low or "tif" in low:
            hit = artifacts.get("tiff", {}).get("file")
        elif "eps" in low:
            hit = artifacts.get("eps", {}).get("file")
        elif "svg" in low or "editable" in low:
            hit = artifacts.get("svg", {}).get("file")
        elif "vector" in low:
            hit = artifacts.get("pdf", {}).get("file") or artifacts.get("svg", {}).get("file")
        elif "provenance" in low or "source_map" in low or "element_map" in low:
            hit = "provenance.json"
        elif "validation" in low:
            hit = "validation.json"
        elif "export" in low:
            hit = "export_report.json"
        elif "result" in low or "json" in low:
            hit = "result.json"
        else:
            hit = None
        if hit:
            mapped[key] = hit
        else:
            mapped[key] = value
            mapped.setdefault("_unmapped_contract_fields", []).append(key)
    return mapped


def _resolve_paths(ir, ir_path, input_dir):
    """Make relative source paths findable no matter where the agent runs from.

    The IR usually lives next to its materials, the container passes an absolute
    /input, and an agent may invoke from /app/work.  Trying all three in order
    removes a whole class of "source file missing" failures.
    """
    bases = [os.path.dirname(os.path.abspath(ir_path)), input_dir, os.getcwd()]
    bases = [b for b in bases if b]

    def resolve(value):
        if not value or os.path.isabs(value):
            return value
        for base in bases:
            candidate = os.path.join(base, value)
            if os.path.exists(candidate):
                return candidate
        return value

    for src in ir.get("sources") or []:
        src["path"] = resolve(src.get("path"))
    panels = ir.get("panels") or [ir]
    for panel in panels:
        data = panel.get("data")
        if isinstance(data, dict) and data.get("csv"):
            data["csv"] = resolve(data["csv"])
    return ir


def build(ir_path, input_dir, out_dir, requested_status="success"):
    os.makedirs(out_dir, exist_ok=True)
    work_notes = []

    case_path = os.path.join(input_dir, "case.json") if input_dir else ""
    case = {}
    if case_path and os.path.exists(case_path):
        try:
            with open(case_path, "r", encoding="utf-8") as fh:
                case = json.load(fh)
        except Exception as exc:
            work_notes.append(f"case.json unreadable: {exc}")
    contract = case.get("output_contract") or {}

    try:
        raw_ir = irmod.load_ir(ir_path)
        preset_notes = irmod.apply_preset(raw_ir)
    except Exception as exc:
        payload = {
            "case_id": case.get("case_id", ""),
            "status": "failed",
            "error": f"could not load IR or apply its preset: {exc}",
            "skill": SKILL_NAME,
            "skill_version": SKILL_VERSION,
        }
        _merge_contract(payload, contract)
        _write_json(os.path.join(out_dir, "result.json"), payload)
        return payload

    work_notes.extend(f"applied preset {name}" for name in preset_notes)
    ir = irmod.normalise(raw_ir)
    cjk_font = irmod.ensure_cjk_font(ir)
    if cjk_font:
        work_notes.append(f"figure contains CJK text: font family set to {cjk_font!r}")
        weight = irmod.font_weight_of(cjk_font)
        if weight is not None and weight < 300:
            # The SVG will show the browser's default 400 instance; the raster
            # backend only has this light face, so the preview is stroked to
            # match instead of shipping hairline labels.
            ir["style"]["thin_cjk_font"] = True
            work_notes.append(
                f"container offers {cjk_font!r} only at weight {weight}; "
                "PNG/TIFF text is stroked to match the SVG weight"
            )
    _resolve_paths(ir, ir_path, input_dir)
    ir["_input_dir"] = input_dir
    ir["_exports"] = irmod.export_targets(ir)
    validation = irmod.validate(ir)
    validation["locators"] = verify_locators(ir, input_dir)
    _write_json(os.path.join(out_dir, "validation.json"), validation)

    if not validation["ok"]:
        payload = {
            "case_id": ir.get("case_id"),
            "status": "failed",
            "reason": "the figure IR did not validate; nothing was rendered rather than guessing",
            "validation": {"errors": validation["errors"], "warnings": validation["warnings"]},
            "skill": SKILL_NAME,
            "skill_version": SKILL_VERSION,
            "generated_at": _now(),
        }
        _merge_contract(payload, contract)
        _write_json(os.path.join(out_dir, "result.json"), payload)
        return payload

    built = layoutmod.layout(ir)
    scene = built["scene"]
    lint = layoutmod.lint_scene(scene, ir["canvas"])
    # The layout stage can raise its own hard errors (an unreadable data table,
    # a declared column that does not exist).  They must reach the status gate
    # too, otherwise a panel that never rendered would still be called success.
    lint["errors"].extend(built["lint"]["errors"])
    lint["warnings"].extend(built["lint"]["warnings"])
    lint["checks"] = built["lint"]["checks"]
    lint["note"] = "geometry is checked on the finished display list, not on the export files"

    svg_text = svg_out.write_svg(
        built["primitives"],
        ir["canvas"],
        ir["style"],
        case_id=ir.get("case_id", ""),
        extra_meta={"generator": f"{SKILL_NAME} {SKILL_VERSION}", "case_id": ir.get("case_id", "")},
    )
    artifact_names, contract_files = _artifact_names(contract)
    if contract_files:
        work_notes.append(
            f"honoured target filenames from the contract: {sorted(set(n for _f, n in contract_files))}"
        )
    svg_path = os.path.join(out_dir, artifact_names["svg"])
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write(svg_text)

    artifacts = {
        "svg": {"path": svg_path, "file": artifact_names["svg"], "format": "svg", "stats": svg_out.svg_stats(svg_text)},
    }
    png_target = next((t for t in ir["_exports"] if t["format"] == "png"), None)
    if png_target:
        png_path = os.path.join(out_dir, artifact_names["png"])
        info = raster_out.write_png(
            built["primitives"], ir["canvas"], ir["style"], png_path, dpi=png_target.get("dpi")
        )
        info["file"] = artifact_names["png"]
        info["format"] = "png"
        artifacts["png"] = info
    if any(t["format"] == "pdf" for t in ir["_exports"]):
        pdf_path = os.path.join(out_dir, artifact_names["pdf"])
        info = raster_out.write_pdf(built["primitives"], ir["canvas"], ir["style"], pdf_path)
        info["file"] = artifact_names["pdf"]
        info["format"] = "pdf"
        artifacts["pdf"] = info
    tiff_target = next((t for t in ir["_exports"] if t["format"] == "tiff"), None)
    if tiff_target:
        tiff_path = os.path.join(out_dir, artifact_names["tiff"])
        info = raster_out.write_tiff(
            built["primitives"], ir["canvas"], ir["style"], tiff_path, dpi=tiff_target.get("dpi")
        )
        info["file"] = artifact_names["tiff"]
        info["format"] = "tiff"
        artifacts["tiff"] = info
    if any(t["format"] == "eps" for t in ir["_exports"]):
        eps_path = os.path.join(out_dir, artifact_names["eps"])
        info = raster_out.write_eps(built["primitives"], ir["canvas"], ir["style"], eps_path)
        info["file"] = artifact_names["eps"]
        info["format"] = "eps"
        artifacts["eps"] = info

    requested_extra = [t["format"] for t in ir["_exports"] if t["format"] not in ("svg", "png", "pdf", "tiff", "eps")]
    export_report = check.run(ir, artifacts, out_dir)
    for fmt in requested_extra:
        export_report["formats"][fmt] = {
            "requested": True,
            "status": "fail",
            "failures": [f"this skill has no {fmt} writer; the format was requested but cannot be produced"],
            "details": {},
        }
    export_report["unsupported_requested"] = requested_extra
    export_report["overall"] = (
        "pass" if export_report["formats"] and all(v["status"] == "pass" for v in export_report["formats"].values()) else "fail"
    )
    _write_json(os.path.join(out_dir, "export_report.json"), export_report)

    ir_hash = irmod.sha256_file(ir_path)
    node_box = {}
    for (_pid, _nid), _rect in scene.node_boxes.items():
        node_box.setdefault(_nid, _rect)
    element_map, row_seen = [], set()
    for prim in built["primitives"]:
        meta = prim.get("meta") or {}
        if meta.get("node"):
            nid = meta["node"]
            if nid in row_seen:
                continue
            row_seen.add(nid)
            box = node_box.get(nid)
            element_map.append(
                {
                    "element": prim.get("id"),
                    "type": "node",
                    "node": nid,
                    "source": meta.get("source"),
                    "locator": meta.get("locator"),
                    "bbox_mm": box.as_list() if box else None,
                }
            )
        elif meta.get("from") and meta.get("to"):
            element_map.append(
                {
                    "element": prim.get("id"),
                    "type": "relation",
                    "from": meta["from"],
                    "to": meta["to"],
                    "relation": meta.get("rel"),
                    "direction": meta.get("direction"),
                    "evidence": meta.get("evidence"),
                    "source": meta.get("source"),
                    "locator": meta.get("locator"),
                }
            )

    sources_report = []
    for src in ir.get("sources") or []:
        entry = {"id": src.get("id"), "kind": src.get("kind", "text"), "path": src.get("path")}
        path = src.get("path")
        if path and os.path.exists(path):
            entry["exists"] = True
            entry["sha256"] = irmod.sha256_file(path)
            entry["bytes"] = os.path.getsize(path)
        else:
            entry["exists"] = False
        sources_report.append(entry)

    provenance = {
        "case_id": ir.get("case_id"),
        "ir_sha256": ir_hash,
        "ir_version": ir.get("ir_version"),
        "generated_at": _now(),
        "sources": sources_report,
        "element_map": element_map,
        "changes": (ir.get("provenance") or {}).get("changes") or [],
        "render": {
            "svg": {"bytes": len(svg_text.encode("utf-8")), "layers": artifacts["svg"]["stats"]["layers"]},
            "png": artifacts.get("png", {}).get("pixels"),
            "pdf": artifacts.get("pdf", {}).get("page_mm"),
        },
        "canvas_mm": [ir["canvas"]["width_mm"], ir["canvas"]["height_mm"]],
        "dpi": ir["canvas"]["dpi"],
        "notes": built.get("notes", []) + work_notes,
    }
    _write_json(os.path.join(out_dir, "provenance.json"), provenance)

    final_status = irmod.apply_status_gate(requested_status, validation, export_report, lint)
    if final_status != requested_status:
        work_notes.append(
            f"status requested as {requested_status!r} but downgraded to {final_status!r} by failed checks"
        )
    if any(u.get("status") == "extraction_failed" for u in (ir.get("uncertainty") or [])) and final_status == "success":
        final_status = "partial"
        work_notes.append(
            "extraction failed, so the figure states that instead of showing science: status is partial"
        )

    payload = {
        "case_id": ir.get("case_id"),
        "status": final_status,
        "requested_status": requested_status,
        "skill": SKILL_NAME,
        "skill_version": SKILL_VERSION,
        "ir_version": ir.get("ir_version"),
        "generated_at": _now(),
        "artifacts": [
            {
                "file": a["file"],
                "format": a["format"],
                "bytes": os.path.getsize(a["path"]),
            }
            for a in artifacts.values()
            if os.path.exists(a["path"])
        ],
        "validation": {
            "ok": validation["ok"],
            "errors": validation["errors"],
            "warnings": validation["warnings"],
            "stats": validation["stats"],
            "locators": {
                k: (v if not isinstance(v, list) else v[:8]) for k, v in validation["locators"].items()
            },
        },
        "geometry_lint": {
            "errors": lint["errors"][:20],
            "warnings": lint["warnings"][:20],
            "counts": {"errors": len(lint["errors"]), "warnings": len(lint["warnings"])},
        },
        "export_check": {
            "overall": export_report["overall"],
            "formats": {k: v["status"] for k, v in export_report["formats"].items()},
            "failures": {k: v["failures"] for k, v in export_report["formats"].items() if v["failures"]},
            "file": "export_report.json",
        },
        "sources": sources_report,
        "uncertainty": ir.get("uncertainty") or [],
        "provenance": {"file": "provenance.json", "elements": len(element_map), "ir_sha256": ir_hash},
        "limits": [
            "The figure is only as correct as the IR the agent wrote; the renderer does not check biology.",
            "JPG has no writer in this skill and is reported missing, never substituted.",
            "Text metrics are estimated, so a box may be a little wider than strictly needed.",
        ],
        "notes": work_notes + [n for n in (ir.get("notes") or [])],
    }
    mapped = _map_contract(contract, artifacts)
    merged = dict(payload)
    merged.update({k: v for k, v in mapped.items() if k not in merged})
    # The contract is also kept verbatim, whatever its type, so no field and no
    # original value can be lost by the mapping above.
    merged["output_contract"] = contract
    _write_json(os.path.join(out_dir, "result.json"), merged)
    return merged


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build an editable schematic from a Figure IR.")
    ap.add_argument("--ir", required=True, help="path to figure_ir.json")
    ap.add_argument("--input", default="", help="materials directory (defaults to /input)")
    ap.add_argument("--out", default="/app/output", help="output directory")
    ap.add_argument("--status", default="success", choices=list(irmod.STATUS_VOCAB))
    args = ap.parse_args(argv)

    input_dir = args.input or ("/input" if os.path.isdir("/input") else "")
    result = build(args.ir, input_dir, args.out, args.status)
    summary = {
        "status": result.get("status"),
        "case_id": result.get("case_id"),
        "artifacts": [a["file"] for a in result.get("artifacts", [])],
        "export_overall": (result.get("export_check") or {}).get("overall"),
        "lint_errors": (result.get("geometry_lint") or {}).get("counts", {}).get("errors"),
        "result": os.path.join(args.out, "result.json"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if result.get("status") == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
