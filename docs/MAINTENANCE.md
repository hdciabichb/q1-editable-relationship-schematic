# Maintenance guide

## Module map

| File | Responsibility | Change here when... |
| --- | --- | --- |
| `prims.py` | Rect, text metrics, boundary intersection, path sampling, collision math | geometry primitives or text-width estimates change |
| `ir.py` | vocabulary loading, presets, normalisation, validation, status gate | a new field, a new validation rule, a new preset type |
| `layout.py` | ranking, bands, panel grid, node/edge placement, routing, labels, legend, geometry lint | layout or a new check |
| `svg_out.py` | SVG serialisation, layers, `data-*` attributes, markers | editable-source format changes |
| `raster_out.py` | Matplotlib PNG/PDF/EPS/TIFF backend | raster/vector rendering changes |
| `chart.py` | CSV reading, bar/line data panels, error bars, cell locators | a new chart type |
| `check.py` | read-back inspection of SVG/PNG/PDF/TIFF/EPS | a new export parameter to verify |
| `build.py` | pipeline, path resolution, locator verification, contract mapping, all JSON reports | output contract or report fields change |
| `bootstrap.py` | rule-based drafting, always-valid IR, uncertainty | extraction heuristics change |
| `rules/*.json` | relation vocabulary, palettes, export presets | colour, marker, legend or preset changes (no Python edit needed) |
| `schema/figure_ir.schema.json` | structural validation | the IR shape changes |
| `tests/test_loom.py` | regression suite | any behaviour change |

## Common changes

**Change a colour, marker, or relation set.** Edit `rules/relations.json`.
`ir.reset_vocabulary()` reloads it at import and before every build, so no
Python change is needed. Add tests for new markers: `_marker()` in `layout.py`
must support the new shape. `tests.test_relations_json_is_the_runtime_vocabulary`
guards JSON/runtime consistency.

**Add a palette.** Add an entry under `rules/palettes.json -> palettes` with
`relations` (colour per relation id) and `roles` (`fill`/`stroke` per role).
The preset is applied only when the IR sets `style.palette`. Always list all
relation ids you want to override; `apply_preset` resets the vocabulary first,
so partial overrides are deterministic.

**Add an export preset.** Add an entry under `rules/journals.json -> journals`
with `canvas`, `style`, and `exports`. Only unset IR fields are filled. Keep the
file's disclaimer that these are engineering reference values, not any
publisher's official specification.

**Add an export format.** In `build.py` add the writer, add the artifact to
`artifacts`, add a `check.check_<fmt>()` read-back function in `check.py`, and
remove the format from `ir.UNSUPPORTED_EXPORTS`. Until all three exist, the
format must remain reported as unsupported — never ship a writer without a
read-back check.

**Add a relation type.** Add it to `rules/relations.json` with `directed`,
`marker`, `color`; update `schema/figure_ir.schema.json`'s `rel` enum; add the
marker to the legend and, if it is a new shape, to `_marker()`; add a validation
test.

**Add a lint rule.** Add the check in `layout.lint_scene()` (or raise
`scene.error()`/`scene.warn()` during layout), then assert its effect in
`tests/`. Remember `build.py` merges both `built["lint"]["errors"]` and
`["warnings"]` into the lint passed to the status gate — a new `scene.error`
must reach the gate to be meaningful.

## Versioning

- `SKILL.md` frontmatter `version` and `build.SKILL_VERSION` must match.
- `ir.IR_VERSION` tracks the IR format; bump it for a breaking field change.
- `CHANGELOG.md` records each change with a date.
- Re-run the full suite and the end-to-end scenarios in `docs/VALIDATION.md`
  before considering a release ready.

## Test and release checklist

```bash
python -m unittest discover -s tests -v
python -c "import json,jsonschema;jsonschema.Draft202012Validator.check_schema(json.load(open('schema/figure_ir.schema.json')))"
```

Before packaging the Skill for submission:

- [ ] Every file is UTF-8 text; no binary assets, no symlinks.
- [ ] File count <= 50, each file < 500 KB, total < 2 MB.
- [ ] No API keys, tokens, passwords, account ids, or private absolute paths.
- [ ] `SKILL.md` has valid `name` + `description` frontmatter.
- [ ] Examples are labelled as examples and contain no official case data.
- [ ] `GITHUB_URL.txt` (if claiming the bonus) points to an anonymously
      accessible location of this exact version.
- [ ] Docs match the code (especially status names, field names, file list).
- [ ] `python -m unittest discover -s tests -v` passes.

## Reproducibility

The same IR produces a byte-identical `figure.svg` and byte-identical JSON
reports except for `generated_at` timestamps. `tests.test_rebuild_is_byte_identical`
asserts the SVG part. When debugging a difference, compare
`provenance.json -> ir_sha256` first: a different hash means a different input,
not a rendering bug.
