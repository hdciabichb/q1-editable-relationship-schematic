# Validation evidence

> **What this is:** checks actually executed on this machine while building this
> Skill, on the delivered code. **What this is not:** an official competition
> evaluation, a score, a case result, a hidden-case run, or a platform
> trajectory. No score, reward, model trace or evaluation outcome is claimed
> here. The examples used are synthetic self-tests (`examples/README.md`).

Environment: Windows, Python 3.13.12, with Matplotlib, Pillow and (for the
optional schema check) jsonschema 4.26.0. All runs used
`PYTHONDONTWRITEBYTECODE=1`.

## 1. Regression suite

```
python -m unittest discover -s tests -v
Ran 63 tests in ~20s -- OK (1 skipped: PDF extraction needs pdftotext)
```

Coverage: IR validation (duplicate ids, group members, group cycles, undeclared
sources, missing locators, vocabulary, undirected/directional conflict),
geometry (border anchoring, no edge through a foreign node, marker presence,
label/box separation, rank order under `reverse`), exports (three deliverables,
PNG pixels/DPI, SVG live text and named layers and `data-source-locator`, PDF
text operators and page size, deterministic rebuild, unsupported format
reported not faked, forced `success` overridden by a failing reader, CMYK keeps
a readable RGB PNG), status gate, data panels (cell binding, missing column),
bootstrap (entity/relation extraction, no unknown groups, translocation
destination is not a residence, empty input still renders), bundled rules
(JSON/runtime vocabulary consistency, palette isolation, journal preset,
unknown preset rejected), and locator verification (matching, out-of-range,
edge labels not required verbatim), and the 1.3.0 additions below.

1.3.0 additions: Latin words are never split by wrapping (`EGFR`, `DUSP6`,
`p-ERK`) while Chinese still breaks per character and the overflow merge keeps
its spaces; a `vector_export` contract key maps to `figure.pdf` and never to
`export_report.json`; all seven documented SVG layers are emitted even when
empty; a long-format table (`group,day,mean,sd`) is pivoted into one series per
condition with row-paired error columns, and its bars read the right cells;
「A与B结合」 followed by 「A激活B」 yields exactly one arrow; 「ERK在细胞核内促进…」
takes ERK as the subject rather than 细胞核; synthetic node ids do not create
false locator mismatches.

## 2. End-to-end scenario matrix

Each row is a real invocation of `build.py` or `bootstrap.py`. `lintE` /
`lintW` are geometry error / warning counts; `loc` is matched/checked locators;
`files` is the number of figure artifacts written.

| Scenario | Command path | status | export | lintE | lintW | loc | mis | files |
| --- | --- | --- | --- | ---: | ---: | --- | ---: | ---: |
| Hand-written IR | `build.py` + `examples/minimal` | `success` | pass | 0 | 2 | 15/15 | 0 | 3 |
| Autopilot draft | `bootstrap.py` + same material | `success` | pass | 0 | 1 | 13/13 | 0 | 3 |
| Data chart | `build.py` + `examples/data_panel` | `success` | pass | 0 | 0 | 0/0 | 0 | 3 |
| Chinese material, autopilot | 6 Chinese sentences (激活/转运/否定) | `success` | pass | 0 | 2 | 16/16 | 0 | 3 |
| Two panels, autopilot | 4 English sentences + `group,day,mean,sd`, 180 x 200 mm | `success` | pass | 0 | 1 | 9/9 | 0 | 3 |
| EPS + TIFF requested | `build.py`, exports svg+eps+tiff | `success` | pass | 0 | 2 | 15/15 | 0 | 4 |
| JPG requested | `build.py`, exports svg+jpg | `partial` | **fail** | 0 | 2 | 15/15 | 0 | 1 |
| Invalid IR | edge to non-existent node | `failed` | — | — | — | — | — | 0 |
| Tiny canvas | 60 x 40 mm | `partial` | pass | **24** | 31 | 15/15 | 0 | 3 |
| CMYK requested | `style.color_space = CMYK` | `success` | pass | 0 | 2 | 15/15 | 0 | 3 |
| Empty input | only `case.json` | `partial` | pass | 0 | 1 | 0/0 | 0 | 3 |
| Preset `single_column` (8 ranks) | `journal: single_column` + print palette | `partial` | pass | **15** | 15 | 15/15 | 0 | 3 |
| Preset `single_column` (4 ranks) | same preset, Chinese 4-node material | `success` | pass | 0 | 2 | 7/7 | 0 | 3 |

Notes on the non-green rows — all are intended behaviour:

- **EPS + TIFF requested**: `figure.svg`, `figure.eps` and `figure.tiff` are all
  written and each passes its read-back check (`%%BoundingBox` and font
  resources for EPS; pixels/DPI/mode for TIFF). Status is `success`.
- **JPG requested**: only `figure.svg` is written; `export_report.json` records
  `jpg` as `fail` with "this skill has no jpg writer". No substitute file is
  created, status is `partial`.
- **Invalid IR**: `result.json` says "the figure IR did not validate; nothing
  was rendered rather than guessing"; no SVG exists.
- **Tiny canvas**: geometry lint reports 24 errors (nodes out of canvas /
  outside bands) and the status is downgraded even though all three files were
  produced and the export checks pass. This is the status gate doing its job.
- **Empty input**: one explicit `material not parsed` node, one
  `extraction_failed` uncertainty entry, status `partial`.
- **CMYK**: `export_report.json` carries `color_space_note` explaining that PNG
  has no CMYK encoding; the PNG remains RGB and readable.
- `lintW=1..2` in clean rows are explanatory warnings, not defects:
  `cycle_broken` (a feedback edge is drawn but excluded from ranking) and
  `vertical_slack_distributed` (bands stretched to fill the panel height).
- `loc=0/0` for the data-chart and empty-input rows means no IR node/edge
  locators were declared in those cases; chart provenance is cell-level and is
  recorded as `data-source-locator` attributes on the bars instead.
- **Preset `single_column` with eight sequential ranks is a capacity finding, not
  a crash**: 89 mm leaves 47 mm of column space once the legend is placed, and
  six rank columns need 126 mm.  The layout steps the node font down towards
  `min_font_pt`, reports `canvas_overflow` and `text_overflow`, and the gate
  downgrades the run to `partial`; it never draws overlapping boxes.  The same
  preset on a four-rank pathway is `success`.  A real fix is to wrap ranks onto
  a second row, which this version does not do (see `LIMITATIONS.md`).

## 3. Deliverable inspection (hand-written IR run)

| Check | Observed |
| --- | --- |
| SVG named layers | `canvas`, `compartments`, `relations`, `entities`, `relation-labels`, `legend`, `title-and-panels` |
| Live `<text>` elements | 29 |
| `data-source-locator` attributes | 26 |
| `node_*` / `edge_*` ids | 7 / 12 (ids plus markers) |
| Empty `relation-labels` layer present | yes (all seven documented layers always emitted) |
| SVG declared size | `180mm x 110mm` |
| SVG minimum font | 5.9 pt (above the 5 pt floor) |
| PNG | 2126 x 1299 px, RGB, DPI metadata 299.9994 (= 300) |
| PNG expected from mm | 180 / 25.4 x 300 = 2126; 110 / 25.4 x 300 = 1299 |
| PDF | `/MediaBox` matches 180 x 110 mm, text operators present |
| `export_check` | svg / png / pdf all `pass` |

`result.json` contract check: `examples/minimal/case.json` declares
`output_contract` = `editable_source`, `png_preview`, `pdf_export`,
`result_json`. All four keys are present in `result.json`, `case_id` is
preserved verbatim (`example-synthetic-mapk`), and no contract field was
dropped or renamed.

## 4. Visual inspection

The generated PNGs were opened and inspected. For the pathway figure: all
arrowheads and the inhibition bar terminate outside the node boxes; no line
passes through a box; edge labels (`phosphorylation`, `negative feedback`,
`nuclear import`, `proposed feedback`) sit clear of lines and compartment
borders; the legend lists the relation markers, entity roles and evidence line
styles actually used. For the bar chart: two series with error bars, Y label
"Relative expression (fold change)", X label "Time after treatment", readable
tick labels, complete legend, no clipping. No blocking visual defect was found
in either.

## 5. Package integrity and originality

Scan over the delivered text files (before this file and `GITHUB_URL.txt` were
added):

| Check | Observed |
| --- | --- |
| File count | 33 (limit 50) |
| Total size | 242,708 bytes (limit 2 MB) |
| Largest file | `layout.py`, 42,650 bytes (limit 500 KB) |
| Symbolic links | 0 |
| `__pycache__` dirs | 0 |
| Non-UTF-8 files | 0 |
| Files containing a NUL byte (binary) | 0 |
| Strict credential scan | 0 hits |
| Byte-identical collisions with the public upstream checkout (24 files) | **0** |
| Prior-author / upstream trace strings (`hehekevin`, `boerproduct`, `week4`, `grok`, `SOURCE_CLEANUP`, `P0_REMEDIATION`, challenge id) | 0 hits |

A first pass with a loose keyword regex reported hits on the ordinary
identifier `token` in `bootstrap.py` and on explanatory sentences in the
notices; a strict pattern (assignment-form keys, `sk-`/`ghp_` tokens, AWS
access-key shape) found none. The loose hits are identifiers and prose, not
credentials.

Originality was also checked by hashing every file in the public upstream
checkout and every file in this package: there is no shared file content. This
implementation was written from scratch; see `THIRD_PARTY_NOTICES.md`.

## 5b. Final submission package

The directory mirrored into the deliverable zip contains **35 UTF-8 text
files, 342,226 bytes total**, largest file 49,528 bytes (`bootstrap.py`),
0 symbolic links, 0 `__pycache__` directories, 0 non-UTF-8 files, 0 files with
a NUL byte, and 0 strict-credential hits. Byte-identical collisions with the
24-file public upstream checkout: **0**. All within the 50-file /
500 KB-per-file / 2 MB-total limits.

`GITHUB_URL.txt` is present at the package root in the required two-line form
(first line link, second line the relative path of the work inside the
submission). Whether the link resolves is checked separately from this local
validation and is reported in the delivery report, not assumed here.

## 6. What was not verified here

- The three official fixed cases, the platform's baseline/Skill comparison,
  any LLM Judge scoring, or the Harbor trace gate — these belong to the
  competition platform, not to a local self-test.
- Real biological correctness of the example (the material is synthetic).
- Fonts other than `DejaVu Sans` and the CJK chain resolved by glyph coverage
  (the test container ships `Noto Sans SC` / `Noto Serif SC` only, both as light
  variable fonts, which is why the raster preview is stroked), and JPG output
  (no writer).
- Behaviour inside the evaluation container itself; paths and dependency
  installation there are described in `README.md` but were not executed here.

## 7. Reproducing

```bash
cd <skill directory>
python -m unittest discover -s tests -v
python build.py --ir examples/minimal/figure_ir.json --input examples/minimal --out /tmp/loom-hand
python bootstrap.py --input examples/minimal --out /tmp/loom-auto --work /tmp/loom-work
python build.py --ir examples/data_panel/figure_ir.json --input examples/data_panel --out /tmp/loom-chart
```
