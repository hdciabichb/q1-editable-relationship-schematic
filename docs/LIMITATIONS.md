# Limitations, scope and comparison

Stating the boundary is part of the deliverable. A tool that claims to solve
everything is harder to trust and harder to score on "applicability and benefit".

## Hard limitations

1. **The renderer does not check biology.** It guarantees that the drawing
   matches the IR and that every element points at a source. If the IR says
   `A inhibits B` when the material says the opposite, the figure will be
   beautifully wrong. Scientific judgement belongs to the Agent/person writing
   the IR.
2. **Rule-based extraction is a draft.** `bootstrap.py` uses an entity regex and
   relation cue lists. It handles active voice, simple passive constructions,
   compartment hints, negation (recorded, never drawn) and same-sentence clause
   chaining, but misses conditionals, cross-sentence anaphora, implicit
   causality and domain-specific abbreviations. It also deliberately refuses to
   draw an arrow when a sentence names two entities but no relation verb. Every
   such gap is recorded in `uncertainty`; human review is required.
3. **Text metrics are estimated.** Width is computed from a per-character table
   rather than by shaping the actual font. A node box may be slightly wider than
   strictly necessary, and a very long label may still need manual shortening.
   Always re-check legibility at the final print size.
4. **No JPG writer.** Requesting it produces an explicit `fail` entry, not a
   converted substitute. SVG, PNG, PDF, TIFF and EPS are the supported set.
5. **PNG cannot be CMYK.** A `CMYK` request is honoured in the PDF/vector intent
   and in TIFF (which stores CMYK for real); the PNG raster stays RGB and the
   report says so rather than pretending.
6. **No bitmap, 3D, or chemical-structure assets.** This is a schematic tool
   for relations, compartments, flows and data panels.
7. **Layout is heuristic, not optimal.** Routing scores a finite set of
   candidates (straight, bows, dog-leg). Dense graphs with many crossing edges
   can still look busy; the lint reports collisions but does not solve every
   aesthetic problem. Splitting into `panels[]` usually helps.
8. **Fonts must exist where the figure is rendered.** The package ships no font
   file. `DejaVu Sans` is available with Matplotlib; any custom family must be
   installed in the evaluation container. Figures with CJK text switch to the
   first container face whose real cmap covers Chinese characters (Noto Sans
   CJK / Noto Sans SC / SimHei / 微软雅黑 …). If that face exists only as a light
   variable font, the raster preview is stroked to match the weight the SVG
   shows; a container with no CJK-capable face at all keeps the figure but the
   export report records the gap.
9. **Narrow canvases cannot hold an arbitrarily deep pathway in one row.** A
   89 mm single-column preset leaves ~47 mm of column space next to the legend;
   six sequential ranks need ~126 mm. The layout steps the node font down to
   `min_font_pt` and, if that is still not enough, reports `canvas_overflow` /
   `text_overflow` and downgrades the status. It does not wrap ranks onto a
   second row; split the figure into panels or widen the canvas instead. A
   four-rank pathway in the same preset builds cleanly.
10. **Long-format tables are pivoted, not reshaped.** `group,day,mean,sd`
   becomes one series per condition with the matching error column. Tables that
   need a calculation (normalisation, fold change, aggregation over replicates)
   are drawn as-is: the chart reads cells and never computes new numbers.
11. **Chinese extraction is draft-grade.** The cue list covers common verbs,
   the passive 「被」 construction, negation (skipped, never drawn as a positive
   arrow), and same-sentence clause chaining (「并促进C」「随后抑制C」), but
   long sentences, cross-sentence anaphora without transition words, and
   domain-specific verbs will produce gaps or near-misses that are recorded in
   `uncertainty` for human confirmation.

## Where it fits

| Approach | Strengths | Where schematic-loom is different / where it loses |
| --- | --- | --- |
| LLM writing SVG by hand | Flexible, no install | No guaranteed geometry, no separate lint, no locator re-check, easy to hide arrowheads behind boxes, hard to edit reproducibly. This Skill replaces ad-hoc SVG with a validated IR + one display list + read-back checks. |
| Graphviz / dot | Excellent automatic graph layout, mature | Layout is graph-topology driven, not scientific-semantics driven: no compartments as bands, no evidence line styles, no data-cell provenance, no export contract. Graphviz is better for very large graphs; this Skill is better for a sourced, journal-oriented figure with a small number of meaningful elements. |
| Hand-written Matplotlib | Full control | Everything (boundary anchoring, label collisions, layer order, DPI/page checks) must be redone per figure. This Skill packages those as reusable, tested steps. A human can still produce a more polished one-off illustration. |
| Commercial diagram editors | Best visual finish, large icon libraries | Often raster-first or proprietary, weak machine-readable provenance, no `result.json`/export gate, not scriptable inside an Agent harness. This Skill wins on traceability, reproducibility and automated verification; it loses on decorative assets. |
| General "diagram prompt" Skill | Fast | Typically stops at "a figure was generated". This Skill outputs 7 files including a read-back export report and a status that cannot lie about a failed check. |

**Concrete benefit claimed:** for a sourced relationship schematic with 5-20
elements, the failure modes that most often force rework — hidden arrowheads,
labels struck through by lines, an arrow crossing an unrelated box, an
unsupported export being silently faked, and a `success` status over a broken
file — are turned into deterministic checks. Each has a regression test in
`tests/test_loom.py`. The cost is a less free-form layout and the need to write
an IR.

## Not in scope

Statistical method selection, statistical computation, poster covers, artistic
illustration, image retouching, manuscript writing, literature review, and
producing pre-computed answers for evaluation cases. The bundled examples are
synthetic self-tests, not official case material.

## Honest reporting

- Missing material, unreadable data, conflicting descriptions, missing fonts and
  failed exports are reported in `result.json`, `validation.json` and
  `export_report.json` with a downgraded status.
- No scores, evaluation results, case outputs, trajectories, or software
  states are fabricated anywhere in this package. `docs/VALIDATION.md` records
  only checks that were actually executed on this machine.
