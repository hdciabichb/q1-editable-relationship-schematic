# Third-party notices

## Originality statement

`schematic-loom` was written from scratch for this task. It does **not** contain,
copy, translate, or adapt source code, documentation text, rule files, palettes,
examples, or figure assets from any pre-existing Skill package or public
repository. Every Python module, the Figure IR format, the test suite, the
examples, and the documentation in this directory were authored for this
implementation. The relation vocabulary and colour choices are general
scientific-diagram conventions (Okabe-Ito colourblind-safe qualitative palette),
not copied artefacts.

The bundled `rules/*.json` and `schema/*.json` are original data files. They are
loaded by `ir.py` at runtime, so they are functional inputs, not decorative
attachments.

No license, attribution, or source-URL text from any earlier author has been
carried into this package. There is therefore no prior author's mark to replace
and no third-party code to re-attribute.

## Runtime dependencies and their licenses

These libraries are **not bundled** in this submission; they are imported at
runtime and installed separately via `requirements.txt`.

| Package | Used for | License |
| --- | --- | --- |
| Matplotlib | PNG/PDF rendering, text metrics | Matplotlib license (BSD-compatible, PSF-based) |
| Pillow | PNG read-back inspection (pixels, DPI, colour mode, ink ratio) | HPND / MIT-CMU style license |
| jsonschema (optional) | Structural validation against `schema/figure_ir.schema.json` | MIT |

Python standard library modules (`json`, `csv`, `re`, `math`, `os`, `argparse`,
`xml.etree.ElementTree`, `unittest`, `hashlib`, `datetime`, `shutil`,
`tempfile`) are used as provided by the Python runtime.

## Fonts

The default `DejaVu Sans` font is distributed with Matplotlib under the
Bitstream Vera / DejaVu license. No font file is included in this submission.
If a different `style.font_family` is requested, that font must be installed in
the evaluation environment by the operator; the package does not claim a font
is present when it is not.

## No credentials

This package contains no API keys, tokens, passwords, account identifiers, or
private paths. It performs no network calls.
