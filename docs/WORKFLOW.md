# Workflow and method

## 1. End-to-end chain

```
material (txt/md/csv/json) + case.json
        |
        v
 bootstrap.py  -- rule-based drafting, ALWAYS writes a valid figure_ir.json
        |         (`--no-build` stops here for human review)
        v
 figure_ir.json  <-- the single contract; agent may edit this by hand
        |
        v
 build.py
   (1) load + apply_preset(journal/palette)
   (2) normalise (fill defaults, flatten panels, index sources)
   (3) validate (semantic checks)
   (4) layout  -> Scene: primitives + node boxes + edge paths + label boxes
   (5) lint_scene (independent geometry pass over the finished display list)
   (6) svg_out / raster_out render from the SAME primitives
   (7) check.run reads the written files back from disk
   (8) apply_status_gate
   (9) write result.json (+ validation/export_report/provenance)
```

Steps 3, 5 and 7 are three separate checks. A failure in any of them
downgrades status. The renderer never inspects `result.json` to decide whether
it succeeded.

## 2. Why there is a display list

`layout.py` produces a flat list of primitive dicts (`rect`, `path`, `line`,
`text`, `poly`, `circle`) each tagged with a layer name. `svg_out.py` and
`raster_out.py` both consume that list and nothing else. Consequences:

- The SVG, PNG, PDF, TIFF and EPS cannot disagree about geometry: there is one
  source of truth, not two drawing implementations.
- The geometry lint runs on the primitives that are actually written, so it
  cannot pass on an idealised model while the export is broken.
- Layer order is declared once and honoured in both backends. The SVG
  `inkscape:label` values are `canvas`, `compartments`, `relations`,
  `entities`, `relation-labels`, `legend`, `title-and-panels` (internal keys:
  `canvas`, `bands`, `edges`, `nodes`, `labels`, `legend`, `chrome`). Putting
  `relations` above `entities` is what keeps arrowheads visible instead of
  buried behind a filled node box.

## 3. Layout method

### 3.1 Ranking

`_ranks()` builds an arc list from the **semantic** direction of each edge
(`forward` uses from->to, `reverse` uses to->from), then assigns each node the
length of its longest path from a root. Nodes of equal rank share a column.
Undirected relations contribute adjacency only, never an ordering constraint.
Cycles are broken by a deterministic tie-break so the layout is reproducible.

### 3.2 Compartments

A `groups[]` entry becomes a horizontal band. Nested groups are flattened by
their descendant members, and nodes with no group go into a separate unlabelled
band. Band heights are computed from the number of rows and node sizes, then
compressed proportionally if the stack exceeds the panel area, with a
`vertical_compression` warning. A node that ends up outside its band's frame is
reported as `node_outside_band`.

### 3.3 Multi-panel grid

`_panel_grid()` places panels side by side when the canvas is wide enough and
stacks them otherwise; each cell is vertically centred so a short panel does not
hang at the top of a tall cell. Panels get `(a)`, `(b)` labels when any panel
declares a label.

### 3.4 Boundary-anchored routing

`prims.boundary_point()` intersects the line between two box centres with the
source rectangle's border (`_slab_exit`); `anchor_pair()` returns both endpoints
and the unit direction. Endpoints are inset slightly so a marker tip lands in
the gap *before* the target box, never inside it. Parallel edges between the
same pair are spread onto lanes along the path normal.

`_pick_route()` scores candidates by

```
hits * 100 + curvature/length penalty + path length * 0.02
```

where `hits` counts foreign node boxes crossed by the sampled path, using the
**same tolerance as the final lint** (`skip=1.0`). Candidates are a straight
line, eight quadratic bows, and an orthogonal dog-leg. This is what stops a
feedback edge from cutting through an unrelated node.

### 3.5 Markers

Terminators are explicit primitives (arrow polygon, inhibition bar, open
arrow, binding dot), drawn on the `relations` layer (internal key `edges`) at
the semantic target end.
`bidirectional` draws one at each end. `direction: none` and undirected
relations draw none. The marker direction comes from the path tangent at the
end, so a curved arrow points along the curve.

### 3.6 Label placement

`_place_edge_label()` samples the path at several fractions, computes the local
normal, and tries a range of offsets. Each candidate text box is penalised for
intersecting node boxes, other labels, band borders, and the path itself; the
lowest-cost slot wins. If even the best slot still collides, a `label_forced`
warning is emitted — the label is never silently dropped and the failure is
visible in `result.json`.

### 3.7 Legend and evidence

The legend lists the relation types actually used (with the exact marker and
colour), the node roles present, and the evidence line styles. Because it is
derived from the IR rather than hand-written, it cannot claim a colour means
something the figure does not show. `evidence` maps to solid / dashed / dotted.

### 3.8 Data panels

`chart.py` reads the CSV with the standard `csv` module. Every drawn bar or
point carries `source` + a locator built from the real row number and column
name. A missing cell is left blank and listed; a declared column that is absent
from the header aborts the panel as a lint error. No interpolation, no invented
numbers, no axis value derived from anything but the table.

## 4. Three checks, one status

| Check | Where | What it can fail on |
| --- | --- | --- |
| `ir.validate` | before rendering | undeclared source, missing locator, unknown relation/direction/evidence, undirected + directional, duplicate ids, group member not a node, group cycle, empty figure |
| `lint_scene` | on the finished display list | node overlap, node outside band, out of canvas, edge through node, label on node/edge/band border, layout-stage data errors |
| `check.run` | reading files back from disk | XML well-formedness, declared canvas size, live `<text>`, named layers, `data-source-*` attributes, min font size, PNG pixels/DPI/mode/non-blank, PDF `/MediaBox`/text operators, TIFF pixels/DPI/mode/non-blank, EPS `%%BoundingBox`/font resources |

`ir.apply_status_gate()` returns `partial` whenever validation, geometry or
export fails. `success` is only possible when all three are clean. A caller that
passes `--status success` cannot override this.

## 5. Editing an existing figure

1. Open `figure_ir.json` (or `/app/work/figure_ir.json` from the bootstrap run).
2. Change what needs changing: add/remove nodes, fix `direction`, change `rel`,
   move ids between `groups[].members`, set `style.palette` or `journal`.
3. Re-run `build.py` with the same `--input`.
4. Compare `provenance.json` to see which element mappings changed.

Because the SVG is deterministic, an unchanged IR produces a byte-identical
`figure.svg` (`tests.test_rebuild_is_byte_identical` locks this in). That makes
edits reviewable as a diff on the IR rather than as a diff on pixels.
