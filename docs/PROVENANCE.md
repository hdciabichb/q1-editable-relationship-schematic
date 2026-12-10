# Provenance, editability and result contract

The competition brief asks that scientific entities, relations, values and
units be traceable, that the source stay editable, and that
`result.json` keep the original `output_contract`. This document describes how
each is implemented and how to verify it independently.

## 1. Three layers of provenance

### Layer 1 — the IR

Every node and edge carries `source` (an id declared in `sources[]`) and
`locator` (a line/row reference into that source). `ir.validate()` rejects a
node/edge without a locator or with an undeclared source id, so an untraceable
element cannot even be drawn.

### Layer 2 — the SVG

`svg_out.py` writes `data-*` attributes on the primitives, for example
`data-source-locator="L3"`, plus element ids such as `node_EGFR`, `edge_e1`,
`mk_e1`. Text remains live `<text>` (never converted to paths), and every
primitive carries an Inkscape layer label. Anyone can open the SVG, select an
arrow, and read where it came from.

Named SVG layers (`inkscape:label`): `canvas`, `compartments`, `relations`,
`entities`, `relation-labels`, `legend`, `title-and-panels`. `relations` is
above `entities`, which is why terminators are not hidden by node fills.

### Layer 3 — the JSON reports

| File | Provenance content |
| --- | --- |
| `validation.json` | `locators`: `checked`, `matched`, `mismatched[]`, `unverifiable[]`; plus IR errors/warnings and stats |
| `provenance.json` | `ir_sha256`, `sources[]` with SHA-256 + byte size + existence, `element_map[]`, `changes[]`, canvas/DPI, render stats |
| `export_report.json` | per-format read-back: declared size, pixels, DPI, mode, min font, live text, layers, page size, text operators |
| `result.json` | `sources`, `uncertainty`, `provenance` summary, `validation`, `geometry_lint`, `export_check`, `limits`, `notes` |

`element_map[]` maps each drawn element to its `source`, `locator`, `from`/`to`,
`relation`, `direction`, `evidence`, and `bbox_mm`. That is the machine-readable
answer to "where did this arrow come from, and where is it on the page".

## 2. Locator re-verification

`build.verify_locators(ir, input_dir)` reopens each source (resolved against the
IR directory, `--input`, or the current directory) and, for a `L<n>` / `row <n>`
locator, reads the cited line plus a one-line adjacency window. It uses two
different probes, because the two kinds of claim are traceable in different
ways:

- **node**: the node's label (or id) must appear on the cited line;
- **relation**: **both endpoint ids** must appear on the cited line. Whether
  those endpoints are linked by activation, inhibition or transport is a
  scientific judgement that the renderer explicitly does not make, so an
  edge's human-readable `label` (e.g. "nuclear import") is *not* required to
  appear verbatim in the source. Requiring it produced false mismatches for
  perfectly sourced relations.

Four outcomes:

- `matched` — probe found on the cited line;
- `mismatched` — probe absent near that line, **or the line number is outside
  the file**;
- `unverifiable` — probe found only in the adjacent window / elsewhere in the
  file (for nodes), or the source file cannot be opened, or an undeclared
  source id or a locator with no number;
- `checked` / `matched` counts plus the two lists.

A locator that points past the end of the material is deliberately treated as
`mismatched`, not quietly accepted. `tests.LocatorTests` covers the happy path,
the out-of-range failure, and the edge-label case.

## 3. Data-cell provenance

`chart.py` builds a locator for every bar/point from the **real CSV row number**
and the column name (`locator_template` is overridable, default
`"{csv} row{row} col {column}"`). Error bars come from `error_column` in the
same row. A missing cell is left blank and listed in a `data_cells_missing`
warning. Nothing is interpolated, and no axis value is derived from anything
but the table.

## 4. Editing while keeping provenance

1. Edit `figure_ir.json` (not the SVG): add/remove nodes, change `rel`,
   `direction`, `evidence`, `label`, group membership, or presets.
2. Re-run `build.py` with the same `--input`.
3. Diff `provenance.json` (or the IR) to review the change. `figure.svg` is
   deterministic, so an unchanged IR yields a byte-identical SVG.

Because the source files are never modified by the renderer, `ir_sha256` and
each source's SHA-256 let a reviewer prove that the figure was built from the
same material that was supplied. `provenance.changes[]` records manual edits
declared in the IR.

## 5. `result.json` contract preservation

`build.py` reads `case.json` from `--input`, takes its `output_contract`, and
maps each field to a real artifact where one fits (`editable_source`,
`png_preview`, `pdf_export`, `result_json`, etc.). Fields with no matching
artifact keep their original value and are listed under
`_unmapped_contract_fields` — they are **never dropped or renamed**. `case_id`
is preserved verbatim. The Skill's own fields are merged under the contract
rather than replacing it.

Status, requested status, sources, uncertainty, version and notes are recorded
alongside. `limits` states plainly that the renderer does not check biology.

## 6. Independent verification checklist

1. `validation.json` -> `locators.matched > 0`, `mismatched` empty.
2. Open `figure.svg`; confirm `<text>` is selectable and layers are named.
3. Spot-check 2-3 `data-source-locator` values against the material.
4. `provenance.json` -> every source has `exists: true` and a SHA-256.
5. `result.json` -> compare its keys with `case.json`'s `output_contract`; none
   may be missing; `case_id` must match.
6. `export_report.json` -> all formats `pass`; PNG pixels equal
   `mm / 25.4 * dpi`; PDF page size matches the canvas in mm.
