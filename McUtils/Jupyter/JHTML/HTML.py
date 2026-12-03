from __future__ import annotations

import itertools
import re
import numbers
import uuid
from xml.etree import ElementTree
import weakref, numpy as np, copy, textwrap, inspect
import contextlib
import io
import keyword

__all__ = [
    "HTML",
    "CSS",
    "ContentXML",
    "SVG",
]

from ...Data import ColorData
from ...Misc import mixedmethod
from .Enums import Options
from .WidgetTools import frozendict

class ValidationError(ValueError):
    ...

_CSS_COLOR_KEYWORDS = {
    "none", "inherit", "currentcolor", "transparent"
}

_RE_HEX3  = re.compile(r"^#[0-9a-f]{3}$",  re.I)
_RE_HEX4  = re.compile(r"^#[0-9a-f]{4}$",  re.I)
_RE_HEX6  = re.compile(r"^#[0-9a-f]{6}$",  re.I)
_RE_HEX8  = re.compile(r"^#[0-9a-f]{8}$",  re.I)
_RE_RGB   = re.compile(r"^rgb\(\s*(\d+%?)\s*,\s*(\d+%?)\s*,\s*(\d+%?)\s*\)$", re.I)
_RE_RGBA  = re.compile(r"^rgba\(\s*(\d+%?)\s*,\s*(\d+%?)\s*,\s*(\d+%?)\s*,\s*([0-9.]+)\s*\)$", re.I)
_RE_HSL   = re.compile(r"^hsl\(\s*[\d.]+\s*,\s*[\d.]+%\s*,\s*[\d.]+%\s*\)$",  re.I)
_RE_HSLA  = re.compile(r"^hsla\(\s*[\d.]+\s*,\s*[\d.]+%\s*,\s*[\d.]+%\s*,\s*[0-9.]+\s*\)$", re.I)
_RE_URL   = re.compile(r"^url\(#[^)]+\)$")
_RE_NUM   = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_RE_LEN   = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?(px|pt|pc|mm|cm|in|em|ex|rem|vh|vw|vmin|vmax|%)?$")
_RE_ANGLE = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)(deg|rad|grad|turn)?$", re.I)


def _is_number(v: str|numbers.Number) -> bool:
    """
    **LLM Docstring**

    Return whether a value is numeric or a string matching the module’s numeric-literal pattern.

    :param v: The value to inspect.
    :type v: str | numbers.Number

    :return: `True` when the implemented condition is satisfied; otherwise `False`.
    :rtype: bool
    """
    return isinstance(v, numbers.Number) or bool(_RE_NUM.match(v.strip()))

def _is_length(v: str) -> bool:
    """
    **LLM Docstring**

    Return whether a string is a CSS/SVG length, optionally including a supported unit.

    :param v: The value to inspect.
    :type v: str

    :return: `True` when the implemented condition is satisfied; otherwise `False`.
    :rtype: bool
    """
    return bool(_RE_LEN.match(v.strip()))

def _is_angle(v: str) -> bool:
    """
    **LLM Docstring**

    Return whether a string is a numeric angle with an optional CSS angle unit.

    :param v: The value to inspect.
    :type v: str

    :return: `True` when the implemented condition is satisfied; otherwise `False`.
    :rtype: bool
    """
    return bool(_RE_ANGLE.match(v.strip()))

def _is_color(v: str) -> bool:
    """
    **LLM Docstring**

    Recognize named colors, CSS color keywords, hexadecimal forms, and supported RGB/HSL function syntax.

    :param v: The value to inspect.
    :type v: str

    :return: `True` when the implemented condition is satisfied; otherwise `False`.
    :rtype: bool
    """
    s = v.strip().lower()
    return (
        s in _CSS_COLOR_KEYWORDS
        or s in ColorData['Named'].data
        or bool(_RE_HEX3.match(s))
        or bool(_RE_HEX4.match(s))
        or bool(_RE_HEX6.match(s))
        or bool(_RE_HEX8.match(s))
        or bool(_RE_RGB.match(s))
        or bool(_RE_RGBA.match(s))
        or bool(_RE_HSL.match(s))
        or bool(_RE_HSLA.match(s))
    )


def _is_paint(v: str) -> bool:
    """Paint value: colour, none, inherit, or url(#id) optionally followed by a fallback colour."""
    s = v.strip()
    if _is_color(s):
        return True
    if _RE_URL.match(s):
        return True
    # url(#id) <fallback-color>
    m = re.match(r"^(url\(#[^)]+\))\s+(.+)$", s)
    if m:
        return _is_color(m.group(2))
    return False


def _is_opacity(v: str|numbers.Number) -> bool:
    """
    **LLM Docstring**

    Convert the value to `float` and test whether it lies in the inclusive interval `[0, 1]`.

    :param v: The value to inspect.
    :type v: str | numbers.Number

    :return: `True` when the implemented condition is satisfied; otherwise `False`.
    :rtype: bool
    """
    try:
        f = float(v)
    except (TypeError, ValueError):
        return False
    else:
        return 0.0 <= f <= 1.0

def _check_oneof(value, attr, types) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate membership in an allowed-value set and build a human-readable `ValidationError` when membership fails.

    :param value: The value to validate or assign.
    :type value: object
    :param attr: The attribute or property name associated with the value.
    :type attr: object
    :param types: The allowed values.
    :type types: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if value not in types:
        types = sorted(list(types))
        if len(types) == 1:
            typeset = f"'{types[0]}'"
        elif len(types) == 2:
            typeset = f"'{types[0]}' or '{types[1]}'"
        else:
            typeset = ", ".join(f"'{t}'" for t in types[:-1]) + f" or '{types[-1]}'"
        return [ValidationError(attr, value, f"must be {typeset}")]
    else:
        return []

# ── fill & stroke ──────────────────────────────────────────────────────────

def _check_paint(attr: str, value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate a paint-valued property as a string containing a color, inherited value, `none`, or an SVG `url(#id)` reference.

    :param attr: The attribute or property name associated with the value.
    :type attr: str
    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if not isinstance(value, str):
        return [ValidationError(attr, value, "must be a string")]
    elif not _is_paint(value):
        return [ValidationError(attr, value,
                    "must be a color, 'none', 'inherit', 'currentColor', or url(#id)")]
    else:
        return []

def check_fill(value): return _check_paint("fill", value)
def check_stroke(value): return _check_paint("stroke", value)
def check_color(value): return _check_paint("color", value)
def check_flood_color(value):_check_paint("flood-color", value)
def check_stop_color(value): _check_paint("stop-color", value)
def check_lighting_color(value): return _check_paint("lighting-color", value)

# ── opacity ────────────────────────────────────────────────────────────────

def _check_opacity_attr(attr: str, value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate an opacity property, accepting `inherit` or a numeric value in `[0, 1]`.

    :param attr: The attribute or property name associated with the value.
    :type attr: str
    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if isinstance(value, str) and value.strip().lower() == "inherit":
        return []
    elif not _is_opacity(value):
        return [ValidationError(attr, value, "must be a number in [0, 1] or 'inherit'")]
    else:
        return []

def check_opacity(value): return _check_opacity_attr("opacity", value)
def check_fill_opacity(value): return _check_opacity_attr("fill-opacity", value)
def check_stroke_opacity(value): return _check_opacity_attr("stroke-opacity", value)
def check_flood_opacity(value): return _check_opacity_attr("flood-opacity", value)
def check_stop_opacity(value): return _check_opacity_attr("stop-opacity", value)


# ── fill-rule ──────────────────────────────────────────────────────────────

def check_fill_rule(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `fill-rule` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if value not in ("nonzero", "evenodd", "inherit"):
        return [ValidationError("fill-rule", value, "must be 'nonzero', 'evenodd', or 'inherit'")]
    else:
        return []

# ── stroke-width ───────────────────────────────────────────────────────────

def check_stroke_width(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `stroke-width` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if isinstance(value, str) and value.strip().lower() == "inherit":
        return []
    if isinstance(value, numbers.Number):
        if value < 0: return [ValidationError("stroke-width", value, "must be non-negative")]
        value = f"{value:.0f}px"
    s = str(value).strip()
    if not _is_length(s):
        return [ValidationError("stroke-width", value, "must be a non-negative length or 'inherit'")]
    else:
        value = re.sub(r"[a-z%]+$", "", s, flags=re.I)
        try:
            value = float(value)
        except (TypeError, ValueError):
            return [ValidationError("stroke-width", value, "must be a non-negative length or 'inherit'")]
        else:
            if value < 0:
                return [ValidationError("stroke-width", value, "must be a non-negative length or 'inherit'")]
            else:
                return []


# ── stroke-linecap ─────────────────────────────────────────────────────────
linecap_types = {"butt", "round", "square", "inherit"}
def check_stroke_linecap(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `stroke-linecap` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    return _check_oneof(value, "stroke-linecap", linecap_types)

# ── stroke-linejoin ────────────────────────────────────────────────────────
linejoin_types = {"miter", "miter-clip", "round", "bevel", "arcs", "inherit"}
def check_stroke_linejoin(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `stroke-linejoin` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    return _check_oneof(value, "stroke-linejoin", linejoin_types)

# ── stroke-miterlimit ──────────────────────────────────────────────────────

def check_stroke_miterlimit(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `stroke-miterlimit` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if isinstance(value, str) and value.strip().lower() == "inherit":
        return []
    if isinstance(value, str):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return [ValidationError("stroke-miterlimit", value, "must be a number ≥ 1 or 'inherit'")]
    if value < 1:
        return  [
            ValidationError("stroke-miterlimit", value, "must be ≥ 1")
        ]
    else:
        return []


# ── stroke-dasharray ───────────────────────────────────────────────────────

def check_stroke_dasharray(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `stroke-dasharray` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if not isinstance(value, str):
        value = " ".join(f"{v:.0f}px" if not isinstance(v, str) else v for v in value)
    s = value.strip().lower()
    if s in ("none", "inherit"):
        return []
    tokens = re.split(r"[\s,]+", s)
    bad = [t for t in tokens if t and not _is_length(t)]
    if len(bad) > 0:
        return [ValidationError("stroke-dasharray", value,
                                f"contains invalid length tokens: {bad}")]
    else:
        return []


# ── stroke-dashoffset ──────────────────────────────────────────────────────

def check_stroke_dashoffset(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `stroke-dashoffset` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if isinstance(value, str) and value.strip().lower() == "inherit":
        return []
    if not isinstance(value, str):
        value = f"{value:.0f}px"
    if not _is_length(str(value).strip()):
        return [ValidationError("stroke-dashoffset", value,
                                "must be a length/percentage or 'inherit'")]
    else:
        return []

# ── visibility ─────────────────────────────────────────────────────────────
visibility_types = {"visible", "hidden", "collapse", "inherit"}
def check_visibility(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `visibility` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    return _check_oneof(value, "visibility", visibility_types)

# ── display ────────────────────────────────────────────────────────────────

display_types = {
    "inline", "block", "list-item", "run-in", "compact",
    "marker", "table", "inline-table", "table-row-group",
    "table-header-group", "table-footer-group", "table-row",
    "table-column-group", "table-column", "table-cell",
    "table-caption", "none", "inherit",
}
def check_display(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `display` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    return _check_oneof(value, "display", display_types)


# ── paint-order ────────────────────────────────────────────────────────────
paint_order_tokens = {"fill", "stroke", "markers"}
def check_paint_order(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `paint-order` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if not isinstance(value, str):
        value = " ".join(value)
    s = value.strip().lower()
    if s in ("normal", "inherit"):
        return []
    tokens = s.split()
    if not all(t in paint_order_tokens for t in tokens) or len(tokens) != len(set(tokens)):
        return [
            ValidationError("paint-order", value,
                            "must be 'normal', or a unique permutation of 'fill', 'stroke', 'markers'")
        ]
    else:
        return []

# ── clip-path / mask / filter ──────────────────────────────────────────────

def _check_uri_or_none(attr: str, value: str) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate a URI-valued presentation property, accepting `none`, `inherit`, or an SVG `url(#id)` reference.

    :param attr: The attribute or property name associated with the value.
    :type attr: str
    :param value: The value to validate or assign.
    :type value: str

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    s = value.strip().lower()
    if s in ("none", "inherit") or _RE_URL.match(value.strip()):
        return []
    else:
        return [
            ValidationError(attr, value, "must be 'none', 'inherit', or url(#id)")
        ]

def check_clip_path(value): return _check_uri_or_none("clip-path", value)
def check_mask(value): return _check_uri_or_none("mask", value)
def check_filter(value): return _check_uri_or_none("filter", value)


# ── transform ──────────────────────────────────────────────────────────────

_RE_TRANSFORM = re.compile(
    r"(?:matrix|translate|scale|rotate|skewX|skewY)"
    r"\(\s*[+-]?[\d.eE+\-]+(?:\s*[,\s]\s*[+-]?[\d.eE+\-]+)*\s*\)",
    re.I,
)

def check_transform(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `transform` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if not isinstance(value, str):
        if isinstance(value, numbers.Number):
            value = f"scale({value:.3f})"
        elif isinstance(value[0], numbers.Number):
            value = "translate(" + ",".join(f"{v:.3f}" for v in value) + ")"
        else:
            value = "matrix(" + ",".join(f"{v:.3f}" for l in value for v in l) + ")"
    s = value.strip().lower()
    if s in ("none", "inherit"):
        return []
    remainder = _RE_TRANSFORM.sub("", value).strip().replace(",", "").strip()
    if remainder:
        return [
            ValidationError("transform", value,
                    "contains unrecognised transform functions or syntax")
        ]
    else:
        return []


# ── pointer-events ─────────────────────────────────────────────────────────

_POINTER_EVENTS = {
    "bounding-box", "visiblepainted", "visiblefill", "visiblestroke",
    "visible", "painted", "fill", "stroke", "all", "none", "inherit",
}
def check_pointer_events(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `pointer-events` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    return _check_oneof(value, "pointer", _POINTER_EVENTS)


# ── cursor ─────────────────────────────────────────────────────────────────

_CURSOR_KEYWORDS = {
    "auto", "default", "none", "context-menu", "help", "pointer",
    "progress", "wait", "cell", "crosshair", "text", "vertical-text",
    "alias", "copy", "move", "no-drop", "not-allowed", "grab", "grabbing",
    "e-resize", "n-resize", "ne-resize", "nw-resize", "s-resize",
    "se-resize", "sw-resize", "w-resize", "ew-resize", "ns-resize",
    "nesw-resize", "nwse-resize", "col-resize", "row-resize",
    "all-scroll", "zoom-in", "zoom-out", "inherit",
}

def check_cursor(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `cursor` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    parts = [p.strip() for p in value.split(",")]
    for part in parts:
        low = part.lower()
        if low in _CURSOR_KEYWORDS:
            continue
        if _RE_URL.match(part):
            continue
        return [ValidationError("cursor", value,
                                f"unknown cursor value '{part}'; must be a keyword or url(#id)")]
    else:
        return []


# ── vector-effect ──────────────────────────────────────────────────────────
vector_effect_types = {"none", "non-scaling-stroke", "non-scaling-size",
               "non-rotation", "fixed-position", "inherit"}
def check_vector_effect(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `vector-effect` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    return _check_oneof(value, "vector-effect", vector_effect_types)


# ── font-family ────────────────────────────────────────────────────────────

def check_font_family(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Accept any font-family value without performing validation; this function currently always returns an empty error list.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    return []

# ── font-size ──────────────────────────────────────────────────────────────

_FONT_SIZE_KEYWORDS = {
    "xx-small", "x-small", "small", "medium", "large",
    "x-large", "xx-large", "smaller", "larger", "inherit",
}
def check_font_size(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `font-size` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if not isinstance(value, str):
        value = f"{value:.0f}"
    s = value.strip().lower()
    if s in _FONT_SIZE_KEYWORDS or _is_length(s):
        return []
    else:
        return [ValidationError("font-size", value,
                                "must be a length, percentage, or keyword "
                                f"({sorted(_FONT_SIZE_KEYWORDS)})")]


# ── font-weight ────────────────────────────────────────────────────────────
font_weight_types = {"normal", "bold", "bolder", "lighter", "inherit"}
def check_font_weight(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `font-weight` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if isinstance(value, str) and value.strip().lower() in font_weight_types:
        return []
    elif not isinstance(value, str):
        w = value
    else:
        try:
            w = int(value)
        except (TypeError, ValueError):
            return [ValidationError("font-weight", value,
                                    "must be 'normal', 'bold', 'bolder', 'lighter', 'inherit', "
                                    "or a multiple of 100 in [100, 1000]")]
    if 100 <= w and w <= 1000 and w % 100 == 0:
        return []
    else:
        return [ValidationError("font-weight", value,
                                "must be 'normal', 'bold', 'bolder', 'lighter', 'inherit', "
                                "or a multiple of 100 in [100, 1000]")]


# ── font-style ─────────────────────────────────────────────────────────────
font_style_types = {"normal", "italic", "oblique", "inherit"}
def check_font_style(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `font-style` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    return _check_oneof(value, "font-style", font_style_types)


# ── font-variant ───────────────────────────────────────────────────────────
font_variant_types = {"normal", "small-caps", "inherit"}
def check_font_variant(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `font-variant` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    return _check_oneof(value, "font-variant", font_variant_types)


# ── text-anchor ────────────────────────────────────────────────────────────
text_anchor_types = {"start", "middle", "end", "inherit"}
def check_text_anchor(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `text-anchor` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    return _check_oneof(value, "text-anchor", text_anchor_types)


# ── dominant-baseline ──────────────────────────────────────────────────────

_DOMINANT_BASELINE = {
    "auto", "text-bottom", "alphabetic", "ideographic", "middle",
    "central", "mathematical", "hanging", "text-top", "inherit",
}
def check_dominant_baseline(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `dominant-baseline` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    return _check_oneof(value, "dominant-baseline", _DOMINANT_BASELINE)


# ── text-decoration ────────────────────────────────────────────────────────
text_decoration_types = {"underline", "overline", "line-through", "blink"}
def check_text_decoration(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `text-decoration` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    if not isinstance(value, str):
        tokens = set(value)
    else:
        s = value.strip().lower()
        if s in {"none", "inherit"}:
            return []
        tokens = set(s.split())
    if not tokens.issubset(text_decoration_types):
        return [ValidationError("text-decoration", value,
                    f"must be 'none', 'inherit', or a combination of: {sorted(text_decoration_types)}")]
    else:
       return []


# ── letter-spacing / word-spacing ──────────────────────────────────────────

def _check_spacing(attr: str, value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate letter or word spacing as `normal`, `inherit`, or a supported CSS length.

    :param attr: The attribute or property name associated with the value.
    :type attr: str
    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    s = value.strip().lower()
    if s in {"normal", "inherit"} or _is_length(s):
        return []
    else:
        return [
            ValidationError(attr, value, "must be 'normal', 'inherit', or a length value")
        ]

def check_letter_spacing(value) -> list[ValidationError]: return _check_spacing("letter-spacing", value)
def check_word_spacing(value)   -> list[ValidationError]: return _check_spacing("word-spacing", value)


# ── writing-mode ───────────────────────────────────────────────────────────
writing_mode_types =  {
        "lr-tb", "rl-tb", "tb-rl", "lr", "rl", "tb",
        "horizontal-tb", "vertical-rl", "vertical-lr", "inherit",
    }
def check_writing_mode(value) -> list[ValidationError]:
    """
    **LLM Docstring**

    Validate the `writing-mode` presentation value according to the constraints implemented in this module.

    :param value: The value to validate or assign.
    :type value: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    return _check_oneof(value, "writing-mode", writing_mode_types)

BASE_VALIDATORS = {
        "fill": check_fill,
        "fill-opacity": check_fill_opacity,
        "fill-rule": check_fill_rule,
        "stroke": check_stroke,
        "stroke-width": check_stroke_width,
        "stroke-opacity": check_stroke_opacity,
        "stroke-linecap": check_stroke_linecap,
        "stroke-linejoin": check_stroke_linejoin,
        "stroke-miterlimit": check_stroke_miterlimit,
        "stroke-dasharray": check_stroke_dasharray,
        "stroke-dashoffset": check_stroke_dashoffset,
        "opacity": check_opacity,
        "visibility": check_visibility,
        "display": check_display,
        "color": check_color,
        "paint-order": check_paint_order,
        "clip-path": check_clip_path,
        "mask": check_mask,
        "filter": check_filter,
        "transform": check_transform,
        "pointer-events": check_pointer_events,
        "cursor": check_cursor,
        "vector-effect": check_vector_effect,
        # COMMON_TEXT_PRESENTATION
        "font-family": check_font_family,
        "font-size": check_font_size,
        "font-weight": check_font_weight,
        "font-style": check_font_style,
        "font-variant": check_font_variant,
        "text-anchor": check_text_anchor,
        "dominant-baseline": check_dominant_baseline,
        "text-decoration": check_text_decoration,
        "letter-spacing": check_letter_spacing,
        "word-spacing": check_word_spacing,
        "writing-mode": check_writing_mode,
    }

def validate_props(props:dict, validators:dict, raise_on_invalid=True, undefined_is_missing=False):
    """
    **LLM Docstring**

    Run registered validators over a property mapping, optionally treating unknown properties as errors and raising aggregated failures.

    :param props: The property mapping to validate or normalize.
    :type props: dict
    :param validators: Mapping from property names to validator callables.
    :type validators: dict
    :param raise_on_invalid: Whether to raise when validation errors are found.
    :type raise_on_invalid: object
    :param undefined_is_missing: Whether unknown properties should be reported as validation errors.
    :type undefined_is_missing: object

    :return: Validation errors found by the check, or an empty list when the value is accepted.
    :rtype: list[ValidationError]
    """
    errors = []
    for k, v in props.items():
        if v is None: continue
        validator = validators.get(k)
        if validator is not None:
            errors.extend(validator(k, v))
        elif undefined_is_missing:
            errors.append(ValidationError("unknown property for validation", k))
    if len(errors) > 0 and raise_on_invalid:
        if len(errors) > 1:
            error = ValidationError(
                "\n".join(str(e) for e in errors)
            )
        else:
            error = errors[0]
        raise error
    return errors

class CSS:
    """
    Defines a holder for CSS properties
    """
    def __init__(self, *selectors, rules=None, **props):
        """
        **LLM Docstring**

        Store CSS selectors and canonicalize underscore-separated property names to hyphenated CSS names.

        :param selectors: CSS selectors associated with the rule.
        :type selectors: tuple
        :param props: The property mapping to validate or normalize.
        :type props: dict
        """
        self.selectors = selectors
        self.rules = None if rules is None else tuple(rules)
        self.props = self.canonicalize_props(props)
    known_properties = set(o.value for o in Options)
    @classmethod
    def construct(cls,
                  *selectors,
                  aspect_ratio=None,
                  background=None,
                  background_attachment=None,
                  background_color=None,
                  background_image=None,
                  background_position=None,
                  background_repeat=None,
                  border=None,
                  border_bottom=None,
                  border_bottom_color=None,
                  border_bottom_style=None,
                  border_bottom_width=None,
                  border_color=None,
                  border_left=None,
                  border_left_color=None,
                  border_left_style=None,
                  border_left_width=None,
                  border_right=None,
                  border_right_color=None,
                  border_right_style=None,
                  border_right_width=None,
                  border_style=None,
                  border_top=None,
                  border_top_color=None,
                  border_top_style=None,
                  border_top_width=None,
                  border_width=None,
                  clear=None,
                  clip=None,
                  color=None,
                  cursor=None,
                  display=None,
                  filter=None,
                  float=None,
                  font=None,
                  font_family=None,
                  font_size=None,
                  font_variant=None,
                  font_weight=None,
                  height=None,
                  left=None,
                  letter_spacing=None,
                  line_height=None,
                  list_style=None,
                  list_style_image=None,
                  list_style_position=None,
                  list_style_type=None,
                  margin=None,
                  margin_bottom=None,
                  margin_left=None,
                  margin_right=None,
                  margin_top=None,
                  overflow=None,
                  padding=None,
                  padding_bottom=None,
                  padding_left=None,
                  padding_right=None,
                  padding_top=None,
                  page_break_after=None,
                  page_break_before=None,
                  position=None,
                  text_align=None,
                  text_decoration=None,
                  text_indent=None,
                  text_transform=None,
                  top=None,
                  vertical_align=None,
                  visibility=None,
                  width=None,
                  z_index=None,
                  **props
                  ):
        """
        Provides a convenience constructor for systems with autocompletions

        :param selectors:
        :type selectors:
        :param background:
        :type background:
        :param background_attachment:
        :type background_attachment:
        :param background_color:
        :type background_color:
        :param background_image:
        :type background_image:
        :param background_position:
        :type background_position:
        :param background_repeat:
        :type background_repeat:
        :param border:
        :type border:
        :param border_bottom:
        :type border_bottom:
        :param border_bottom_color:
        :type border_bottom_color:
        :param border_bottom_style:
        :type border_bottom_style:
        :param border_bottom_width:
        :type border_bottom_width:
        :param border_color:
        :type border_color:
        :param border_left:
        :type border_left:
        :param border_left_color:
        :type border_left_color:
        :param border_left_style:
        :type border_left_style:
        :param border_left_width:
        :type border_left_width:
        :param border_right:
        :type border_right:
        :param border_right_color:
        :type border_right_color:
        :param border_right_style:
        :type border_right_style:
        :param border_right_width:
        :type border_right_width:
        :param border_style:
        :type border_style:
        :param border_top:
        :type border_top:
        :param border_top_color:
        :type border_top_color:
        :param border_top_style:
        :type border_top_style:
        :param border_top_width:
        :type border_top_width:
        :param border_width:
        :type border_width:
        :param clear:
        :type clear:
        :param clip:
        :type clip:
        :param color:
        :type color:
        :param cursor:
        :type cursor:
        :param display:
        :type display:
        :param filter:
        :type filter:
        :param float:
        :type float:
        :param font:
        :type font:
        :param font_family:
        :type font_family:
        :param font_size:
        :type font_size:
        :param font_variant:
        :type font_variant:
        :param font_weight:
        :type font_weight:
        :param height:
        :type height:
        :param left:
        :type left:
        :param letter_spacing:
        :type letter_spacing:
        :param line_height:
        :type line_height:
        :param list_style:
        :type list_style:
        :param list_style_image:
        :type list_style_image:
        :param list_style_position:
        :type list_style_position:
        :param list_style_type:
        :type list_style_type:
        :param margin:
        :type margin:
        :param margin_bottom:
        :type margin_bottom:
        :param margin_left:
        :type margin_left:
        :param margin_right:
        :type margin_right:
        :param margin_top:
        :type margin_top:
        :param overflow:
        :type overflow:
        :param padding:
        :type padding:
        :param padding_bottom:
        :type padding_bottom:
        :param padding_left:
        :type padding_left:
        :param padding_right:
        :type padding_right:
        :param padding_top:
        :type padding_top:
        :param page_break_after:
        :type page_break_after:
        :param page_break_before:
        :type page_break_before:
        :param position:
        :type position:
        :param text_align:
        :type text_align:
        :param text_decoration:
        :type text_decoration:
        :param text_indent:
        :type text_indent:
        :param text_transform:
        :type text_transform:
        :param top:
        :type top:
        :param vertical_align:
        :type vertical_align:
        :param visibility:
        :type visibility:
        :param width:
        :type width:
        :param z_index:
        :type z_index:
        :param props:
        :type props:
        :return:
        :rtype:
        """
        common_props = dict(
            aspect_ratio=aspect_ratio,
            background=background,
            background_attachment=background_attachment,
            background_color=background_color,
            background_image=background_image,
            background_position=background_position,
            background_repeat=background_repeat,
            border=border,
            border_bottom=border_bottom,
            border_bottom_color=border_bottom_color,
            border_bottom_style=border_bottom_style,
            border_bottom_width=border_bottom_width,
            border_color=border_color,
            border_left=border_left,
            border_left_color=border_left_color,
            border_left_style=border_left_style,
            border_left_width=border_left_width,
            border_right=border_right,
            border_right_color=border_right_color,
            border_right_style=border_right_style,
            border_right_width=border_right_width,
            border_style=border_style,
            border_top=border_top,
            border_top_color=border_top_color,
            border_top_style=border_top_style,
            border_top_width=border_top_width,
            border_width=border_width,
            clear=clear,
            clip=clip,
            color=color,
            cursor=cursor,
            display=display,
            filter=filter,
            float=float,
            font=font,
            font_family=font_family,
            font_size=font_size,
            font_variant=font_variant,
            font_weight=font_weight,
            height=height,
            left=left,
            letter_spacing=letter_spacing,
            line_height=line_height,
            list_style=list_style,
            list_style_image=list_style_image,
            list_style_position=list_style_position,
            list_style_type=list_style_type,
            margin=margin,
            margin_bottom=margin_bottom,
            margin_left=margin_left,
            margin_right=margin_right,
            margin_top=margin_top,
            overflow=overflow,
            padding=padding,
            padding_bottom=padding_bottom,
            padding_left=padding_left,
            padding_right=padding_right,
            padding_top=padding_top,
            page_break_after=page_break_after,
            page_break_before=page_break_before,
            position=position,
            text_align=text_align,
            text_decoration=text_decoration,
            text_indent=text_indent,
            text_transform=text_transform,
            top=top,
            vertical_align=vertical_align,
            visibility=visibility,
            width=width,
            z_index=z_index
        )
        for k, v in common_props.items():
            if v is not None:
                props[k] = v
        return cls(*selectors, **props)
    @classmethod
    def canonicalize_props(cls, props):
        """
        **LLM Docstring**

        Convert Python-style underscore property names to CSS hyphenated names without changing values.

        :param props: The property mapping to validate or normalize.
        :type props: object

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        return {k if k.startswith('--') else k.replace("_", "-"):v for k,v in props.items()}
    @staticmethod
    def _tokens(text, delimiters):
        """Top-level delimiters only: preserve strings, comments and functions."""
        quote = None
        escaped = False
        comment = False
        stack = []
        i = 0
        while i < len(text):
            c = text[i]
            if comment:
                if text[i:i+2] == '*/':
                    comment = False
                    i += 1
            elif escaped:
                escaped = False
            elif c == '\\':
                escaped = True
            elif quote:
                if c == quote:
                    quote = None
            elif text[i:i+2] == '/*':
                comment = True
                i += 1
            elif c in ('"', "'"):
                quote = c
            elif c in delimiters and not stack:
                yield i, c
                if c in '([{':stack.append(c)
                elif c in ')]}':return
            elif c in '([{':
                stack.append(c)
            elif c in ')]}':
                if not stack or '([{'.index(stack.pop()) != ')]}'.index(c):
                    raise ValueError('Unbalanced CSS delimiters')
            i += 1
        if quote or comment or stack or escaped:
            raise ValueError('Unterminated CSS string, comment or block')

    @classmethod
    def _declarations(cls, text):
        props = {}
        cuts = [-1] + [i for i, c in cls._tokens(text, ';')] + [len(text)]
        for a, b in zip(cuts, cuts[1:]):
            declaration = text[a+1:b].strip()
            if not declaration:
                continue
            colon = next((i for i, c in cls._tokens(declaration, ':')), None)
            if colon is None:
                if declaration.startswith('/*') and declaration.endswith('*/'):
                    continue
                raise ValueError('CSS declaration requires a colon: ' + declaration)
            key = re.sub(r'/\*.*?\*/', '', declaration[:colon], flags=re.S).strip()
            props[key] = declaration[colon+1:].strip()
        return props

    @classmethod
    def parse(cls, sty):
        """Parse inline declarations or rules, retaining nested conditional rules.

        Quoted strings, comments, data URLs and functions are never split on
        their internal punctuation. Rule blocks return a list, as before.
        """
        tokens = list(cls._tokens(sty, '{;'))
        if not any(c == '{' for _, c in tokens) and not sty.lstrip().startswith('@'):
            return cls(**cls._declarations(sty))
        rules = []
        pos = 0
        while pos < len(sty):
            rest = sty[pos:]
            # Comments between rules are not selector text.
            rest = re.sub(r'^(?:\s|/\*.*?\*/)+', '', rest, flags=re.S)
            if not rest:
                break
            token = next(cls._tokens(rest, '{;'), None)
            if token is None:
                raise ValueError('CSS rule requires a block or semicolon')
            i, delimiter = token
            prelude = rest[:i].strip()
            if delimiter == ';':
                rule = cls(prelude)
                rule._statement = True
                rules.append(rule)
                pos = len(sty) - len(rest) + i + 1
                continue
            # A synthetic outer block makes the scanner find its matching end.
            tail = rest[i+1:]
            # _tokens tracks braces; locate the outer close with a sentinel.
            end = next((j for j, c in cls._tokens(tail, '}')), None)
            if end is None:
                raise ValueError('Unterminated CSS rule')
            body = tail[:end]
            nested = any(c == '{' for _, c in cls._tokens(body, '{'))
            if nested or prelude.startswith(('@media', '@container', '@supports', '@layer', '@keyframes', '@scope')):
                rules.append(cls(prelude, rules=cls.parse(body) if body.strip() else ()))
            else:
                cuts = [-1]+[j for j,c in cls._tokens(prelude,',')]+[len(prelude)]
                selectors = [prelude[a+1:b].strip() for a,b in zip(cuts,cuts[1:])]
                rules.append(cls(*selectors, **cls._declarations(body)))
            pos = len(sty) - len(rest) + i + 1 + end + 1
        return rules

    def tostring(self):
        """
        **LLM Docstring**

        Serialize the stored CSS rule as either a selector block or an inline declaration string.

        :return: The generated string representation.
        :rtype: str
        """
        if getattr(self, '_statement', False):
            return ','.join(self.selectors) + ';'
        if self.rules is not None:
            return ','.join(self.selectors) + ' {\n' + '\n'.join(rule.tostring() for rule in self.rules) + '\n}'
        if len(self.selectors) > 0:
            return "{sel} {{\n  {body}\n}}".format(
                sel=",".join(self.selectors),
                body="\n  ".join("{k}:{v};".format(k=k,v=v) for k,v in self.props.items())
            )
        else:
            return " ".join("{k}:{v};".format(k=k,v=v) for k,v in self.props.items())

    validators = BASE_VALIDATORS
    def validate(self, **kwargs):
        """
        **LLM Docstring**

        Validate the stored CSS properties with the class validator mapping.

        :param kwargs: Additional attributes or options forwarded to the constructed element.
        :type kwargs: dict

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        return validate_props(self.props, self.validators, **kwargs)

class HTMLManager:
    @classmethod
    def manage_class(kls, cls):
        """
        **LLM Docstring**

        Normalize a class specification into a list of class-name strings.

        :param kls: The manager class performing normalization.
        :type kls: object

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        if cls is None:
            cls = []
        elif hasattr(cls, 'tostring'):
            cls = cls.tostring
        if isinstance(cls, str):
            cls = cls.split()
        else:
            try:
                iter(cls)
            except TypeError:
                cls = str(cls).split()
        return list(cls)

    @classmethod
    def manage_styles(cls, styles):
        """
        **LLM Docstring**

        Convert mappings or strings into a `CSS` object while leaving existing style objects unchanged.

        :param styles: Style values to apply.
        :type styles: object

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        if hasattr(styles, 'items'):
            styles = CSS(**styles)
        elif isinstance(styles, str):
            styles = CSS.parse(styles)
        return styles

    keyword_replacements = {
        'cls': 'class',
        'in_': 'in',
        'use_for': 'for',
        'custom_type': 'is'
    }

    @classmethod
    def clean_key(cls, k):
        """
        **LLM Docstring**

        Map reserved Python attribute aliases and underscores to their HTML attribute spelling.

        :param k: The attribute or property name.
        :type k: object

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        if k in cls.keyword_replacements:
            return cls.keyword_replacements[k]
        else:
            return k.replace("_", "-")

    @classmethod
    def sanitize_value(cls, val):
        """
        **LLM Docstring**

        Convert NumPy scalars and rich display objects into plain Python or HTML element representations.

        :param val: The value to sanitize.
        :type val: object

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        if isinstance(val, np.integer):
            val = int(val)
        elif isinstance(val, np.floating):
            val = float(val)
        elif (not hasattr(val, 'to_tree')) and hasattr(val, '_repr_html_'):
            val = HTML.parse(val._repr_html_())
        elif hasattr(val, '_repr_png_'):
            val = HTML.image_from_string(val._repr_png_())
        return val

    @classmethod
    def manage_attrs(cls, attrs, sanitize=True):
        """
        **LLM Docstring**

        Canonicalize attribute names and optionally sanitize each attribute value.

        :param attrs: Attribute values to normalize or apply.
        :type attrs: object
        :param sanitize: Whether to convert supported Python values into HTML-compatible representations.
        :type sanitize: object

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        for k, v in cls.keyword_replacements.items():
            if k in attrs:
                attrs[v] = attrs[k]
                del attrs[k]
        attrs = {k.replace("_", "-"): v for k, v in attrs.items()}
        if sanitize:
            attrs = {k: cls.sanitize_value(v) for k, v in attrs.items()}
        return attrs

    @classmethod
    def extract_styles(cls, attrs, style_props=None, ignored_styles=None):
        """
        **LLM Docstring**

        Remove recognized style properties from an attribute mapping and return them separately.

        :param attrs: Attribute values to normalize or apply.
        :type attrs: object
        :param style_props: The set of attribute names treated as CSS properties.
        :type style_props: object
        :param ignored_styles: Style names to exclude from extraction.
        :type ignored_styles: object

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        if style_props is None:
            style_props = CSS.known_properties
        if ignored_styles is not None:
            style_props = style_props - set(ignored_styles)
        styles = {}
        for k, v in tuple(attrs.items()):
            if k in style_props:
                styles[k] = v
                del attrs[k]
        return styles, attrs

    validators = BASE_VALIDATORS
    @classmethod
    def validate_props(cls, props, **kwargs):
        """
        **LLM Docstring**

        Validate a property mapping using `HTMLManager.validators`.

        :param props: The property mapping to validate or normalize.
        :type props: object
        :param kwargs: Additional attributes or options forwarded to the constructed element.
        :type kwargs: dict

        :return: Validation errors found by the check, or an empty list when the value is accepted.
        :rtype: list[ValidationError]
        """
        return validate_props(props, cls.validators, **kwargs)

    class ElementModifier:
        def __init__(self, my_el, copy=False):
            """
            **LLM Docstring**

            Initialize a deferred element modifier and record whether modification requires copying.

            :param my_el: The element or modifier to wrap.
            :type my_el: object
            :param copy: Whether modifications should operate on a copy.
            :type copy: object
            """
            self.el = my_el
            self.needs_copy = copy
            self._parents = None
            self._tree_cache = None
        def modify(self):
            """
            **LLM Docstring**

            Return either the wrapped element or a copy, depending on the modifier setting.

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            if self.needs_copy:
                el = self.el.copy()
            else:
                el = self.el
            return el
        def tostring(self):
            """
            **LLM Docstring**

            Serialize the element produced by `modify`.

            :return: The generated string representation.
            :rtype: str
            """
            return self.modify().tostring()
        def _repr_html_(self):
            """
            **LLM Docstring**

            Return the modified element’s HTML serialization for notebook display.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return self.tostring()
        def copy(self):
            """
            **LLM Docstring**

            Shallow-copy the modifier and replace its wrapped element with a copied element.

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            import copy
            new = copy.copy(self)
            new.el = new.el.copy()
        def add_class(self, *cls, copy=True):
            """
            **LLM Docstring**

            Create a class-adding modifier around this modifier.

            :param copy: Whether modifications should operate on a copy.
            :type copy: object
            :param cls: The class performing the operation.
            :type cls: tuple

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            return self.el.context.ClassAdder(self, cls=cls, copy=copy)
        def remove_class(self, *cls, copy=True):
            """
            **LLM Docstring**

            Create a class-removing modifier around this modifier.

            :param copy: Whether modifications should operate on a copy.
            :type copy: object
            :param cls: The class performing the operation.
            :type cls: tuple

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            return self.el.ClassRemover(self, cls=cls, copy=copy)
        def add_styles(self, copy=True, **sty):
            """
            **LLM Docstring**

            Create a style-adding modifier around this modifier.

            :param copy: Whether modifications should operate on a copy.
            :type copy: object
            :param sty: A CSS declaration string or complete rule block.
            :type sty: dict

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            return self.el.StyleAdder(self, copy=copy, **sty)
    class ClassAdder(ElementModifier):
        cls = None
        def __init__(self, el, cls=None, copy=True):
            """
            **LLM Docstring**

            Initialize or apply a deferred class addition, preserving existing classes and avoiding duplicates.

            :param el: The element or modifier to wrap.
            :type el: object
            :param copy: Whether modifications should operate on a copy.
            :type copy: object
            """
            if cls is None:
                cls = self.cls
            if isinstance(cls, str):
                cls = cls.split()
            self.cls = cls
            super().__init__(el, copy=copy)
        def modify(self):
            """
            **LLM Docstring**

            Initialize or apply a deferred class addition, preserving existing classes and avoiding duplicates.

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            if hasattr(self.el, 'modify'):
                el = self.el.modify()
            else:
                if self.needs_copy:
                    el = self.el.copy()
                else:
                    el = self.el
            if 'class' in el.attrs:
                if isinstance(el['class'], str):
                    el.make_class_list()
                class_list = list(el['class'])
                for cls in self.cls:
                    cls = str(cls)
                    if cls not in class_list:
                        class_list.append(cls)
                el['class'] = tuple(class_list)
            else:
                el['class'] = self.cls
            return el
        def __repr__(self):
            """
            **LLM Docstring**

            Return a debugging representation of the class-adder modifier.

            :return: The generated string representation.
            :rtype: str
            """
            return "{}({}, {})".format(type(self).__name__, self.el, self.cls)
    class ClassRemover(ElementModifier):
        cls = None
        def __init__(self, el, cls=None, copy=True):
            """
            **LLM Docstring**

            Initialize or apply a deferred class removal, silently ignoring classes that are absent.

            :param el: The element or modifier to wrap.
            :type el: object
            :param copy: Whether modifications should operate on a copy.
            :type copy: object
            """
            if cls is None:
                cls = self.cls
            if isinstance(cls, str):
                cls = cls.split()
            self.cls = cls
            super().__init__(el, copy=copy)
        def modify(self):
            """
            **LLM Docstring**

            Initialize or apply a deferred class removal, silently ignoring classes that are absent.

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            if hasattr(self.el, 'modify'):
                el = self.el.modify()
            else:
                if self.needs_copy:
                    el = self.el.copy()
                else:
                    el = self.el
            if 'class' in el.attrs:
                if isinstance(el['class'], str):
                    el.make_class_list()
                class_list = list(el['class'])
                for cls in self.cls:
                    cls = str(cls)
                    try:
                        class_list.remove(cls)
                    except ValueError:
                        pass
                el['class'] = tuple(class_list)
            else:
                el['class'] = self.cls
            return el
        def __repr__(self):
            """
            **LLM Docstring**

            Return a debugging representation of the class-remover modifier.

            :return: The generated string representation.
            :rtype: str
            """
            return "{}({}, {})".format(type(self).__name__, self.el, self.cls)
    class StyleAdder(ElementModifier):
        def __init__(self, el, copy=True, **styles):
            """
            **LLM Docstring**

            Initialize or apply a deferred style merge onto an element’s inline `CSS` mapping.

            :param el: The element or modifier to wrap.
            :type el: object
            :param copy: Whether modifications should operate on a copy.
            :type copy: object
            :param styles: Style values to apply.
            :type styles: dict
            """
            self.styles = styles
            super().__init__(el, copy=copy)
        def modify(self):
            """
            **LLM Docstring**

            Initialize or apply a deferred style merge onto an element’s inline `CSS` mapping.

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            if hasattr(self.el, 'modify'):
                el = self.el.modify()
            else:
                if self.needs_copy:
                    el = self.el.copy()
                else:
                    el = self.el

            if 'style' in el.attrs:
                style = el.attrs['style']
                if isinstance(style, str):
                    style = CSS.parse(style)
                else:
                    style = style.copy()
                style.props = dict(style.props, **self.styles)
                el.attrs['style'] = style
            else:
                el.attrs['style'] = CSS(**self.styles)
            return el
        def __repr__(self):
            """
            **LLM Docstring**

            Return a debugging representation of the style-adder modifier.

            :return: The generated string representation.
            :rtype: str
            """
            return "{}({}, {})".format(type(self).__name__, self.el, self.styles)

    class StyleRemover(ElementModifier):
        def __init__(self, el, *styles, copy=True):
            """
            **LLM Docstring**

            Initialize or apply removal of selected inline style keys when a style attribute exists.

            :param el: The element or modifier to wrap.
            :type el: object
            :param copy: Whether modifications should operate on a copy.
            :type copy: object
            :param styles: Style values to apply.
            :type styles: tuple
            """
            self.styles = styles
            super().__init__(el, copy=copy)
        def modify(self):
            """
            **LLM Docstring**

            Initialize or apply removal of selected inline style keys when a style attribute exists.

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            if hasattr(self.el, 'modify'):
                el = self.el.modify()
            else:
                if self.needs_copy:
                    el = self.el.copy()
                else:
                    el = self.el

            if 'style' in el.attrs:
                style = el.attrs['style']
                if isinstance(style, str):
                    style = CSS.parse(style)
                else:
                    style = style.copy()
                for k in self.styles:
                    if k in style.props:
                        del style.props[k]
                el.attrs['style'] = style
            # else:
            #     el.attrs['style'] = CSS(**self.styles)
            return el
        def __repr__(self):
            """
            **LLM Docstring**

            Return a debugging representation of the style-remover modifier.

            :return: The generated string representation.
            :rtype: str
            """
            return "{}({}, {})".format(type(self).__name__, self.el, self.styles)

    @classmethod
    def xml_to_json(cls, tree:ElementTree.Element, root=None):
        """
        **LLM Docstring**

        Recursively convert an `ElementTree` node into the module’s JSON-compatible tree representation, preserving registered raw HTML.

        :param tree: The XML tree node to convert.
        :type tree: ElementTree.Element
        :param root: Destination root element or XPath root expression.
        :type root: object

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        children = []
        if root is not None and tree.text in root._raw_html_cache:
            node = dict(tag='raw', body=root._raw_html_cache[tree.text])
        else:
            node = dict(tag=tree.tag, body=tree.text, tail=tree.tail, children=children, attrs=tree.attrib)
            for child in tree.getchildren():
                children.append(cls.xml_to_json(child))
        return node

class XMLBase:

    class ElementBase:
        ...

    @classmethod
    def find_globals(cls):
        """
        **LLM Docstring**

        Find the first `__main__` global namespace in the call stack, falling back to the immediate caller globals.

        :return: The value produced by the implemented operation.
        :rtype: object | None
        """
        for frame in inspect.stack(1):
            globs = frame.frame.f_globals
            if globs['__name__'] == '__main__':
                return globs
        else:
            return inspect.stack(1)[1].frame.f_globals

    @classmethod
    def expose(cls, globs=None):
        """
        **LLM Docstring**

        Insert every registered tag class into a target global namespace under its class name.

        :param globs: Namespace into which generated element classes are exposed.
        :type globs: object

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        if globs is None:
            globs = cls.find_globals()
        for x in cls.get_class_map().values():
            globs[x.__name__] = x

    _cls_map = None
    @classmethod
    def get_class_map(cls):
        """
        **LLM Docstring**

        Lazily build and cache the tag-to-element-class mapping from nested classes defining `tag`.

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        if cls._cls_map is None:
            cls._cls_map = {}
            for v in cls.__dict__.values():
                if isinstance(v, type) and hasattr(v, 'tag'):
                    cls._cls_map[v.tag] = v
        return cls._cls_map

    @classmethod
    @contextlib.contextmanager
    def class_map_context(cls, extra_classes):
        """
        **LLM Docstring**

        Temporarily extend the cached tag-class mapping and restore the previous mapping afterward.

        :param extra_classes: Additional tag-to-class mappings active inside the context.
        :type extra_classes: object

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        og_map = cls._cls_map
        try:
            base_map = cls.get_class_map().copy()
            base_map.update(extra_classes)
            cls._cls_map = base_map
            yield base_map
        finally:
            cls._cls_map = og_map

    base_element = None
    @classmethod
    def get_element_type(cls, tag, namespace=None, attrs=None):
        el = cls.get_class_map().get(tag)
        if el is None and tag[:1].isupper():
            # X3D tags are capitalized; without their element classes, X3D-specific attributes that
            # collide with CSS names (``position``, ``height``, ``top``, ...) get moved into ``style``,
            # which X3DOM ignores (e.g. a ``Viewpoint`` loses its camera position)
            el = cls._get_x3d_element_type(tag)
        return cls.base_element if el is None else el

    @classmethod
    def _get_x3d_element_type(cls, tag):
        try:
            from ..X3D import X3DHTML
        except ImportError: # pragma: no cover
            return None
        return X3DHTML.get_x3d_map().get(tag)

    @classmethod
    def convert(cls, etree:ElementTree.Element, strip=True, converter=None, namespace_data=None, **extra_attrs):
        """
        **LLM Docstring**

        Recursively convert an `ElementTree` element, including text and tails, into registered wrapper classes.

        :param etree: The `ElementTree` element to convert.
        :type etree: ElementTree.Element
        :param strip: Whether surrounding newline characters and empty text nodes are removed.
        :type strip: object
        :param converter: Recursive element conversion callable.
        :type converter: object
        :param namespace_data: Per-node lexical names and declarations captured while parsing.
        :type namespace_data: dict | None
        :param extra_attrs: Additional attributes merged onto the converted element.
        :type extra_attrs: dict

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        import copy

        if converter is None:
            converter = lambda node, **opts: cls.convert(node, namespace_data=namespace_data, **opts)
        children = []
        for x in etree:
            if x.tail is not None:
                original = x
                x = copy.copy(x)
                if namespace_data is not None:
                    namespace_data[x] = namespace_data[original]
                t = x.tail
                x.tail = None
                children.append(converter(x, strip=strip))
                children.append(t)
            else:
                children.append(converter(x, strip=strip))
        text = etree.text
        if text is not None:
            if isinstance(text, str):
                text = [text]
        else:
            text = []
        tail = etree.tail
        if tail is not None:
            if isinstance(tail, str):
                tail = [tail]
        else:
            tail = []
        tag = etree.tag

        elems = (
                [t.strip("\n") if strip else t for t in text]
                + children
                + [t.strip("\n") if strip else t for t in tail]
        )
        if strip:
            elems = [e for e in elems if not isinstance(e, str) or len(e) > 0]

        attrs = {} if etree.attrib is None else etree.attrib
        if namespace_data is not None:
            lexical_tag, attrs = namespace_data[etree]
        else:
            lexical_tag = tag
        attrs = dict(extra_attrs, **attrs)
        tag_class = cls.get_element_type(tag, attrs=attrs)
        constructor_attrs = attrs if namespace_data is None else {}
        node = tag_class(lexical_tag, *elems, **constructor_attrs) if tag_class is cls.base_element \
            else tag_class(*elems, **constructor_attrs)
        if namespace_data is not None:
            # Parsed names are literal XML, not Python keyword aliases.
            node.tag = lexical_tag
            node._attrs = attrs
            node._attr_view = None
        return node

    _void_tag_pattern = re.compile(
        r"""<(area|base|br|col|embed|hr|img|input|link|meta|param|source|track|wbr)"""
        r"""((?:\s(?:[^>"']|"[^"]*"|'[^']*')*?)?)\s*(?<!/)>""", re.IGNORECASE)

    @classmethod
    def _close_void_elements(cls, source):
        """
        Self-close HTML void elements (``<input ...>`` -> ``<input .../>``). `tostring` writes HTML, in which void
        elements have no end tag, but the parser reads XML, where every element needs one.
        """
        return cls._void_tag_pattern.sub(lambda m: f"<{m.group(1)}{m.group(2)}/>", source)

    @classmethod
    def _parse_etree(cls, source, preserve_namespaces=False):
        try:
            return cls._parse_etree_xml(source, preserve_namespaces=preserve_namespaces)
        except ElementTree.ParseError:
            if not isinstance(source, str):
                raise
            closed = cls._close_void_elements(source)
            if closed == source:
                raise
            try:
                return cls._parse_etree_xml(closed, preserve_namespaces=preserve_namespaces)
            except ElementTree.ParseError:
                pass
            raise

    @classmethod
    def _parse_etree_xml(cls, source, preserve_namespaces=False):
        if not preserve_namespaces:
            return ElementTree.fromstring(source), None
        stream = io.StringIO(source) if isinstance(source, str) else io.BytesIO(source)
        stack, pending, namespace_data = [], [], {}

        def lexical(name, scope, attribute=False):
            if not name.startswith('{'):
                return name
            uri, local = name[1:].split('}', 1)
            for prefix, value in scope.items():
                if value == uri and (prefix or not attribute):
                    return (prefix + ':' if prefix else '') + local
            raise ValueError('undeclared namespace: ' + uri)

        parser = ElementTree.iterparse(stream, events=('start-ns', 'start', 'end'))
        for event, value in parser:
            if event == 'start-ns':
                pending.append(value)
            elif event == 'start':
                scope = dict(stack[-1]) if stack else {'xml': 'http://www.w3.org/XML/1998/namespace'}
                declarations = dict(pending)
                scope.update(declarations)
                pending.clear()
                attrs = {lexical(key, scope, attribute=True): val for key, val in value.attrib.items()}
                attrs.update({'xmlns' + (':' + prefix if prefix else ''): uri
                              for prefix, uri in declarations.items()})
                namespace_data[value] = lexical(value.tag, scope), attrs
                stack.append(scope)
            else:
                stack.pop()
        return parser.root, namespace_data

    @classmethod
    def parse(cls, str, strict=True, strip=True, fallback=None, converter=None, namespace=None,
              preserve_namespaces=False):
        """
        **LLM Docstring**

        Parse XML/HTML text and, in non-strict mode, wrap multi-root or invalid input with a fallback element.

        :param str: The XML or HTML source string.
        :type str: object
        :param strict: Whether parsing errors should be propagated instead of using a fallback.
        :type strict: object
        :param strip: Whether surrounding newline characters and empty text nodes are removed.
        :type strip: object
        :param fallback: Callable used to wrap invalid or multi-root input when non-strict parsing is enabled.
        :type fallback: object
        :param converter: Recursive element conversion callable.
        :type converter: object
        :param namespace: Optional default XML namespace to register before parsing.
        :type namespace: object
        :param preserve_namespaces: Retain lexical prefixes and scoped namespace declarations during conversion.
        :type preserve_namespaces: bool

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        if namespace is not None:
            ElementTree.register_namespace("", namespace)
        if hasattr(str, 'read'):
            str = str.read()
        if strict:
            etree, namespace_data = cls._parse_etree(str, preserve_namespaces=preserve_namespaces)
        else:
            try:
                etree, namespace_data = cls._parse_etree(str, preserve_namespaces=preserve_namespaces)
            except ElementTree.ParseError as e:
                # print('no element found' in e.args[0])
                if 'junk after document element' in e.args[0]:
                    try:
                        wrapped = b'<div>\n\n' + str + b'\n\n</div>' if isinstance(str, bytes) \
                            else '<div>\n\n' + str + '\n\n</div>'
                        return cls.parse(wrapped, strict=True, strip=strip, fallback=fallback,
                                         converter=converter, preserve_namespaces=preserve_namespaces)
                    except ElementTree.ParseError:
                        if fallback is None:
                            fallback = HTML.Span
                        return fallback(str)
                if fallback is None:
                    fallback = HTML.Span
                return fallback(str)

        if converter is None:
            return cls.convert(etree, strip=strip, namespace_data=namespace_data)

        return converter(etree, strip=strip)
    # @classmethod
    # def split_roots(cls, xml_chunk:str, end_tag="/>", open_tag="<"):
    #     #TODO: pull this out of the RDKit parser code
    #     chunk = ""
    #     cur_l = -1
    #     end_l = len(xml_chunk)
    #     cur_counts = 0
    #     end_counts = 0
    #     while cur_l < end_l:
    #         tag_end = xml_chunk.find(end_tag, cur_l+1)
    #         if tag_end < 0:
    #             break
    #         end_counts += 1
    #         sub_chunk = xml_chunk[cur_l:tag_end]
    #         chunk += sub_chunk
    #         cur_l += len(sub_chunk)
    #         cur_counts += sub_chunk.count(open_tag)
    #         if cur_counts == end_counts:
    #             yield chunk
    #             cur_counts = 0
    #             end_counts = 0
    # @classmethod
    # def parse_iter(cls, xml_chunk:str, end_tag="/>", open_tag="<", **opts):
    #     for chunk in cls.split_roots(xml_chunk, end_tag=end_tag, open_tag=open_tag):
    #         yield cls.parse(chunk, **opts)


class HTML(XMLBase):
    """
    A namespace for holding various HTML attributes
    """

    @classmethod
    def _parse_etree(cls, source, preserve_namespaces=False):
        """Accept HTML documents/raw text while retaining the XML fast path.

        The HTML tokenizer ignores doctypes, handles void elements, and keeps
        script/style contents literal. It does not repair mismatched markup.
        Explicit namespace-preserving XML uses the existing XML path.
        """
        if preserve_namespaces or not isinstance(source, (str, bytes)):
            return super()._parse_etree(source, preserve_namespaces=preserve_namespaces)
        document_pattern = (br'\s*(?:<!--.*?-->\s*)*<!doctype\s+html\b'
                            if isinstance(source, bytes) else
                            r'\s*(?:<!--.*?-->\s*)*<!doctype\s+html\b')
        if re.match(document_pattern, source, re.IGNORECASE | re.DOTALL):
            return cls._parse_etree_html(source), None
        try:
            return cls._parse_etree_xml(source)
        except ElementTree.ParseError as xml_error:
            try:
                return cls._parse_etree_html(source), None
            except (ElementTree.ParseError, UnicodeDecodeError):
                raise xml_error from None

    @classmethod
    def _parse_etree_html(cls, source):
        from html import unescape
        from html.parser import HTMLParser

        class HTMLTreeParser(HTMLParser):
            # HTMLParser folds names to lowercase. Retain the lexical spelling
            # so X3D tags and fields (Viewpoint, fieldOfView, whichChoice, ...)
            # still dispatch to their existing element classes.
            tag_pattern = re.compile(r'<\s*([^\s/>]+)')
            attribute_pattern = re.compile(
                r'''([^\s/>=]+)(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+))?''')
            void_tags = frozenset({
                'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
                'link', 'meta', 'param', 'source', 'track', 'wbr'
            })

            def __init__(self):
                super().__init__(convert_charrefs=False)
                self.tree = ElementTree.TreeBuilder()
                self.stack = []

            def start(self, tag, attrs, closed=False):
                raw = self.get_starttag_text()
                match = self.tag_pattern.match(raw)
                name = match.group(1)
                names = [m.group(1) for m in self.attribute_pattern.finditer(raw, match.end())]
                if len(names) != len(attrs) or len({key.lower() for key in names}) != len(names):
                    raise ElementTree.ParseError('invalid HTML attributes')
                values = {key: value if value is not None else key
                          for key, (_, value) in zip(names, attrs)}
                self.tree.start(name, values)
                if closed or tag in self.void_tags:
                    self.tree.end(name)
                else:
                    self.stack.append((tag, name))

            def handle_starttag(self, tag, attrs):
                self.start(tag, attrs)

            def handle_startendtag(self, tag, attrs):
                self.start(tag, attrs, closed=True)

            def handle_endtag(self, tag):
                if tag in self.void_tags:
                    return
                if not self.stack or self.stack[-1][0] != tag:
                    raise ElementTree.ParseError('mismatched HTML tag: ' + tag)
                self.tree.end(self.stack.pop()[1])

            def handle_data(self, data):
                if not self.stack and data.strip():
                    raise ElementTree.ParseError('text outside the document element')
                self.tree.data(data)

            def handle_entityref(self, name):
                self.handle_data(unescape('&' + name + ';'))

            def handle_charref(self, name):
                self.handle_data(unescape('&#' + name + ';'))

            def result(self):
                self.close()
                if self.stack or self.rawdata:
                    raise ElementTree.ParseError('unclosed HTML element')
                return self.tree.close()

        parser = HTMLTreeParser()
        parser.feed(source.decode('utf-8-sig') if isinstance(source, bytes) else source)
        return parser.result()

    class XMLElement(XMLBase.ElementBase):
        """
        Convenience API for ElementTree
        """

        ignored_styles = None
        unsynced_properties = None
        can_be_dynamic = True
        style_props = None
        context = HTMLManager
        use_css_styles = True
        text_separator = "\n"
        cache_tree = True

        @classmethod
        def get_class_map_updates(cls):
            """
            **LLM Docstring**

            Return additional tag-class mappings for this element type; the base implementation supplies none.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return {}

        @classmethod
        def expanded_class_map(cls):
            """
            **LLM Docstring**

            Return a context manager that temporarily installs this element type’s class-map updates.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return HTML.class_map_context(cls.get_class_map_updates())

        def __init__(self, tag, *elems, on_update=None, style=None, activator=None, can_be_dynamic=None, **attrs):
            """
            **LLM Docstring**

            Initialize an HTML element, sanitize children and attributes, split inline styles, and prepare callback and serialization caches.

            :param tag: The element tag name.
            :type tag: object
            :param on_update: Callbacks invoked when element content or attributes change.
            :type on_update: object
            :param style: Inline style specification.
            :type style: object
            :param activator: Callable that converts the element into an active representation.
            :type activator: object
            :param can_be_dynamic: Optional override controlling whether the element may be converted to a dynamic widget.
            :type can_be_dynamic: object
            :param elems: Child elements or text content.
            :type elems: tuple
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict
            """
            self.tag = tag
            self._elems = [
                self.context.sanitize_value(v)
                for v in (
                    elems[0]
                        if len(elems) == 1 and isinstance(elems[0], (list, tuple)) else
                    elems
                )
            ]
            self._elem_view = None
            attrs = self.context.manage_attrs(attrs)
            extra_styles, attrs = self.context.extract_styles(attrs, style_props=self.style_props, ignored_styles=self.ignored_styles)
            if not self.use_css_styles:
                if style is not None:
                    attrs['style'] = style
            elif style is not None:
                style = self.context.manage_styles(style).props
                for k,v in extra_styles.items():
                    if k in style:
                        raise ValueError("got style {} specified in two different locations".format(k))
                    style[k] = v
            elif self.use_css_styles:
                style = extra_styles
            if self.use_css_styles and len(style) > 0:
                attrs['style'] = style
            self._attrs = attrs
            self._attr_view = None
            self._parents = weakref.WeakSet()
            self._tree_cache = None
            self._tree_root = None
            self._json_cache = None
            self._on_update_callbacks = self._canonicalize_callback_dict(on_update)
            self.activator = activator
            if can_be_dynamic is not None:
                self.can_be_dynamic = can_be_dynamic
        class _update_callbacks:
            """
            Simple set of callbacks both weakly keyed and default
            """
            def __init__(self, base_callbacks, weak_callbacks):
                """
                **LLM Docstring**

                Store global callbacks and optional weakly keyed registrant-specific callbacks.

                :param base_callbacks: Callbacks not associated with a registrant.
                :type base_callbacks: object
                :param weak_callbacks: Weak-keyed callbacks associated with registrant objects.
                :type weak_callbacks: object
                """
                self.base_callbacks = base_callbacks
                self.weak_callbacks = weak_callbacks
            @classmethod
            def from_raw(cls, data):
                """
                **LLM Docstring**

                Canonicalize callback input into global and weakly keyed callback mappings.

                :param data: Raw callback data or values to convert.
                :type data: object

                :return: The value produced by the implemented operation.
                :rtype: object
                """
                if data is None:
                    base = {}
                    weak = None
                elif isinstance(data, dict):
                    if all(k is None or isinstance(k, str) for k in data):
                        base = data
                        weak = None
                    else:
                        base = data.get(None, {})
                        if len(data) > 1:
                            weak = weakref.WeakKeyDictionary(
                                {
                                    k: {None: x if isinstance(x, list) else [x]} if not isinstance(x, dict) else x
                                    for k, x in data.items()
                                    if k is not None
                                }
                            )
                        else:
                            weak = None
                elif isinstance(data, weakref.WeakKeyDictionary):
                    base = {}
                    weak = data
                else:
                    base = {None: [data]}
                    weak = None
                return cls(base, weak)
            def items(self):
                """
                **LLM Docstring**

                Iterate registrant-specific callback mappings followed by the global callback mapping.

                :return: An iterator or view over the requested values.
                :rtype: iterator
                """
                if self.weak_callbacks is not None:
                    for k,v in self.weak_callbacks.items():
                        yield k,v
                yield None,self.base_callbacks
            def __contains__(self, item):
                """
                **LLM Docstring**

                Test whether a registrant-specific callback mapping exists; `None` always denotes the global mapping.

                :param item: The attribute name or child index.
                :type item: object

                :return: `True` when the implemented condition is satisfied; otherwise `False`.
                :rtype: bool
                """
                if item is None:
                    return True
                elif self.weak_callbacks is None:
                    return False
                else:
                    return item in self.weak_callbacks
            def __setitem__(self, key, value):
                """
                **LLM Docstring**

                Replace either the global callback mapping or a registrant-specific weak mapping.

                :param key: The update category or mapping key.
                :type key: object
                :param value: The value to validate or assign.
                :type value: object

                :return: The value produced by the implemented operation.
                :rtype: object
                """
                if key is None:
                    self.base_callbacks = value
                else:
                    if self.weak_callbacks is None: self.weak_callbacks = weakref.WeakKeyDictionary()
                    self.weak_callbacks[key] = value
            def get(self, item, default):
                """
                **LLM Docstring**

                Retrieve callbacks for the global or a registrant-specific mapping.

                :param item: The attribute name or child index.
                :type item: object
                :param default: Fallback value returned when the item is absent.
                :type default: object

                :return: The value produced by the implemented operation.
                :rtype: object
                """
                if item is None:
                    return self.base_callbacks
                else:
                    if self.weak_callbacks is None:
                        return default
                    else:
                        return self.weak_callbacks.get(item, default)
            def __getitem__(self, item):
                """
                **LLM Docstring**

                Retrieve callbacks and raise `KeyError` when a non-global registrant is absent.

                :param item: The attribute name or child index.
                :type item: object

                :return: The value produced by the implemented operation.
                :rtype: object
                """
                if item is None:
                    return self.base_callbacks
                else:
                    if self.weak_callbacks is None:
                        raise KeyError("key {} not found".format(item))
                    else:
                        return self.weak_callbacks[item]
        def _canonicalize_callback_dict(self, on_update):
            """
            **LLM Docstring**

            Convert raw update callback input into the internal callback container.

            :param on_update: Callbacks invoked when element content or attributes change.
            :type on_update: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if not isinstance(on_update, self._update_callbacks):
                on_update = self._update_callbacks.from_raw(on_update)
            return on_update
        def on_update(self, key, new_value, old_value, subkey=None):
            """
            **LLM Docstring**

            Invoke callbacks registered for the specific update key and callbacks registered for all updates.

            :param key: The update category or mapping key.
            :type key: object
            :param new_value: The value after an update.
            :type new_value: object
            :param old_value: The value before an update.
            :type old_value: object
            :param subkey: The affected nested key or element index.
            :type subkey: object

            :return: No value is returned.
            :rtype: None
            """
            for registrant, callback_dict in self._on_update_callbacks.items():
                for f in callback_dict.get(key, []) + callback_dict.get(None, []):
                    sentinel = f(self, key, new_value, old_value, registrant, subkey)
                    # TODO: handle breaks from the sentinel
        def update_callbacks(self, key=None, registrant=None):
            """
            **LLM Docstring**

            Return callbacks registered for a key and optional registrant.

            :param key: The update category or mapping key.
            :type key: object
            :param registrant: Optional object used to weakly scope callbacks.
            :type registrant: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return self._on_update_callbacks.get(registrant, {}).get(key, [])
        def add_update_callback(self, callback, key=None, registrant=None):
            """
            **LLM Docstring**

            Register an update callback under an optional update key and registrant.

            :param callback: The callback to register or remove.
            :type callback: object
            :param key: The update category or mapping key.
            :type key: object
            :param registrant: Optional object used to weakly scope callbacks.
            :type registrant: object

            :return: No value is returned.
            :rtype: None
            """
            if registrant not in self._on_update_callbacks: self._on_update_callbacks[registrant] = {}
            if key not in self._on_update_callbacks[registrant]: self._on_update_callbacks[registrant][key] = []
            self._on_update_callbacks[registrant][key].append(callback)
        def remove_update_callback(self, callback, key=None, registrant=None):
            """
            **LLM Docstring**

            Remove a previously registered update callback.

            :param callback: The callback to register or remove.
            :type callback: object
            :param key: The update category or mapping key.
            :type key: object
            :param registrant: Optional object used to weakly scope callbacks.
            :type registrant: object

            :return: No value is returned.
            :rtype: None
            """
            if registrant not in self._on_update_callbacks: self._on_update_callbacks[registrant] = {}
            if key not in self._on_update_callbacks[registrant]: self._on_update_callbacks[registrant][key] = []
            self._on_update_callbacks[registrant][key].remove(callback)

        def __call__(self, *elems, **kwargs):
            """
            **LLM Docstring**

            Create another element of the same type by appending children and merging attributes.

            :param elems: Child elements or text content.
            :type elems: tuple
            :param kwargs: Additional attributes or options forwarded to the constructed element.
            :type kwargs: dict

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return type(self)(
                self.tag,
                self._elems + list(elems),
                activator=self.activator,
                on_update=self.on_update,
                **dict(self.attrs, **kwargs)
            )
        @property
        def attrs(self):
            """
            **LLM Docstring**

            Access or replace the element’s immutable attribute view; assignment normalizes attributes and emits an update.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if self._attr_view is None:
                self._attr_view = frozendict(self._attrs)
            return self._attr_view
        @attrs.setter
        def attrs(self, attrs):
            """
            **LLM Docstring**

            Access or replace the element’s immutable attribute view; assignment normalizes attributes and emits an update.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            old_attrs = self.attrs
            self._attrs = self.context.manage_attrs(attrs)
            self._attr_view = None
            self.invalidate_cache()
            self.on_update('attributes', attrs, old_attrs)
        @property
        def elems(self):
            """
            **LLM Docstring**

            Access or replace the element’s immutable child view, converting scalar numeric children to strings on read.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if self._elem_view is None:
                self._elem_view = tuple(
                        str(x)
                            if isinstance(x, (int, float, bool, numbers.Number)) else
                        x
                        for x in self._elems
                )
            return self._elem_view
        @elems.setter
        def elems(self, elems):
            """
            **LLM Docstring**

            Access or replace the element’s immutable child view, converting scalar numeric children to strings on read.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            self.set_elems(elems)
        def set_elems(self, elems):
            """
            **LLM Docstring**

            Replace child content, invalidate cached trees, and emit an element-update callback.

            :param elems: Child elements or text content.
            :type elems: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            old_elems = self.elems
            self._elems = elems
            self._elem_view = None
            self.invalidate_cache()
            # self.on_update(self)
            self.on_update('elements', elems, old_elems)
        def activate(self):
            """
            **LLM Docstring**

            Pass the element to its configured activator callable.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return self.activator(self)

        class StyleWrapper: # proxy for style
            def __init__(self, style_dict, obj):
                """
                **LLM Docstring**

                Create a mapping-like proxy that writes style changes back through the owning element.

                :param style_dict: The underlying mutable style mapping.
                :type style_dict: object
                :param obj: The element that owns the style mapping.
                :type obj: object
                """
                self.base_dict = style_dict
                self.base_obj = obj
            def __repr__(self):
                """
                **LLM Docstring**

                Return a representation of the wrapped style dictionary.

                :return: The generated string representation.
                :rtype: str
                """
                return "{}({})".format(type(self).__name__, self.base_dict)
            def __getitem__(self, item):
                """
                **LLM Docstring**

                Read a style value from the wrapped mapping.

                :param item: The attribute name or child index.
                :type item: object

                :return: The value produced by the implemented operation.
                :rtype: object
                """
                return self.base_dict[item]
            def __setitem__(self, key, value):
                """
                **LLM Docstring**

                Copy-update one style entry and assign the resulting mapping through the owning element.

                :param key: The update category or mapping key.
                :type key: object
                :param value: The value to validate or assign.
                :type value: object

                :return: The value produced by the implemented operation.
                :rtype: object
                """
                self.base_dict = dict(self.base_dict, **{key:value})
                self.base_obj.style = self.base_dict
            def __iter__(self):
                """
                **LLM Docstring**

                Iterate style keys.

                :return: The value produced by the implemented operation.
                :rtype: object
                """
                return iter(self.base_dict)
            def get(self, item, default=None):
                """
                **LLM Docstring**

                Return a style value with an optional default.

                :param item: The attribute name or child index.
                :type item: object
                :param default: Fallback value returned when the item is absent.
                :type default: object

                :return: The value produced by the implemented operation.
                :rtype: object
                """
                return self.base_dict.get(item, default)
            def items(self):
                """
                **LLM Docstring**

                Return the style mapping’s items view.

                :return: An iterator or view over the requested values.
                :rtype: iterator
                """
                return self.base_dict.items()
            def keys(self):
                """
                **LLM Docstring**

                Return the style mapping’s keys view.

                :return: An iterator or view over the requested values.
                :rtype: iterator
                """
                return self.base_dict.keys()
            def values(self):
                """
                **LLM Docstring**

                Return the style mapping’s values view.

                :return: An iterator or view over the requested values.
                :rtype: iterator
                """
                return self.base_dict.values()

        @property
        def style(self):
            """
            **LLM Docstring**

            Access inline styles through a write-through mapping proxy, or replace the style attribute.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if 'style' in self._attrs:
                return self.StyleWrapper(self._attrs['style'], self)
        @style.setter
        def style(self, styles):
            """
            **LLM Docstring**

            Access inline styles through a write-through mapping proxy, or replace the style attribute.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            self['style'] = styles

        @property
        def class_list(self):
            """
            **LLM Docstring**

            Return the normalized list of CSS classes.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if 'class' in self._attrs:
                return self.context.manage_class(self._attrs['class'])
            else:
                return []

        def invalidate_cache(self):
            """
            **LLM Docstring**

            Clear the cached `ElementTree` representation and recursively invalidate parent elements.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if self._tree_cache is not None:
                self._tree_cache = None
                self._tree_root = None
                for p in tuple(self._parents):
                    p.invalidate_cache()
                    self._parents.remove(p)
        def __getitem__(self, item):
            """
            **LLM Docstring**

            Read an attribute by string key or a child by numeric/slice index.

            :param item: The attribute name or child index.
            :type item: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if isinstance(item, str):
                item = item if item in self._attrs else self.context.clean_key(item)
                return self._attrs[item]
            else:
                return self._elems[item]
        def __setitem__(self, item, value):
            """
            **LLM Docstring**

            Assign an attribute or child, invalidate serialization caches, and emit an update callback.

            :param item: The attribute name or child index.
            :type item: object
            :param value: The value to validate or assign.
            :type value: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if isinstance(item, str):
                item = item if item in self._attrs else self.context.clean_key(item)
                old_value = self._attrs.get(item, None)
                self._attrs[item] = self.context.sanitize_value(value)
                self._attr_view = None
            else:
                old_value = self._elems[item]
                self._elems[item] = value
                self._elem_view = None
            self.invalidate_cache()
            self.on_update('attribute', value, old_value, subkey=item)
        def insert(self, where, child):
            """
            **LLM Docstring**

            Insert a child at an index or append when the index is `None`, then invalidate caches and emit an update.

            :param where: Insertion index, or `None` to append.
            :type where: object
            :param child: Child object to insert.
            :type child: object

            :return: No value is returned.
            :rtype: None
            """
            if where is None:
                where = len(self._elems)
            self._elems.insert(where, child)
            self._elem_view = None
            self.invalidate_cache()
            self.on_update('element', child, None, subkey=where)
        def append(self, child):
            """
            **LLM Docstring**

            Append a child through `insert`.

            :param child: Child object to insert.
            :type child: object

            :return: No value is returned.
            :rtype: None
            """
            self.insert(None, child)
        def __delitem__(self, item):
            """
            **LLM Docstring**

            Delete an attribute or child if present, invalidate caches, and emit the corresponding update callback.

            :param item: The attribute name or child index.
            :type item: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if isinstance(item, str):
                item = item if item in self._attrs else self.context.clean_key(item)
                old_value = self._attrs.get(item, None)
                try:
                    del self._attrs[item]
                except KeyError:
                    pass
                else:
                    self._attr_view = None
            else:
                old_value = self._elems[item]
                del self._elems[item]
                self._elem_view = None
            self.invalidate_cache()
            self.on_update('attribute' if isinstance(item, str) else 'element', None, old_value, subkey=item)

        atomic_types = (int, bool, float)
        @classmethod
        def construct_etree_element(cls, elem, root, top, parent=None, attr_converter=None):
            """
            **LLM Docstring**

            Append one child to an `ElementTree`, handling wrapped elements, raw HTML sentinels, text, modifiers, widgets, and native nodes.

            :param elem: Child object to serialize into an `ElementTree` node.
            :type elem: object
            :param root: Destination root element or XPath root expression.
            :type root: object
            :param top: Top-level tree root carrying raw-HTML substitutions.
            :type top: object
            :param parent: Parent element used for cache invalidation or selector traversal.
            :type parent: object
            :param attr_converter: Optional callable that converts the serialized attribute mapping.
            :type attr_converter: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if isinstance(elem, cls.atomic_types):
                elem = str(elem)
            elif isinstance(elem, HTML.RawHTML):
                key = f"$~raw:{elem.id}~$"
                top._raw_html_cache[key] = elem
                elem = key
            if hasattr(elem, 'to_tree'):
                elem.to_tree(root=root, parent=parent, top=top, attr_converter=attr_converter)
            elif hasattr(elem, 'modify'):
                elem.modify().to_tree(root=root, parent=parent, attr_converter=attr_converter)
            elif isinstance(elem, ElementTree.Element):
                root.append(elem)
            elif isinstance(elem, (str, int, float, CSS)):
                elem = str(elem)
                kids = list(root)
                if len(kids) > 0:
                    if kids[-1].tail is None:
                        kids[-1].tail = elem
                    else:
                        kids[-1].tail += cls.text_separator + elem
                else:
                    root.text = (root.text + cls.text_separator if root.text is not None else "") + elem
            elif hasattr(elem, 'to_widget'):
                elem = elem.to_widget()
                if not isinstance(elem, HTML.XMLElement):
                    raise ValueError(
                        f"can't convert {elem} to pure HTML. "
                        "It looks like a Jupyter widget so look for the appropriate `JHTML` subclass."
                    )
                else:
                    cls.construct_etree_element(elem, root, top, parent=parent, attr_converter=attr_converter)
            else:
                raise ValueError(f"don't know what to do with {elem} in converting {parent}")

        boolean_values = (None, 'true')  # (False, True); `None` drops the attribute
        @classmethod
        def convert_attrs(cls, attrs):
            """
            **LLM Docstring**

            Default attribute conversion, needed since `ElementTree` only serializes strings: booleans
            map through `boolean_values` (`open=True` -> `open="true"`, `False` drops the attribute)
            and `None`-valued attributes are dropped. XML subclasses (`ContentXML.Element`, ...)
            install their own converters.

            :param attrs: Attribute values to normalize.
            :type attrs: dict
            :return: The converted attributes.
            :rtype: dict
            """
            if not any(v is None or isinstance(v, (bool, np.bool_)) for v in attrs.values()):
                return attrs
            attrs = {k: (cls.boolean_values[bool(v)] if isinstance(v, (bool, np.bool_)) else v)
                     for k, v in attrs.items()}
            return {k: v for k, v in attrs.items() if v is not None}
        attr_converter = convert_attrs
        @classmethod
        def construct_etree_attrs(cls, attrs, attr_converter=None):
            """
            **LLM Docstring**

            Convert style and class attributes to serialized strings and apply an optional final attribute converter.

            :param attrs: Attribute values to normalize or apply.
            :type attrs: object
            :param attr_converter: Optional callable that converts the serialized attribute mapping.
            :type attr_converter: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            _copied = False
            if cls.use_css_styles and 'style' in attrs:
                styles = attrs['style']
                if hasattr(styles, 'items'):
                    styles = CSS(**styles)
                if hasattr(styles, 'tostring'):
                    if not _copied:
                        attrs = attrs.copy()
                        _copied = True
                    attrs['style'] = styles.tostring()
            if cls.use_css_styles and 'class' in attrs and (attrs['class'] is None or attrs['class'] is False):
                # no class (rather than `class="None"`)
                attrs = {k: v for k, v in attrs.items() if k != 'class'}
            if cls.use_css_styles and 'class' in attrs:
                if not isinstance(attrs['class'], str):
                    if not _copied:
                        attrs = attrs.copy()
                        _copied = True
                    try:
                        iter(attrs['class'])
                    except TypeError:
                        attrs['class'] = str(attrs['class'])
                    else:
                        attrs['class'] = " ".join(str(c) for c in attrs['class'])
                    if len(attrs['class']) == 0:
                        del attrs['class']
            if attr_converter is None:
                attr_converter = cls.attr_converter
            if attr_converter is not None:
                attrs = attr_converter(attrs)
            return attrs
        @property
        def tree(self):
            """
            **LLM Docstring**

            Return the cached or newly constructed `ElementTree` node.

            :return: The value produced by the implemented operation.
            :rtype: ElementTree.Element
            """
            return self.to_tree()
        class TreeRoot(ElementTree.Element):
            def __init__(self):
                """
                **LLM Docstring**

                Initialize the synthetic tree root and its raw-HTML replacement cache.
                """
                super().__init__('root')
                self._raw_html_cache = {}
                self._namespace_scopes = {}
            def __repr__(self):
                """
                **LLM Docstring**

                Return a compact representation of the synthetic root.

                :return: The generated string representation.
                :rtype: str
                """
                return f'{type(self).__name__}()'
        def construct_etree_node(self, root, top, attrs):
            """Create a node; XML adapters can supply namespace declarations here."""
            return ElementTree.SubElement(root, self.tag, attrs)

        def to_tree(self, root=None, top=None, parent=None, attr_converter=None):
            """
            **LLM Docstring**

            Build or attach the cached `ElementTree` node while tracking parent relationships and the shared raw-HTML root.

            :param root: Destination root element or XPath root expression.
            :type root: object
            :param top: Top-level tree root carrying raw-HTML substitutions.
            :type top: object
            :param parent: Parent element used for cache invalidation or selector traversal.
            :type parent: object
            :param attr_converter: Optional callable that converts the serialized attribute mapping.
            :type attr_converter: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if parent is not None:
                self._parents.add(parent)
            if attr_converter is None:
                attr_converter = self.__dict__.get('attr_converter') # don't want to resolve to class-level converter
            if self._tree_cache is None or not self.cache_tree:
                if top is None and self.cache_tree:
                    top = self._tree_root
                if top is None and parent is not None:
                    top = parent._tree_root
                if top is None:
                    top = self.TreeRoot()
                if root is None:
                    root = top
                attrs = self.construct_etree_attrs(self.attrs, attr_converter=attr_converter)
                my_el = self.construct_etree_node(root, top, attrs)
                if all(isinstance(e, str) for e in self.elems):
                    my_el.text = self.text_separator.join(self.elems)
                else:
                    for elem in self.elems:
                        self.construct_etree_element(elem, my_el, top, parent=self, attr_converter=attr_converter)
                self._tree_root = top
                self._tree_cache = my_el
            elif root is not None:
                if self._tree_cache not in root:
                    root.append(self._tree_cache)
                if self._tree_root is None and top is not None:
                    self._tree_root = top
            return self._tree_cache, self._tree_root
        def modify(self, elems=None, **attrs):
            """
            **LLM Docstring**

            Create a new element with optionally replaced children and merged attributes/styles.

            :param elems: Child elements or text content.
            :type elems: object
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            attrs = self.context.manage_attrs(attrs)
            extra_styles, attrs = self.context.extract_styles(attrs, style_props=self.style_props, ignored_styles=self.ignored_styles)
            base_attrs = dict(self.attrs, **attrs)
            return type(self)(
                self.elems if elems is None else elems,
                style=dict(base_attrs.pop('style', {}), **extra_styles),
                **base_attrs
            )
        def clean_props(self, attr_converter=None):
            """
            **LLM Docstring**

            Recursively rebuild the element after applying an attribute converter to this element and compatible children.

            :param attr_converter: Optional callable that converts the serialized attribute mapping.
            :type attr_converter: object

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            if attr_converter is None:
                attr_converter = self.attr_converter
            return self.modify(
                elems=[
                    e.clean_props(attr_converter=attr_converter)
                        if hasattr(e, 'clean_props') else e
                    for e in self.elems
                ],
                **(attr_converter(self.attrs) if attr_converter is not None else self.attrs)
            )
        def to_json(self, root=None, parent=None, attr_converter=None):
            """
            **LLM Docstring**

            Convert the serialized tree into the module’s JSON-compatible node representation.

            :param root: Destination root element or XPath root expression.
            :type root: object
            :param parent: Parent element used for cache invalidation or selector traversal.
            :type parent: object
            :param attr_converter: Optional callable that converts the serialized attribute mapping.
            :type attr_converter: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            tree, root = self.to_tree(root=root, parent=parent, attr_converter=attr_converter)
            return self.context.xml_to_json(tree, root)
        @classmethod
        def _prettyify(cls, current, *, indent, riffle, parent=None, index=-1, depth=0):
            """Indent structural children without changing meaningful text nodes."""
            tag = str(current.tag)
            # Every descendant of a whitespace-sensitive element is literal.
            if tag.lower() in {"pre", "code", "script", "style", "textarea"}:
                return
            for i, node in enumerate(current):
                cls._prettyify(node, indent=indent, riffle=riffle,
                               parent=current, index=i, depth=depth + 1)
            if not len(current):
                return

            # Whitespace is content between inline elements. Preserve mixed
            # content such as <span>A<b>B</b>C</span> as well.
            if current.text is not None and current.text.strip():
                return
            if any(node.tail is not None and node.tail.strip() for node in current):
                return

            structural = {
                "div", "section", "article", "header", "footer", "main",
                "nav", "aside", "ul", "ol", "li", "table", "thead",
                "tbody", "tfoot", "tr", "th", "td", "blockquote",
            }
            x3d_children = tag[:1].isupper() and all(
                str(node.tag)[:1].isupper() for node in current
            )
            if not x3d_children and not all(
                str(node.tag).lower() in structural for node in current
            ):
                return

            current.text = riffle + indent * (depth + 1)
            for i, node in enumerate(current):
                node.tail = riffle + indent * (depth + 1 if i < len(current) - 1 else depth)

        default_indent = "  "
        default_newline = "\n"
        def tostring(self, attr_converter=None, indent=None, method='html', riffle=True, prettify=False,
                     write_string=None,
                     **base_etree_opts):
            """
            **LLM Docstring**

            Serialize the element, optionally pretty-printing or riffle-joining fragments, then restore raw HTML sentinels.
            An explicit byte encoding returns bytes; the default returns a string.

            :param attr_converter: Optional callable that converts the serialized attribute mapping.
            :type attr_converter: object
            :param indent: Indentation string.
            :type indent: object
            :param method: Serialization method passed to `ElementTree`.
            :type method: object
            :param riffle: Text inserted between serialized fragments or lines.
            :type riffle: object
            :param prettify: Whether to run the custom recursive pretty-printer.
            :type prettify: object
            :param write_string: Optional final serialization callable.
            :type write_string: object
            :param base_etree_opts: Additional keyword arguments passed to `ElementTree` serialization.
            :type base_etree_opts: dict

            :return: The generated string representation.
            :rtype: str
            """
            tree, root = self.to_tree(attr_converter=attr_converter)
            encoding = base_etree_opts.get('encoding')
            return_bytes = encoding is not None and encoding != 'unicode'
            if prettify:
                if indent is not False:
                    if indent is None or indent is True:
                        indent = self.default_indent
                else:
                    indent = ""
                if riffle is not False:
                    if riffle is None or riffle is True:
                        riffle = self.default_newline
                else:
                    riffle = ""
                tree = copy.deepcopy(tree)
                self._prettyify(tree, indent=indent, riffle=riffle)
                if write_string is None:
                    write_string = ElementTree.tostring
                base_str = write_string(tree, method=method, **base_etree_opts)
            else:
                if indent is not None and indent is not False:
                    if indent is True:
                        indent = self.default_indent
                    tree = copy.deepcopy(tree)
                    ElementTree.indent(tree, space=indent)

                if riffle is not None and indent is not False:
                    if riffle is True:
                        riffle = self.default_newline
                    strs = ElementTree.tostringlist(tree, method=method, **base_etree_opts)
                    if return_bytes:
                        base_str = riffle.encode(encoding).join(strs)
                    else:
                        base_str = riffle.join(s.decode() if isinstance(s, bytes) else s for s in strs)
                    if write_string is not None:
                        base_str = write_string(base_str)
                else:
                    if write_string is None:
                        write_string = ElementTree.tostring
                    base_str = write_string(tree, method=method, **base_etree_opts)

            if hasattr(base_str, 'decode') and not return_bytes:
                base_str = base_str.decode()
            try:
                replacements = root._raw_html_cache
            except AttributeError:
                replacements = {}
            if len(replacements) > 0:
                for key,elem in replacements.items():
                    value = elem.tostring()
                    if isinstance(base_str, bytes):
                        key, value = key.encode(encoding), value.encode(encoding)
                    base_str = base_str.replace(key, value)
            return base_str

        def to_copy_button(self, label='Copy', prettify=False, **etc):
            return HTML.ClickToCopy(
                self.tostring(prettify=prettify),
                label=label,
                **etc
            )

        def sanitize_key(self, key):
            """
            **LLM Docstring**

            Convert an HTML attribute name into the Python keyword-safe spelling used by constructor representations.

            :param key: The update category or mapping key.
            :type key: object

            :return: The generated string representation.
            :rtype: str
            """
            key = key.replace("-", "_")
            for safe, danger in self.context.keyword_replacements.items():
                key = key.replace(danger, safe)
            return key
        def format(self, padding="", prefix="", linewidth=100):
            """
            **LLM Docstring**

            Build a reconstructible constructor-style representation, switching to multiline output when it exceeds the requested width.

            :param padding: Indentation prefix used in the generated constructor representation.
            :type padding: object
            :param prefix: Prefix added to the generated class name.
            :type prefix: object
            :param linewidth: Maximum preferred output width before switching to multiline formatting.
            :type linewidth: object

            :return: The generated string representation.
            :rtype: str
            """
            template_header = "{name}("
            template_footer = ")"
            template_pieces = []
            args_joiner = ", "
            full_joiner = ""
            elem_padding = ""
            def use_lines():
                """
                **LLM Docstring**

                Switch the enclosing formatter closure to multiline separators and indentation.

                :return: The value produced by the implemented operation.
                :rtype: object
                """
                nonlocal full_joiner, args_joiner, elem_padding, template_footer
                full_joiner = "\n"
                args_joiner = ",\n"
                elem_padding = padding + "  "
                template_footer = "{padding}  )"

            name = type(self).__name__
            tag = repr(self.tag) if len(template_pieces) > 1 else repr(self.tag)

            inner_comps = [
                (x.format(padding=padding+"  ", prefix=prefix, linewidth=linewidth) if isinstance(x, HTML.XMLElement) else repr(x))
                for x in self.elems if not (isinstance(x, str) and x.strip() == "")
            ]

            if not isinstance(self, HTML.TagElement):
                template_pieces.append("{tag}")
            if len(self.attrs) > 0:
                attr_pieces = ["{}={!r}".format(self.sanitize_key(k), v) for k,v in self.attrs.items()]
                if len(inner_comps) > 0:
                    template_pieces.append("{inner}")
                    template_pieces.append("{attrs}")
                else:
                    template_pieces.append("{attrs}")
            else:
                attr_pieces = []
                template_pieces.append("{inner}")
                # if "\n" not in inner:
                #     inner = inner.strip()
                #     full_joiner = ""
                #     template_footer = ")"

            template = full_joiner.join([
                template_header,
                args_joiner.join(template_pieces),
                template_footer
            ])
            out = template.format(
                padding=padding,
                tag=padding + "  " + tag,
                name=prefix+name,
                inner=args_joiner.join(elem_padding+x for x in inner_comps),
                attrs=args_joiner.join(elem_padding+x for x in attr_pieces),
            )
            if len(out) > linewidth + len(prefix):
                use_lines()
                template = full_joiner.join([
                    template_header,
                    args_joiner.join(template_pieces),
                    template_footer
                ])
                out = template.format(
                    padding=padding,
                    tag=padding + "  " + tag,
                    name=prefix + name,
                    inner=args_joiner.join(elem_padding + x for x in inner_comps),
                    attrs=args_joiner.join(elem_padding + x for x in attr_pieces),
                )
            return out
        def dump(self, prefix="", linewidth=80):
            """
            **LLM Docstring**

            Print the constructor-style representation.

            :param prefix: Prefix added to the generated class name.
            :type prefix: object
            :param linewidth: Maximum preferred output width before switching to multiline formatting.
            :type linewidth: object

            :return: No value is returned.
            :rtype: None
            """
            print(self.format(prefix=prefix, linewidth=linewidth))
        def write(self, file, **opts):
            """
            **LLM Docstring**

            Serialize the element and write it to a path or writable stream.

            :param file: Path or writable stream receiving serialized content.
            :type file: object
            :param opts: Additional options forwarded to the underlying operation.
            :type opts: dict

            :return: No value is returned.
            :rtype: None
            """
            ## Stream version is faster but more fragile
            # def write_str(tree, **base_opts):
            #     if isinstance(tree, str):
            #         if hasattr(file, 'write'):
            #             file.write(tree)
            #         else:
            #             with open(file, 'w+') as f:
            #                 f.write(tree)
            #     elif hasattr(tree, 'write'):
            #         tree.write(file, **base_opts)
            #     else:
            #         write_str(ElementTree.tostring(tree), **base_opts)
            base_str = self.tostring(**opts)
            if hasattr(file, 'write'):
                file.write(base_str)
            else:
                with open(file, 'w+') as dump:
                    dump.write(base_str)

        DEFAULT_RASTERIZE_ARGS = [
            "--use-gl=swiftshader",
            "--enable-webgl",
            "--ignore-gpu-blocklist",
            "--enable-unsafe-swiftshader",
        ]

        @staticmethod
        def resolve_chromium_launch_kwargs(playwright_chromium, executable_path=None, channel=None):
            """
            **LLM Docstring**

            Find a Chromium/Chrome executable for `rasterize` to drive,
            without hard-coding a path to one: an explicit
            `executable_path`/`channel` override, then the
            `MCUTILS_CHROME_EXECUTABLE` environment variable, then
            Playwright's own managed Chromium install (so on a machine
            where `playwright install chromium` has been run, or in an
            environment that ships one -- e.g. under
            `PLAYWRIGHT_BROWSERS_PATH` -- nothing further needs to be
            configured), then a system Google Chrome via Playwright's
            `channel` mechanism, and finally a `PATH`/common-install-location
            search. Raises a `RuntimeError` explaining all of that if
            nothing is found.

            :param playwright_chromium: the `playwright.sync_api.Playwright.chromium`
                (or async equivalent) browser-type object to try launching
            :param executable_path: an explicit executable to use, skipping
                auto-detection entirely
            :type executable_path: str | None
            :param channel: an explicit Playwright browser channel (e.g.
                `"chrome"` or `"msedge"`) to use, skipping auto-detection
            :type channel: str | None
            :return: the keyword arguments to forward to `playwright_chromium.launch(...)`
            :rtype: dict
            """
            import os
            import shutil

            if executable_path is not None:
                return {"executable_path": executable_path}
            if channel is not None:
                return {"channel": channel}

            env_path = os.environ.get("MCUTILS_CHROME_EXECUTABLE")
            if env_path:
                return {"executable_path": env_path}

            errors = []

            try:
                browser = playwright_chromium.launch(headless=True)
                browser.close()
            except Exception as e:
                errors.append(e)
            else:
                return {}

            try:
                browser = playwright_chromium.launch(headless=True, channel="chrome")
                browser.close()
            except Exception as e:
                errors.append(e)
            else:
                return {"channel": "chrome"}

            candidates = [
                "chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome",
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Chromium.app/Contents/MacOS/Chromium",
            ]
            for candidate in candidates:
                if os.path.isabs(candidate):
                    if os.path.isfile(candidate):
                        return {"executable_path": candidate}
                else:
                    found = shutil.which(candidate)
                    if found:
                        return {"executable_path": found}

            raise RuntimeError(
                "couldn't find a Chromium/Chrome install to rasterize with; run "
                "`playwright install chromium`, install Google Chrome, or point "
                "`executable_path=`/`channel=` (on `rasterize(...)`) or the "
                "MCUTILS_CHROME_EXECUTABLE environment variable at a "
                f"Chromium/Chrome binary (tried: {errors})"
            )

        @staticmethod
        def _parse_pixel_length(value):
            """
            **LLM Docstring**

            Parse a CSS pixel-ish length -- a plain number, or a string
            like `"400px"`/`"400"` -- into a plain `int`, or return `None`
            if `value` is `None` or not parseable.

            :param value: the raw attribute/style value
            :return: the length in pixels, or `None`
            :rtype: int | None
            """
            if value is None:
                return None
            if isinstance(value, (int, float)):
                return int(round(value))
            if isinstance(value, str):
                v = value.strip()
                if v.endswith('px'):
                    v = v[:-2].strip()
                try:
                    return int(round(float(v)))
                except ValueError:
                    return None
            return None

        def get_pixel_size(self):
            """
            **LLM Docstring**

            Try to work out this element's own rendered width/height, in
            pixels, from its `width`/`height` attributes and/or its
            inline `style` (checked in that order, matching how e.g.
            `X3DInterface.X3D.to_widget` already reads a rendered
            element's size back out).

            :return: `(width, height)`; either may be `None` if it
                couldn't be determined
            :rtype: tuple
            """
            attrs = self.attrs
            width = self._parse_pixel_length(attrs.get('width'))
            height = self._parse_pixel_length(attrs.get('height'))
            style = self.style
            if style is not None:
                if width is None:
                    width = self._parse_pixel_length(style.get('width'))
                if height is None:
                    height = self._parse_pixel_length(style.get('height'))
            return width, height

        def rasterize(self, file=None, width=None, height=None, device_scale_factor=1,
                      ready_function=None, delay_time=250, timeout=15000,
                      image_format='png', transparent=None,
                      screenshot_selector=None,
                      executable_path=None, channel=None, browser_args=None,
                      keep_html=False, ready_timeout_action='warn'):
            """
            **LLM Docstring**

            Render this element as a standalone page in a headless
            Chromium (via Playwright) and screenshot it. This works on
            any `HTML.XMLElement` -- it isn't specific to X3D scenes,
            which is what it was first written for; see
            `X3DInterface.X3D.rasterize`, which now just builds the page
            it wants (with a scene-specific `ready_function` and
            `screenshot_selector`) and calls this.

            There's no general way to know when an arbitrary page is
            "done" the way there is for an X3DOM scene, so by default
            this just waits `delay_time` milliseconds and then takes the
            screenshot. Pass `ready_function` (a JS expression, as a
            string, in the shape Playwright's `wait_for_function` expects)
            for anything that can do better.

            Playwright's *sync* API (used here) refuses to run on a
            thread that already has an asyncio event loop running on it
            -- which is exactly the situation inside a Jupyter kernel --
            so the actual browser-driving work always runs on a
            short-lived worker thread, whether or not the calling thread
            has one.

            :param file: destination; a path, a writable/bytes-like
                buffer (anything with a `.write(bytes)` method, e.g.
                `io.BytesIO()`), or `None` to just get a new `io.BytesIO`
                back without writing it anywhere
            :param width: viewport/image width in pixels; inferred from
                this element's own `width` attribute/style (via
                `get_pixel_size`) if not given
            :param height: viewport/image height in pixels; inferred the
                same way
            :param ready_function: a JS predicate (the body Playwright's
                `wait_for_function` expects) polled until it returns
                truthy, or until `timeout` elapses
            :param delay_time: milliseconds to sleep before capturing,
                used only when `ready_function` is not given
            :type delay_time: int
            :param timeout: milliseconds to wait for `ready_function`
                before giving up (irrelevant when `ready_function` is
                `None`)
            :type timeout: int
            :param image_format: `"png"` or `"jpg"`/`"jpeg"`
            :type image_format: str
            :param transparent: if truthy, take the screenshot with
                `omit_background=True` so a transparent page background
                can come through as alpha
            :param screenshot_selector: a CSS selector for the specific
                element to screenshot (e.g. a `<canvas>` some script on
                the page creates); defaults to the whole page/viewport
            :param executable_path: forwarded to `resolve_chromium_launch_kwargs`
            :param channel: forwarded to `resolve_chromium_launch_kwargs`
            :param browser_args: extra Chromium command-line flags;
                defaults to `DEFAULT_RASTERIZE_ARGS` (a software-WebGL
                config that works headless without a GPU)
            :param keep_html: if truthy, don't delete the intermediate
                HTML file/directory (useful for debugging what got
                rendered)
            :type keep_html: bool
            :param ready_timeout_action: `"warn"` (default, via the
                `warnings` module), `"raise"`, or `"ignore"` -- what to
                do if `ready_function` doesn't return truthy within
                `timeout`
            :type ready_timeout_action: str
            :return: `file` if given (the path or buffer passed in),
                otherwise a new `io.BytesIO` holding the image
            """
            if width is None or height is None:
                own_width, own_height = self.get_pixel_size()
                if width is None:
                    width = own_width
                if height is None:
                    height = own_height
            if width is None or height is None:
                raise ValueError(
                    "rasterize() couldn't infer this element's width/height "
                    "(no width=/height= was given, and neither could be read "
                    "off its own attributes/style) -- pass them explicitly"
                )
            width = int(round(width))
            height = int(round(height))

            import tempfile
            import shutil
            import os
            import concurrent.futures

            tmp_dir = tempfile.mkdtemp(prefix="mcutils_rasterize_")
            tmp_html = os.path.join(tmp_dir, "page.html")
            try:
                self.write(tmp_html)

                def _do_rasterize():
                    return self._playwright_rasterize(
                        tmp_html, width, height, device_scale_factor,
                        image_format, transparent,
                        browser_args, executable_path, channel,
                        ready_function, delay_time, timeout, ready_timeout_action,
                        screenshot_selector
                    )

                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    buf = pool.submit(_do_rasterize).result()
            finally:
                if not keep_html:
                    shutil.rmtree(tmp_dir, ignore_errors=True)

            if file is None:
                return buf
            elif hasattr(file, 'write'):
                file.write(buf.getvalue())
                return file
            else:
                with open(file, 'wb') as f:
                    f.write(buf.getvalue())
                return file

        def _playwright_rasterize(self, tmp_html, width, height, device_scale_factor,
                                  image_format, transparent,
                                  browser_args, executable_path, channel,
                                  ready_function, delay_time, timeout, ready_timeout_action,
                                  screenshot_selector):
            """
            **LLM Docstring**

            The actual Playwright work behind `rasterize` -- launch a
            headless Chromium, load `tmp_html`, wait for it to be ready,
            and return the screenshot as an `io.BytesIO`. Only ever called
            from the worker thread `rasterize` spins up (see its
            docstring for why), never directly.

            :return: the screenshot bytes, wrapped in `io.BytesIO`
            :rtype: io.BytesIO
            """
            try:
                from playwright.sync_api import sync_playwright, TimeoutError as _PWTimeoutError
            except ImportError:
                raise ImportError(
                    "rasterize() needs the `playwright` package "
                    "(`pip install playwright` and then `playwright install chromium`)"
                )
            import io
            import warnings

            args = list(browser_args) if browser_args is not None else list(self.DEFAULT_RASTERIZE_ARGS)
            with sync_playwright() as p:
                launch_kwargs = self.resolve_chromium_launch_kwargs(
                    p.chromium, executable_path=executable_path, channel=channel
                )
                browser = p.chromium.launch(headless=True, args=args, **launch_kwargs)
                try:
                    page = browser.new_page(viewport={"width": width + 40, "height": height + 40},
                                            device_scale_factor=device_scale_factor)
                    try:
                        page.goto("file://" + tmp_html)
                        if ready_function is not None:
                            try:
                                page.wait_for_function(ready_function, timeout=timeout)
                            except _PWTimeoutError:
                                msg = (
                                    f"rasterize(): ready_function didn't return truthy within "
                                    f"{timeout}ms; the exported image may be incomplete or blank"
                                )
                                if ready_timeout_action == 'raise':
                                    raise TimeoutError(msg)
                                elif ready_timeout_action == 'warn':
                                    warnings.warn(msg)
                        else:
                            page.wait_for_timeout(delay_time)

                        shot_kwargs = {}
                        if image_format.lower() in ('jpg', 'jpeg'):
                            shot_kwargs['type'] = 'jpeg'
                        if transparent:
                            shot_kwargs['omit_background'] = True

                        try:
                            if screenshot_selector is not None:
                                png_bytes = page.locator(screenshot_selector).first.screenshot(
                                    timeout=timeout, **shot_kwargs
                                )
                            else:
                                png_bytes = page.screenshot(**shot_kwargs)
                        except _PWTimeoutError:
                            raise RuntimeError(
                                f"rasterize(): couldn't find {screenshot_selector!r} to "
                                "screenshot -- the page likely failed to render as expected"
                            )
                        return io.BytesIO(png_bytes)
                    finally:
                        page.close()
                finally:
                    browser.close()

        MAX_REPR_LENGTH = 1000
        def __repr__(self):
            """
            **LLM Docstring**

            Return a bounded-length representation containing the element type, children, and attributes.

            :return: The generated string representation.
            :rtype: str
            """
            base_repr = "{}({}, {})".format(type(self).__name__, self.elems, self.attrs)
            if len(base_repr) > self.MAX_REPR_LENGTH + 3:
                split_len = self.MAX_REPR_LENGTH // 2
                base_repr = base_repr[:split_len] + "..." + base_repr[-split_len:]
            return base_repr
        def _repr_html_(self):
            """
            **LLM Docstring**

            Return the HTML serialization used by notebook rich display.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return self.tostring()
        def _ipython_display_(self):
            """
            **LLM Docstring**

            Display the element using the environment-sensitive display method.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            self.display()
        def get_display_element(self):
            """
            **LLM Docstring**

            Wrap the element in a `div.jhtml` display container.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return HTML.Div(self, cls='jhtml')
        def get_mime_bundle(self):
            """
            **LLM Docstring**

            Build a `text/html` MIME bundle for notebook display.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            # from .WidgetTools import JupyterAPIs
            # display = JupyterAPIs.get_display_api()
            # from IPython.display import HTML as dispHTML
            wrapper = self.get_display_element()
            data = {
                'text/html': wrapper.tostring()
            }
            return data

        @classmethod
        def _cross_plat_open(cls, file, delay=5):
            """
            **LLM Docstring**

            Open a file with the platform’s default application and keep it alive for the requested delay.

            :param file: Path or writable stream receiving serialized content.
            :type file: object
            :param delay: Seconds to keep the temporary browser file available after opening it.
            :type delay: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            import os, sys, subprocess, time
            if sys.platform.startswith('darwin'):  # macOS
                subprocess.run(['open', file])
            elif sys.platform.startswith('win'):  # Windows
                os.startfile(file, 'open')
            elif sys.platform.startswith('linux'):  # Linux
                subprocess.run(['xdg-open', file])
            else:
                raise NotImplementedError(f"unsure how to open file on {sys.platform}")
            time.sleep(delay)

        @classmethod
        def display_in_browser_from_wrapper(cls, wrapper):
            """
            **LLM Docstring**

            Write a wrapper to a temporary HTML file and open it in the default browser.

            :param wrapper: Element wrapper to display.
            :type wrapper: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            import tempfile as tf

            with tf.NamedTemporaryFile(suffix='.html', prefix=type(wrapper).__name__+"-", mode='w+',
                                       # delete=False
                                       ) as tmp_html:
                tmp_html.write(wrapper.tostring())
                tmp_html.seek(0)
                tmp_html.flush()
                cls._cross_plat_open(tmp_html.name)
        def display_in_browser(self):
            """
            **LLM Docstring**

            Ensure the element is wrapped in `body` and `html` tags before browser display.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if self.tag.lower() != 'html':
                if self.tag.lower() != 'body':
                    wrapper = HTML.Body(self.get_display_element())
                else:
                    wrapper = self
                wrapper = HTML.Html(wrapper)
            else:
                wrapper = self
            return self.display_in_browser_from_wrapper(wrapper)

        @classmethod
        def display_ipython_from_wrapper(self, wrapper):
            """
            **LLM Docstring**

            Render a wrapper through IPython’s HTML display object.

            :param wrapper: Element wrapper to display.
            :type wrapper: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            from .WidgetTools import JupyterAPIs

            display = JupyterAPIs.get_display_api()
            return display.display(display.HTML(wrapper.tostring()))

        wrap_display_element = True
        def display_ipython(self):
            """
            **LLM Docstring**

            Display the element’s standard display wrapper in IPython.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if self.wrap_display_element:
                elem = self.get_display_element()
            else:
                elem = self
            return self.display_ipython_from_wrapper(elem)

        def display(self):
            """
            **LLM Docstring**

            Choose IPython display in Jupyter and browser display otherwise.

            :return: No value is returned.
            :rtype: None
            """
            from .WidgetTools import JupyterAPIs

            use_ipython = JupyterAPIs.in_jupyter_environment()
            if use_ipython:
                self.display_ipython()
            else:
                self.display_in_browser()
        @mixedmethod
        def _ipython_pinfo_(self):
            """
            **LLM Docstring**

            Delegate rich object inspection to the project documentation helper.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            from ...Docs import jdoc
            return jdoc(self)

        def validate_props(self, **kwargs):
            """
            **LLM Docstring**

            Validate the element’s stored attributes using the manager validator mapping.

            :param kwargs: Additional attributes or options forwarded to the constructed element.
            :type kwargs: dict

            :return: Validation errors found by the check, or an empty list when the value is accepted.
            :rtype: list[ValidationError]
            """
            return self.context.validate_props(self._attrs, **kwargs)

        def make_class_list(self):
            """
            **LLM Docstring**

            Split a string-valued `class` attribute into a list in place.

            :return: No value is returned.
            :rtype: None
            """
            self._attrs['class'] = self._attrs['class'].split()
        def add_class(self, *cls, copy=True):
            """
            **LLM Docstring**

            Return an element with the requested classes added.

            :param copy: Whether modifications should operate on a copy.
            :type copy: object
            :param cls: The class performing the operation.
            :type cls: tuple

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            return self.context.ClassAdder(self, cls, copy=copy).modify()
        def remove_class(self, *cls, copy=True):
            """
            **LLM Docstring**

            Return an element with the requested classes removed.

            :param copy: Whether modifications should operate on a copy.
            :type copy: object
            :param cls: The class performing the operation.
            :type cls: tuple

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            return self.context.ClassRemover(self, cls, copy=copy).modify()
        def add_styles(self, copy=True, **sty):
            """
            **LLM Docstring**

            Return an element with the requested inline styles merged.

            :param copy: Whether modifications should operate on a copy.
            :type copy: object
            :param sty: A CSS declaration string or complete rule block.
            :type sty: dict

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            return self.context.StyleAdder(self, copy=copy, **sty).modify()
        def remove_styles(self, copy=True, **sty):
            """
            **LLM Docstring**

            Return an element with the requested inline styles removed.

            :param copy: Whether modifications should operate on a copy.
            :type copy: object
            :param sty: A CSS declaration string or complete rule block.
            :type sty: dict

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            return self.context.StyleRemover(self, copy=copy, **sty).modify()
        # def remove_styles(self, copy=True, **sty):
        #     return HTML.StyleAdder(self, copy=copy, **sty).modify()

        def _find_child_node(self, etree):
            """
            **LLM Docstring**

            Breadth-first search the wrapped element hierarchy for the object corresponding to an `ElementTree` node.

            :param etree: The `ElementTree` element to convert.
            :type etree: object

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            from collections import deque
            # BFS to try to find the element that matches
            remaining = deque()
            remaining.append(self)
            while remaining:
                elem = remaining.popleft()
                if isinstance(elem, self.context.ElementModifier):
                    elem = elem.modify()
                if isinstance(elem, HTML.XMLElement):
                    if etree == elem.tree:
                        return elem
                    else:
                        for e in elem.elems:
                            remaining.append(e)

        def find(self, path, find_element=True):
            """
            **LLM Docstring**

            Run an XPath search and optionally map the result back to its wrapped element.

            :param path: ElementTree-compatible XPath expression.
            :type path: str
            :param find_element: Whether matching tree nodes should be mapped back to their `XMLElement` objects.
            :type find_element: object

            :return: The value produced by the implemented operation.
            :rtype: object | None
            """
            base = self.tree.find(path)
            if find_element and base is not None:
                new = self._find_child_node(base)
                if new is not None:
                    base = new
            return base
        def findall(self, path, find_element=True):
            """
            **LLM Docstring**

            Run an XPath search for all matches and optionally map each result back to its wrapped element.

            :param path: ElementTree-compatible XPath expression.
            :type path: str
            :param find_element: Whether matching tree nodes should be mapped back to their `XMLElement` objects.
            :type find_element: object

            :return: The value produced by the implemented operation.
            :rtype: list
            """
            bases = self.tree.findall(path)
            if find_element:
                new = []
                for b in bases:
                    newb = self._find_child_node(b)
                    if newb is not None:
                        new.append(newb)
                    else:
                        new.append(b)
                bases = new
            return bases
        def iterfind(self, path, find_element=True):
            """
            **LLM Docstring**

            Iterate XPath matches and optionally map each result back to its wrapped element.

            :param path: ElementTree-compatible XPath expression.
            :type path: str
            :param find_element: Whether matching tree nodes should be mapped back to their `XMLElement` objects.
            :type find_element: object

            :return: An iterator or view over the requested values.
            :rtype: iterator
            """
            bases = self.tree.iterfind(path)
            for b in bases:
                if find_element:
                    newb = self._find_child_node(b)
                    if newb is not None:
                        yield newb
                    else:
                        yield b
                else:
                    yield b
        def _build_single_selector(self, root='.//', node_type='*', parents=None, **attrs):
            """
            **LLM Docstring**

            Construct one ElementTree XPath selector from a root, tag, attribute constraints, and parent traversal count.

            :param root: Destination root element or XPath root expression.
            :type root: object
            :param node_type: Element tag used in a generated XPath selector.
            :type node_type: object
            :param parents: Number of parent traversals appended to the selector.
            :type parents: object
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict

            :return: The generated string representation.
            :rtype: str
            """
            return "{root}{node_type}{atts}{parents}".format(
                root=root,
                node_type=node_type,
                atts='[' +
                     ' and '.join(
                         "@{k}='{v}'".format(k='class' if k == 'cls' else k, v=v)
                         for k,v in attrs.items()
                     ) + ']' if len(attrs) > 0 else '',
                parents="" if parents is None else ('.' + '.' * parents)
            )

        def _build_xpath_selector(self,  root='.//', node_type='*', parents=None, **attrs):
            """
            **LLM Docstring**

            Expand iterable selector arguments into a union of concrete XPath selectors.

            :param root: Destination root element or XPath root expression.
            :type root: object
            :param node_type: Element tag used in a generated XPath selector.
            :type node_type: object
            :param parents: Number of parent traversals appended to the selector.
            :type parents: object
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict

            :return: The generated string representation.
            :rtype: str
            """
            attrs.update({
                'root':root,
                'node_type':node_type,
                'parents':parents
            })
            direct_prod_attrs = [
                [v]
                    if v is None else
                [str(vv) for vv in v]
                    if not isinstance(v, (str, int, float, bool)) else
                [str(v)]
                for v in attrs.values()
            ]
            selectors = [
                self._build_single_selector(
                    **dict(zip(attrs.keys(), p))
                )
                for p in itertools.product(*direct_prod_attrs)
            ]
            return " | ".join(selectors)

        def find_by_id(self, id, mode='first', parent=None, find_element=True):
            """
            **LLM Docstring**

            Search for an element with a given `id` using first, all, or iterator mode.

            :param id: Optional element identifier.
            :type id: object
            :param mode: The operation mode or compositing mode.
            :type mode: str
            :param parent: Parent element used for cache invalidation or selector traversal.
            :type parent: object
            :param find_element: Whether matching tree nodes should be mapped back to their `XMLElement` objects.
            :type find_element: bool

            :return: The value produced by the implemented operation.
            :rtype: object | None
            """
            fn = {
                'first':self.find,
                'all':self.findall,
                'iter':self.iterfind
            }[mode]
            sel = ".//*[@id='{id}']{parents}".format(id=id, parents="" if parent is None else ('.'+'.'*parent))
            return fn(sel, find_element=find_element)
        def find_by_attributes(self,
                               *,
                               root='.//', node_type='*', parents=None,
                               mode='first',
                               find_element=True,
                               **attrs
        ):
            """
            **LLM Docstring**

            Build an attribute selector and dispatch to first, all, or iterator search mode.

            :param root: Destination root element or XPath root expression.
            :type root: object
            :param node_type: Element tag used in a generated XPath selector.
            :type node_type: object
            :param parents: Number of parent traversals appended to the selector.
            :type parents: object
            :param mode: The operation mode or compositing mode.
            :type mode: object
            :param find_element: Whether matching tree nodes should be mapped back to their `XMLElement` objects.
            :type find_element: object
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict

            :return: The value produced by the implemented operation.
            :rtype: object | None
            """
            fn = {
                'first': self.find,
                'all': self.findall,
                'iter': self.iterfind
            }[mode]
            sel = self._build_xpath_selector(root=root, node_type=node_type, parents=parents, **attrs)
            return fn(sel, find_element=find_element)
        def build_selector(self, *dicts, **attrs):
            """
            **LLM Docstring**

            Build a selector from keyword constraints or chain multiple selector dictionaries.

            :param dicts: Sequential selector specifications.
            :type dicts: tuple
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            if len(dicts) == 0:
                return self._build_xpath_selector(**attrs)
            elif len(attrs) == 0:
                cur = self._build_xpath_selector(**dicts[0])
                for d in dicts[1:]:
                    if 'root' in d:
                        raise ValueError("root is inherited from previous selector")
                    d = dict(d, root=cur+'/')
                    cur = self._build_xpath_selector(**d)
                return cur
            else:
                raise ValueError("unsure what to do when given both dicts and kwargs?")


        def copy(self):
            """
            **LLM Docstring**

            Shallow-copy the element, copy its attributes, and reset parent and tree caches.

            :return: The value produced by the implemented operation.
            :rtype: HTML.XMLElement
            """
            import copy
            base = copy.copy(self)
            base.attrs = base.attrs.copy()
            base._tree_cache = None
            base._parents = weakref.WeakSet()
            return base

    base_element = XMLElement

    class RawHTML(XMLElement):
        """
        Not a properly constructed subclass, but inserted as part of the
        type hierarchy for explicit isintance check purposes, should have a
        trait-style base class but too much work now
        """
        def __init__(self, text, id=None):
            """
            **LLM Docstring**

            Store an opaque HTML fragment with a unique replacement identifier.

            :param text: Raw HTML or CDATA text.
            :type text: object
            :param id: Optional element identifier.
            :type id: object
            """
            if id is None:
                id = str(uuid.uuid4())
            self.id = id
            self.text = text
        def __repr__(self):
            return f"{type(self).__name__}<{self.text}>"
        @property
        def elems(self):
            return []
        @property
        def attrs(self):
            return {}
        def tostring(self, **opts):
            """
            **LLM Docstring**

            Return the raw fragment unchanged.

            :param opts: Additional options forwarded to the underlying operation.
            :type opts: dict

            :return: The generated string representation.
            :rtype: str
            """
            return self.text
        def display(self):
            """
            **LLM Docstring**

            Choose IPython or browser display for the raw fragment.

            :return: No value is returned.
            :rtype: None
            """
            from .WidgetTools import JupyterAPIs

            use_ipython = JupyterAPIs.in_jupyter_environment()
            if use_ipython:
                self.display_ipython()
            else:
                self.display_in_browser()
        def display_in_browser(self):
            """
            **LLM Docstring**

            Display the raw fragment through the shared temporary-browser helper.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return self.display_in_browser_from_wrapper(self)
        def display_ipython(self):
            """
            **LLM Docstring**

            Display the raw fragment through the shared IPython helper.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return self.display_ipython_from_wrapper(self)
        def _repr_html_(self):
            """
            **LLM Docstring**

            Return the raw fragment for notebook display.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return self.tostring()
        def _ipython_display_(self):
            """
            **LLM Docstring**

            Display the raw fragment.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            self.display()
        def get_display_element(self):
            """
            **LLM Docstring**

            Wrap the raw fragment in a `div.jhtml` container.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return HTML.Div(self, cls='jhtml')
        def dump(self, prefix="", linewidth=80):
            """
            **LLM Docstring**

            Print the raw fragment.

            :param prefix: Prefix added to the generated class name.
            :type prefix: object
            :param linewidth: Maximum preferred output width before switching to multiline formatting.
            :type linewidth: object

            :return: No value is returned.
            :rtype: None
            """
            print(self.tostring())
        def write(self, file, **opts):
            """
            **LLM Docstring**

            Write the raw fragment to a path or writable stream.

            :param file: Path or writable stream receiving serialized content.
            :type file: object
            :param opts: Additional options forwarded to the underlying operation.
            :type opts: dict

            :return: No value is returned.
            :rtype: None
            """
            base_str = self.tostring(**opts)
            if hasattr(file, 'write'):
                file.write(base_str)
            else:
                with open(file, 'w+') as dump:
                    dump.write(base_str)

    class CDATA(RawHTML):
        def __init__(self, text, id=None):
            """
            **LLM Docstring**

            Wrap text in a CDATA section and initialize it as raw HTML.

            :param text: Raw HTML or CDATA text.
            :type text: object
            :param id: Optional element identifier.
            :type id: object
            """
            super().__init__(f"<![CDATA[{text}]]>", id)

    @classmethod
    def ClickToCopy(cls, text, *, label="Copy", button_type=None, **attrs):
        """Build a plain button with a browser-side clipboard action."""
        import json
        # if not isinstance(text, str):
        #     raise TypeError("text must be a string")
        if any(key in attrs for key in ("onclick", "on_click", "event_handlers")):
            raise ValueError("ClickToCopy manages its own click handler")
        # JSON quotes the JavaScript string; McUtils HTML-escapes the attribute.
        attrs["onclick"] = f"navigator.clipboard.writeText({json.dumps(text, ensure_ascii=True)});"
        attrs.setdefault("title", "Copy to clipboard")
        if button_type is None:
            button_type = cls.Button
        return button_type(label, **attrs)

    class Comment(XMLElement):
        def __init__(self, *elems, **attrs):
            """
            **LLM Docstring**

            Construct an `ElementTree.Comment` wrapper from the supplied content and attributes.

            :param elems: Child elements or text content.
            :type elems: tuple
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict
            """
            super().__init__(ElementTree.Comment, *elems, **attrs)

    class TagElement(XMLElement):
        tag = None
        def __init__(self, *elems, **attrs):
            """
            **LLM Docstring**

            Construct the fixed-tag element from children and attributes.

            :param elems: Child elements or text content.
            :type elems: tuple
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict
            """
            super().__init__(self.tag, *elems, **attrs)
        def __call__(self, *elems, **kwargs):
            """
            **LLM Docstring**

            Clone the fixed-tag element with appended children and merged attributes.

            :param elems: Child elements or text content.
            :type elems: tuple
            :param kwargs: Additional attributes or options forwarded to the constructed element.
            :type kwargs: dict

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return type(self)(
                self._elems + list(elems),
                activator=self.activator,
                on_update=self.on_update,
                **dict(self.attrs, **kwargs)
            )
    class Nav(TagElement): tag='nav'
    class Anchor(TagElement): tag='a'
    class Text(TagElement): tag='p'
    class Div(TagElement): tag='div'
    class Heading(TagElement): tag='h1'
    class SubHeading(TagElement): tag='h2'
    class SubsubHeading(TagElement): tag='h3'
    class SubsubsubHeading(TagElement): tag='h4'
    class SubHeading5(TagElement): tag='h5'
    class SubHeading6(TagElement): tag='h6'
    class Small(TagElement): tag='small'
    class Bold(TagElement): tag='b'
    class Italic(TagElement): tag='i'
    class Image(TagElement): tag='img'
    @classmethod
    def image_from_string(cls, image_string: bytes | str, format='image/png', **styles):
        """
        **LLM Docstring**

        Create an `<img>` element whose source is a base64 data URI, encoding byte input when necessary.

        :param image_string: Raw image bytes or an already base64-encoded string.
        :type image_string: bytes | str
        :param format: MIME type used in the generated data URI.
        :type format: object
        :param styles: Style values to apply.
        :type styles: dict

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        import base64
        if isinstance(image_string, bytes):
            image_string = base64.b64encode(image_string).decode()
        return cls.Image(
            src=f"data:{format};base64,{image_string}",
            **styles
        )
    class ListItem(TagElement): tag='li'
    class BaseList(TagElement):
        def __init__(self, *elems, item_attributes=None, **attrs):
            """
            **LLM Docstring**

            Initialize a list container; `item_attributes` is accepted but the current implementation does not apply it to children.

            :param item_attributes: Attributes intended for generated list items; currently retained only for API compatibility.
            :type item_attributes: object
            :param elems: Child elements or text content.
            :type elems: tuple
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict
            """
            if item_attributes is None:
                item_attributes = {}
            # elems = [HTML.ListItem(x, **item_attributes) if not isinstance(x, HTML.ListItem) else x for x in elems]
            super().__init__(*elems, **attrs)
    class List(BaseList): tag='ul'
    class NumberedList(BaseList): tag='ol'
    class Pre(TagElement): tag='pre'
    class Style(TagElement): tag='style'
    class Script(TagElement): tag='script'
    class Span(TagElement): tag='span'
    class Button(TagElement): tag='button'
    class TableRow(TagElement): tag='tr'
    class TableHeading(TagElement): tag='th'
    class TableHeader(TagElement): tag='thead'
    class TableFooter(TagElement): tag='tfoot'
    class TableBody(TagElement): tag='tbody'
    class TableItem(TagElement): tag='td'
    class Table(TagElement):
        tag = 'table'
        def __init__(self, *rows, headers=None, **attrs):
            """
            **LLM Docstring**

            Normalize rows and optional headers into `TableRow`, `TableItem`, and `TableHeading` wrappers before constructing the table.

            :param headers: Optional header row.
            :type headers: object
            :param rows: Rows used to construct the table.
            :type rows: tuple
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict
            """
            if len(rows) == 1 and isinstance(rows[0], (list, tuple)):
                rows = rows[0]
            # table sections/captions and existing rows/cells are used as given (wrapping a <thead>
            # or <tbody> in <tr><td> produced invalid, mis-styled tables)
            passthrough = (HTML.TableRow, HTML.TableHeader, HTML.TableBody, HTML.TableFooter,
                           HTML.Caption, HTML.Colgroup)
            cells = (HTML.TableItem, HTML.TableHeading)
            rows = [
                HTML.TableRow(
                    [HTML.TableItem(y) if not isinstance(y, cells) else y for y in x]
                ) if not isinstance(x, passthrough) else x for x in rows
            ]
            if headers is not None:
                rows = [
                    HTML.TableRow([HTML.TableHeading(x) if not isinstance(x, HTML.TableHeading) else x for x in headers])
                ] + rows
            super().__init__(rows, **attrs)

    class Canvas(TagElement): tag='canvas'

    A = Anchor
    class Abbr(TagElement): tag= "abbr"
    class Address(TagElement): tag= "address"
    class Area(TagElement): tag= "area"
    class Article(TagElement): tag= "article"
    class Aside(TagElement): tag= "aside"
    class Audio(TagElement): tag= "audio"
    class B(TagElement): tag= "b"
    class Base(TagElement): tag= "base"
    class Bdi(TagElement): tag= "bdi"
    class Bdo(TagElement): tag= "bdo"
    class Blockquote(TagElement): tag= "blockquote"
    class Body(TagElement): tag= "body"
    class Br(TagElement): tag= "br"
    class Caption(TagElement): tag= "caption"
    class Cite(TagElement): tag= "cite"
    class Code(TagElement): tag= "code"
    class Col(TagElement): tag= "col"
    class Colgroup(TagElement): tag= "colgroup"
    class Data(TagElement): tag= "data"
    class Datalist(TagElement): tag= "datalist"
    class Dd(TagElement): tag= "dd"
    class Del(TagElement): tag= "del"
    class Details(TagElement): tag= "details"
    class Dfn(TagElement): tag= "dfn"
    class Dialog(TagElement): tag= "dialog"
    class Dl(TagElement): tag= "dl"
    class Dt(TagElement): tag= "dt"
    class Em(TagElement): tag= "em"
    class Embed(TagElement): tag= "embed"
    class Fieldset(TagElement): tag= "fieldset"
    class Figcaption(TagElement): tag= "figcaption"
    class Figure(TagElement): tag= "figure"
    class Footer(TagElement): tag= "footer"
    class Form(TagElement): tag= "form"
    class Head(TagElement): tag= "head"
    class Header(TagElement): tag= "header"
    class Hr(TagElement): tag= "hr"
    class Html(TagElement): tag = "html"
    i = Italic
    class Iframe(TagElement): tag= "iframe"
    Img = Image
    class Inline(TagElement): tag= "inline"
    class Input(TagElement): tag= "input"
    class Ins(TagElement): tag= "ins"
    class Kbd(TagElement): tag= "kbd"
    class Label(TagElement): tag= "label"
    class Legend(TagElement): tag= "legend"
    Li = ListItem
    class Link(TagElement): tag= "link"
    class Main(TagElement): tag= "main"
    class Map(TagElement): tag= "map"
    class Mark(TagElement): tag= "mark"
    class Meta(TagElement): tag= "meta"
    class Meter(TagElement): tag= "meter"
    class Noscript(TagElement): tag= "noscript"
    class Object(TagElement): tag= "object"
    Ol = NumberedList
    P = Text
    class Optgroup(TagElement): tag= "optgroup"
    class Option(TagElement): tag= "option"
    class Output(TagElement): tag= "output"
    class Param(TagElement): tag= "param"
    class Picture(TagElement): tag= "picture"
    class Progress(TagElement): tag= "progress"
    class Q(TagElement): tag= "q"
    class Rp(TagElement): tag= "rp"
    class Rt(TagElement): tag= "rt"
    class Ruby(TagElement): tag= "ruby"
    class S(TagElement): tag= "s"
    class Samp(TagElement): tag= "samp"
    class Section(TagElement): tag= "section"
    class Select(TagElement): tag= "select"
    class Source(TagElement): tag= "source"
    class Strong(TagElement): tag= "strong"
    class Sub(TagElement): tag= "sub"
    class Summary(TagElement): tag= "summary"
    class Sup(TagElement): tag= "sup"
    class Svg(TagElement): tag= "svg"
    Tbody = TableBody
    Td = TableItem
    class Template(TagElement): tag= "template"
    class Textarea(TagElement): tag= "textarea"
    Tfoot = TableFooter
    Th = TableHeading
    Thead = TableHeader
    class Time(TagElement): tag= "time"
    class Title(TagElement): tag= "title"
    Tr = TableRow
    class Track(TagElement): tag= "track"
    class U(TagElement): tag= "u"
    Ul = List
    class Var(TagElement): tag= "var"
    class Video(TagElement): tag= "video"
    class Wbr(TagElement): tag= "wbr"

    # @classmethod
    # def extract_body(cls, etree, strip=True):
    #     text = etree.text
    #     if text is not None:
    #         if isinstance(text, str):
    #             text = [text]
    #     else:
    #         text = []
    #     tail = etree.tail
    #     if tail is not None:
    #         if isinstance(tail, str):
    #             tail = [tail]
    #     else:
    #         tail = []
    #     tag = etree.tag
    #
    #     elems = (
    #             [t.strip() if strip else t for t in text]
    #             + children
    #             + [t.strip() if strip else t for t in tail]
    #     )
    #     if strip:
    #         elems = [e for e in elems if not isinstance(e, str) or len(e) > 0]

class ContentXML(XMLBase, HTMLManager):

    namespace_uris = {'xml': 'http://www.w3.org/XML/1998/namespace'}
    namespace_attributes = ()
    boolean_values = ('false', 'true')
    keyword_replacements = {}

    @classmethod
    def manage_attrs(cls, attrs, sanitize=True):
        # XML attributes are case-sensitive and must not become HTML/CSS styles.
        return {(k[:-1] if k.endswith("_") and keyword.iskeyword(k[:-1]) else k)
                .replace("__", ":"): v for k, v in attrs.items()}

    @classmethod
    def clean_key(cls, key):
        return next(iter(cls.manage_attrs({key: None}, sanitize=False)))

    @classmethod
    def sanitize_value(cls, value):
        return value.item() if isinstance(value, np.generic) else value

    @classmethod
    def extract_styles(cls, attrs, **opts):
        return {}, attrs

    @classmethod
    def attr_value(cls, value):
        if hasattr(value, 'item'):
            value = value.item()
        if isinstance(value, bool):
            return cls.boolean_values[value]
        if isinstance(value, (list, tuple)):
            return ' '.join(cls.attr_value(v) for v in value)
        return str(value)

    @classmethod
    def add_namespace_declarations(cls, tag, attrs, scope):
        attrs = dict(attrs)
        for key, value in attrs.items():
            if key == 'xmlns' or key.startswith('xmlns:'):
                scope[key.partition(':')[2]] = value
        prefixes = {name.split(':', 1)[0] for name in (tag, *attrs)
                    if ':' in name and not name.startswith(('xmlns:', '{'))}
        for key in cls.namespace_attributes:
            prefixes.update(attrs.get(key, '').split())
        for prefix in sorted(prefixes - scope.keys()):
            if prefix not in cls.namespace_uris:
                raise ValueError('undeclared namespace prefix: ' + prefix)
            scope[prefix] = attrs['xmlns:' + prefix] = cls.namespace_uris[prefix]
        return attrs

    @classmethod
    def parse(cls, xml, strip=False, preserve_namespaces=True, **opts):
        """Use the shared parser while retaining XML whitespace and namespace scopes."""
        return super().parse(xml, strip=strip, preserve_namespaces=preserve_namespaces, **opts)

    class Element(HTML.XMLElement):
        ignored_styles = CSS.known_properties
        use_css_styles = False
        text_separator = ''
        # Namespace bindings depend on the parent scope, so XML trees are rebuilt.
        cache_tree = False
        default_prettify = True

        @classmethod
        def convert_attrs(cls, attrs):
            return {key: cls.context.attr_value(value) for key, value in attrs.items() if value is not None}

        attr_converter = convert_attrs

        def construct_etree_node(self, root, top, attrs):
            scopes = getattr(top, '_namespace_scopes', {})
            scope = dict(scopes.get(root, {'xml': self.context.namespace_uris['xml']}))
            attrs = self.context.add_namespace_declarations(self.tag, attrs, scope)
            node = super().construct_etree_node(root, top, attrs)
            scopes[node] = scope
            return node

        @classmethod
        def construct_etree_element(cls, elem, root, top, **opts):
            if elem is not None:
                return super().construct_etree_element(elem, root, top, **opts)

        def to_etree(self, **opts):
            """Return the element produced by the shared tree builder."""
            return self.to_tree(**opts)[0]

        def get_display_element(self):
            """
            **LLM Docstring**

            Wrap XML serialization in a preformatted HTML display element.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return HTML.Pre(self.tostring()).get_display_element()
        def tostring(self, method='xml', prettify=None, riffle=None, **opts):
            """
            **LLM Docstring**

            Serialize content as prettified XML by default using the shared serializer.

            :param method: Serialization method passed to `ElementTree`.
            :type method: object
            :param prettify: Whether to run the custom recursive pretty-printer.
            :type prettify: object
            :param opts: Additional options forwarded to the underlying operation.
            :type opts: dict

            :return: The generated string representation.
            :rtype: str
            """
            if prettify is None:
                prettify = self.default_prettify
            return super().tostring(method=method, prettify=prettify, riffle=riffle, **opts)

        def to_bytes(self, **opts):
            opts.setdefault('encoding', 'utf-8')
            opts.setdefault('xml_declaration', True)
            return self.tostring(**opts)

    base_element = Element
    class TagElement(Element):
        tag = None

        def __init__(self, *elems, **attrs):
            """
            **LLM Docstring**

            Construct the fixed-tag element from children and attributes.

            :param elems: Child elements or text content.
            :type elems: tuple
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict
            """
            super().__init__(self.tag, *elems, **attrs)

        def __call__(self, *elems, **kwargs):
            """
            **LLM Docstring**

            Clone the fixed-tag element with appended children and merged attributes.

            :param elems: Child elements or text content.
            :type elems: tuple
            :param kwargs: Additional attributes or options forwarded to the constructed element.
            :type kwargs: dict

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return type(self)(
                self._elems + list(elems),
                activator=self.activator,
                on_update=self.on_update,
                **dict(self.attrs, **kwargs)
            )

    class DeclarativeElement(TagElement):
        def __init__(self, *elems, **attrs):
            """
            **LLM Docstring**

            Use the subclass name as the XML tag before constructing the declarative element.

            :param elems: Child elements or text content.
            :type elems: tuple
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict
            """
            self.tag = type(self).__name__
            super().__init__(*elems, **attrs)

    class Comment(HTML.Comment): ...

    class PrefixedElement(Element):
        prefix = None
        def __init__(self, base_tag, *elems, **attrs):
            """
            **LLM Docstring**

            Construct or clone an XML element whose tag is formed by prepending the class prefix to a stored base tag.

            :param base_tag: Unprefixed XML element name.
            :type base_tag: object
            :param elems: Child elements or text content.
            :type elems: tuple
            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict
            """
            self.base_tag = base_tag
            super().__init__(self.prefix + base_tag, *elems, **attrs)
        def __call__(self, *elems, **kwargs):
            """
            **LLM Docstring**

            Construct or clone an XML element whose tag is formed by prepending the class prefix to a stored base tag.

            :param elems: Child elements or text content.
            :type elems: tuple
            :param kwargs: Additional attributes or options forwarded to the constructed element.
            :type kwargs: dict

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return type(self)(
                self.base_tag,
                self._elems + list(elems),
                activator=self.activator,
                on_update=self.on_update,
                **dict(self.attrs, **kwargs)
            )


ContentXML.Element.context = ContentXML


COMMON_PRESENTATION = {
    "fill": "black",  # interior fill colour
    "fill-opacity": 1.0,  # 0–1
    "fill-rule": "nonzero",  # "nonzero" | "evenodd"
    "stroke": "none",  # outline colour
    "stroke-width": 1,  # in user units
    "stroke-opacity": 1.0,
    "stroke-linecap": "butt",  # "butt" | "round" | "square"
    "stroke-linejoin": "miter",  # "miter" | "round" | "bevel"
    "stroke-miterlimit": 4,
    "stroke-dasharray": "none",  # e.g. "5 3" for dashes
    "stroke-dashoffset": 0,
    "opacity": 1.0,  # applies to fill + stroke together
    "visibility": "visible",  # "visible" | "hidden" | "collapse"
    "display": "inline",
    "color": "inherit",
    "paint-order": "fill",  # "fill" | "stroke" | "markers"
    "clip-path": "none",  # url(#id)
    "mask": "none",  # url(#id)
    "filter": "none",  # url(#id)
    "transform": None,  # e.g. "rotate(45) translate(10,0)"
    "pointer-events": "visiblePainted",
    "cursor": "auto",
    "vector-effect": "none",  # "non-scaling-stroke" is very useful
}

COMMON_TEXT_PRESENTATION = {
    "font-family": "sans-serif",
    "font-size": "16px",
    "font-weight": "normal",  # "normal" | "bold" | 100–900
    "font-style": "normal",  # "normal" | "italic" | "oblique"
    "font-variant": "normal",
    "text-anchor": "start",  # "start" | "middle" | "end"
    "dominant-baseline": "auto",  # "auto" | "central" | "hanging" …
    "text-decoration": "none",
    "letter-spacing": "normal",
    "word-spacing": "normal",
    "writing-mode": "lr-tb",
}

COMMON_ALL = COMMON_PRESENTATION | COMMON_TEXT_PRESENTATION
class SVG(HTML):
    COMMON_PRESENTATION = COMMON_PRESENTATION
    COMMON_ALL = COMMON_ALL
    COMMON_TEXT_PRESENTATION = COMMON_TEXT_PRESENTATION


    _class_map = None
    @classmethod
    def get_class_map(cls):
        """
        **LLM Docstring**

        Lazily build and cache the SVG tag-to-wrapper-class mapping.

        :return: The value produced by the implemented operation.
        :rtype: object
        """
        if cls._class_map is None:
            cls._class_map = {}
            for v in cls.__dict__.values():
                if isinstance(v, type) and hasattr(v, 'tag'):
                    cls._class_map[v.tag] = v
        return cls._class_map


    class TagElement(HTML.TagElement):
        tag = None
        required: dict
        optional: dict
        display_opts: dict

        ignored_styles = {"height", "width", "position", "color", "overflow"}
        can_be_dynamic = False

        @classmethod
        def get_class_map_updates(cls):
            """
            **LLM Docstring**

            Return the complete SVG class map for temporary expansion during conversion.

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return SVG.get_class_map()

        @classmethod
        def convert_attrs(cls, attrs: dict):
            """
            **LLM Docstring**

            Copy and stringify non-string SVG attributes, flattening arrays and iterables and omitting `None` values.

            :param attrs: Attribute values to normalize or apply.
            :type attrs: dict

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            copied = False
            for k, v in attrs.items():
                if isinstance(v, str):
                    continue
                if not copied:
                    copied = True
                    attrs = attrs.copy()
                if v is None:
                    del attrs[k]
                else:
                    if hasattr(v, 'tolists') and hasattr(v, 'ndim') and v.ndim == 0:
                        v = v.tolists() # flatten len(0) arrays
                    if hasattr(v, "__getitem__") or hasattr(v, "__iter__"):
                        if hasattr(v, 'reshape'):
                            v = v.reshape(-1)
                        v = " ".join(str(x) for x in v)
                    elif v in {True, False}:
                        v = str(v).lower()
                    else:
                        v = str(v)
                    attrs[k] = v
            return attrs
        attr_converter = convert_attrs
        
        def validate(self, **kwargs):
            """
            **LLM Docstring**

            Check required SVG attributes and then validate presentation properties; the current required-key difference is computed in the implemented direction.

            :param kwargs: Additional attributes or options forwarded to the constructed element.
            :type kwargs: dict

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            attrs = self.attrs
            missing = attrs.keys() - self.required.keys()
            if len(missing) > 0:
                raise ValueError(f"missing required attributes {missing}")
            #TODO: check other props
            self.validate_props(**kwargs)

        def __call__(self, *elems, **kwargs):
            """
            **LLM Docstring**

            Clone the SVG element with appended children and merged attributes.

            :param elems: Child elements or text content.
            :type elems: tuple
            :param kwargs: Additional attributes or options forwarded to the constructed element.
            :type kwargs: dict

            :return: The value produced by the implemented operation.
            :rtype: object
            """
            return type(self)(
                self._elems + list(elems),
                activator=self.activator,
                on_update=self.on_update,
                **dict(self.attrs, **kwargs)
            )
    class Svg(TagElement):
       '''Root element. Always set viewBox for responsive sizing.'''
       tag = 'svg'
       required = {'xmlns': str, 'width': str, 'height': str}
       optional = {'viewBox': None, 'preserveAspectRatio': str, 'version': str, 'x': numbers.Number, 'y': numbers.Number}
       styles = ['transform', 'overflow']
       def __init__(self, *elems, xmlns='http://www.w3.org/2000/svg', width='100%', height='auto', **kwargs):
           """
           **LLM Docstring**

           Construct a root SVG element and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param xmlns: The SVG XML namespace URI.
           :type xmlns: object
           :param width: The element width or width-like SVG attribute.
           :type width: object
           :param height: The element height or height-like SVG attribute.
           :type height: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, xmlns=xmlns, width=width, height=height, **kwargs)
    class G(TagElement):
       '''Group element. Inherits presentation attrs to all children.'''
       tag = 'g'
       required = {}
       optional = {'id': None, 'transform': None}
       styles = COMMON_PRESENTATION
       def __init__(self, *elems, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG group and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, **kwargs)
    class Defs(TagElement):
       '''Container for reusable definitions (markers, gradients, etc.).'''
       tag = 'defs'
       required = {}
       optional = {'id': None}
       styles = []
       def __init__(self, *elems, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG definitions container and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, **kwargs)
    class Symbol(TagElement):
       '''Reusable graphic referenced via <use>. Not rendered directly.'''
       tag = 'symbol'
       required = {'id': None}
       optional = {'viewBox': None, 'preserveAspectRatio': str, 'x': numbers.Number, 'y': numbers.Number, 'width': None, 'height': None}
       styles = COMMON_PRESENTATION
       def __init__(self, *elems, id=None, **kwargs):
           """
           **LLM Docstring**

           Construct a reusable SVG symbol and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param id: Optional element identifier.
           :type id: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, id=id, **kwargs)
    class Use(TagElement):
       '''Instantiates a <symbol> or any element by id.'''
       tag = 'use'
       required = {'href': None}
       optional = {'x': numbers.Number, 'y': numbers.Number, 'width': None, 'height': None}
       styles = COMMON_PRESENTATION
       def __init__(self, *elems, href=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG use reference and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param href: The referenced resource or element identifier.
           :type href: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, href=href, **kwargs)
    class Rect(TagElement):
       '''Axis-aligned rectangle. rx/ry round the corners.'''
       tag = 'rect'
       required = {'x': numbers.Number, 'y': numbers.Number, 'width': None, 'height': None}
       optional = {'rx': numbers.Number, 'ry': numbers.Number}
       styles = COMMON_PRESENTATION
       def __init__(self, *elems, x=0, y=0, width=None, height=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG rectangle and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param x: The x coordinate.
           :type x: object
           :param y: The y coordinate.
           :type y: object
           :param width: The element width or width-like SVG attribute.
           :type width: object
           :param height: The element height or height-like SVG attribute.
           :type height: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, x=x, y=y, width=width, height=height, **kwargs)
    class Circle(TagElement):
       '''Circle defined by centre (cx, cy) and radius r.'''
       tag = 'circle'
       required = {'cx': numbers.Number, 'cy': numbers.Number, 'r': None}
       optional = {}
       styles = COMMON_PRESENTATION
       def __init__(self, *elems, cx=0, cy=0, r=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG circle and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param cx: The center x coordinate.
           :type cx: object
           :param cy: The center y coordinate.
           :type cy: object
           :param r: The circle radius.
           :type r: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, cx=cx, cy=cy, r=r, **kwargs)
    class Ellipse(TagElement):
       '''Ellipse with independent x- and y-radii.'''
       tag = 'ellipse'
       required = {'cx': numbers.Number, 'cy': numbers.Number, 'rx': None, 'ry': None}
       optional = {}
       styles = COMMON_PRESENTATION
       def __init__(self, *elems, cx=0, cy=0, rx=None, ry=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG ellipse and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param cx: The center x coordinate.
           :type cx: object
           :param cy: The center y coordinate.
           :type cy: object
           :param rx: The horizontal radius or corner radius.
           :type rx: object
           :param ry: The vertical radius or corner radius.
           :type ry: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, cx=cx, cy=cy, rx=rx, ry=ry, **kwargs)
    class Line(TagElement):
       '''Straight line. stroke must be set; fill has no effect.'''
       tag = 'line'
       required = {'x1': numbers.Number, 'y1': numbers.Number, 'x2': numbers.Number, 'y2': numbers.Number}
       optional = {'marker-start': None, 'marker-mid': None, 'marker-end': None}
       styles = COMMON_PRESENTATION
       def __init__(self, *elems, x1=0, y1=0, x2=0, y2=0, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG line and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param x1: The first x coordinate.
           :type x1: object
           :param y1: The first y coordinate.
           :type y1: object
           :param x2: The second x coordinate.
           :type x2: object
           :param y2: The second y coordinate.
           :type y2: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, x1=x1, y1=y1, x2=x2, y2=y2, **kwargs)
    class Polyline(TagElement):
       '''Open polygon (not closed). Use fill='none' for pure outline.'''
       tag = 'polyline'
       required = {'points': None}
       optional = {'marker-start': None, 'marker-mid': None, 'marker-end': None}
       styles = COMMON_PRESENTATION
       def __init__(self, *elems, points=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG polyline and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param points: Coordinate sequence for the SVG shape.
           :type points: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, points=points, **kwargs)
    class Polygon(TagElement):
       '''Closed polygon. Last point auto-connects to first.'''
       tag = 'polygon'
       required = {'points': None}
       optional = {'marker-start': None, 'marker-mid': None, 'marker-end': None}
       styles = COMMON_PRESENTATION
       def __init__(self, *elems, points=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG polygon and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param points: Coordinate sequence for the SVG shape.
           :type points: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, points=points, **kwargs)
    class Path(TagElement):
       '''Most versatile shape. Path commands: M/m (move), L/l (line), H/h (horiz), V/v (vert), C/c (cubic bezier), S/s (smooth cubic), Q/q (quadratic), T/t (smooth quad), A/a (arc), Z/z (close).'''
       tag = 'path'
       required = {'d': None}
       optional = {'pathLength': None, 'marker-start': None, 'marker-mid': None, 'marker-end': None}
       styles = COMMON_PRESENTATION
       def __init__(self, *elems, d=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG path and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param d: The SVG path-data string.
           :type d: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, d=d, **kwargs)
    class Text(TagElement):
       '''Text element. Contains plain text or <tspan> children.'''
       tag = 'text'
       required = {'x': numbers.Number, 'y': numbers.Number}
       optional = {'dx': numbers.Number, 'dy': numbers.Number, 'rotate': None, 'textLength': None, 'lengthAdjust': str}
       styles = COMMON_ALL
       def __init__(self, *elems, x=0, y=0, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG text element and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param x: The x coordinate.
           :type x: object
           :param y: The y coordinate.
           :type y: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, x=x, y=y, **kwargs)
    class Tspan(TagElement):
       '''Inline text span; child of <text>. Use dy='1.2em' for line breaks.'''
       tag = 'tspan'
       required = {}
       optional = {'x': None, 'y': None, 'dx': None, 'dy': None, 'rotate': None, 'textLength': None, 'lengthAdjust': str}
       styles = COMMON_ALL
       def __init__(self, *elems, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG text span and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, **kwargs)
    class Textpath(TagElement):
       '''Renders text along a <path>.'''
       tag = 'textPath'
       required = {'href': None}
       optional = {'startOffset': str, 'method': str, 'spacing': str, 'side': str}
       styles = COMMON_ALL
       def __init__(self, *elems, href=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG text-path element and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param href: The referenced resource or element identifier.
           :type href: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, href=href, **kwargs)
    class Image(TagElement):
       '''Embeds a raster or SVG image.'''
       tag = 'image'
       required = {'href': None, 'x': numbers.Number, 'y': numbers.Number, 'width': None, 'height': None}
       optional = {'preserveAspectRatio': str, 'crossorigin': None, 'decoding': str, 'image-rendering': str}
       styles = ['opacity', 'transform', 'clip-path', 'mask', 'filter']
       def __init__(self, *elems, href=None, x=0, y=0, width=None, height=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG image element and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param href: The referenced resource or element identifier.
           :type href: object
           :param x: The x coordinate.
           :type x: object
           :param y: The y coordinate.
           :type y: object
           :param width: The element width or width-like SVG attribute.
           :type width: object
           :param height: The element height or height-like SVG attribute.
           :type height: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, href=href, x=x, y=y, width=width, height=height, **kwargs)
    class Foreignobject(TagElement):
       '''Embeds arbitrary XML (e.g. HTML) inside SVG.'''
       tag = 'foreignObject'
       required = {'x': numbers.Number, 'y': numbers.Number, 'width': None, 'height': None}
       optional = {}
       styles = ['opacity', 'transform', 'clip-path', 'mask']
       def __init__(self, *elems, x=0, y=0, width=None, height=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG foreign-object element and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param x: The x coordinate.
           :type x: object
           :param y: The y coordinate.
           :type y: object
           :param width: The element width or width-like SVG attribute.
           :type width: object
           :param height: The element height or height-like SVG attribute.
           :type height: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, x=x, y=y, width=width, height=height, **kwargs)
    class Lineargradient(TagElement):
       '''Define with <stop> children; apply via fill='url(#id)'.'''
       tag = 'linearGradient'
       required = {'id': None}
       optional = {'x1': str, 'y1': str, 'x2': str, 'y2': str, 'gradientUnits': str, 'gradientTransform': None, 'spreadMethod': str, 'href': None}
       styles = []
       def __init__(self, *elems, id=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG linear gradient and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param id: Optional element identifier.
           :type id: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, id=id, **kwargs)
    class Radialgradient(TagElement):
       '''Radial gradient. fx/fy shift the highlight off-centre.'''
       tag = 'radialGradient'
       required = {'id': None}
       optional = {'cx': str, 'cy': str, 'r': str, 'fx': None, 'fy': None, 'fr': str, 'gradientUnits': str, 'gradientTransform': None, 'spreadMethod': str, 'href': None}
       styles = []
       def __init__(self, *elems, id=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG radial gradient and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param id: Optional element identifier.
           :type id: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, id=id, **kwargs)
    class Stop(TagElement):
       '''Colour stop inside a gradient. Always set stop-color.'''
       tag = 'stop'
       required = {'offset': None}
       optional = {'stop-color': str, 'stop-opacity': numbers.Number}
       styles = []
       def __init__(self, *elems, offset=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG gradient stop and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param offset: The gradient-stop or animation offset.
           :type offset: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, offset=offset, **kwargs)
    class Pattern(TagElement):
       '''Tiling pattern paint server. Apply via fill='url(#id)'.'''
       tag = 'pattern'
       required = {'id': None, 'width': None, 'height': None}
       optional = {'x': numbers.Number, 'y': numbers.Number, 'patternUnits': str, 'patternContentUnits': str, 'patternTransform': None, 'viewBox': None, 'preserveAspectRatio': str, 'href': None}
       styles = []
       def __init__(self, *elems, id=None, width=None, height=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG pattern and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param id: Optional element identifier.
           :type id: object
           :param width: The element width or width-like SVG attribute.
           :type width: object
           :param height: The element height or height-like SVG attribute.
           :type height: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, id=id, width=width, height=height, **kwargs)
    class Clippath(TagElement):
       '''Hard clip. Apply via clip-path='url(#id)' on the target.'''
       tag = 'clipPath'
       required = {'id': None}
       optional = {'clipPathUnits': str, 'transform': None}
       styles = []
       def __init__(self, *elems, id=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG clip path and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param id: Optional element identifier.
           :type id: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, id=id, **kwargs)
    class Mask(TagElement):
       '''Luminance mask (white=visible, black=hidden). Apply via mask='url(#id)'.'''
       tag = 'mask'
       required = {'id': None}
       optional = {'x': str, 'y': str, 'width': str, 'height': str, 'maskUnits': str, 'maskContentUnits': str}
       styles = []
       def __init__(self, *elems, id=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG mask and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param id: Optional element identifier.
           :type id: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, id=id, **kwargs)
    class Marker(TagElement):
       '''Arrowhead / endpoint decoration. orient='auto-start-reverse' flips for start markers automatically.'''
       tag = 'marker'
       required = {'id': None, 'viewBox': str, 'refX': numbers.Number, 'refY': numbers.Number, 'markerWidth': numbers.Number, 'markerHeight': numbers.Number}
       optional = {
           'orient': str,
           'markerUnits': str,
           'preserveAspectRatio': str,
           'overflow': str
       }
       styles = COMMON_PRESENTATION
       def __init__(self, *elems, id=None, viewBox='0 0 10 10', refX=5, refY=5, markerWidth=6, markerHeight=6, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG marker and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param id: Optional element identifier.
           :type id: object
           :param viewBox: The SVG view-box specification.
           :type viewBox: object
           :param refX: The marker reference x coordinate.
           :type refX: object
           :param refY: The marker reference y coordinate.
           :type refY: object
           :param markerWidth: The rendered marker width.
           :type markerWidth: object
           :param markerHeight: The rendered marker height.
           :type markerHeight: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, id=id, viewBox=viewBox, refX=refX, refY=refY, markerWidth=markerWidth, markerHeight=markerHeight, **kwargs)
    class Filter(TagElement):
       '''Container for filter primitives. Apply via filter='url(#id)'.'''
       tag = 'filter'
       required = {'id': None}
       optional = {'x': str, 'y': str, 'width': str, 'height': str, 'filterUnits': str, 'primitiveUnits': str, 'color-interpolation-filters': str}
       styles = []
       def __init__(self, *elems, id=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG filter container and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param id: Optional element identifier.
           :type id: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, id=id, **kwargs)
    class Fegaussianblur(TagElement):
       '''Gaussian blur. stdDeviation='x y' for asymmetric blur.'''
       tag = 'feGaussianBlur'
       required = {'stdDeviation': None}
       optional = {'in': str, 'result': None, 'edgeMode': str}
       styles = []
       def __init__(self, *elems, stdDeviation=None, **kwargs):
           """
           **LLM Docstring**

           Construct a Gaussian-blur filter primitive and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param stdDeviation: The Gaussian blur standard deviation.
           :type stdDeviation: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, stdDeviation=stdDeviation, **kwargs)
    class Fecolormatrix(TagElement):
       '''Colour transform. type='saturate' values='0' → grayscale.'''
       tag = 'feColorMatrix'
       required = {'type': str}
       optional = {'in': str, 'result': None, 'values': None}
       styles = []
       def __init__(self, *elems, type='matrix', **kwargs):
           """
           **LLM Docstring**

           Construct a color-matrix filter primitive and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param type: The SVG operation or animation type.
           :type type: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, type=type, **kwargs)
    class Feblend(TagElement):
       '''Composites two inputs using a blend mode.'''
       tag = 'feBlend'
       required = {'in': str, 'in2': str}
       optional = {'mode': str, 'result': None}
       styles = []
       def __init__(self, *elems, in_='SourceGraphic', in2='BackgroundImage', **kwargs):
           """
           **LLM Docstring**

           Construct a blend filter primitive and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param in_: The primary SVG filter input; the trailing underscore avoids Python’s `in` keyword.
           :type in_: object
           :param in2: The secondary SVG filter input.
           :type in2: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, in_=in_, in2=in2, **kwargs)
    class Fecomposite(TagElement):
       '''Alpha compositing of two filter inputs.'''
       tag = 'feComposite'
       required = {'in': str, 'in2': str}
       optional = {'operator': str, 'k1': numbers.Number, 'k2': numbers.Number, 'k3': numbers.Number, 'k4': numbers.Number, 'result': None}
       styles = []
       def __init__(self, *elems, in_='SourceGraphic', in2='SourceGraphic', **kwargs):
           """
           **LLM Docstring**

           Construct a composite filter primitive and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param in_: The primary SVG filter input; the trailing underscore avoids Python’s `in` keyword.
           :type in_: object
           :param in2: The secondary SVG filter input.
           :type in2: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, in_=in_, in2=in2, **kwargs)
    class Feoffset(TagElement):
       '''Shifts its input. Combine with feGaussianBlur for drop shadows.'''
       tag = 'feOffset'
       required = {'dx': numbers.Number, 'dy': numbers.Number}
       optional = {'in': str, 'result': None}
       styles = []
       def __init__(self, *elems, dx=0, dy=0, **kwargs):
           """
           **LLM Docstring**

           Construct a offset filter primitive and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param dx: The horizontal offset.
           :type dx: object
           :param dy: The vertical offset.
           :type dy: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, dx=dx, dy=dy, **kwargs)
    class Femerge(TagElement):
       '''Combines multiple filter results. Children are <feMergeNode in_='…'>.'''
       tag = 'feMerge'
       required = {}
       optional = {'result': None}
       styles = []
       def __init__(self, *elems, **kwargs):
           """
           **LLM Docstring**

           Construct a merge filter primitive and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, **kwargs)
    class Femergenode(TagElement):
       '''Child of <feMerge>; references a filter result by name.'''
       tag = 'feMergeNode'
       required = {}
       optional = {'in': None}
       styles = []
       def __init__(self, *elems, **kwargs):
           """
           **LLM Docstring**

           Construct a merge-node filter primitive and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, **kwargs)
    class Feflood(TagElement):
       '''Fills filter region with a solid colour.'''
       tag = 'feFlood'
       required = {'flood-color': None}
       optional = {'flood-opacity': numbers.Number, 'result': None}
       styles = []
       def __init__(self, *elems, flood_color=None, **kwargs):
           """
           **LLM Docstring**

           Construct a flood filter primitive and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param flood_color: The color used by the flood filter primitive.
           :type flood_color: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, flood_color=flood_color, **kwargs)
    class Feturbulence(TagElement):
       '''Perlin / fractal noise. Good base for texture effects.'''
       tag = 'feTurbulence'
       required = {'baseFrequency': None}
       optional = {'type': str, 'numOctaves': numbers.Number, 'seed': numbers.Number, 'stitchTiles': str, 'result': None}
       styles = []
       def __init__(self, *elems, baseFrequency=None, **kwargs):
           """
           **LLM Docstring**

           Construct a turbulence filter primitive and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param baseFrequency: The turbulence base-frequency value.
           :type baseFrequency: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, baseFrequency=baseFrequency, **kwargs)
    class Fedisplacementmap(TagElement):
       '''Warps 'in' using a displacement map from 'in2'.'''
       tag = 'feDisplacementMap'
       required = {'in': str, 'in2': None, 'scale': numbers.Number}
       optional = {'xChannelSelector': str, 'yChannelSelector': str, 'result': None}
       styles = []
       def __init__(self, *elems, in_='SourceGraphic', in2=None, scale=0, **kwargs):
           """
           **LLM Docstring**

           Construct a displacement-map filter primitive and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param in_: The primary SVG filter input; the trailing underscore avoids Python’s `in` keyword.
           :type in_: object
           :param in2: The secondary SVG filter input.
           :type in2: object
           :param scale: The displacement scale factor.
           :type scale: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, in_=in_, in2=in2, scale=scale, **kwargs)
    class Animate(TagElement):
       '''SMIL animation of a single attribute on the parent element.'''
       tag = 'animate'
       required = {'attributeName': None}
       optional = {'from': None, 'to': None, 'values': None, 'keyTimes': None, 'keySplines': None, 'calcMode': str, 'dur': None, 'repeatCount': str, 'repeatDur': None, 'begin': str, 'end': None, 'fill': str, 'additive': str, 'accumulate': str}
       styles = []
       def __init__(self, *elems, attributeName=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG attribute animation and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param attributeName: The SVG attribute targeted by the animation.
           :type attributeName: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, attributeName=attributeName, **kwargs)
    class Animatetransform(TagElement):
       '''Animates a transform. type='rotate' from/to can include cx,cy: '0 50 50'.'''
       tag = 'animateTransform'
       required = {'attributeName': str, 'type': str}
       optional = {'from': None, 'to': None, 'values': None, 'dur': None, 'repeatCount': str, 'begin': str, 'fill': str, 'additive': str}
       styles = []
       def __init__(self, *elems, attributeName='transform', type='rotate', **kwargs):
           """
           **LLM Docstring**

           Construct a SVG transform animation and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param attributeName: The SVG attribute targeted by the animation.
           :type attributeName: object
           :param type: The SVG operation or animation type.
           :type type: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, attributeName=attributeName, type=type, **kwargs)
    class Animatemotion(TagElement):
       '''Moves element along a path. Add <mpath href='#path-id'> as child.'''
       tag = 'animateMotion'
       required = {}
       optional = {'path': None, 'keyPoints': None, 'rotate': str, 'dur': None, 'repeatCount': str, 'begin': str, 'calcMode': str}
       styles = []
       def __init__(self, *elems, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG motion animation and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, **kwargs)
    class Set(TagElement):
       '''Discretely sets an attribute value for a duration (no interpolation).'''
       tag = 'set'
       required = {'attributeName': None, 'to': None}
       optional = {'begin': str, 'dur': None, 'end': None, 'fill': str}
       styles = []
       def __init__(self, *elems, attributeName=None, to=None, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG set animation and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param attributeName: The SVG attribute targeted by the animation.
           :type attributeName: object
           :param to: The target animation value.
           :type to: object
           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, attributeName=attributeName, to=to, **kwargs)
    class Title(TagElement):
       '''Accessible name for the SVG or a group. First child of <svg> or <g>.'''
       tag = 'title'
       required = {}
       optional = {}
       styles = []
       def __init__(self, *elems, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG title and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, **kwargs)
    class Desc(TagElement):
       '''Longer accessible description. Complements <title>.'''
       tag = 'desc'
       required = {}
       optional = {}
       styles = []
       def __init__(self, *elems, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG description and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, **kwargs)
    class Metadata(TagElement):
       '''Container for non-SVG metadata (e.g. RDF, XMP).'''
       tag = 'metadata'
       required = {}
       optional = {}
       styles = []
       def __init__(self, *elems, **kwargs):
           """
           **LLM Docstring**

           Construct a SVG metadata element and forward its element-specific defaults and attributes to `SVG.TagElement`.

           :param elems: Child elements or text content.
           :type elems: tuple
           :param kwargs: Additional attributes or options forwarded to the constructed element.
           :type kwargs: dict
           """
           super().__init__(*elems, **kwargs)


del COMMON_ALL
del COMMON_PRESENTATION
del COMMON_TEXT_PRESENTATION
