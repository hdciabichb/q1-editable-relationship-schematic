# Figure IR specification (v1.1)

The IR is the single contract between scientific judgement and rendering. It is
a UTF-8 JSON file. `schema/figure_ir.schema.json` checks its **structure**;
`ir.validate()` checks its **meaning**. Both are used: the schema is optional
(needs `jsonschema`), the Python validator is always run.

## Design rules

1. **Membership is declared once.** A node belongs to a group only through
   `groups[].members`. A node never carries a parent field, so the two can never
   disagree.
2. **Direction is semantic.** `forward` means the material states from -> to;
   `reverse` means it states to -> from and the layout rank order is flipped
   accordingly. It is not a cosmetic arrow switch.
3. **Every drawn claim has a locator.** Each node and each edge needs `source`
   plus `locator`. `build.verify_locators()` reopens the source and checks the
   reference.
4. **Evidence is visible.** `evidence` selects the line style, so a hypothesis
   cannot look like an established result.
5. **Presets never win over the case.** Priority is: case contract > explicit IR
   field > `journal`/`palette` preset > built-in default.

## Top-level fields

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `case_id` | string | **yes** | Copied verbatim into `result.json`. Usually from `case.json`. |
| `title` | string | no | Figure title; empty is allowed (warning only). |
| `ir_version` | string | no | Defaults to `1.1`. |
| `journal` | string | no | Preset name from `rules/journals.json`; fills unset canvas/style/exports. |
| `canvas` | object | no | `{width_mm, height_mm, dpi, background}`. Defaults `180 x 110 mm @ 300 dpi`, white. |
| `style` | object | no | See below. |
| `exports` | array | no | Strings or `{format, dpi}` objects. Defaults to SVG + PNG + PDF, with the PNG DPI taken from `canvas.dpi` (never a hard-coded 300). Supported formats: `svg`, `png`, `pdf`, `tiff`, `eps`. |
| `sources` | array | no | `{id, kind, path, note}`. Relative `path` is resolved against the IR dir, `--input`, then cwd. |
| `nodes`, `edges`, `groups` | arrays | no | Single-panel shorthand. |
| `panels` | array | no | Multi-panel form; each panel has its own nodes/edges/groups/data. |
| `data` | object | no | Single-panel data-chart shorthand. |
| `uncertainty` | array | no | `{item, status, reason, ...}`; e.g. `status: "extraction_failed"`. |
| `provenance` | object | no | `changes` list, copied into `provenance.json`. |
| `notes` | array | no | Free-text notes copied into `result.json`. |

### `style`

`font_family` (default `DejaVu Sans`), `base_font_pt` (8), `min_font_pt` (5),
`line_width_pt` (0.6), `title_pt` (9.5), `legend_pt` (6.5), `band_pt` (7),
`color_space` (`RGB` / `CMYK` / `GRAY` / `L`), and `palette` (name from
`rules/palettes.json`). `CMYK` is accepted but the PNG stays RGB; TIFF stores
CMYK for real, and the export report records each format's actual behaviour.

When any label contains CJK and the declared family cannot cover it, the build
switches `font_family` to a container-available Noto Sans CJK family (recorded
in `result.json.notes`); the SVG always carries a CJK + Latin fallback stack.
Long labels wrap onto up to three lines and re-wrap against the final column
width.

## Object shapes

### node

```json
{"id": "EGFR", "label": "EGFR", "role": "protein", "shape": "box",
 "source": "mat", "locator": "L2", "value": null, "unit": null}
```

`id` and `locator` are mandatory. `role` is one of `protein`, `gene`,
`metabolite`, `complex`, `cell`, `compartment`, `process`, `other`; it selects
the node fill/stroke and appears in the legend. A `value` without a `unit`
produces a warning.

### edge

```json
{"id": "e1", "from": "EGFR", "to": "RAS", "rel": "activates",
 "direction": "forward", "evidence": "established",
 "source": "mat", "locator": "L3", "label": null}
```

- `rel` must be in `rules/relations.json`: `activates`, `inhibits`,
  `transports`, `converts`, `regulates`, `binds`, `causes`, `precedes`,
  `contains`, `part_of`, `associates`.
- `direction`: `forward` / `reverse` / `bidirectional` / `none`.
- `evidence`: `established` (solid) / `proposed` (dashed) / `conflicting` (dotted).
- Undirected relations (`contains`, `part_of`, `associates`) may not carry a
  directional setting; the validator rejects it.
- `label` is optional; the layout engine searches for a collision-free slot.

### group

```json
{"id": "g1", "label": "Membrane", "parent": null, "members": ["EGFR"],
 "locator": "L2"}
```

Groups may nest via `parent`; descendants are flattened into the band's members.
Cycles and unknown parents are errors. A node may appear in only one group.

### panel

```json
{"id": "a", "label": "a", "groups": [], "nodes": [], "edges": [],
 "data": {"csv": "data.csv", "x": "condition", "chart": "bar",
          "series": [{"name": "control", "column": "ctrl", "error_column": "ctrl_sd"}],
          "categories": [], "ylim": null, "locator_template": null}}
```

A panel may contain nodes/edges, a data chart, or both. `data.series[].column`
must exist in the CSV header; otherwise the panel aborts with a lint error
instead of inventing values.

## Semantic validation (`ir.validate`)

**Errors** (=> `status: failed`, nothing rendered):

- missing `case_id`; canvas smaller than 20 mm on a side;
  `base_font_pt < min_font_pt`; unsupported `color_space`;
- duplicate or id-less source; duplicate node/edge/group id; id-less node or group;
- node with no `locator`; node citing an undeclared `source`;
- group member that is not a declared node; a node listed in two groups;
  unknown group `parent`; group containment cycle;
- edge with unknown relation, unknown direction, invalid evidence, undeclared
  endpoint, no locator, or undeclared source;
- a panel with neither nodes nor a data block; a figure with no nodes and no
  data panel.

**Warnings** (figure still rendered, recorded in `validation.json`):

- empty title; node without a label; unknown role (drawn as `other`); value
  without unit; source file not found on disk; self-loop edge (skipped);
  unsupported or unknown export format; the CMYK/PNG note.

## Minimal example

```json
{
  "case_id": "demo",
  "title": "Example only",
  "sources": [{"id": "m", "kind": "text", "path": "material.txt"}],
  "nodes": [
    {"id": "A", "role": "protein", "source": "m", "locator": "L1"},
    {"id": "B", "role": "gene", "source": "m", "locator": "L2"}
  ],
  "edges": [
    {"id": "e1", "from": "A", "to": "B", "rel": "activates",
     "source": "m", "locator": "L2"}
  ]
}
```

`normalise()` fills every default, so downstream code never re-checks for
missing keys. Structural pre-validation, if desired:

```bash
python -c "import json,jsonschema; s=json.load(open('schema/figure_ir.schema.json')); \
jsonschema.Draft202012Validator(s).validate(json.load(open('figure_ir.json')))"
```
