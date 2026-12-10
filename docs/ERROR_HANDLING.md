# Error handling and status discipline

The governing rule: **a missing, unreadable, or unverifiable input is reported as
such. Nothing is invented to fill the gap, and a failure is never hidden behind
a `success` status.**

## Status vocabulary

`success` / `partial` / `failed` / `not_attempted` (`ir.STATUS_VOCAB`).

| Status | Meaning |
| --- | --- |
| `success` | IR valid, geometry lint clean, every requested export checked and passing |
| `partial` | something was produced but a check failed, or the extraction did not succeed |
| `failed` | IR could not be loaded/validated, or the caller explicitly declared failure; no figure is rendered in the validation-failure path |
| `not_attempted` | caller-declared; the gate does not upgrade it |

`ir.apply_status_gate()` downgrades `success` to `partial` whenever validation,
geometry errors, or the export report is not clean. Passing `--status success`
does not override it — `tests.test_forced_success_cannot_override_a_failed_export`
simulates a failing PNG reader to prove this.

## Failure catalogue

| Layer | Condition | Detection | Output | Status |
| --- | --- | --- | --- | --- |
| Input | IR file missing / not JSON | `ir.load_ir` -> `IRProblem` | `result.json` with `error`, no figure | `failed` |
| Input | unknown `journal` / `palette` preset | `ir.apply_preset` -> `IRProblem` | `result.json` with `error`, no figure | `failed` |
| IR | any semantic error (see `IR_SPEC.md`) | `ir.validate` | `validation.json` with per-item errors; nothing rendered | `failed` |
| IR | locator points past the end of the source | `build.verify_locators` | `validation.locators.mismatched` | recorded; inspect before trusting the figure |
| Data | CSV missing / unreadable / empty | `chart._read_table` | lint `data_unavailable` | `partial` |
| Data | x column not in header | `chart.render_panel` | lint `data_column_missing` | `partial` |
| Data | declared series column not in header | `chart.render_panel` | lint `data_column_missing`; panel not drawn | `partial` |
| Data | individual cell empty / non-numeric | per-cell loop | bar left blank, `data_cells_missing` warning with up to 3 examples | figure still drawn, status unaffected if other values are real |
| Data | no numeric values at all | `chart.render_panel` | lint `data_all_missing` | `partial` |
| Geometry | node overlap, node outside band, out of canvas, edge through node | `layout.lint_scene` on the display list | `geometry_lint.errors` | `partial` |
| Geometry | label on node/edge/band border, forced label slot, vertical compression | `lint_scene` / layout warnings | `geometry_lint.warnings` | figure still drawn, warning visible |
| Geometry | label still wider than its box after wrapping to the column budget | layout overflow check | lint `text_overflow` | `partial` |
| Export | requested format has no writer (JPG) | `build` + `check.run` | `export_report.formats.<fmt> = fail`, no file created | `partial` |
| Export | SVG malformed, wrong size, no live text, no named layers, font too small | `check.check_svg` | per-format `failures` | `partial` |
| Export | PNG wrong pixels/DPI/mode, blank canvas | `check.check_png` | per-format `failures` | `partial` |
| Export | PDF wrong `/MediaBox`, no text operators | `check.check_pdf` | per-format `failures` | `partial` |
| Export | TIFF wrong pixels/DPI/mode, blank canvas | `check.check_tiff` | per-format `failures` | `partial` |
| Export | EPS not PostScript, wrong `%%BoundingBox`, no font resources | `check.check_eps` | per-format `failures` | `partial` |
| Colour | `CMYK` requested | `validate` + `check` | warning + `color_space_note` explaining PNG has no CMYK encoding; TIFF stores CMYK for real | `success` (honest note, not a silent substitution) |
| Font | requested font not installed in the container | `style.font_family` is declared but metrics fall back | export report records the declared font | inspect; install the font or use `DejaVu Sans` |
| Font | figure contains CJK, declared font has no CJK glyphs | `ir.ensure_cjk_font` | family switched to an available Noto Sans CJK font; `result.json.notes` records it | `success`; if no CJK font exists in the container, the gap is recorded |
| Input | material is a PDF | `bootstrap._pdf_text` via `pdftotext` | text extracted in memory; without `pdftotext` the Agent extracts text and saves `.txt` (SKILL.md §2) | unchanged status flow |
| Input | `output_contract` is a list or string | `build._merge_contract` / `_map_contract` | preserved verbatim under `output_contract`; the run finishes normally | `success` |
| Extraction | no entities found in the material | `bootstrap.build_ir` | one explicit `material not parsed` node, `uncertainty: extraction_failed` | `partial` |
| Extraction | sentence names two entities but no relation verb | `bootstrap.extract_schematic` | `uncertainty: human_confirm`, no arrow drawn | figure still drawn, gap is declared |
| Extraction | Chinese sentence states a relation but one side names no entity | `bootstrap.extract_schematic` | `uncertainty: human_confirm` naming the clause | figure still drawn, gap is declared |
| Extraction | negated relation (「并不抑制」 / "does not inhibit") | `_negated_before` in `bootstrap` | `uncertainty: human_confirm` with "negates …"; no arrow drawn | figure still drawn, negation is declared |

## What the Agent should do on each outcome

1. **Read `result.json` first.** Check `status`, then
   `export_check.failures`, `geometry_lint.errors`, `validation.errors`,
   `uncertainty`, and `notes`.
2. **`failed` with validation errors** — fix `figure_ir.json` (usually a missing
   locator, an undeclared source, or a typo in `rel`). Re-run `build.py`.
3. **`partial` with a data error** — check the CSV header against
   `panels[].data.series[].column`. Do not fabricate a column; either correct
   the name or state that the data is unavailable.
4. **`partial` with geometry errors** — try a larger `canvas`, fewer nodes per
   band, or fewer edges; `validation.json`/`result.json` name the offending
   elements. Do not simply delete the check.
5. **`partial` with an export `fail`** — either drop the unsupported format from
   `exports` or implement a writer + read-back check. Never ship a substituted
   file under the requested name.
6. **`locators.mismatched` non-empty** — the figure's claims cannot be traced to
   the stated lines. Correct the locators in the IR; do not leave them.
7. **`uncertainty` non-empty** — review each `human_confirm` item against the
   material before treating the figure as final science.

## What this Skill will never do

- invent a gene, a value, a unit, a relation, or an evidence strength;
- silently drop a declared export and still report it as produced;
- claim `success` while a check failed;
- turn an unsupported format into a different file with the same name;
- hide a label collision by removing the label;
- treat "the source file is missing" as "the source supports this claim".

## Quick diagnostics

```bash
# What exactly failed?
python -c "import json;r=json.load(open('/app/output/result.json'));\
print(r['status']);print(r['export_check']['failures']);\
print([e['detail'] for e in r['geometry_lint']['errors']]);print(r['notes'])"

# Full export report
python -c "import json;print(json.dumps(json.load(open('/app/output/export_report.json')),indent=1))"
```
