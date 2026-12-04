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

Start with a title, the scientific question, and a short statement of what the
reader will calculate and see. Use Markdown headings as section markers. A useful
sequence is:

1. **Inputs and assumptions:** the system, parameters, units, and approximation.
2. **Model:** the essential relationship or equations behind the calculation.
3. **Calculation:** a short sequence of cells showing the package workflow.
4. **Results:** targeted Readouts and the explanation needed to read them.
5. **Interpretation:** what the results show and, when useful, one parameter to vary.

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
  [Readout guidelines](../Readouts/resources/READOUT_GUIDELINES.md) when adding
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
blockquotes with labels such as **Assumption**, **Observation**, or **Try this**
also work. Choose formatting supported by the target notebook renderer.

Keep callouts selective and concise. Give a card one clear message or coherent
group of results. Put an interpretation beside its visual and support it with
the calculated data. Do not hard-code changing numerical conclusions into prose.

## Package the demo

Prefer a notebook built from explicit `("markdown", text)` and `("code", source)`
cells through `Demo(cells=...)`, or supply a predefined notebook through
`Demo(notebook=...)`. The builder reuses `NotebookWriter`; do not introduce another
notebook writer or command-line authoring interface.

For a predefined notebook with helpers and data, adapt this example to real paths:

```python
from McUtils.Scaffolding import Demo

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
