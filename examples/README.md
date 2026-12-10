# Examples — synthetic self-test cases only

**These are examples, not official competition cases and not the output of any
platform evaluation.** The material text is deliberately synthetic and does not
describe a real biological finding. Do not submit these files, or figures built
from them, as if they were formal case results. They exist to let another person
or Agent run the Skill end to end and verify that it works.

## `examples/minimal/`

A hand-written Figure IR for a small synthetic signalling cascade, plus the
text material it cites. Locators like `L2` refer to line numbers in
`material.txt`. Useful for checking arrowheads, compartment frames, labels and
the legend.

```bash
python build.py --ir examples/minimal/figure_ir.json \
                --input examples/minimal --out /tmp/loom-minimal
```

Also used to exercise the automatic drafting path:

```bash
python bootstrap.py --input examples/minimal --out /tmp/loom-auto \
                    --work /tmp/loom-work
```

`bootstrap.py` copies nothing from the bundled IR — it re-reads the material and
builds its own IR, so this is a genuine extraction test.

## `examples/data_panel/`

A single-panel bar chart read from a real `data.csv` (two series with error
bars), demonstrating cell-level provenance and the "missing column" failure
mode.

```bash
python build.py --ir examples/data_panel/figure_ir.json \
                --input examples/data_panel --out /tmp/loom-chart
```

Change `panels[0].data.series[0].column` to a name that is not in the CSV
header to see the panel abort with a lint error and `result.json` downgrade to
`partial` instead of inventing numbers.

## What the examples deliberately do not contain

- No real experimental data, measurements, or literature claims.
- No official `case.json` with a real `output_contract` from the platform.
- No pre-rendered figures. Figures are produced at run time into `--out`.
- No binary assets; every file in this directory is UTF-8 text.
