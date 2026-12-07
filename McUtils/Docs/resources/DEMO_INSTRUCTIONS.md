# Demo authoring instructions

Build a focused, readable demonstration that helps the reader understand a
specific scientific workflow and interpret its results. Use the package's public
interfaces and the `Demo` builder. Read the project's instructions and inspect
the public exports in the selected package revision before writing code.

## Priorities, in order

1. **Small, easy-to-understand code blocks.** Each cell should express one
   meaningful step with a few clear statements. Prefer descriptive variables,
   explicit inputs, and direct public API calls. Keep the workflow visible.
2. **A specific use case with a clear path through it.** Choose concrete inputs
   and demonstrate the requested calculation. Keep environment detection,
   compatibility branches, repeated assertions, and defensive wrappers out of
   the instructional cells. Necessary validation belongs in setup or helpers;
   a branch belongs in the notebook when it is part of what the reader is learning.
3. **Visually comprehensible Readout-based outputs.** Present results through
   readable Readouts with useful plots, tables, summaries, and appropriate scenes.
   Move Readout construction into a helper module/package when its implementation
   is incidental to the scientific lesson.
4. **Clear sections and concise mathematical exposition.** Give the reader enough
   mathematics and context to interpret the visuals. Use Markdown, alerts, and
   cards to highlight the important assumptions, observations, and conclusions.
   Keep derivations and background proportional to the use case.

Apply these priorities when deciding what to expose, move into helpers, or omit.

## Notebook structure

Start with a title and a concise description of the calculation and model.
Use Markdown headings as section markers. A useful
sequence is:

1. **Inputs and assumptions:** the system, parameters, units, and approximation.
2. **Model:** the essential relationship or equations behind the calculation.
3. **Calculation:** a short sequence of cells showing the package workflow.
4. **Results:** targeted Readouts and the explanation needed to read them.

Combine sections when that improves the flow. Place explanations next to the
calculation or visual they support; avoid a long introductory theory chapter.

Give most code cells one purpose: define inputs, perform a calculation, or display
a result. A few lines per cell is a useful default, rather than a rigid line limit.
Keep related statements together and avoid splitting a simple expression merely
to create more cells. Import the required public symbols clearly near their use
or in a short setup cell.

Use McUtils for supported numerical, parsing, layout, and scientific utilities;
use Psience for supported molecular and quantum-chemical calculations. Inspect
and reuse existing functionality before proposing an extension. Follow the
project's approval rules for alternatives. Keep the central scientific operation
and its important parameters in the notebook even when supporting work uses helpers.

## Keep setup and robustness outside the lesson

Use the demo launcher to prepare the environment. Declare extra dependencies in
`environment.yml`; keep installation commands and environment-manager selection
out of notebook cells. Target the chosen package versions directly. When a demo
depends on specific McUtils/Psience behavior, use full commit SHA requirements.

Avoid repeated `hasattr` checks, import fallbacks, catch-all `try`/`except` blocks,
and alternative implementations around ordinary workflow steps. Put necessary
input validation, file handling, and helpful error messages in the supporting
code. Keep a domain condition visible when it changes the scientific meaning of
the calculation. A failed calculation must remain visible; do not replace it
with fabricated results or silently switch the model being demonstrated.

Choose small inputs and a practical runtime. State units and approximations.
For stochastic examples, make the relevant randomness reproducible. Label toy
models and precomputed data honestly and retain their provenance.

## Design the results around Readouts

Prefer the result object's existing `to_readout(...)` interface when available,
and select the sections relevant to the question. Otherwise, compose the existing
public `McUtils.Readouts` components in a small helper. Verify available sections
and signatures in the target revision rather than assuming every object has the
same Readout interface.

- Give each result a clear title and each visual a specific purpose. Include axis
  labels, units, useful legends, and a brief caption explaining what to notice.
- Use compact tables or fields for important numerical values. Keep large arrays,
  verbose object representations, and long diagnostic logs out of the main flow.
- Keep labels, colors, scales, and units consistent across comparisons. Arrange
  related results together without making the output too wide to read normally.
- Keep the underlying numerical data attached to plots and tables. Preserve
  semantic field/column names, quantities, and canonical units; follow the
  [Readout guidelines](../../Readouts/resources/READOUT_GUIDELINES.md) when adding
  Readout content or adapters.
- Use existing McUtils plotting and layout components. For molecular visuals,
  prefer Psience's public plotting/animation APIs with the X3D backend, preserving
  default molecular styling, bond orders, units, and native playback controls.

Readout styling, table preparation, and scene assembly may live in a bundled
helper module or package. A notebook can then compute its result and call one
clearly named display helper. Keep helpers small and discoverable, document their
inputs, and keep the notebook's important scientific choices explicit. If the
demo teaches Readout construction itself, expose that construction in its cells.

## Mathematics, Markdown, alerts, and cards

Introduce the equation needed to understand the next computation or figure.
Define its symbols, state the relevant assumptions and units, and connect those
symbols to the notebook's variables and plotted quantities. Usually one or two
equations and a short paragraph are enough for a section. Include additional
derivation only when it is needed to explain the requested behavior.

Use Markdown headings, inline mathematics, displayed equations, short lists, and
selective emphasis. Use the package's existing alert/card components or Readout
panels for a key assumption, limitation, observation, or takeaway. Plain Markdown
blockquotes with labels such as **Assumption** or **Observation**
also work. Choose formatting supported by the target notebook renderer.

Keep callouts selective and concise. Give a card one clear message or coherent
group of results. Put an interpretation beside its visual and support it with
the calculated data. Do not hard-code changing numerical conclusions into prose.

## Package the demo

Keep shared presentation/export helpers in the `McUtils.Docs.DemoHelpers`
package. Import the package as a module and qualify its functions:

```python
from McUtils.Docs import DemoHelpers
from McUtils.Readouts import line_chart

report = DemoHelpers.publish(
    "result", "Calculation results", "Model and result details.",
    DemoHelpers.fields("Parameters", {"temperature": 298.15}),
)
```

Use the public Readouts/Plots functions directly for functionality already
provided there. Do not copy `demo_readouts.py` or `readout_export.py` into bundles.
Helpers specific to one scientific calculation may stay with that demo.
Keep the calculation, model assumptions, numerical results, and factual captions
visible. Do not add question, exercise, or next-experiment framing sections.

Prefer a notebook built from explicit `("markdown", text)` and `("code", source)`
cells through `Demo(cells=...)`, or supply a predefined notebook through
`Demo(notebook=...)`. The builder reuses `NotebookWriter`; do not introduce another
notebook writer or command-line authoring interface.

For a predefined notebook with helpers and data, adapt this example to real paths:

```python
from McUtils.Docs import Demo

Demo(
    "Specific use case",
    notebook="example.ipynb",
    files={
        "demo_helpers": "support/demo_helpers",
        "data": "inputs",
    },
).write("demo_bundle")
```

The `files` keys are destinations inside the bundle; values are source files or
directories. Keep data paths relative to the demo directory. Plain helper modules
can be imported from there. Installable local projects or wheels also need their
bundled paths declared in the environment's pip dependencies. All additional
packages must be declared in `environment.yml`, including display dependencies.

`packages=(...)` selects the installed projects and replaces the default
McUtils/Psience list; it also accepts named Git requirements pinned to full SHAs.
`launcher_scripts={...}` replaces individual launcher templates when necessary.
Use the builder's existing notebook, script, and REPL launch behavior.

## Descriptions, downloads, and portfolio indices

`Demo` and `DemoPortfolio` are public objects in `McUtils.Docs`. Give a demo an
explicit `description="..."`, or supply a README whose first prose paragraph
describes the scientific task. Leading Markdown/RST headings and blank lines are
skipped. README filenames are matched without case sensitivity, in this order:
`README.md`, `README.rst`, `README.txt`, `README`. Missing READMEs give an empty
description. An explicit empty string suppresses the inferred description;
assign `None` to infer it again. Only explicit descriptions are saved in
`demo.json`, so an inferred description follows later README edits.

For example, a `README.md` can start with:

```markdown
# Water isotope shifts

Replace a hydrogen mass with deuterium and compare the vibrational frequencies
and molecular mode animations.

Further instructions and scientific background go here.
```

Load an existing demo with `Demo.from_directory("demos/water_isotope_shift")`.
`demo.archive()` writes `demo.zip` with the entire demo folder, including its
hidden `.demo.py` bootstrap and launchers. It excludes generated `.demo`
environments, Git metadata, Python caches, and notebook checkpoints. An alternate
archive path can keep downloads outside the scientific bundle. Existing archives
are protected unless `overwrite=True` is passed.

```python
from McUtils.Docs import DemoPortfolio

portfolio = DemoPortfolio(
    "demos",
    title="Molecular spectroscopy demos",
    description="Explore molecular structures, vibrational models, and spectra.",
)
portfolio.build()
```

This discovers immediate child folders containing `demo.json`, writes
`demos/index.html`, and creates `demos/downloads/<demo folder>/demo.zip`.
Each card uses the demo name and description. Readout links default to sibling
`readouts/<demo folder>.html` or `readout.html` inside the demo. A demo can set
`readout=` to a different path, relative to its own folder, or an HTTPS URL.
Without a readout, the card links to the notebook or script. Downloads and local
readouts use relative, URL-encoded links, suitable for GitHub Pages project sites.
The default index includes instructions for downloading and launching demos.

### Card thumbnails

Supply an optional static image with `Demo(thumbnail="thumbnail.png", ...)` and
include it through `files={"thumbnail.png": source_image}`. An authored demo also
discovers `thumbnail.png`, `thumbnail.svg`, `thumbnail.webp`, `thumbnail.jpg`, or
`thumbnail.jpeg` in its own folder. The standard card places the thumbnail below
the title and description, above the readout and download links.

Choose the demo's most distinctive scientific figure. Prefer images containing
molecules: structures with mode displacements, reaction geometries, signed
densities, or molecular wavefunction isosurfaces are useful examples. A simple
potential surface is usually a weaker choice when a more unique molecular figure
is available. Use a static export or capture of the native McUtils/Psience visual,
with a clear composition that remains legible at card size.

For an X3D molecular figure, use its native `savefig` export:

```python
figure = molecule.plot(backend="x3d")
figure.savefig("thumbnail.png")
```

PNG export may require Playwright and its Chromium browser. Export the scientific
figure itself rather than capturing the surrounding Readout page.

Use a demo-relative image path so the image travels with the bundle and the
GitHub Pages build. HTTP(S) image URLs are also accepted. A demo without an image
keeps its text-only card. Custom templates can use `thumbnail_html` or the escaped
`thumbnail_url` and `thumbnail_alt` fields to place the image differently.

Use `recursive=True` to discover demos inside grouping folders. Discovery stops
at each demo root and skips generated environments. Alternatively, pass
`demos=[demo_a, demo_b]` to control membership and order. Indexing reads metadata
and files; it does not execute notebooks/scripts or prepare environments.

`build("readouts/index.html")` places the index at another path relative to the
portfolio folder and adjusts its links. Absolute output paths are also accepted.
`build(create_archives=False)` uses available archives without creating new ones.
`downloads_directory=None` uses each demo's existing archive or its local
`demo.zip`; the default keeps generated archives in a separate downloads tree.

### File-backed templates

The default index and card are separate files in `Docs/resources/templates`:

- `templates/demo_index.html`: the complete page, styles, and launch instructions.
- `templates/demo_card.html`: the layout of a single demo entry.

`DemoPortfolio` uses the existing `McUtils.Formatters.ResourceLocator` and
`TemplateEngine`, following the Docs template conventions. Supply a directory
containing one or both replacement files; omitted files fall back to the bundled
templates. A list of directories is searched in order. An explicit
`ResourceLocator` supplies the entire search policy.

```python
portfolio = DemoPortfolio("demos", templates_directory="site_templates")
portfolio.build()

# Or select an entirely different index file:
portfolio = DemoPortfolio("demos", index_template="site_templates/table.html")
portfolio.build("table.html")
```

`index_template=` and `card_template=` accept resource names or existing file
paths. Templates use the normal Docs `{field}` syntax. Double literal braces
(`{{` and `}}`) in CSS or JavaScript. Additional keyword arguments to
`DemoPortfolio` become index template parameters.

Index fields are `title`, `description`, `demo_count`, `cards`, `demos`, and
`empty_message`. `cards` is the already-rendered card HTML; `demos` is an ordered
list of entry dictionaries for indices that use their own table/list layout.
Each entry supplies `id`, `name`, `description`, `python`, `kind`, `url`,
`readout_url`, `download_url`, `name_link`, `primary_link`, `download_link`,
`thumbnail_url`, `thumbnail_alt`, `thumbnail_html`, and the underlying `demo`
object. Text and URL fields are HTML-escaped; link fields, `thumbnail_html`,
and `cards` contain HTML. A custom template that reads raw attributes
from `demo` is responsible for escaping those values.

For example, a minimal replacement index file is:

```html
<!doctype html>
<html lang="en">
<meta charset="utf-8">
<title>{title}</title>
<h1>{title}</h1>
<p>{description}</p>
<main>{cards}</main>
</html>
```

## Include portfolios in the standard documentation build

Place runnable demo folders under `<repository>/ci/demos`, with their executed
HTML and associated export assets in `ci/demos/readouts`. For example:

```text
ci/demos/
  water_isotope_shift/
    README.md
    demo.json
    demo.ipynb
    environment.yml
    .demo.py
    launch.sh
    launch.cmd
    launch.ps1
  readouts/
    water_isotope_shift.html
```

When `DocBuilder(root=..., target=...)` finds `root/ci/demos`, it copies the tree
into `target/demos` and builds the portfolio there. Generated environments,
Git metadata, Python caches, and notebook checkpoints are excluded. The source
demo tree is unchanged: generated indices and ZIP downloads live in the docs
output. The documentation build does not execute the demos or install their
dependencies; prepare the executed readouts beforehand.

The standard McUtils and Psience `ci/build_docs.py` scripts already pass `root`
and `target`, so this convention requires no additional build-script arguments.
Pass `demos=False` to disable discovery, a different folder to select a source,
or a dictionary to configure the native portfolio:

```python
DocBuilder(
    # ... existing package, root, target, and config options ...
    demos={
        "directory": "ci/demos",
        "title": "Molecular spectroscopy demos",
        "recursive": True,
        "index_template": "spectroscopy_index.html",
    },
).build()
```

By default, demo templates use the documentation builder's existing resource
locator, including repository template overrides. Set `templates_directory` in
the demo options to give the portfolio its own template search path. The demo
source and publication folders must be separate.

The standard Pages workflow builds the API docs with Jekyll, then copies
`ci/docs/demos` into `_site/demos` before uploading the existing Pages artifact.
This preserves the standalone HTML, styles, and scripts exactly. The repository
documentation navigation links to `/McUtils/demos/` or `/Psience/demos/`.
The Demos link is generated only when a demo source is present and enabled, so
the framework and workflow changes can be merged before the demo content.
Keep readouts and local assets within the demo tree and use relative paths so
the published tree remains portable under either repository prefix.

## Review before delivery

- Restart the kernel and run the notebook in order using its declared environment.
  Check that it does not rely on hidden state or the author's filesystem.
- Inspect rendered outputs, including Readouts, mathematics, alerts/cards, and
  interactive scenes. Check readability, missing outputs, clipping, units, and
  captions. Report any rendering or execution checks that could not be performed.
- Check that every code cell advances the use case and that each visual is
  supported by enough explanation to understand it.
- Confirm that scientific calculations remain visible and incidental display or
  setup machinery has been moved into helpers where appropriate.
- Verify that companion files and declared packages are sufficient to run the
  demo from a relocated bundle, within the project's authorized validation scope.
- Deliver the notebook, launchers, dependency declaration, and required helpers
  together. Preserve existing project files and follow its draft/patch rules.
