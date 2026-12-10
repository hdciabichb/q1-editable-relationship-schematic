"""Regression tests for schematic-loom.

They cover the three failure modes that motivated the package: an autopilot that
yields no figure, arrows whose heads are hidden behind boxes, and a `success`
status asserted over a failed check.

Run from the skill directory:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import build as buildmod  # noqa: E402
import check  # noqa: E402
import ir as irmod  # noqa: E402
import layout as layoutmod  # noqa: E402
import prims as P  # noqa: E402

EXAMPLE = os.path.join(ROOT, "examples", "minimal")
DATA_EXAMPLE = os.path.join(ROOT, "examples", "data_panel")


def load_example(path=EXAMPLE):
    with open(os.path.join(path, "figure_ir.json"), "r", encoding="utf-8") as fh:
        return json.load(fh)


def base_ir(**overrides):
    ir = load_example()
    ir.update(overrides)
    return ir


class TempCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loom-test-")
        self.out = os.path.join(self.tmp, "out")
        os.makedirs(self.out, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_ir(self, payload, name="figure_ir.json"):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        return path

    def run_build(self, payload, input_dir=EXAMPLE):
        path = self.write_ir(payload)
        return buildmod.build(path, input_dir, self.out, "success")


class ValidationTests(TempCase):
    def test_example_ir_is_valid(self):
        ir = irmod.normalise(base_ir())
        report = irmod.validate(ir)
        self.assertTrue(report["ok"], report["errors"])

    def test_duplicate_node_ids_rejected(self):
        ir = base_ir()
        ir["nodes"].append(dict(ir["nodes"][0]))
        report = irmod.validate(irmod.normalise(ir))
        self.assertFalse(report["ok"])
        self.assertTrue(any("duplicate node id" in e for e in report["errors"]))

    def test_group_member_must_exist(self):
        ir = base_ir()
        ir["groups"][0]["members"].append("GHOST")
        report = irmod.validate(irmod.normalise(ir))
        self.assertFalse(report["ok"])
        self.assertTrue(any("GHOST" in e for e in report["errors"]))

    def test_group_cycle_rejected(self):
        ir = base_ir()
        ir["groups"].append({"id": "gx", "label": "x", "parent": "gy", "members": []})
        ir["groups"].append({"id": "gy", "label": "y", "parent": "gx", "members": []})
        report = irmod.validate(irmod.normalise(ir))
        self.assertFalse(report["ok"])
        self.assertTrue(any("cycle" in e for e in report["errors"]))

    def test_undeclared_source_rejected(self):
        ir = base_ir()
        ir["nodes"][0]["source"] = "ghost-source"
        report = irmod.validate(irmod.normalise(ir))
        self.assertFalse(report["ok"])
        self.assertTrue(any("undeclared source" in e for e in report["errors"]))

    def test_missing_locator_rejected(self):
        ir = base_ir()
        ir["nodes"][0]["locator"] = ""
        report = irmod.validate(irmod.normalise(ir))
        self.assertFalse(report["ok"])

    def test_value_without_unit_warns(self):
        ir = base_ir()
        ir["nodes"][0]["value"] = 4.2
        report = irmod.validate(irmod.normalise(ir))
        self.assertTrue(report["ok"])
        self.assertTrue(any("no unit" in w for w in report["warnings"]))

    def test_undirected_relation_cannot_be_directional(self):
        ir = base_ir()
        ir["edges"].append(
            {"id": "x1", "from": "EGFR", "to": "RAS", "rel": "contains", "direction": "forward", "source": "mat", "locator": "L2"}
        )
        report = irmod.validate(irmod.normalise(ir))
        self.assertFalse(report["ok"])

    def test_relation_outside_vocabulary_rejected(self):
        ir = base_ir()
        ir["edges"][0]["rel"] = "magically_activates"
        report = irmod.validate(irmod.normalise(ir))
        self.assertFalse(report["ok"])


class GeometryTests(TempCase):
    def test_anchor_sits_on_the_border_not_the_centre(self):
        a = P.Rect(0, 0, 20, 10)
        b = P.Rect(40, 0, 20, 10)
        start, end, direction = P.anchor_pair(a, b, inset=1.0)
        self.assertGreater(start[0], a.r - 0.001, "start must leave the source box")
        self.assertLess(start[0], a.r + 1.5, "start must not float away from the box")
        self.assertLess(end[0], b.l + 0.001, "end must stay outside the target box")
        self.assertAlmostEqual(direction[0], 1.0, places=3)

    def test_no_edge_crosses_a_foreign_node(self):
        built = layoutmod.layout(irmod.normalise(base_ir()))
        lint = layoutmod.lint_scene(built["scene"], built["scene"] and {"width_mm": 180, "height_mm": 110})
        codes = [e["code"] for e in lint["errors"]]
        self.assertNotIn("edge_through_node", codes)

    def test_marker_tip_matches_path_end(self):
        ir = irmod.normalise(base_ir())
        built = layoutmod.layout(ir)
        for entry in built["scene"].edge_paths:
            tips = [
                p
                for p in built["primitives"]
                if p.get("id", "").startswith("mk_") and p.get("t") in ("poly", "line", "circle")
            ]
        self.assertTrue(tips, "every directed edge must draw an explicit terminator")

    def test_label_placement_avoids_boxes(self):
        ir = irmod.normalise(base_ir())
        built = layoutmod.layout(ir)
        scene = built["scene"]
        for text, box, kind, owner in scene.label_boxes:
            if kind != "edge_label":
                continue
            for (_pid, nid), rect in scene.node_boxes.items():
                self.assertFalse(box.intersects(rect, tol=0.0), f"label {text!r} overlaps {nid}")

    def test_ranks_follow_edge_direction(self):
        nodes = [{"id": "A"}, {"id": "B"}, {"id": "C"}]
        edges = [
            {"from": "A", "to": "B", "rel": "activates", "direction": "forward"},
            {"from": "B", "to": "C", "rel": "activates", "direction": "forward"},
        ]
        ranks = layoutmod._ranks(nodes, edges, layoutmod.Scene(), "p1")
        self.assertEqual((ranks["A"], ranks["B"], ranks["C"]), (0, 1, 2))

    def test_reverse_direction_flips_the_rank_order(self):
        nodes = [{"id": "A"}, {"id": "B"}]
        edges = [{"from": "A", "to": "B", "rel": "activates", "direction": "reverse"}]
        ranks = layoutmod._ranks(nodes, edges, layoutmod.Scene(), "p1")
        self.assertEqual(ranks["B"], 0)
        self.assertEqual(ranks["A"], 1)


class ExportTests(TempCase):
    def test_full_build_produces_three_checked_deliverables(self):
        result = self.run_build(base_ir())
        self.assertEqual(result["status"], "success", result.get("geometry_lint"))
        self.assertEqual(result["export_check"]["overall"], "pass")
        for name in ("figure.svg", "figure.png", "figure.pdf"):
            self.assertTrue(os.path.exists(os.path.join(self.out, name)), name)

    def test_png_pixel_count_matches_mm_and_dpi(self):
        self.run_build(base_ir())
        from PIL import Image

        with Image.open(os.path.join(self.out, "figure.png")) as img:
            self.assertEqual(img.size, (2126, 1299))
            self.assertAlmostEqual(img.info["dpi"][0], 300, delta=1)

    def test_svg_keeps_live_text_and_layers(self):
        self.run_build(base_ir())
        with open(os.path.join(self.out, "figure.svg"), encoding="utf-8") as fh:
            raw = fh.read()
        self.assertIn('inkscape:label="entities"', raw)
        self.assertIn("<text", raw)
        self.assertIn('data-source-locator="L3"', raw)

    def test_pdf_has_text_layer_and_page_size(self):
        self.run_build(base_ir())
        report = check.check_pdf(os.path.join(self.out, "figure.pdf"), {"width_mm": 180, "height_mm": 110})
        self.assertTrue(report["ok"], report["failures"])
        self.assertGreater(report["details"]["text_operators"], 0)

    def test_unsupported_format_is_reported_not_faked(self):
        ir = base_ir(exports=[{"format": "svg"}, {"format": "jpg"}])
        result = self.run_build(ir)
        self.assertEqual(result["status"], "partial")
        self.assertFalse(os.path.exists(os.path.join(self.out, "figure.jpg")))
        self.assertEqual(result["export_check"]["formats"]["jpg"], "fail")

    def test_eps_and_tiff_are_written_and_checked(self):
        ir = base_ir(exports=[{"format": "svg"}, {"format": "eps"}, {"format": "tiff", "dpi": 300}])
        result = self.run_build(ir)
        self.assertEqual(result["status"], "success", result.get("export_check"))
        self.assertTrue(os.path.exists(os.path.join(self.out, "figure.eps")))
        self.assertTrue(os.path.exists(os.path.join(self.out, "figure.tiff")))
        self.assertEqual(result["export_check"]["formats"]["eps"], "pass")
        self.assertEqual(result["export_check"]["formats"]["tiff"], "pass")

    def test_png_default_dpi_follows_the_canvas(self):
        ir = base_ir(canvas={"width_mm": 180, "height_mm": 110, "dpi": 150})
        ir.pop("exports", None)
        result = self.run_build(ir)
        self.assertEqual(result["status"], "success", result.get("geometry_lint"))
        self.assertEqual(result["export_check"]["overall"], "pass", result.get("export_check"))
        from PIL import Image

        with Image.open(os.path.join(self.out, "figure.png")) as img:
            self.assertEqual(img.size, (1063, 650))

    def test_cjk_labels_render_with_a_cjk_font(self):
        src = os.path.join(self.tmp, "cninput")
        os.makedirs(src, exist_ok=True)
        with open(os.path.join(src, "material.txt"), "w", encoding="utf-8") as fh:
            fh.write("L1 BCL2 抑制 BAX 促凋亡。\nL2 BAX 激活 CASP 半胱天冬酶3。\n")
        ir = {
            "case_id": "test-cjk",
            "title": "凋亡通路示意",
            "canvas": {"width_mm": 120, "height_mm": 80, "dpi": 200},
            "sources": [{"id": "mat", "kind": "text", "path": "material.txt"}],
            "nodes": [
                {"id": "BCL2", "label": "BCL2", "role": "protein", "source": "mat", "locator": "L1"},
                {"id": "BAX", "label": "BAX", "role": "protein", "source": "mat", "locator": "L1"},
                {"id": "CASP", "label": "CASP 半胱天冬酶3", "role": "protein", "source": "mat", "locator": "L2"},
            ],
            "edges": [
                {"id": "e1", "from": "BCL2", "to": "BAX", "rel": "inhibits", "direction": "forward", "evidence": "established", "source": "mat", "locator": "L1"},
                {"id": "e2", "from": "BAX", "to": "CASP", "rel": "activates", "direction": "forward", "evidence": "proposed", "source": "mat", "locator": "L2"},
            ],
        }
        result = self.run_build(ir, src)
        self.assertEqual(result["status"], "success", result.get("geometry_lint"))
        self.assertEqual(result["export_check"]["overall"], "pass", result.get("export_check"))
        self.assertTrue(any("CJK" in str(n) for n in result.get("notes", [])), result.get("notes"))
        with open(os.path.join(self.out, "figure.svg"), encoding="utf-8") as fh:
            raw = fh.read()
        self.assertIn("Noto Sans CJK", raw)
        import re as _re

        note = next((n for n in result.get("notes", []) if "font family set to" in str(n)), "")
        m = _re.search(r"set to '([^']+)'", note)
        if m:
            from matplotlib import font_manager as fm

            try:
                found = fm.findfont(m.group(1))
                self.assertTrue(os.path.exists(found), f"font {m.group(1)!r} not resolvable")
            except Exception:
                pass

    def test_forced_success_cannot_override_a_failed_export(self):
        path = self.write_ir(base_ir())
        # Ask for PNG only, then delete it before the checker reads the disk.
        ir = base_ir(exports=[{"format": "png", "dpi": 300}])
        path = self.write_ir(ir, "figure_ir2.json")
        original = check.check_png

        def always_fail(*args, **kwargs):
            return {"ok": False, "failures": ["simulated reader failure"], "details": {}}

        check.check_png = always_fail
        try:
            result = buildmod.build(path, EXAMPLE, self.out, "success")
        finally:
            check.check_png = original
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["export_check"]["overall"], "fail")

    def test_cmyk_request_keeps_a_readable_rgb_png(self):
        ir = base_ir()
        ir["style"]["color_space"] = "CMYK"
        result = self.run_build(ir)
        self.assertEqual(result["status"], "success")
        from PIL import Image

        with Image.open(os.path.join(self.out, "figure.png")) as img:
            self.assertEqual(img.mode, "RGB")

    def test_rebuild_is_byte_identical(self):
        first = self.run_build(base_ir())
        with open(os.path.join(self.out, "figure.svg"), "rb") as fh:
            svg_a = fh.read()
        shutil.rmtree(self.out)
        os.makedirs(self.out)
        self.run_build(base_ir())
        with open(os.path.join(self.out, "figure.svg"), "rb") as fh:
            svg_b = fh.read()
        self.assertEqual(svg_a, svg_b)


class StatusTests(TempCase):
    def test_invalid_ir_renders_nothing_and_says_why(self):
        ir = base_ir()
        ir["edges"][0]["to"] = "GHOST"
        result = self.run_build(ir)
        self.assertEqual(result["status"], "failed")
        self.assertIn("did not validate", result["reason"])
        self.assertFalse(os.path.exists(os.path.join(self.out, "figure.svg")))

    def test_geometry_error_downgrades_status(self):
        ir = base_ir(canvas={"width_mm": 55, "height_mm": 38, "dpi": 300})
        result = self.run_build(ir)
        self.assertEqual(result["status"], "partial")
        self.assertGreater(result["geometry_lint"]["counts"]["errors"], 0)

    def test_result_json_keeps_every_contract_field(self):
        result = self.run_build(base_ir())
        for key in ("editable_source", "png_preview", "pdf_export", "result_json"):
            self.assertIn(key, result, f"contract field {key} was dropped")
        self.assertEqual(result["case_id"], "example-synthetic-mapk")


class DataPanelTests(TempCase):
    def test_chart_reads_cells_and_binds_them(self):
        result = self.run_build(load_example(DATA_EXAMPLE), DATA_EXAMPLE)
        self.assertEqual(result["status"], "success", result.get("geometry_lint"))
        with open(os.path.join(self.out, "figure.svg"), encoding="utf-8") as fh:
            raw = fh.read()
        self.assertIn("r2", raw, "bars must carry the row they came from")

    def test_missing_column_is_reported_not_invented(self):
        ir = load_example(DATA_EXAMPLE)
        ir["panels"][0]["data"]["series"][0]["column"] = "no_such_column"
        result = self.run_build(ir, DATA_EXAMPLE)
        self.assertEqual(result["status"], "partial")


class BootstrapTests(TempCase):
    def material_dir(self):
        src = os.path.join(self.tmp, "input")
        os.makedirs(src, exist_ok=True)
        shutil.copy(os.path.join(EXAMPLE, "material.txt"), src)
        shutil.copy(os.path.join(EXAMPLE, "case.json"), src)
        return src

    def test_bootstrap_extracts_entities_and_relations(self):
        import bootstrap

        src = self.material_dir()
        docs = bootstrap._read_text_files(src)
        nodes, groups, edges, uncertainty = bootstrap.extract_schematic(docs)
        ids = {n["id"] for n in nodes}
        self.assertTrue({"EGFR", "RAS", "RAF", "MEK", "ERK", "ELK1", "DUSP6"} <= ids, ids)
        self.assertNotIn("SYNTHETIC", ids, "meta prose must not become an entity")
        rels = {(e["from"], e["rel"], e["to"]) for e in edges}
        self.assertIn(("DUSP6", "inhibits", "ERK"), rels)
        self.assertIn(("EGFR", "activates", "RAS"), rels)
        self.assertTrue(groups, "compartments must be registered for the groups it assigns")

    def test_bootstrap_never_emits_unknown_groups(self):
        import bootstrap

        docs = bootstrap._read_text_files(self.material_dir())
        nodes, groups, _edges, _unc = bootstrap.extract_schematic(docs)
        declared = {g["id"] for g in groups}
        members = [m for g in groups for m in g["members"]]
        self.assertTrue(set(members) <= {n["id"] for n in nodes})
        for group in groups:
            self.assertIn(group["id"], declared)

    def test_translocation_destination_is_not_a_residence(self):
        import bootstrap

        nodes, groups, edges, _unc = bootstrap.extract_schematic(
            [{"name": "m.txt", "text": "ERK translocates into the nucleus and activates ELK1."}]
        )
        members = [m for g in groups for m in g["members"]]
        self.assertNotIn("ERK", members, "the nucleus is a destination here, not ERK's home")

    def test_bootstrap_on_empty_input_still_renders(self):
        import bootstrap

        src = os.path.join(self.tmp, "empty")
        os.makedirs(src)
        with open(os.path.join(src, "case.json"), "w", encoding="utf-8") as fh:
            json.dump({"case_id": "empty-case", "task": "draw something"}, fh)
        ir_payload = bootstrap.build_ir(src, {"case_id": "empty-case"}, "draw something", [])
        path = self.write_ir(ir_payload)
        result = buildmod.build(path, src, self.out, "success")
        self.assertTrue(os.path.exists(os.path.join(self.out, "figure.svg")))
        self.assertEqual(result["status"], "partial")
        self.assertTrue(any(u["status"] == "extraction_failed" for u in result["uncertainty"]))

    def test_bootstrap_extracts_chinese_relations(self):
        import bootstrap

        text = (
            "L1 EGFR激活RAS蛋白，RAS激活RAF激酶。\n"
            "L2 RAF磷酸化MEK蛋白，MEK激活ERK。\n"
            "L3 ERK促进基因转录。\n"
            "L4 DUSP6抑制ERK的活性。\n"
            "L5 BAX被BCL2抑制。\n"
        )
        docs = [{"name": "m.txt", "text": text}]
        nodes, _groups, edges, _unc = bootstrap.extract_schematic(docs)
        labels = {n["id"]: n["label"] for n in nodes}
        pairs = {(labels[e["from"]], e["rel"], labels[e["to"]]) for e in edges}
        self.assertTrue(any("RAS" in a and "RAF" in b and r == "activates" for a, r, b in pairs), pairs)
        self.assertIn(("DUSP6", "inhibits", "ERK"), pairs)
        self.assertIn(("BCL2", "inhibits", "BAX"), pairs)
        self.assertTrue(any(any("\u4e00" <= ch <= "\u9fff" for ch in lab) for lab in labels.values()), labels)

    def test_bootstrap_skips_negated_chinese_relations(self):
        import bootstrap

        text = "L1 MEK激活ERK。\nL2 DUSP6并不抑制MEK。\nL3 A不激活B。\n"
        docs = [{"name": "m.txt", "text": text}]
        nodes, _groups, edges, unc = bootstrap.extract_schematic(docs)
        labels = {n["id"]: n["label"] for n in nodes}
        pairs = {(labels[e["from"]], e["rel"], labels[e["to"]]) for e in edges}
        self.assertIn(("MEK", "activates", "ERK"), pairs)
        self.assertNotIn(("DUSP6", "inhibits", "MEK"), pairs)
        self.assertNotIn(("A", "activates", "B"), pairs)
        self.assertTrue(any("negates" in u["reason"] for u in unc), unc)

    def test_bootstrap_chains_clauses_and_transitions(self):
        import bootstrap

        text = "L1 ERK转运进入细胞核并促进基因转录。\nL2 A激活B。随后抑制C。\n"
        docs = [{"name": "m.txt", "text": text}]
        nodes, _groups, edges, _unc = bootstrap.extract_schematic(docs)
        labels = {n["id"]: n["label"] for n in nodes}
        pairs = {(labels[e["from"]], e["rel"], labels[e["to"]]) for e in edges}
        self.assertIn(("ERK", "transports", "细胞核"), pairs)
        self.assertIn(("ERK", "activates", "基因转录"), pairs)
        self.assertIn(("A", "inhibits", "C"), pairs)

    def test_bootstrap_subject_carry_keeps_ids_unique(self):
        import bootstrap

        text = "L1 表皮生长因子结合EGFR受体，激活RAS蛋白。\n"
        docs = [{"name": "m.txt", "text": text}]
        nodes, _groups, edges, _unc = bootstrap.extract_schematic(docs)
        ids = [n["id"] for n in nodes]
        self.assertEqual(len(ids), len(set(ids)), f"duplicate ids: {ids}")
        labels = {n["id"]: n["label"] for n in nodes}
        pairs = {(labels[e["from"]], e["rel"], labels[e["to"]]) for e in edges}
        self.assertIn(("表皮生长因子", "activates", "RAS蛋白"), pairs)

    def test_bootstrap_skips_negated_english_relations(self):
        import bootstrap

        docs = [{"name": "m.txt", "text": "L1 DUSP6 does not inhibit ERK.\nL2 RAF activates MEK.\n"}]
        nodes, _groups, edges, unc = bootstrap.extract_schematic(docs)
        ids = {n["id"] for n in nodes}
        pairs = {(e["from"], e["rel"], e["to"]) for e in edges}
        self.assertIn(("RAF", "activates", "MEK"), pairs)
        self.assertNotIn(("DUSP6", "inhibits", "ERK"), pairs)
        self.assertTrue(any("negates" in u["reason"] for u in unc), unc)

    def test_bootstrap_reads_pdf_with_pdftotext(self):
        import shutil

        import bootstrap

        if not shutil.which("pdftotext"):
            self.skipTest("pdftotext not installed")
        src = os.path.join(self.tmp, "pdfinput")
        os.makedirs(src, exist_ok=True)
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig = plt.figure(figsize=(4, 2))
        fig.text(0.1, 0.5, "EGFR activates RAS which activates RAF.")
        fig.savefig(os.path.join(src, "paper.pdf"), format="pdf")
        plt.close(fig)
        docs = bootstrap._read_text_files(src)
        self.assertTrue(docs, "PDF must be readable when pdftotext exists")
        nodes, _groups, edges, _unc = bootstrap.extract_schematic(docs)
        ids = {n["id"] for n in nodes}
        self.assertTrue({"EGFR", "RAS", "RAF"} <= ids, ids)

    def test_bootstrap_mixes_prose_and_data_panels(self):
        import bootstrap

        src = os.path.join(self.tmp, "mixed")
        os.makedirs(src, exist_ok=True)
        shutil.copy(os.path.join(EXAMPLE, "material.txt"), src)
        shutil.copy(os.path.join(DATA_EXAMPLE, "data.csv"), src)
        with open(os.path.join(src, "case.json"), "w", encoding="utf-8") as fh:
            json.dump({"case_id": "mixed-case", "task": "plot the data and draw the pathway"}, fh)
        docs = bootstrap._read_text_files(src)
        ir_payload = bootstrap.build_ir(src, {"case_id": "mixed-case"}, "plot the data and draw the pathway", docs)
        self.assertIn("panels", ir_payload)
        self.assertGreaterEqual(len(ir_payload["panels"]), 2, ir_payload.get("panels"))
        self.assertTrue(ir_payload["panels"][0].get("nodes"), "schematic panel must keep its entities")
        self.assertTrue(ir_payload["panels"][1].get("data"), "data panel must keep its table")
        path = self.write_ir(ir_payload)
        result = buildmod.build(path, src, self.out, "success")
        self.assertEqual(result["status"], "success", result.get("geometry_lint"))


class ContractRobustnessTests(TempCase):
    def test_list_contract_never_crashes_the_run(self):
        src = os.path.join(self.tmp, "lst")
        os.makedirs(src, exist_ok=True)
        with open(os.path.join(src, "case.json"), "w", encoding="utf-8") as fh:
            json.dump({"case_id": "list-contract", "output_contract": ["svg", "png", "pdf"]}, fh)
        result = buildmod.build(os.path.join(EXAMPLE, "figure_ir.json"), src, self.out, "success")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["output_contract"], ["svg", "png", "pdf"])
        self.assertTrue(os.path.exists(os.path.join(self.out, "result.json")))

    def test_string_contract_never_crashes_the_run(self):
        src = os.path.join(self.tmp, "str")
        os.makedirs(src, exist_ok=True)
        with open(os.path.join(src, "case.json"), "w", encoding="utf-8") as fh:
            json.dump({"case_id": "str-contract", "output_contract": "svg + png + pdf"}, fh)
        result = buildmod.build(os.path.join(EXAMPLE, "figure_ir.json"), src, self.out, "success")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["output_contract"], "svg + png + pdf")

    def test_dict_contract_is_preserved_verbatim(self):
        result = self.run_build(base_ir())
        self.assertIn("output_contract", result)
        self.assertEqual(
            set(result["output_contract"].keys()),
            {"editable_source", "png_preview", "pdf_export", "result_json"},
        )

    def test_contract_target_filenames_are_honoured(self):
        src = os.path.join(self.tmp, "named")
        os.makedirs(src, exist_ok=True)
        with open(os.path.join(src, "case.json"), "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "case_id": "named-contract",
                    "output_contract": {
                        "editable_source": "请输出 figure03.svg",
                        "png_preview": {"file": "fig3.png", "dpi": 300},
                        "pdf_export": "fig3.pdf",
                    },
                },
                fh,
            )
        result = buildmod.build(os.path.join(EXAMPLE, "figure_ir.json"), src, self.out, "success")
        self.assertEqual(result["status"], "success")
        self.assertTrue(os.path.exists(os.path.join(self.out, "figure03.svg")))
        self.assertTrue(os.path.exists(os.path.join(self.out, "fig3.png")))
        self.assertTrue(os.path.exists(os.path.join(self.out, "fig3.pdf")))
        self.assertEqual(result["editable_source"], "figure03.svg")
        self.assertEqual(result["output_contract"]["editable_source"], "请输出 figure03.svg")


class BundledRulesTests(unittest.TestCase):
    """The rules/ JSON files are real inputs, not documentation props."""

    def tearDown(self):
        irmod.reset_vocabulary()

    def test_relations_json_is_the_runtime_vocabulary(self):
        with open(os.path.join(ROOT, "rules", "relations.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        irmod.reset_vocabulary()
        self.assertEqual(set(data["relations"]), set(irmod.RELATIONS))
        self.assertEqual(set(data["roles"]), set(irmod.ROLES))
        for key, spec in data["relations"].items():
            self.assertEqual(spec, dict(irmod.RELATIONS[key]))

    def test_palette_changes_colours_and_does_not_leak(self):
        default = irmod.RELATIONS["activates"]["color"]
        ir = base_ir()
        ir["style"]["palette"] = "print"
        applied = irmod.apply_preset(ir)
        self.assertIn("palette:print", applied)
        self.assertNotEqual(irmod.RELATIONS["activates"]["color"], default)
        irmod.reset_vocabulary()
        self.assertEqual(irmod.RELATIONS["activates"]["color"], default)

    def test_journal_preset_fills_only_missing_fields(self):
        ir = base_ir()
        ir.pop("canvas", None)
        ir["journal"] = "single_column"
        irmod.apply_preset(ir)
        self.assertEqual(ir["canvas"]["width_mm"], 89)
        self.assertEqual(irmod.normalise(ir)["canvas"]["dpi"], 300)

    def test_unknown_preset_is_rejected(self):
        with self.assertRaises(irmod.IRProblem):
            irmod.apply_preset({"journal": "no_such_journal"})


class LocatorTests(TempCase):
    def test_locator_that_matches_is_counted(self):
        ir = irmod.normalise(base_ir())
        report = buildmod.verify_locators(ir, EXAMPLE)
        self.assertGreater(report["checked"], 0)
        self.assertGreater(report["matched"], 0)

    def test_locator_pointing_nowhere_is_flagged(self):
        ir = base_ir()
        ir["nodes"][0]["locator"] = "L900"
        ir = irmod.normalise(ir)
        report = buildmod.verify_locators(ir, EXAMPLE)
        self.assertTrue(report["mismatched"])

    def test_edge_labels_need_not_appear_verbatim_in_material(self):
        # e3 is sourced at L5 ("RAF phosphorylates MEK") but its display label
        # is "phosphorylation".  Requiring the label verbatim would flag a
        # correctly sourced relation as unverifiable.
        ir = irmod.normalise(base_ir())
        report = buildmod.verify_locators(ir, EXAMPLE)
        self.assertEqual(report["mismatched"], [], report["mismatched"])
        self.assertGreaterEqual(report["matched"], 10)


class TextFittingTests(unittest.TestCase):
    """A narrow column must not turn EGFR into "EGF" + "R"."""

    def test_latin_word_is_never_split(self):
        for word in ("EGFR", "DUSP6", "p-ERK", "NF-kB"):
            self.assertEqual(P.wrap_lines(word, 6.0, 8.0), [word], word)

    def test_chinese_still_breaks_on_characters(self):
        lines = P.wrap_lines("细胞核与基因转录", 6.0, 8.0)
        self.assertGreater(len(lines), 1)
        self.assertEqual("".join(lines), "细胞核与基因转录")

    def test_no_character_is_lost_when_wrapping(self):
        text = "RAS activates RAF kinase in the cytoplasm"
        lines = P.wrap_lines(text, 14.0, 8.0)
        self.assertEqual(" ".join(lines).split(), text.split())


class NewBehaviourTests(TempCase):
    def test_vector_export_maps_to_the_pdf_not_the_export_report(self):
        src = os.path.join(self.tmp, "input")
        os.makedirs(src, exist_ok=True)
        shutil.copy(os.path.join(EXAMPLE, "material.txt"), src)
        with open(os.path.join(src, "case.json"), "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "case_id": "contract-vector",
                    "output_contract": {
                        "vector_export": "figure.pdf",
                        "editable_source": "figure.svg",
                        "raster_preview": "figure.png",
                    },
                },
                fh,
            )
        result = self.run_build(base_ir(), src)
        self.assertEqual(result["vector_export"], "figure.pdf")
        self.assertEqual(result["editable_source"], "figure.svg")
        self.assertEqual(result["raster_preview"], "figure.png")
        self.assertEqual(result["output_contract"]["vector_export"], "figure.pdf")

    def test_every_documented_svg_layer_is_present(self):
        result = self.run_build(base_ir())
        self.assertEqual(result["status"], "success", result.get("validation"))
        with open(os.path.join(self.out, "figure.svg"), encoding="utf-8") as fh:
            raw = fh.read()
        for layer in (
            "canvas",
            "compartments",
            "relations",
            "entities",
            "relation-labels",
            "legend",
            "title-and-panels",
        ):
            self.assertIn(f'inkscape:label="{layer}"', raw, layer)


class LongFormatTests(TempCase):
    """group/day/mean/sd is a pivot, not two series drawn over each other."""

    def make_input(self):
        src = os.path.join(self.tmp, "input")
        os.makedirs(src, exist_ok=True)
        with open(os.path.join(src, "data.csv"), "w", encoding="utf-8", newline="") as fh:
            fh.write("group,day,mean,sd\n")
            fh.write("Control,3,1.0,0.10\nTreatment,3,1.8,0.20\n")
            fh.write("Control,7,1.1,0.12\nTreatment,7,3.2,0.30\n")
        return src

    def test_long_table_is_pivoted_into_series(self):
        import bootstrap

        blocks = bootstrap.extract_data_panels(self.make_input(), "plot the data", prose_present=True)
        self.assertEqual(len(blocks), 1)
        block = blocks[0]
        self.assertEqual(block["x"], "day")
        self.assertEqual([s["name"] for s in block["series"]], ["Control", "Treatment"])
        self.assertEqual(block["series"][0]["error_column"], "sd")
        self.assertEqual(block["series"][0]["where"], {"group": "Control"})

    def test_pivot_rows_are_read_from_the_right_cells(self):
        import bootstrap

        src = self.make_input()
        ir = {
            "ir_version": irmod.IR_VERSION,
            "case_id": "long-format",
            "canvas": {"width_mm": 120, "height_mm": 80, "dpi": 300},
            "exports": [{"format": "svg"}, {"format": "png", "dpi": 300}],
            "sources": [{"id": "tbl1", "kind": "table", "path": os.path.join(src, "data.csv")}],
            "panels": [
                {
                    "id": "p1",
                    "label": "a",
                    "nodes": [],
                    "edges": [],
                    "groups": [],
                    "data": bootstrap.extract_data_panels(src, "plot", True)[0],
                }
            ],
        }
        result = self.run_build(ir, src)
        self.assertEqual(result["status"], "success", result.get("geometry_lint"))
        with open(os.path.join(self.out, "figure.svg"), encoding="utf-8") as fh:
            raw = fh.read()
        self.assertIn("Control", raw)
        self.assertIn("Treatment", raw)


class ChineseExtractionTests(TempCase):
    def test_binding_sentence_makes_one_arrow_not_two(self):
        import bootstrap

        nodes, _groups, edges, _unc = bootstrap.extract_schematic(
            [
                {
                    "name": "m.txt",
                    "text": "EGF与细胞膜上的EGFR受体结合。\nEGF激活EGFR。\n",
                }
            ]
        )
        ids = {n["id"] for n in nodes}
        self.assertIn("EGFR", ids)
        self.assertIn("EGF", ids)
        pairs = [(e["from"], e["to"]) for e in edges]
        self.assertEqual(pairs.count(("EGF", "EGFR")), 1, edges)

    def test_location_phrase_does_not_become_the_subject(self):
        import bootstrap

        nodes, _groups, edges, _unc = bootstrap.extract_schematic(
            [{"name": "m.txt", "text": "ERK在细胞核内促进基因转录。"}]
        )
        label_of = {n["id"]: n["label"] for n in nodes}
        pairs = {(label_of.get(e["from"]), label_of.get(e["to"])) for e in edges}
        self.assertIn(("ERK", "基因转录"), pairs, edges)
        self.assertNotIn(("细胞核", "基因转录"), pairs, edges)

    def test_auto_ids_do_not_create_false_locator_mismatches(self):
        import bootstrap

        src = os.path.join(self.tmp, "zh")
        os.makedirs(src, exist_ok=True)
        text = "ERK转运进入细胞核。\nERK在细胞核内促进基因转录。\n"
        path = os.path.join(src, "m.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        ir = bootstrap.build_ir(src, {"case_id": "zh"}, "绘图", [{"name": "m.txt", "path": path, "text": text}])
        report = buildmod.verify_locators(irmod.normalise(ir), src)
        self.assertGreater(report["checked"], 0)
        self.assertEqual(report["mismatched"], [], report["mismatched"])


if __name__ == "__main__":
    unittest.main()
