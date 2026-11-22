"""
The instructions a report server gives a model (the MCP ``initialize`` text), at three context levels.

``context_level`` trades how much the model is told for how much it has to read on every request:

1. ``compact`` — for small or slow models (tested on a 30B model that ran out of time, not out of rules): the
   sources and their templates are listed in the instructions (no ``list_sources`` / ``describe_source`` round
   trips while the catalog is small), the instructions are short, tool descriptions are one sentence, every change
   returns the report's block order, and results say what to do next (``next``).
2. ``standard`` — the v2 behaviour: full descriptions, receipts without the order, the model reads the report with
   ``outline`` / ``compile``. The default.
3. ``full`` — everything in ``standard`` plus the reasons behind the rules, for models that plan several steps
   ahead.

Every level tells the model, strongly, to write values from the data as placeholders (``{r3.frequency[2]}``): the
server writes the number and its unit, so nothing is mistyped or given in the wrong unit. Readout data is shown as
placeholders too (``peek`` lists a section's columns and their placeholders; ``expand=true`` gives the text with the
values), and a number that does not come from the data is written ``{=300 K}``. Typing numbers is allowed by default:
the number check is opt-in (``policy="grounded"``) and the instructions describe it only then. Things switched on by the
owner, not by the level: computed values (``derived``), the ``apply_edits`` tool, ``autolink`` and the grounded policy;
the instructions mention them only when they are on.

The guards (the number check when it is on, citations, locks) are the same at every level: a level changes what the
model is shown and which conveniences it gets, never what the server accepts.
"""

from .Templates import find_report_template

__all__ = ["CONTEXT_LEVELS", "context_level", "REPORT_INSTRUCTIONS", "report_instructions", "catalog_summary",
           "DERIVED_NOTE", "APPLY_EDITS_NOTE", "ADVICE_NOTE", "GROUNDED_NOTE", "AUTOLINK_NOTE"]

CONTEXT_LEVELS = {"compact": 1, "standard": 2, "full": 3}


def context_level(level):
    """``1``, ``2`` or ``3`` from a number or a name (``compact``, ``standard``, ``full``)."""
    if isinstance(level, str):
        if level in CONTEXT_LEVELS:
            return CONTEXT_LEVELS[level]
        if level.isdigit():
            level = int(level)
    if isinstance(level, bool) or level not in (1, 2, 3):
        raise ValueError(f"context_level must be 1, 2, 3 or one of {list(CONTEXT_LEVELS)}, got {level!r}")
    return level


# the mentions of the ``values`` tool in REPORT_INSTRUCTIONS (left out when the tool is not offered)
_VALUES_A = ("; values(block_id) lists a block's placeholders again, and values(block_id, column) gives every row of a "
             "column with its placeholder")
_VALUES_B = " (or values(block_id, column) for one column's rows)"

REPORT_INSTRUCTIONS = """\
You are building a report from readouts of named sources. You choose and order content and write short captions and
prose; the server renders everything.

Start with list_sources, then describe_source for the sources you use: it shows the sections and the source's report
template. If the requested source is not listed, tell the user which sources are available and stop; do not substitute
another source or write about it from memory. apply_template builds a source's standard report in one call (optionally
with some of its optional sections); then adjust with add_readout, add_heading, add_text, edit_text, set_caption, move,
move_section, move_source and remove.

Two kinds of names: a source handle (hoh) and section name (frequencies) are for describe_source, peek, add_readout and
apply_template; a block id (h1, r2, p1), from any receipt, outline or compile, is for after, under, cites, move,
edit_text, set_caption and remove. `after` is one block id; to add under a heading use `under` with its id. Moving a
heading does not move what is under it; move_section does. move_source(handle, after) moves all sections of one source.
Every change returns a receipt that ends with `order`, the report's blocks in order, so you do not need to look the
report up again.

To see what changed, call diff: since='last_change', since='template' (since apply_template) or since='start'; checkpoint(label)
records your own baseline for diff(since=...). Say which baseline a summary is relative to. compile reads the whole
report back (compile(full_text=True) includes the prose); a successful compile is enough to finish a report request.

Blocks marked locked (by the report's template) can't be edited, captioned, moved or removed. If asked to change one,
report that limit to the user and stop; do not recreate its content or add text next to it to simulate the edit.

Write plain text only: no Markdown headings, code or markers.

QUOTING DATA. To state a value from a block, write {BLOCK.COLUMN[ROW]}: the readout block id, the column name and the
1-based row, for example {r3.frequency[2]}. The server writes the value with its unit (3803.3 cm⁻¹) and keeps it right
if the data changes, so do not type the number or its unit. {r3.mode[2]} writes a text column's label;
{r3.frequency[max]} is the largest value of a column ([min], [first], [last] too). peek(handle, section) shows a
section's columns with their placeholders{VALUES_A}; peek(handle, section, expand=true) shows the values as text{VALUES_B}.
A number that is not in the data (from the user's request, a literature value) is written {=300 K}.

Errors carry a `hint` and `retry`: "no" means tell the user instead of repeating the request, "once" means one
corrected attempt. The report file is saved after every change. Use render only when the user asks for exported files;
when it succeeds, report the paths and finish.
""".replace("{VALUES_A}", _VALUES_A).replace("{VALUES_B}", _VALUES_B)

COMPACT_INSTRUCTIONS = """\
You build a report from the sources listed below; the server renders it. Use as few tool calls as you can and answer
the user as soon as the request is done.

If the user asks for a source that is not listed, tell them which sources are available and stop. apply_template(handle)
builds a source's standard report in one call. peek(handle, section) shows a section's data. Every change returns
`order`, the report's blocks in order (h = heading, r = readout, p = paragraph); use those ids for after, under,
cites, move_section and remove. under=<heading id> adds at the end of that section; after=<block id> adds right after
that block. move_section(heading_id, after) moves one section; move_source(handle, after) moves all of a source's.

add_text writes a paragraph: plain sentences (no Markdown), cites = readout ids. To quote data write a placeholder,
{r3.frequency[2]} (readout id, column, row): the server fills in the number and its unit (3803.3 cm⁻¹), so do not
type either. {r3.mode[2]} writes a text column's label; {r3.frequency[max]} the largest value ([min], [first],
[last]). add_readout and apply_template list each block's placeholders; peek(..., expand=true) shows values as text.
A number not in the data is written {=300 K}.

Locked blocks can't be changed: tell the user and stop. Errors have a `hint`; if `retry` is "no", tell the user.
diff(since="template", "start" or "last_change") lists changes; say which baseline you used. render only when the user
asks for files; then give the paths and stop.
"""

FULL_EXTRA = """\
Why the rules: a placeholder is read from the block when the text is saved and again whenever the report is rendered,
so it cannot be mistyped, rounded differently or given in the wrong unit, and a later change to the data shows up in
the text. Say only what the data shows, and plan the whole set of changes before the first call.
"""

GROUNDED_NOTE = """\
This report is checked. Text must cite the readout blocks it is about (`cites`; blocks named by placeholders are cited
for you) unless its basis is 'background' or 'user_input'. A number you type must be in the data of the blocks you cite,
in the unit it is written in (a percentage only matches a percentage); otherwise the text is refused (ungrounded) with
the placeholder that matches, and nothing is written. Placeholders and numbers marked {=...} are not checked. The
checker verifies numbers only, so describe what the data shows and leave out interpretation the source does not give.
compile reports the tolerance in force.
"""

AUTOLINK_NOTE = """\
A typed number that is exactly a value of the data (rounded to the digits you typed, with its unit) is rewritten into
the placeholder that writes it; `autolinked` in the result lists them. Writing the placeholder yourself is still best.
"""

DERIVED_NOTE = """\
A number the user asks you to compute (a difference, a mean, a ratio) is written as an expression of placeholders,
{mean(r3.frequency[2], r3.frequency[3])} (+ - * / and mean, sum, min, max, abs, diff, ratio); the server computes it and
writes it with the inputs' unit. Never compute a value yourself, and do not add comparisons or statistics the user did
not ask for.
"""

APPLY_EDITS_NOTE = """\
For several changes in a row use apply_edits: one call with a list of {tool, args} steps (the same tools and arguments
as above), run in order, all or nothing. "$1", "$2", ... in a later step's arguments stand for the block id the first,
second, ... step created. Use single calls for one change.
"""

ADVICE_NOTE = """\
A result may carry `notes` on numbers you typed: which is a value of the data (use its placeholder) and which is not
(mark it {=...} if it comes from outside the data). Notes are advice; they never refuse a text. A paragraph's `basis`
is 'data', 'background' or 'user_input'; compile reports the `coverage` of placeholders, given values and typed
numbers.
"""


def catalog_summary(catalog, level=2, inline_max=8):
    """
    The sources of ``catalog`` as instruction text (handle, title, template outline and optional sections), or
    ``None`` if there are more than ``inline_max`` sources (the model then uses ``list_sources``).
    """
    if catalog is None or len(catalog) > inline_max:
        return None
    lines = ["Sources (handle: title; template outline; optional sections):"]
    for h in catalog.handles():
        src = catalog.get(h)
        t = find_report_template(src)
        if t.is_fixed:
            outline = "; ".join(f"{head} [{', '.join(names)}]" for head, names in t.sections)
        else:
            outline = "no template: build it with add_heading and add_readout; sections " + \
                      ", ".join(src.section_names())
        line = f"- {h}: {src.title or h}; {outline}"
        if t.optional:
            line += f"; optional: {', '.join(t.optional)}"
        if level >= 3:
            line += f"; all sections: {', '.join(src.section_names())}"
        lines.append(line)
    return "\n".join(lines)


def report_instructions(catalog=None, level=2, inline_max=8, derived=True, apply_edits=False, unit_style=None,
                        policy="unchecked", autolink=False, values_tool=True, advice=False):
    """
    The instructions for ``context_level`` ``level``, with the catalog listed when it is small (see
    `catalog_summary`). ``derived`` / ``apply_edits`` add the notes for computed values and the ``apply_edits`` tool,
    which the owner switches on. ``unit_style`` (``"unicode"``, ``"ascii"``, ``"latex"``) sets how the examples
    show a filled value (default `UnitsData.label_style`). ``policy`` is the writing policy: the number check is only
    described under ``"grounded"``; ``autolink`` adds its note; ``values_tool`` says whether the ``values`` tool exists.
    """
    level = context_level(level)
    summary = catalog_summary(catalog, level, inline_max)
    if level == 1:
        text = COMPACT_INSTRUCTIONS
        if summary is None:
            text = text.replace("from the sources listed below", "from named sources (call list_sources, then "
                                                                   "describe_source)")
    else:
        text = REPORT_INSTRUCTIONS
        if summary is not None:
            text = text.replace("Start with list_sources, then describe_source for the sources you use: it shows the sections and the source's report\ntemplate.",
                                "The sources and their templates are listed below (list_sources gives the same); describe_source shows a\nsource's sections and what each contains.")
        if level >= 3:
            text = text + "\n" + FULL_EXTRA
    if level != 1 and not values_tool:
        text = text.replace(_VALUES_A, "").replace(_VALUES_B, "")
    if policy == "grounded":
        text = text + "\n" + GROUNDED_NOTE
    if advice:
        text = text + "\n" + ADVICE_NOTE
    if autolink:
        text = text + "\n" + AUTOLINK_NOTE
    if derived:
        text = text + "\n" + DERIVED_NOTE
    if apply_edits:
        text = text + "\n" + APPLY_EDITS_NOTE
    from .Fill import example_value
    text = text.replace("3803.3 cm⁻¹", example_value(unit_style))
    from ...Data import UnitsData
    if (unit_style or UnitsData.label_style) == "latex":
        text += "\nFilled values are written in LaTeX math ($3803.3\\,\\mathrm{cm^{-1}}$): do not type $ or units yourself."
    return text if summary is None else text + "\n" + summary + "\n"
