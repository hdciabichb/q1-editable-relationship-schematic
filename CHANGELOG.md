# Changelog

## 1.3.0 (2026-12-10)

A run against a realistic Chinese case exposed defects that the earlier suite
did not cover: tofu labels in PNG/PDF, broken Latin words, a wrong contract
mapping, and a data panel that silently dropped a long-format table.

- **CJK font is chosen by glyph coverage, not by name.** `Noto Sans SC`,
  `Noto Serif SC`, `Microsoft YaHei`, `SimHei` … are now recognised by probing
  the real cmap, so a container that ships the Chinese face under a name
  without "CJK" no longer renders 豆腐块. When the only available face is a
  light variable font, the raster preview is stroked to match the weight the
  SVG shows in a browser (recorded in `result.json.notes`).
- **Latin words are never split.** "EGFR" could become "EGF" + "R" when a
  column was narrow; wrapping is now script-aware (CJK per character, Latin per
  word) and the overflow merge keeps the spaces it removed.
- **`vector_export` no longer points at `export_report.json`.** Format tokens
  are matched before generic words, and a contract value that names a real
  artifact is used verbatim.
- **Auto ids no longer cause false locator mismatches.** Edge traceability is
  checked against node labels, so a sentence about 细胞核 does not "fail"
  because the node id is `ZH1`.
- **Long-format tables are pivoted.** `group, day, mean, sd` now becomes a
  bar chart with one series per condition and error bars from the matching
  error column, instead of plotting two numeric columns over each other. A CSV
  that looks like measurements is used even when the task sentence never says
  "chart".
- **Titles are readable.** `# 任务` and the instruction sentence are no longer
  used as the figure title; headings and list markers are stripped, and the
  material's language decides the fallback ("信号通路示意图").
- **Bands hug their contents.** Compartment boxes no longer grow 1.4x to fill
  the panel; the stack is centred with at most a little breathing room.
- **PNG/TIFF are written once from the canvas buffer.** Rewriting a file that
  PIL still held open failed on Windows (EINVAL), which is how an RGBA TIFF
  shipped as if it were RGB.
- **All seven documented SVG layers exist even when empty.**
- Regression suite grew from 53 to 63 tests.

## 1.2.0 (2026-12-10)

Draft extraction that respects what the material actually says, and contract
filenames that follow what the case actually asks for.

- **Negation is never drawn as a positive arrow.** 「DUSP6并不抑制MEK」 and
  "DUSP6 does not inhibit ERK" produce an `uncertainty` note ("negates …")
  instead of an inhibits edge, in both languages.
- **Chinese clause chains.** 「A激活B，并促进C」 and 「A激活B。随后抑制C。」
  now yield A→C edges: later clauses without their own subject reuse the chain
  subject (gated on transition words, a comma continuation, or a later
  sub-clause of the same sentence), and the same sentence can contribute
  several relations from several cues.
- **Compartments as targets.** 「ERK转运进入细胞核」 now draws ERK transports
  细胞核 (the nucleus becomes a node); compartment words were removed from the
  entity stop list, and residence claims still go to bands, not destinations.
- **Contract filenames are honoured.** Any target filename stated inside
  `output_contract` (「figure03.svg」, `{"file": "fig3.png"}`) is detected
  recursively and the artifact is written under that exact name; the verbatim
  contract is still preserved in `result.json.output_contract`.
- Regression suite grew from 48 to 53 tests.

## 1.1.0 (2026-12-10)

Chinese materials and labels end to end; wider export matrix; a pipeline that
survives unusual case contracts.

- **Chinese extraction**: `bootstrap.py` now parses Chinese relation cues
  (激活/抑制/磷酸化/转运/结合/降解…), Chinese passive voice (「B被A抑制」→ A→B),
  Chinese compartment cues, and Chinese entity runs around the cue. Chinese
  clauses split on full-width punctuation, so one line with two relations
  yields two draft edges.
- **CJK rendering**: `ir.ensure_cjk_font` switches figures containing CJK to an
  available Noto Sans CJK family (recorded in `result.json.notes`); the SVG font
  stack carries both CJK and Latin fallbacks. Node labels wrap by character and
  re-wrap against the final column budget, so long Chinese labels no longer
  overlap or overflow silently (`text_overflow` reports the honest remainder).
- **TIFF and EPS writers** join SVG/PNG/PDF: same display list, real read-back
  checks (`check.check_tiff` / `check.check_eps`); TIFF is the only raster that
  can genuinely store CMYK. Only JPG remains unsupported and is reported
  missing, never faked.
- **PDF materials**: `bootstrap` converts PDFs with `pdftotext` when present;
  SKILL.md documents the Agent fallback when it is not.
- **Mixed figures**: prose + CSV now bootstrap into a schematic panel plus one
  data panel per table, stacked full-width instead of side by side.
- **Contract robustness**: `output_contract` may be a dict, list or string —
  `result.json` keeps it verbatim under `output_contract` and maps dict fields
  to the actual artifacts; a non-dict contract can no longer abort the run.
- **DPI consistency**: the default export list follows the canvas DPI, and the
  PNG is written at the target DPI, so writer and checker can never disagree.
- Regression suite grew from 39 to 48 tests covering all of the above.

## 1.0.0 (2026-12-09)

Initial release. Written from scratch as an original implementation; no code or
text was carried over from any pre-existing Skill package.

Core pipeline (`build.py`): load IR -> apply preset -> normalise -> validate ->
layout + independent geometry lint -> render SVG/PNG/PDF from one display list ->
read the written files back for export checks -> status gate -> write
`result.json` with the original `output_contract` fields preserved.

Deliberate design decisions, each covered by a regression test:

- Edge endpoints are computed at node **borders** (`prims.boundary_point` /
  `_slab_exit`), not at node centres; terminators are drawn outside the box and
  the `relations` layer sits above `entities` in both backends.
- Route selection scores straight / bowed / dog-leg candidates by how many
  foreign node boxes they cross, using the same tolerance as the final lint.
- Edge labels search multiple positions and normal offsets and are scored for
  collision with nodes, other labels, band borders and the path itself; an
  unavoidable collision is reported as `label_forced` rather than hidden.
- `direction` is semantic: `reverse` also flips the rank order used for layout.
- `evidence` drives line style (solid / dashed / dotted) and is explained in
  the legend, so a hypothesis cannot be mistaken for an established finding.
- Data panels read CSV cell by cell. A declared column absent from the header is
  a hard error, a missing value is left blank, and nothing is interpolated.
- `bootstrap.py` always emits a valid IR; an empty parse produces an explicit
  `material not parsed` placeholder and `extraction_failed` uncertainty.
- `success` cannot survive a failed validation, geometry error, or export check
  (`ir.apply_status_gate`), and unsupported formats are reported missing rather
  than substituted.
- Locators are re-opened against the source files; a locator pointing outside
  the file is flagged as mismatched.
- `rules/relations.json`, `rules/palettes.json` and `rules/journals.json` are
  real runtime inputs, reset before every build so presets never leak.

Known limitations are recorded in `docs/LIMITATIONS.md`. Validation evidence is
in `docs/VALIDATION.md`.
