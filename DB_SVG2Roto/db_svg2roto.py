# ==============================================================================
# DB SVG2ROTO - SVG TO NUKE ROTO CONVERTER
# ==============================================================================
#
# Sections, in file order:
#
#   SHARED HELPERS   small utilities used across the sections
#   FEATHER CURVES   rewrite of the serialised curves knob; keeps the feather
#                    curve on the outline and marks open splines
#   WARNINGS         problems are collected instead of raising
#   PROGRESS         best effort progress bar, silent outside the GUI
#   1. PARSER        path data, primitives, transforms, CSS, colours, viewBox
#   2. GEOMETRY      contour classification, holes, stroke outlines
#   3. NUKE TREE     descriptors for the tree and the builder that creates it
#   4. CONVERSION    svg_to_nuke_roto: the orchestration and the walk
#
# Only the standard library is used outside nuke.rotopaint.
# ==============================================================================


import os
import re
import math
import itertools
import traceback
import xml.etree.ElementTree as ET
from functools import partial
import nuke
import nuke.rotopaint as rp


# ------------------------------------------------------------------------------
# SHARED HELPERS
# ------------------------------------------------------------------------------

# The SVG number grammar, shared by the path scanner, transform arguments,
# polyline points and the viewBox.
_NUMBER_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _numbers(text):
    """Every number in a string, in order (SVG list grammar)."""
    return [float(token) for token in _NUMBER_RE.findall(text)]


def _local_tag(elem):
    """Element tag without its XML namespace."""
    return elem.tag.split("}")[-1]


def _to_float(value, default):
    """float() with a fallback, the way SVG attribute parsing needs it."""
    try:
        return float(value)
    except ValueError:
        return default


def _gap(first, second):
    """Distance between two points."""
    return math.hypot(first[0] - second[0], first[1] - second[1])


def _dedupe(points, eps):
    """Drop consecutive points closer than eps; the first point always stays."""
    cleaned = []
    for point in points:
        if not cleaned or _gap(point, cleaned[-1]) > eps:
            cleaned.append(point)
    return cleaned


# ------------------------------------------------------------------------------
# FEATHER CURVES
# ------------------------------------------------------------------------------

_INNERMOST_BRACES = re.compile(r"\{([^{}]*)\}")


def _brace_end(text, start):
    """Index just past the brace block that starts at `start`."""
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return index + 1
    return len(text)


_OPEN_SPLINE_FLAG = 1 << 20


def _set_open_flag(out, flags_start, flags_end):
    """OR the open-spline bit into a curvegroup header flag."""
    return (out[:flags_start]
            + str(int(out[flags_start:flags_end]) | _OPEN_SPLINE_FLAG)
            + out[flags_end:])


def _open_curve_flags(out, main_curve):
    """OR the open-spline bit into the main curve's {f ...} flags."""
    flag_start = out.find("{f ", main_curve)
    flag_end = out.find("}", flag_start)
    if 0 <= flag_start < flag_end:
        value = int(out[flag_start + len("{f "):flag_end]) | _OPEN_SPLINE_FLAG
        out = out[:flag_start] + "{f %d" % value + out[flag_end:]
    return out


def _rewrite_point_list(out, main_curve, group_end, open_width):
    """Rebuild the {px ...} point list with normalised entries.

    An open spline gets the 'px 1' head and a width/falloff block on every
    centre point; a closed shape keeps the usual head and plain entries.
    """
    points = out.find("{p", main_curve)
    if points < 0 or points >= group_end:
        return out
    points_end = _brace_end(out, points)
    entries = []
    for position, entry in enumerate(
            _INNERMOST_BRACES.findall(out[points:points_end])):
        values = entry.split()
        if len(values) < 2:
            continue
        if open_width is not None and position % 3 == 1:
            # centre point, carrying its own width and falloff
            entries.append("      {{a osw {{1 1}} osf {{1 0}}}  %s %s}"
                           % (values[0], values[1]))
        else:
            entries.append("      {%s %s}" % (values[0], values[1]))
    if not entries:
        return out
    head = "{px 1" if open_width is not None else "{px x41880000"
    return out[:points] + head + "\n" + "\n".join(entries) + "}" + out[points_end:]


def _patch_shape_attributes(out, group, group_end, open_width):
    """Add the open-spline end types and half-width to the shape attributes.

    The attributes come after the shape transform; searching from the
    curvegroup start would hit the per-point osw block inside {px.
    """
    transform = out.find("{tx ", group)
    attribute_start = out.find("{a ", transform) if transform >= 0 else -1
    if not (0 <= attribute_start < group_end):
        return out
    attribute_end = _brace_end(out, attribute_start)
    attribute = out[attribute_start:attribute_end]
    attribute = attribute.replace("{a ", "{a osbe 0 osee 0 ", 1)
    attribute = re.sub(r"osw [^ }\n]+", "osw %.6g" % (open_width * 0.5),
                       attribute, count=1)
    return out[:attribute_start] + attribute + out[attribute_end:]


def _collapse_feather(out, main_curve, group_end):
    """Replace the empty feather curve with 'idem' (feather = outline)."""
    feather_curve = out.find("{cc", main_curve + 3) if main_curve >= 0 else -1
    if 0 <= feather_curve < group_end:
        feather_end = _brace_end(out, feather_curve)
        out = out[:feather_curve].rstrip() + " idem" + out[feather_end:]
    return out


def _rewrite_curves(text, open_shapes=None):
    """Rewrite the serialised curves knob before it is handed to the node.

    Two corrections are applied. Every shape gets a feather curve that follows
    its outline: a shape built through the Python API carries a second curve
    with no points at all, and Nuke then draws the feather towards the origin.
    Shapes listed in `open_shapes` are in addition turned into open splines,
    which needs the open bit on the group header and on the curve flags, the
    point list head 'px 1' and a width block on every point.
    """
    open_shapes = open_shapes or {}
    out = text
    search = 0
    while True:
        group = out.find("{curvegroup ", search)
        if group < 0:
            break

        name_start = group + len("{curvegroup ")
        name_end = out.index(" ", name_start)
        flags_start = name_end + 1
        flags_end = out.index(" ", flags_start)
        open_width = open_shapes.get(out[name_start:name_end])

        if open_width is not None:
            out = _set_open_flag(out, flags_start, flags_end)

        group_end = _brace_end(out, group)
        main_curve = out.find("{cc", group)

        if main_curve >= 0 and open_width is not None:
            out = _open_curve_flags(out, main_curve)
            group_end = _brace_end(out, group)

        if main_curve >= 0:
            out = _rewrite_point_list(out, main_curve, group_end, open_width)
            group_end = _brace_end(out, group)

        if open_width is not None:
            out = _patch_shape_attributes(out, group, group_end, open_width)
            group_end = _brace_end(out, group)

        out = _collapse_feather(out, main_curve, group_end)
        search = _brace_end(out, group)
    return out


def _normalise_feather_curves(knob, open_shapes=None):
    """Apply the serialisation rewrite to a whole curves knob."""
    try:
        script = knob.toScript(False)
    except Exception:
        return
    patched = _rewrite_curves(script, open_shapes)
    if patched == script:
        return
    try:
        knob.fromScript(patched)
    except Exception as error:
        _warn("could not normalise the feather curves: %s" % error)


# ------------------------------------------------------------------------------
# WARNINGS
# ------------------------------------------------------------------------------

_warnings = []


def _warn(message):
    """Record a non-fatal conversion problem and report it to the user."""
    if message in _warnings:
        return
    _warnings.append(message)
    try:
        nuke.warning("DB SVG2Roto: %s" % message)
    except Exception:
        print("DB SVG2Roto: warning: %s" % message)


def get_warnings():
    """Return the warnings collected by the last conversion."""
    return list(_warnings)


def _reset_warnings():
    del _warnings[:]


class _Progress(object):
    """Best effort conversion progress, safe to use outside the GUI."""

    def __init__(self, title, total):
        self.total = max(1, total)
        self.done = 0
        self.task = None
        try:
            self.task = nuke.ProgressTask(title)
            self.task.setProgress(0)
        except Exception:
            self.task = None

    def step(self, message=None):
        if self.task is None:
            return
        self.done += 1
        try:
            self.task.setProgress(min(99, int(100.0 * self.done / self.total)))
            if message:
                self.task.setMessage(message)
        except Exception:
            self.task = None

    def finish(self):
        task = self.task
        self.task = None
        if task is not None:
            try:
                del task
            except Exception:
                pass


_SHAPE_TAGS = frozenset((
    "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
))

# Elements that carry content the converter cannot express. One message each so
# that repeated elements collapse into a single warning.
_UNSUPPORTED_TAGS = {
    "text": "text is not converted",
    "tspan": "text is not converted",
    "image": "embedded images are not converted",
    "foreignObject": "foreignObject content is not converted",
    "symbol": "symbol elements are not converted",
}


def _count_shape_elements(root):
    """Count the shapes the walk is going to visit, for the progress bar.

    Subtrees that walk_element skips are left out, so the number is only an
    approximation for <use> references, which the counter does not follow.
    """
    total = 0
    stack = [root]
    while stack:
        element = stack.pop()
        tag = _local_tag(element)
        if tag in ("defs", "clipPath", "mask"):
            continue
        if tag in _SHAPE_TAGS:
            total += 1
        stack.extend(element)
    return total


# ==============================================================================
# 1. BUILT-IN SVG PARSER (STANDARD PYTHON ONLY, NO EXTERNAL DEPENDENCIES)
# ==============================================================================

NAMED_COLORS = {
    "aliceblue": "#f0f8ff", "antiquewhite": "#faebd7", "aqua": "#00ffff", "aquamarine": "#7fffd4",
    "azure": "#f0ffff", "beige": "#f5f5dc", "bisque": "#ffe4c4", "black": "#000000",
    "blanchedalmond": "#ffebcd", "blue": "#0000ff", "blueviolet": "#8a2be2", "brown": "#a52a2a",
    "burlywood": "#deb887", "cadetblue": "#5f9ea0", "chartreuse": "#7fff00", "chocolate": "#d2691e",
    "coral": "#ff7f50", "cornflowerblue": "#6495ed", "cornsilk": "#fff8dc", "crimson": "#dc143c",
    "cyan": "#00ffff", "darkblue": "#00008b", "darkcyan": "#008b8b", "darkgoldenrod": "#b8860b",
    "darkgray": "#a9a9a9", "darkgreen": "#006400", "darkgrey": "#a9a9a9", "darkkhaki": "#bdb76b",
    "darkmagenta": "#8b008b", "darkolivegreen": "#556b2f", "darkorange": "#ff8c00", "darkorchid": "#9932cc",
    "darkred": "#8b0000", "darksalmon": "#e9967a", "darkseagreen": "#8fbc8f", "darkslateblue": "#483d8b",
    "darkslategray": "#2f4f4f", "darkslategrey": "#2f4f4f", "darkturquoise": "#00ced1", "darkviolet": "#9400d3",
    "deeppink": "#ff1493", "deepskyblue": "#00bfff", "dimgray": "#696969", "dimgrey": "#696969",
    "dodgerblue": "#1e90ff", "firebrick": "#b22222", "floralwhite": "#fffaf0", "forestgreen": "#228b22",
    "fuchsia": "#ff00ff", "gainsboro": "#dcdcdc", "ghostwhite": "#f8f8ff", "gold": "#ffd700",
    "goldenrod": "#daa520", "gray": "#808080", "green": "#008000", "greenyellow": "#adff2f",
    "grey": "#808080", "honeydew": "#f0fff0", "hotpink": "#ff69b4", "indianred": "#cd5c5c",
    "indigo": "#4b0082", "ivory": "#fffff0", "khaki": "#f0e68c", "lavender": "#e6e6fa",
    "lavenderblush": "#fff0f5", "lawngreen": "#7cfc00", "lemonchiffon": "#fffacd", "lightblue": "#add8e6",
    "lightcoral": "#f08080", "lightcyan": "#e0ffff", "lightgoldenrodyellow": "#fafad2", "lightgray": "#d3d3d3",
    "lightgreen": "#90ee90", "lightgrey": "#d3d3d3", "lightpink": "#ffb6c1", "lightsalmon": "#ffa07a",
    "lightseagreen": "#20b2aa", "lightskyblue": "#87cefa", "lightslategray": "#778899", "lightslategrey": "#778899",
    "lightsteelblue": "#b0c4de", "lightyellow": "#ffffe0", "lime": "#00ff00", "limegreen": "#32cd32",
    "linen": "#faf0e6", "magenta": "#ff00ff", "maroon": "#800000", "mediumaquamarine": "#66cdaa",
    "mediumblue": "#0000cd", "mediumorchid": "#ba55d3", "mediumpurple": "#9370db", "mediumseagreen": "#3cb371",
    "mediumslateblue": "#7b68ee", "mediumspringgreen": "#00fa9a", "mediumturquoise": "#48d1cc", "mediumvioletred": "#c71585",
    "midnightblue": "#191970", "mintcream": "#f5fffa", "mistyrose": "#ffe4e1", "moccasin": "#ffe4b5",
    "navajowhite": "#ffdead", "navy": "#000080", "oldlace": "#fdf5e6", "olive": "#808000",
    "olivedrab": "#6b8e23", "orange": "#ffa500", "orangered": "#ff4500", "orchid": "#da70d6",
    "palegoldenrod": "#eee8aa", "palegreen": "#98fb98", "paleturquoise": "#afeeee", "palevioletred": "#db7093",
    "papayawhip": "#ffefd5", "peachpuff": "#ffdab9", "peru": "#cd853f", "pink": "#ffc0cb",
    "plum": "#dda0dd", "powderblue": "#b0e0e6", "purple": "#800080", "red": "#ff0000",
    "rosybrown": "#bc8f8f", "royalblue": "#4169e1", "saddlebrown": "#8b4513", "salmon": "#fa8072",
    "sandybrown": "#f4a460", "seagreen": "#2e8b57", "seashell": "#fff5ee", "sienna": "#a0522d",
    "silver": "#c0c0c0", "skyblue": "#87ceeb", "slateblue": "#6a5acd", "slategray": "#708090",
    "slategrey": "#708090", "snow": "#fffafa", "springgreen": "#00ff7f", "steelblue": "#4682b4",
    "tan": "#d2b48c", "teal": "#008080", "thistle": "#d8bfd8", "tomato": "#ff6347",
    "turquoise": "#40e0d0", "violet": "#ee82ee", "wheat": "#f5deb3", "white": "#ffffff",
    "whitesmoke": "#f5f5f5", "yellow": "#ffff00", "yellowgreen": "#9acd32",
}


_COLOR_FUNCTION_RE = re.compile(r"^(rgba?|hsla?)\s*\(([^)]*)\)$", re.I)

_OPAQUE_BLACK = (0.0, 0.0, 0.0, 1.0)

# Special keywords that need no parsing. 'none' and the empty string mean
# "no paint"; transparent is black with zero alpha.
_SPECIAL_COLORS = {"none": None, "": None, "transparent": (0.0, 0.0, 0.0, 0.0)}

# Hex digit count -> digits per channel.
_HEX_WIDTHS = {3: 1, 4: 1, 6: 2, 8: 2}


def _clamp01(value):
    return min(1.0, max(0.0, value))


def _split_color_arguments(text):
    """Split colour function arguments into (value, is_percentage) pairs."""
    parts = []
    for token in re.split(r"[\s,/]+", text.strip()):
        if not token:
            continue
        is_percentage = token.endswith("%")
        if is_percentage:
            token = token[:-1]
        try:
            parts.append((float(token), is_percentage))
        except ValueError:
            return None
    return parts


def _hsl_to_rgb(hue, saturation, lightness):
    """Convert HSL (hue in degrees, saturation and lightness in 0..1) to RGB."""
    hue = (hue % 360.0) / 360.0

    if saturation <= 0.0:
        return (lightness, lightness, lightness)

    def channel(offset):
        position = (hue + offset) % 1.0
        if position < 1.0 / 6.0:
            return pivot_a + (pivot_b - pivot_a) * 6.0 * position
        if position < 0.5:
            return pivot_b
        if position < 2.0 / 3.0:
            return pivot_a + (pivot_b - pivot_a) * (2.0 / 3.0 - position) * 6.0
        return pivot_a

    pivot_b = (lightness * (1.0 + saturation) if lightness < 0.5
               else lightness + saturation - lightness * saturation)
    pivot_a = 2.0 * lightness - pivot_b
    return (channel(1.0 / 3.0), channel(0.0), channel(-1.0 / 3.0))


def _parse_hex_color(hex_val):
    """(r, g, b, a) from lower-case hex digits without the '#'.

    Returns None for a digit count SVG does not define, so the caller can
    fall through. NOTE: invalid digits raise ValueError — current behaviour,
    pinned by the unit suite; guarding it is a separate behaviour change.
    """
    width = _HEX_WIDTHS.get(len(hex_val))
    if width is None:
        return None
    channels = []
    for index in range(0, len(hex_val), width):
        digits = hex_val[index:index + width]
        if width == 1:
            digits = digits * 2  # #rgb is shorthand for #rrggbb
        channels.append(_clamp01(int(digits, 16) / 255.0))
    if len(channels) == 3:
        channels.append(1.0)
    return tuple(channels)


def _hsl_channels(parts):
    """RGB channels from the first three hsl() arguments."""
    hue = parts[0][0]
    saturation = parts[1][0] / 100.0 if parts[1][1] else parts[1][0]
    lightness = parts[2][0] / 100.0 if parts[2][1] else parts[2][0]
    return list(_hsl_to_rgb(hue, _clamp01(saturation), _clamp01(lightness)))


def _parse_color_function(match, text):
    """Resolve an rgb()/rgba()/hsl()/hsla() match; text is for warnings."""
    name, body = match.group(1), match.group(2)
    parts = _split_color_arguments(body)
    if not parts or len(parts) < 3:
        _warn("invalid colour %r; using black" % text)
        return _OPAQUE_BLACK
    if name.startswith("rgb"):
        channels = [_clamp01(value / 100.0 if is_percentage else value / 255.0)
                    for value, is_percentage in parts[:3]]
    else:
        channels = _hsl_channels(parts)
    alpha = 1.0
    if len(parts) >= 4:
        value, is_percentage = parts[3]
        alpha = _clamp01(value / 100.0 if is_percentage else value)
    return (channels[0], channels[1], channels[2], alpha)


def _parse_color(color_str):
    """Return an (r, g, b, a) tuple in 0.0..1.0, or None for 'none'."""
    if not color_str:
        return None
    text = str(color_str).strip()
    lowered = text.lower()
    if lowered in _SPECIAL_COLORS:
        return _SPECIAL_COLORS[lowered]
    if lowered.startswith("url("):
        _warn("paint servers such as gradients and patterns are not supported; "
              "using black")
        return _OPAQUE_BLACK
    if lowered == "currentcolor":
        _warn("currentColor is not supported; using black")
        return _OPAQUE_BLACK

    if lowered in NAMED_COLORS:
        lowered = NAMED_COLORS[lowered]

    if lowered.startswith("#"):
        rgba = _parse_hex_color(lowered[1:])
        if rgba is not None:
            return rgba

    match = _COLOR_FUNCTION_RE.match(lowered)
    if match:
        return _parse_color_function(match, text)

    _warn("unsupported colour %r; using black" % text)
    return _OPAQUE_BLACK


_LENGTH_UNITS = {
    "": 1.0, "px": 1.0, "pt": 1.333333, "pc": 16.0,
    "mm": 3.779528, "cm": 37.79528, "in": 96.0,
}
_LENGTH_RE = re.compile(r"^([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*([a-zA-Z%]*)$")


def _parse_length(val_str, default=0.0, ref_size=100.0):
    """Parse a number with an optional unit (px, pt, mm, cm, in, %)."""
    if val_str is None:
        return default
    s = str(val_str).strip()
    if not s:
        return default
    m = _LENGTH_RE.match(s)
    if not m:
        return default
    num = float(m.group(1))
    unit = m.group(2).lower()
    if unit == "%":
        return (num / 100.0) * ref_size
    return num * _LENGTH_UNITS.get(unit, 1.0)


# --- viewBox alignment ---

# preserveAspectRatio alignment keywords mapped to fractions of the leftover
# space: 0.0 for min, 0.5 for mid, 1.0 for max, in SVG orientation where YMin
# is the top edge.
_ASPECT_ALIGNMENTS = {
    "xMinYMin": (0.0, 0.0), "xMidYMin": (0.5, 0.0), "xMaxYMin": (1.0, 0.0),
    "xMinYMid": (0.0, 0.5), "xMidYMid": (0.5, 0.5), "xMaxYMid": (1.0, 0.5),
    "xMinYMax": (0.0, 1.0), "xMidYMax": (0.5, 1.0), "xMaxYMax": (1.0, 1.0),
}


def _parse_aspect_alignment(value):
    """Return (x, y) alignment factors from a preserveAspectRatio value."""
    for token in (value or "").split():
        alignment = _ASPECT_ALIGNMENTS.get(token)
        if alignment is not None:
            return alignment
    return (0.5, 0.5)


def _viewbox(root):
    """(x, y, w, h) of the SVG canvas, from viewBox or width/height."""
    vb_str = root.get("viewBox") or root.get("viewbox")
    if vb_str:
        return tuple(_numbers(vb_str)[:4])
    svg_w = _parse_length(root.get("width"), 1920.0, 1920.0)
    svg_h = _parse_length(root.get("height"), 1080.0, 1080.0)
    if root.get("width"):
        svg_w = _parse_length(root.get("width"), svg_w, svg_w)
    if root.get("height"):
        svg_h = _parse_length(root.get("height"), svg_h, svg_h)
    return (0.0, 0.0, svg_w, svg_h)


def _fit_scale(fit_mode, svg_w, svg_h, target_w, target_h, align_x, align_y):
    """(scale_x, scale_y, offset_x, offset_y) mapping the viewBox to the format.

    preserveAspectRatio only decides where the leftover space goes; whether
    the result is scaled to fit or to cover is the caller's choice.
    """
    if fit_mode == "contain":
        scale_x = scale_y = min(target_w / svg_w, target_h / svg_h)
    elif fit_mode == "cover":
        scale_x = scale_y = max(target_w / svg_w, target_h / svg_h)
    elif fit_mode == "stretch":
        return (target_w / svg_w, target_h / svg_h, 0.0, 0.0)
    else:
        if fit_mode != "none":
            _warn("unknown fit mode %r; using 'none'" % fit_mode)
        return (1.0, 1.0, 0.0, 0.0)
    offset_x = (target_w - svg_w * scale_x) * align_x
    offset_y = (target_h - svg_h * scale_y) * align_y
    return (scale_x, scale_y, offset_x, offset_y)


class _Viewport:
    """Maps SVG coordinates into node-format pixels. Pure data, no nuke."""

    def __init__(self, viewbox, aspect_ratio, target_w, target_h,
                 fit_mode, flip_y):
        self.svg_x, self.svg_y, self.svg_w, self.svg_h = viewbox
        align_x, align_y = _parse_aspect_alignment(aspect_ratio)
        if flip_y:
            align_y = 1.0 - align_y
        (self.scale_x, self.scale_y,
         self.offset_x, self.offset_y) = _fit_scale(
            fit_mode, self.svg_w, self.svg_h, target_w, target_h,
            align_x, align_y)
        self.flip_y = flip_y

    def to_nuke(self, x, y):
        nx = float(x) - self.svg_x
        ny = float(y) - self.svg_y
        if self.flip_y:
            ny = self.svg_h - ny
        return (nx * self.scale_x + self.offset_x,
                ny * self.scale_y + self.offset_y)


# --- 3x3 affine matrices stored as (a, b, c, d, e, f) ---
# | a  c  e |
# | b  d  f |
# | 0  0  1 |
IDENTITY_MATRIX = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _mat_mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _mat_apply(m, pt):
    a, b, c, d, e, f = m
    x, y = pt
    return (a * x + c * y + e, b * x + d * y + f)


def _mat_scale_avg(m):
    """Average scale factor of a matrix, used for stroke width."""
    a, b, c, d, _, _ = m
    sx = math.hypot(a, b)
    sy = math.hypot(c, d)
    return (sx + sy) * 0.5


def _transform_matrix(args):
    if len(args) >= 6:
        return tuple(args[:6])
    return IDENTITY_MATRIX


def _translate_matrix(args):
    tx = args[0]
    ty = args[1] if len(args) > 1 else 0.0
    return (1.0, 0.0, 0.0, 1.0, tx, ty)


def _scale_matrix(args):
    sx = args[0]
    sy = args[1] if len(args) > 1 else sx
    return (sx, 0.0, 0.0, sy, 0.0, 0.0)


def _rotate_matrix(args):
    ang = math.radians(args[0])
    cos_a, sin_a = math.cos(ang), math.sin(ang)
    rot = (cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
    if len(args) >= 3:
        cx, cy = args[1], args[2]
        t1 = (1.0, 0.0, 0.0, 1.0, cx, cy)
        t2 = (1.0, 0.0, 0.0, 1.0, -cx, -cy)
        return _mat_mul(_mat_mul(t1, rot), t2)
    return rot


def _skewx_matrix(args):
    return (1.0, 0.0, math.tan(math.radians(args[0])), 1.0, 0.0, 0.0)


def _skewy_matrix(args):
    return (1.0, math.tan(math.radians(args[0])), 0.0, 1.0, 0.0, 0.0)


_TRANSFORM_BUILDERS = {
    "matrix": _transform_matrix,
    "translate": _translate_matrix,
    "scale": _scale_matrix,
    "rotate": _rotate_matrix,
    "skewx": _skewx_matrix,
    "skewy": _skewy_matrix,
}


def _parse_transform(tf_str):
    """Parse transform='translate(...) rotate(...) scale(...) matrix(...)'."""
    if not tf_str:
        return IDENTITY_MATRIX
    mat = IDENTITY_MATRIX
    for func, args_str in re.findall(r"([a-zA-Z]+)\s*\(([^)]*)\)", tf_str):
        args = _numbers(args_str)
        if not args:
            continue
        builder = _TRANSFORM_BUILDERS.get(func.lower())
        cur = builder(args) if builder is not None else IDENTITY_MATRIX
        mat = _mat_mul(mat, cur)
    return mat


def _style_declarations(text):
    """Parse 'name: value; ...' declarations into a dict."""
    props = {}
    for declaration in text.split(";"):
        if ":" in declaration:
            name, value = declaration.split(":", 1)
            props[name.strip()] = value.strip()
    return props


def _parse_css_styles(root):
    """Collect simple tag, class and id rules from <style> blocks."""
    css_rules = {}
    for elem in root.iter():
        if _local_tag(elem) == "style" and elem.text:
            text = re.sub(r"/\*.*?\*/", "", elem.text, flags=re.S)
            for selectors, body in re.findall(r"([^{]+)\{([^}]+)\}", text):
                props = _style_declarations(body)
                for sel in selectors.split(","):
                    sel = sel.strip()
                    if sel:
                        css_rules.setdefault(sel, {}).update(props)
    return css_rules


# Properties that an element takes from its parent when it does not set them
# itself. 'opacity' and 'display' are deliberately absent: neither is inherited.
INHERITED_PROPERTIES = frozenset((
    "fill", "fill-opacity", "fill-rule",
    "stroke", "stroke-width", "stroke-opacity", "stroke-linecap",
    "stroke-linejoin", "stroke-miterlimit", "stroke-dasharray",
    "stroke-dashoffset", "visibility",
))


def _paint_values(style, reference_width, matrix):
    """Resolve the paint of one element into plain numbers.

    opacity, fill-opacity and stroke-opacity multiply, and the alpha of the
    paint itself folds into the same product, so a caller only has to compare
    the result against zero.
    """
    base_opacity = _to_float(style.get("opacity", 1.0), 1.0)

    # SVG fills with black when no fill is specified
    fill_rgba = _parse_color(style.get("fill", "black"))
    fill_alpha = _to_float(style.get("fill-opacity", 1.0), 1.0)

    stroke_rgba = _parse_color(style.get("stroke", "none"))
    stroke_alpha = _to_float(style.get("stroke-opacity", 1.0), 1.0)

    stroke_width = _parse_length(style.get("stroke-width"),
                                 1.0 if stroke_rgba else 0.0, reference_width)

    return {
        "fill_rgb": fill_rgba[:3] if fill_rgba else None,
        "fill_opacity": base_opacity * fill_alpha * fill_rgba[3] if fill_rgba else 0.0,
        "stroke_rgb": stroke_rgba[:3] if stroke_rgba else None,
        "stroke_opacity": base_opacity * stroke_alpha * stroke_rgba[3] if stroke_rgba else 0.0,
        "stroke_width": stroke_width * _mat_scale_avg(matrix),
    }


def _inherited_style(parent_style):
    """The inherited properties, with opacity reset (it does not inherit)."""
    style = dict((name, value) for name, value in parent_style.items()
                 if name in INHERITED_PROPERTIES)
    style["opacity"] = "1.0"
    return style


def _apply_css_rules(style, elem, css_rules):
    """Author-level cascade by specificity: tag, then class, then id."""
    tag_name = _local_tag(elem)
    if tag_name in css_rules:
        style.update(css_rules[tag_name])

    for class_name in (elem.get("class") or "").split():
        rule = css_rules.get("." + class_name)
        if rule:
            style.update(rule)

    element_id = elem.get("id")
    if element_id:
        rule = css_rules.get("#" + element_id)
        if rule:
            style.update(rule)


def _get_computed_style(elem, parent_style, css_rules):
    """Build the effective style of an element.

    Precedence, lowest first: inherited values, presentation attributes, CSS
    rules by specificity (tag, then class, then id) and finally the inline
    style attribute. Presentation attributes are ordinary author level
    declarations, so a rule from a <style> block has to beat them.
    """
    style = _inherited_style(parent_style)

    for name, value in elem.attrib.items():
        if name != "style":
            style[name] = value

    _apply_css_rules(style, elem, css_rules)

    inline_style = elem.get("style")
    if inline_style:
        style.update(_style_declarations(inline_style))

    return style


# --- Bezier and arc geometry ---

class CubicSeg:
    """A cubic Bezier segment: start, control1, control2, end."""
    def __init__(self, p0, c1, c2, p3):
        self.start = p0
        self.control1 = c1
        self.control2 = c2
        self.end = p3

    def point(self, t):
        mt = 1.0 - t
        mt2 = mt * mt
        t2 = t * t
        x = (mt2 * mt * self.start[0] +
             3.0 * mt2 * t * self.control1[0] +
             3.0 * mt * t2 * self.control2[0] +
             t2 * t * self.end[0])
        y = (mt2 * mt * self.start[1] +
             3.0 * mt2 * t * self.control1[1] +
             3.0 * mt * t2 * self.control2[1] +
             t2 * t * self.end[1])
        return (x, y)

    @classmethod
    def from_line(cls, p0, p1):
        # Zero length handles describe the same straight line as the usual
        # one third / two thirds handles, but Nuke renders them as a corner
        # instead of a smooth point, which is what a straight edge should be.
        return cls(p0, p0, p1, p1)

    @classmethod
    def from_quad(cls, p0, q1, p2):
        c1 = (p0[0] + 2.0 / 3.0 * (q1[0] - p0[0]), p0[1] + 2.0 / 3.0 * (q1[1] - p0[1]))
        c2 = (p2[0] + 2.0 / 3.0 * (q1[0] - p2[0]), p2[1] + 2.0 / 3.0 * (q1[1] - p2[1]))
        return cls(p0, c1, c2, p2)


def _arc_to_cubics(p0, rx, ry, x_axis_rotation, large_arc_flag, sweep_flag, p1):
    """Convert an SVG elliptical arc (A/a) into a list of CubicSeg."""
    x1, y1 = p0
    x2, y2 = p1
    if (x1 == x2 and y1 == y2) or rx == 0.0 or ry == 0.0:
        return [CubicSeg.from_line(p0, p1)]

    rx = abs(rx)
    ry = abs(ry)
    phi = math.radians(x_axis_rotation % 360.0)
    cos_phi = math.cos(phi)
    sin_phi = math.sin(phi)

    dx2 = (x1 - x2) * 0.5
    dy2 = (y1 - y2) * 0.5
    x1p = cos_phi * dx2 + sin_phi * dy2
    y1p = -sin_phi * dx2 + cos_phi * dy2

    rx_sq = rx * rx
    ry_sq = ry * ry
    x1p_sq = x1p * x1p
    y1p_sq = y1p * y1p

    radii_check = x1p_sq / rx_sq + y1p_sq / ry_sq
    if radii_check > 1.0:
        scale = math.sqrt(radii_check)
        rx *= scale
        ry *= scale
        rx_sq = rx * rx
        ry_sq = ry * ry

    sign = -1.0 if large_arc_flag == sweep_flag else 1.0
    num = max(0.0, rx_sq * ry_sq - rx_sq * y1p_sq - ry_sq * x1p_sq)
    den = rx_sq * y1p_sq + ry_sq * x1p_sq
    coef = sign * math.sqrt(num / den) if den != 0 else 0.0

    cxp = coef * ((rx * y1p) / ry)
    cyp = coef * (-(ry * x1p) / rx)

    cx = cos_phi * cxp - sin_phi * cyp + (x1 + x2) * 0.5
    cy = sin_phi * cxp + cos_phi * cyp + (y1 + y2) * 0.5

    def vec_angle(ux, uy, vx, vy):
        dot = ux * vx + uy * vy
        len_u = math.hypot(ux, uy)
        len_v = math.hypot(vx, vy)
        ang = math.acos(max(-1.0, min(1.0, dot / (len_u * len_v))))
        if ux * vy - uy * vx < 0:
            ang = -ang
        return ang

    ux = (x1p - cxp) / rx
    uy = (y1p - cyp) / ry
    vx = (-x1p - cxp) / rx
    vy = (-y1p - cyp) / ry

    theta1 = vec_angle(1.0, 0.0, ux, uy)
    dtheta = vec_angle(ux, uy, vx, vy)

    if not sweep_flag and dtheta > 0:
        dtheta -= 2.0 * math.pi
    elif sweep_flag and dtheta < 0:
        dtheta += 2.0 * math.pi

    n_segs = max(1, int(math.ceil(abs(dtheta) / (math.pi * 0.5))))
    delta = dtheta / n_segs
    t_handle = (4.0 / 3.0) * math.tan(delta * 0.25)

    cubics = []
    for i in range(n_segs):
        t1 = theta1 + i * delta
        t2 = t1 + delta

        cos1, sin1 = math.cos(t1), math.sin(t1)
        cos2, sin2 = math.cos(t2), math.sin(t2)

        q1 = (cos1 - t_handle * sin1, sin1 + t_handle * cos1)
        q2 = (cos2 + t_handle * sin2, sin2 - t_handle * cos2)
        ep = (cos2, sin2)

        def map_pt(pt):
            px = pt[0] * rx
            py = pt[1] * ry
            return (cos_phi * px - sin_phi * py + cx, sin_phi * px + cos_phi * py + cy)

        sp = p0 if i == 0 else cubics[-1].end
        cubics.append(CubicSeg(sp, map_pt(q1), map_pt(q2), map_pt(ep)))

    return cubics


_PATH_COMMANDS = frozenset("MmZzLlHhVvCcSsQqTtAa")
_PATH_SEPARATORS = " \t\r\n,"


class _PathDataError(Exception):
    """Raised when the path data ends in the middle of an argument group."""


class _PathScanner(object):
    """On-demand scanner for the SVG path 'd' grammar.

    The grammar cannot be tokenized up front: an arc flag is a single
    character, so '01160' is two flags followed by the number 160. Arguments
    are read one at a time, with the caller knowing their type.
    """

    def __init__(self, text):
        self.text = text or ""
        self.pos = 0

    def at_end(self):
        self.skip_separators()
        return self.pos >= len(self.text)

    def skip_separators(self):
        text = self.text
        length = len(text)
        while self.pos < length and text[self.pos] in _PATH_SEPARATORS:
            self.pos += 1

    def peek_command(self):
        self.skip_separators()
        if self.pos >= len(self.text):
            return None
        char = self.text[self.pos]
        return char if char in _PATH_COMMANDS else None

    def read_command(self):
        command = self.peek_command()
        if command is None:
            raise _PathDataError("expected a path command at offset %d" % self.pos)
        self.pos += 1
        return command

    def next_is_number(self):
        self.skip_separators()
        if self.pos >= len(self.text):
            return False
        char = self.text[self.pos]
        return char.isdigit() or char in "+-."

    def read_number(self):
        self.skip_separators()
        match = _NUMBER_RE.match(self.text, self.pos)
        if match is None:
            raise _PathDataError("expected a number at offset %d" % self.pos)
        self.pos = match.end()
        return float(match.group(0))

    def read_flag(self):
        self.skip_separators()
        if self.pos >= len(self.text):
            raise _PathDataError("expected an arc flag at the end of the data")
        char = self.text[self.pos]
        if char == "0":
            self.pos += 1
            return False
        if char == "1":
            self.pos += 1
            return True
        # Tolerate malformed flags such as "0.0" or "2".
        return self.read_number() != 0.0


def _read_pair(scanner, point, relative):
    """One (x, y) argument group, resolved against the current point."""
    x = scanner.read_number()
    y = scanner.read_number()
    if relative:
        return (point[0] + x, point[1] + y)
    return (x, y)


def _resolve_command(scanner, command):
    """Return (command, stop_message) for the next argument group.

    An explicit command letter always wins. Implicit repetition continues
    the previous command, except before any moveto or after a closepath,
    where SVG error processing stops the parse with a warning.
    """
    letter = scanner.peek_command()
    if letter is not None:
        return scanner.read_command(), None
    if command is None:
        return None, "path data does not start with a moveto; the rest is ignored"
    if command in "Zz":
        return None, "unexpected data after closepath; the rest is ignored"
    return command, None


class _PathParser:
    """Command dispatcher for the path 'd' grammar.

    Each handler reads ONE argument group and returns its segments; the
    dispatch loop owns implicit repetition, so every command shares it.
    The parser state (current point, subpath start, reflection controls)
    lives here; handlers mutate it as they read.
    """

    def __init__(self, text):
        self.scanner = _PathScanner(text)
        self.point = (0.0, 0.0)
        self.subpath_start = (0.0, 0.0)
        self.cubic_control = None
        self.quad_control = None
        self.subpaths = []
        self.segments = []
        self.command = None

    def finish(self, closed):
        if self.segments:
            self.subpaths.append((list(self.segments), closed))
            del self.segments[:]

    def close_subpath(self):
        if self.segments and _gap(self.point, self.subpath_start) > 1e-6:
            self.segments.append(CubicSeg.from_line(self.point, self.subpath_start))
        self.finish(True)
        self.point = self.subpath_start
        self.cubic_control = None
        self.quad_control = None

    def parse(self):
        scanner = self.scanner
        try:
            while not scanner.at_end():
                position = scanner.pos
                self.command, stop = _resolve_command(scanner, self.command)
                if stop is not None:
                    _warn(stop)
                    break

                upper = self.command.upper()
                relative = self.command.islower()
                if upper == "Z":
                    self.close_subpath()
                else:
                    handler = _PATH_HANDLERS[upper]
                    if upper == "M":
                        # The first group is the moveto; implicit repetitions
                        # are linetos with the same absoluteness.
                        self.segments.extend(handler(self, relative))
                        handler = _PATH_HANDLERS["L"]
                        self.command = "l" if relative else "L"
                    while scanner.next_is_number():
                        self.segments.extend(handler(self, relative))

                if scanner.pos == position:
                    _warn("path data parser made no progress; the rest is ignored")
                    break

        except _PathDataError as error:
            _warn("invalid path data: %s" % error)

        self.finish(False)
        return self.subpaths


def _path_moveto(parser, relative):
    target = _read_pair(parser.scanner, parser.point, relative)
    parser.finish(False)
    parser.point = target
    parser.subpath_start = target
    parser.cubic_control = None
    parser.quad_control = None
    return []


def _path_lineto(parser, relative):
    start = parser.point
    target = _read_pair(parser.scanner, start, relative)
    parser.point = target
    parser.cubic_control = None
    parser.quad_control = None
    return [CubicSeg.from_line(start, target)]


def _path_horizontal(parser, relative):
    start = parser.point
    x = parser.scanner.read_number()
    if relative:
        x += start[0]
    target = (x, start[1])
    parser.point = target
    parser.cubic_control = None
    parser.quad_control = None
    return [CubicSeg.from_line(start, target)]


def _path_vertical(parser, relative):
    start = parser.point
    y = parser.scanner.read_number()
    if relative:
        y += start[1]
    target = (start[0], y)
    parser.point = target
    parser.cubic_control = None
    parser.quad_control = None
    return [CubicSeg.from_line(start, target)]


def _path_cubic(parser, relative):
    start = parser.point
    scanner = parser.scanner
    control1 = _read_pair(scanner, start, relative)
    control2 = _read_pair(scanner, start, relative)
    target = _read_pair(scanner, start, relative)
    parser.point = target
    parser.cubic_control = control2
    parser.quad_control = None
    return [CubicSeg(start, control1, control2, target)]


def _path_smooth_cubic(parser, relative):
    start = parser.point
    scanner = parser.scanner
    control2 = _read_pair(scanner, start, relative)
    target = _read_pair(scanner, start, relative)
    if parser.cubic_control is None:
        control1 = start
    else:
        control1 = (2.0 * start[0] - parser.cubic_control[0],
                    2.0 * start[1] - parser.cubic_control[1])
    parser.point = target
    parser.cubic_control = control2
    parser.quad_control = None
    return [CubicSeg(start, control1, control2, target)]


def _path_quad(parser, relative):
    start = parser.point
    scanner = parser.scanner
    control = _read_pair(scanner, start, relative)
    target = _read_pair(scanner, start, relative)
    parser.point = target
    parser.quad_control = control
    parser.cubic_control = None
    return [CubicSeg.from_quad(start, control, target)]


def _path_smooth_quad(parser, relative):
    start = parser.point
    target = _read_pair(parser.scanner, start, relative)
    if parser.quad_control is None:
        control = start
    else:
        control = (2.0 * start[0] - parser.quad_control[0],
                   2.0 * start[1] - parser.quad_control[1])
    parser.point = target
    parser.quad_control = control
    parser.cubic_control = None
    return [CubicSeg.from_quad(start, control, target)]


def _path_arc(parser, relative):
    start = parser.point
    scanner = parser.scanner
    radius_x = scanner.read_number()
    radius_y = scanner.read_number()
    rotation = scanner.read_number()
    large_arc = scanner.read_flag()
    sweep = scanner.read_flag()
    target = _read_pair(scanner, start, relative)
    try:
        segments = _arc_to_cubics(start, radius_x, radius_y, rotation,
                                  large_arc, sweep, target)
    except (ZeroDivisionError, ValueError) as error:
        _warn("invalid arc parameters (%s); using a straight line" % error)
        segments = [CubicSeg.from_line(start, target)]
    parser.point = target
    parser.cubic_control = None
    parser.quad_control = None
    return segments


# Z is handled by the dispatch loop itself: it takes no arguments and closes
# the subpath. Every other command reads argument groups through its handler.
_PATH_HANDLERS = {
    "M": _path_moveto,
    "L": _path_lineto,
    "H": _path_horizontal,
    "V": _path_vertical,
    "C": _path_cubic,
    "S": _path_smooth_cubic,
    "Q": _path_quad,
    "T": _path_smooth_quad,
    "A": _path_arc,
}


def _parse_svg_path_d(d_str):
    """Parse the d attribute into [(segments, is_closed), ...].

    Malformed data never raises: parsing stops at the first problem and the
    geometry collected so far is kept, which matches SVG error processing.
    """
    return _PathParser(d_str).parse()


def _parse_path(attrib, svg_w, svg_h):
    return _parse_svg_path_d(attrib.get("d", ""))


def _corner_radii(rx, ry, w, h):
    """Resolve rect corner radii: one given implies the other, both clamped."""
    if rx < 0 and ry < 0:
        rx = ry = 0.0
    elif rx < 0:
        rx = ry
    elif ry < 0:
        ry = rx
    return min(rx, w * 0.5), min(ry, h * 0.5)


def _parse_rect(attrib, svg_w, svg_h):
    x = _parse_length(attrib.get("x"), 0.0, svg_w)
    y = _parse_length(attrib.get("y"), 0.0, svg_h)
    w = _parse_length(attrib.get("width"), 0.0, svg_w)
    h = _parse_length(attrib.get("height"), 0.0, svg_h)
    if w <= 0 or h <= 0:
        return []
    rx = _parse_length(attrib.get("rx"), -1.0, svg_w)
    ry = _parse_length(attrib.get("ry"), -1.0, svg_h)
    rx, ry = _corner_radii(rx, ry, w, h)

    if rx == 0.0 and ry == 0.0:
        pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        segs = [CubicSeg.from_line(pts[i], pts[(i + 1) % 4]) for i in range(4)]
        return [(segs, True)]

    k = 0.552284749831
    kx, ky = rx * k, ry * k
    segs = [
        CubicSeg.from_line((x + rx, y), (x + w - rx, y)),
        CubicSeg((x + w - rx, y), (x + w - rx + kx, y), (x + w, y + ry - ky), (x + w, y + ry)),
        CubicSeg.from_line((x + w, y + ry), (x + w, y + h - ry)),
        CubicSeg((x + w, y + h - ry), (x + w, y + h - ry + ky), (x + w - rx + kx, y + h), (x + w - rx, y + h)),
        CubicSeg.from_line((x + w - rx, y + h), (x + rx, y + h)),
        CubicSeg((x + rx, y + h), (x + rx - kx, y + h), (x, y + h - ry + ky), (x, y + h - ry)),
        CubicSeg.from_line((x, y + h - ry), (x, y + ry)),
        CubicSeg((x, y + ry), (x, y + ry - ky), (x + rx - kx, y), (x + rx, y)),
    ]
    return [(segs, True)]


def _parse_circle(attrib, svg_w, svg_h):
    cx = _parse_length(attrib.get("cx"), 0.0, svg_w)
    cy = _parse_length(attrib.get("cy"), 0.0, svg_h)
    r = _parse_length(attrib.get("r"), 0.0, svg_w)
    if r <= 0:
        return []
    return _ellipse_subpaths(cx, cy, r, r)


def _parse_ellipse(attrib, svg_w, svg_h):
    cx = _parse_length(attrib.get("cx"), 0.0, svg_w)
    cy = _parse_length(attrib.get("cy"), 0.0, svg_h)
    rx = _parse_length(attrib.get("rx"), 0.0, svg_w)
    ry = _parse_length(attrib.get("ry"), 0.0, svg_h)
    if rx <= 0 or ry <= 0:
        return []
    return _ellipse_subpaths(cx, cy, rx, ry)


def _parse_line(attrib, svg_w, svg_h):
    x1 = _parse_length(attrib.get("x1"), 0.0, svg_w)
    y1 = _parse_length(attrib.get("y1"), 0.0, svg_h)
    x2 = _parse_length(attrib.get("x2"), 0.0, svg_w)
    y2 = _parse_length(attrib.get("y2"), 0.0, svg_h)
    return [([CubicSeg.from_line((x1, y1), (x2, y2))], False)]


def _parse_poly(attrib, svg_w, svg_h, is_closed):
    nums = _numbers(attrib.get("points", ""))
    pts = [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
    if len(pts) < 2:
        return []
    segs = [CubicSeg.from_line(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    if is_closed and _gap(pts[-1], pts[0]) > 1e-5:
        segs.append(CubicSeg.from_line(pts[-1], pts[0]))
    return [(segs, is_closed)]


_PRIMITIVE_PARSERS = {
    "path": _parse_path,
    "rect": _parse_rect,
    "circle": _parse_circle,
    "ellipse": _parse_ellipse,
    "line": _parse_line,
    "polyline": partial(_parse_poly, is_closed=False),
    "polygon": partial(_parse_poly, is_closed=True),
}


def _shape_element_to_subpaths(tag_name, attrib, svg_w, svg_h):
    """Convert a shape element into [(segments, is_closed), ...]."""
    parser = _PRIMITIVE_PARSERS.get(tag_name)
    if parser is None:
        return []
    return parser(attrib, svg_w, svg_h)


def _ellipse_subpaths(cx, cy, rx, ry):
    """One closed subpath approximating an ellipse with four cubics.

    A circle is the special case rx == ry, so both primitives share this.
    """
    kx = rx * 0.552284749831
    ky = ry * 0.552284749831
    segs = [
        CubicSeg((cx, cy - ry), (cx + kx, cy - ry), (cx + rx, cy - ky), (cx + rx, cy)),
        CubicSeg((cx + rx, cy), (cx + rx, cy + ky), (cx + kx, cy + ry), (cx, cy + ry)),
        CubicSeg((cx, cy + ry), (cx - kx, cy + ry), (cx - rx, cy + ky), (cx - rx, cy)),
        CubicSeg((cx - rx, cy), (cx - rx, cy - ky), (cx - kx, cy - ry), (cx, cy - ry)),
    ]
    return [(segs, True)]


# ==============================================================================
# 2. GEOMETRY FOR HOLES (XOR) AND STROKE OUTLINES
# ==============================================================================

def _point_in_poly(pt, poly):
    x, y = pt
    inside = False
    n = len(poly)
    if n < 3:
        return False
    p1x, p1y = poly[0]
    for i in range(1, n + 1):
        p2x, p2y = poly[i % n]
        if y > min(p1y, p2y):
            if y <= max(p1y, p2y):
                if x <= max(p1x, p2x):
                    if p1y != p2y:
                        xinters = (y - p1y) * (p2x - p1x) / (p2y - p1y) + p1x
                    if p1x == p2x or x <= xinters:
                        inside = not inside
        p1x, p1y = p2x, p2y
    return inside


def _signed_area(points):
    """Return the signed area of a polygon; the sign encodes the winding."""
    total = 0.0
    count = len(points)
    for index in range(count):
        x1, y1 = points[index]
        x2, y2 = points[(index + 1) % count]
        total += x1 * y2 - x2 * y1
    return total * 0.5


def _contour_depth_winding(polygons, directions, index):
    """How many contours contain this one, and the summed winding."""
    depth = 0
    winding = directions[index]
    for other, candidate in enumerate(polygons):
        if other == index or len(candidate) < 3:
            continue
        if _point_in_poly(polygons[index][0], candidate):
            depth += 1
            winding += directions[other]
    return depth, winding


def _classify_contours(polygons, fill_rule):
    """Return [(is_hole, depth)] for the contours of one compound path.

    The region just inside a contour is painted when the fill rule says so.
    When it is not painted, the contour punches a hole in whatever contains
    it. Nesting depth and winding direction are what the fill rule looks at:
    evenodd counts crossings, nonzero sums winding directions.
    """
    directions = [1 if _signed_area(polygon) > 0.0 else -1 for polygon in polygons]
    classification = []
    for index, polygon in enumerate(polygons):
        if len(polygon) < 3:
            classification.append((False, 0))
            continue
        depth, winding = _contour_depth_winding(polygons, directions, index)
        filled = (depth % 2 == 0) if fill_rule == "evenodd" else (winding != 0)
        classification.append((not filled, depth))
    return classification


def _bounds(points):
    """Return (min x, min y, max x, max y) for a polygon."""
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _bounds_inside(inner, outer):
    """True when the inner bounds lie entirely within the outer bounds."""
    left, bottom, right, top = inner
    x0, y0, x1, y1 = outer
    return left >= x0 and bottom >= y0 and right <= x1 and top <= y1


def _holes_overflow(contours, classification):
    """True when a hole is not contained by the bounds of a painted contour.

    A hole is subtracted with the "minus" blend mode, which goes negative
    outside the contour it subtracts from, so this case is worth a warning.
    """
    painted = []
    holes = []
    for contour, (is_hole, _) in zip(contours, classification):
        if not contour:
            continue
        if is_hole:
            holes.append(_bounds(contour))
        else:
            painted.append(_bounds(contour))
    if not painted:
        return False
    for hole in holes:
        if not any(_bounds_inside(hole, outer) for outer in painted):
            return True
    return False


def _closed_segments(segments):
    """Return the segments with an explicit closing line, for filling."""
    if not segments:
        return []
    first = segments[0].start
    last = segments[-1].end
    if _gap(last, first) > 1e-6:
        return list(segments) + [CubicSeg.from_line(last, first)]
    return list(segments)


def _order_ring(polygons):
    """Return (outer, inner) for the two loops of a closed stroke outline."""
    first, second = polygons[0], polygons[1]
    if abs(_signed_area(first)) >= abs(_signed_area(second)):
        return first, second
    return second, first


# Blend mode that subtracts a shape from what is already composited: "minus"
# in the Nuke merge enum. A hole has to be composited after the contour that
# contains it, which is why contours are emitted from the outermost inward.
_HOLE_BLEND_MODE = 12.0


def _rotate(items, index):
    """Rotate a closed list (points or segments) so it starts at the index."""
    if not items:
        return []
    index = index % len(items)
    return list(items[index:]) + list(items[:index])


def _nearest_index(points, target):
    """Index of the point closest to target, plus the squared distance."""
    best = 0
    best_distance = None
    for index, point in enumerate(points):
        distance = (point[0] - target[0]) ** 2 + (point[1] - target[1]) ** 2
        if best_distance is None or distance < best_distance:
            best, best_distance = index, distance
    return best, best_distance


def _segments_cross(a1, a2, b1, b2):
    """True when the two segments properly cross, touching excluded."""
    def side(origin, first, second):
        return ((first[0] - origin[0]) * (second[1] - origin[1])
                - (first[1] - origin[1]) * (second[0] - origin[0]))

    d1 = side(b1, b2, a1)
    d2 = side(b1, b2, a2)
    d3 = side(a1, a2, b1)
    d4 = side(a1, a2, b2)
    return (((d1 > 0.0) != (d2 > 0.0)) and (d1 != 0.0) and (d2 != 0.0)
            and ((d3 > 0.0) != (d4 > 0.0)) and (d3 != 0.0) and (d4 != 0.0))


def _bridge_is_clear(start, end, obstacles):
    """True when the cut from start to end does not cross any obstacle edge."""
    for polygon in obstacles:
        count = len(polygon)
        if count < 2:
            continue
        for index in range(count):
            if _segments_cross(start, end, polygon[index], polygon[(index + 1) % count]):
                return False
    return True


def _choose_bridge(outer_points, hole_points, obstacles, worth_trying=8):
    """Pick an outer vertex and a hole vertex whose connecting cut is clear.

    A cut that crosses another contour leaves a one pixel sliver of matte
    inside a transparent area, which is the seam that shows up in the Viewer.
    The nearest pairs are tried first, so the usual case stays short.
    """
    outer_order = sorted(range(len(outer_points)),
                         key=lambda index: (outer_points[index][0] - hole_points[0][0]) ** 2
                                           + (outer_points[index][1] - hole_points[0][1]) ** 2)
    for outer_index in outer_order[:worth_trying]:
        source = outer_points[outer_index]
        hole_order = sorted(range(len(hole_points)),
                            key=lambda index: (hole_points[index][0] - source[0]) ** 2
                                              + (hole_points[index][1] - source[1]) ** 2)
        for hole_index in hole_order[:worth_trying * 2]:
            if _bridge_is_clear(source, hole_points[hole_index], obstacles):
                return outer_index, hole_index

    outer_index = outer_order[0]
    source = outer_points[outer_index]
    hole_index = min(range(len(hole_points)),
                     key=lambda index: (hole_points[index][0] - source[0]) ** 2
                                       + (hole_points[index][1] - source[1]) ** 2)
    return outer_index, hole_index


def _prepare_holes(outer, holes, obstacles):
    """Rotate each hole to its bridge vertex and sort by the outer slot."""
    prepared = []
    for hole in holes:
        if len(hole) < 3:
            continue
        slot, best = _choose_bridge(outer, hole, obstacles)
        prepared.append((slot, _rotate(hole, best)))
    prepared.sort(key=lambda item: item[0])
    return prepared


def _hole_traversal(hole, outer_positive):
    """Walk the hole so its winding cancels the outer ring's."""
    if outer_positive == (_signed_area(hole) > 0):
        # Same direction as the outer ring, so flip it to cancel.
        return list(reversed(hole))
    # Already opposite, just close it.
    return list(hole) + [hole[0]]


def _band_contour(outer, holes, obstacles=None):
    """Build one polygon ring that encloses a region with holes cut out.

    The ring follows the outer boundary, then walks each hole backwards, which
    is the usual way to write a polygon with holes as a single contour. The
    reversed winding cancels inside the hole, so the fill rule leaves it empty
    and whatever was painted below shows through.
    """
    if not holes:
        return list(outer)

    if obstacles is None:
        obstacles = [outer] + [hole for hole in holes if len(hole) >= 3]

    outer_positive = _signed_area(outer) > 0
    prepared = _prepare_holes(outer, holes, obstacles)

    ring = []
    index = 0
    for slot in range(len(outer)):
        ring.append(outer[slot])
        while index < len(prepared) and prepared[index][0] == slot:
            _, hole = prepared[index]
            index += 1
            ring.append(hole[0])
            ring.extend(_hole_traversal(hole, outer_positive))

    return _dedupe(ring, 1e-6)


def _reverse_segments(segments):
    """Return the same path walked in the opposite direction."""
    return [CubicSeg(segment.end, segment.control2, segment.control1, segment.start)
            for segment in reversed(segments)]


def _split_cubic(segment, t):
    """Split a cubic segment at t and return both halves."""
    def mix(first, second, amount):
        return (first[0] + (second[0] - first[0]) * amount,
                first[1] + (second[1] - first[1]) * amount)

    p0, p1, p2, p3 = segment.start, segment.control1, segment.control2, segment.end
    a = mix(p0, p1, t)
    b = mix(p1, p2, t)
    c = mix(p2, p3, t)
    d = mix(a, b, t)
    e = mix(b, c, t)
    f = mix(d, e, t)
    return CubicSeg(p0, a, d, f), CubicSeg(f, e, c, p3)


def _subsegment(segment, start_t, end_t):
    """Return the part of a cubic between two parameters."""
    if start_t <= 1e-9 and end_t >= 1.0 - 1e-9:
        return segment
    if start_t <= 1e-9:
        return _split_cubic(segment, end_t)[0]
    if end_t >= 1.0 - 1e-9:
        return _split_cubic(segment, start_t)[1]
    left, right = _split_cubic(segment, start_t)
    return _split_cubic(right, (end_t - start_t) / (1.0 - start_t))[0]


def _closest_on_contour(outer, point):
    """Locate the closest spot on a segment list: (index, t, squared distance)."""
    best = None
    for index, segment in enumerate(outer):
        parameters = [0.0, 1.0]
        if _is_straight(segment):
            # Straight edges get the exact projection, everything else is
            # sampled roughly, which is enough to place a cut.
            a, b = segment.start, segment.end
            dx = b[0] - a[0]
            dy = b[1] - a[1]
            length_squared = dx * dx + dy * dy
            if length_squared > 1e-12:
                t = ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length_squared
                parameters.append(min(1.0, max(0.0, t)))
        else:
            parameters.extend(step / 8.0 for step in range(1, 8))

        for t in parameters:
            spot = segment.point(t)
            distance = (spot[0] - point[0]) ** 2 + (spot[1] - point[1]) ** 2
            if best is None or distance < best[2]:
                best = (index, t, distance)
    return best


def _band_anchor(outer, hole, obstacles):
    """Where the cut leaves the outer contour: (index, t, hole anchor point).

    The closest point on the contour wins, so the cut stays short. When it
    would cross another contour, fall back to a vertex-to-vertex bridge,
    which is guaranteed not to cross.
    """
    candidates = [segment.start for segment in hole]
    best = None
    for candidate in candidates:
        found = _closest_on_contour(outer, candidate)
        if best is None or found[2] < best[2]:
            best = found + (candidate,)
    index, t, _, anchor_hole_point = best

    source = outer[index].point(t)
    if not _bridge_is_clear(source, anchor_hole_point, obstacles):
        index, best_index = _choose_bridge(
            [segment.start for segment in outer], candidates, obstacles)
        t = 0.0
        anchor_hole_point = candidates[best_index]
    return index, t, anchor_hole_point


def _insert_holes(outer, placed):
    """Walk the outer contour, splicing each hole in at its anchor.

    The outer segment is split at the anchor parameter; the cut runs to the
    hole, around it, and back to the same point, so it cancels itself.
    """
    segments = []
    index = 0
    for slot, segment in enumerate(outer):
        cursor = 0.0
        while index < len(placed) and placed[index][0] == slot:
            _, t, hole, flip = placed[index]
            index += 1
            t = min(max(t, 0.0), 1.0)
            if t > cursor + 1e-9:
                segments.append(_subsegment(segment, cursor, t))
                cursor = t
            source = segment.point(t)
            hole_start = hole[0].start
            segments.append(CubicSeg.from_line(source, hole_start))
            segments.extend(_reverse_segments(hole) if flip else hole)
            segments.append(CubicSeg.from_line(hole_start, source))
        if cursor < 1.0 - 1e-9:
            segments.append(_subsegment(segment, cursor, 1.0))
    return segments


def _band_segments(outer, holes, obstacles=None):
    """Build one closed contour with holes, keeping the curve handles.

    Same idea as _band_contour but for segments, so the result stays a Bezier
    shape instead of a polygon. Each hole is a (segments, flip) pair: flip is
    True when the hole runs in the same direction as the outer ring and has to
    be reversed for the windings to cancel.

    The cut to a hole leaves the outer contour at the closest point on it, not
    just at a vertex, and the segment is split there. A short cut stays inside
    the filled band, where it leaves no visible line; a long one can cross
    another hole and show up as a one pixel seam.
    """
    if not holes:
        return list(outer)

    if obstacles is None:
        # NOTE: broken default (points, not polygons), pinned by the unit
        # suite; production always passes explicit obstacles. Fixing it is a
        # separate behaviour change.
        obstacles = [segment.start for segment in outer]

    placed = []
    for hole, flip in holes:
        if len(hole) < 2:
            continue
        index, t, anchor_hole_point = _band_anchor(outer, hole, obstacles)
        best_hole, _ = _nearest_index([segment.start for segment in hole], anchor_hole_point)
        placed.append((index, t, _rotate(hole, best_hole), flip))

    placed.sort(key=lambda item: (item[0], item[1]))
    return _insert_holes(outer, placed)


def _is_straight(segment):
    """True when both handles are degenerate, so the segment is a line."""
    return (math.hypot(segment.control1[0] - segment.start[0],
                       segment.control1[1] - segment.start[1]) < 1e-4
            and math.hypot(segment.control2[0] - segment.end[0],
                           segment.control2[1] - segment.end[1]) < 1e-4)


def _segment_length(segment):
    """Approximate the length of a segment by its control polygon."""
    points = (segment.start, segment.control1, segment.control2, segment.end)
    return sum(math.hypot(second[0] - first[0], second[1] - first[1])
               for first, second in zip(points, points[1:]))


def _sample_subpath_points(segments, is_closed, max_step=8.0,
                           min_steps=4, max_steps=64):
    """Sample segments into a polygon outline.

    The step is in the same units as the segments, so a curve covering many
    pixels gets more points than a small one instead of always using the same
    count. Straight segments only contribute their endpoints.
    """
    pts = []
    for index, segment in enumerate(segments):
        if _is_straight(segment):
            if index == 0:
                pts.append(segment.start)
            pts.append(segment.end)
            continue
        steps = int(_segment_length(segment) / max_step)
        steps = max(min_steps, min(max_steps, steps))
        start_i = 0 if index == 0 else 1
        for step in range(start_i, steps + 1):
            pts.append(segment.point(step / float(steps)))

    clean_pts = _dedupe(pts, 1e-4)

    if is_closed and len(clean_pts) > 2:
        if _gap(clean_pts[0], clean_pts[-1]) < 1e-4:
            clean_pts.pop()
    return clean_pts


def _miter_offset(n1, n2, half_w, linejoin, miter_limit):
    """Offset vector at a vertex: the miter bisector, clamped by the limit.

    Round and bevel joins fall back to the plain half-width, which leaves a
    flat corner (approximation documented in the README).
    """
    bx, by = n1[0] + n2[0], n1[1] + n2[1]
    blen = math.hypot(bx, by)
    if blen < 1e-6:
        bx, by = n2
        scale = half_w
    else:
        bx /= blen
        by /= blen
        dot = bx * n2[0] + by * n2[1]
        scale = half_w / max(dot, 0.1)
        if linejoin != "miter" or abs(scale) > half_w * miter_limit:
            scale = half_w
    return bx * scale, by * scale


def _segment_normals(pts, is_closed):
    """Unit left normal of every edge, plus the edge count."""
    n = len(pts)
    seg_count = n if is_closed else n - 1
    normals = []
    for i in range(seg_count):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length < 1e-6:
            normals.append((0.0, 0.0))
        else:
            normals.append((-dy / length, dx / length))
    return normals, seg_count


def _offset_polyline(pts, half_w, is_closed, linejoin="miter", miter_limit=4.0):
    n = len(pts)
    if n < 2:
        return [], []

    seg_normals, seg_count = _segment_normals(pts, is_closed)

    left_pts, right_pts = [], []
    for i in range(n):
        x, y = pts[i]
        if not is_closed and (i == 0 or i == n - 1):
            # Open ends offset along the single adjacent edge normal.
            nx, ny = seg_normals[0] if i == 0 else seg_normals[-1]
            left_pts.append((x + nx * half_w, y + ny * half_w))
            right_pts.append((x - nx * half_w, y - ny * half_w))
        else:
            n1 = seg_normals[(i - 1) % seg_count]
            n2 = seg_normals[i % seg_count]
            bx, by = _miter_offset(n1, n2, half_w, linejoin, miter_limit)
            left_pts.append((x + bx, y + by))
            right_pts.append((x - bx, y - by))

    return left_pts, right_pts


def _build_stroke_polygons(pts, width, is_closed, linecap="butt", linejoin="miter", miter_limit=4.0):
    half_w = width * 0.5
    left_pts, right_pts = _offset_polyline(pts, half_w, is_closed, linejoin, miter_limit)
    if not left_pts:
        return []

    if is_closed:
        return [left_pts, list(reversed(right_pts))]

    p_start, p_next = pts[0], pts[1]
    dx0, dy0 = p_next[0] - p_start[0], p_next[1] - p_start[1]
    l0 = math.hypot(dx0, dy0) or 1.0
    tx0, ty0 = dx0 / l0, dy0 / l0

    p_end, p_prev = pts[-1], pts[-2]
    dx1, dy1 = p_end[0] - p_prev[0], p_end[1] - p_prev[1]
    l1 = math.hypot(dx1, dy1) or 1.0
    tx1, ty1 = dx1 / l1, dy1 / l1

    start_cap, end_cap = [], []
    if linecap == "square":
        left_pts[0] = (left_pts[0][0] - tx0 * half_w, left_pts[0][1] - ty0 * half_w)
        right_pts[0] = (right_pts[0][0] - tx0 * half_w, right_pts[0][1] - ty0 * half_w)
        left_pts[-1] = (left_pts[-1][0] + tx1 * half_w, left_pts[-1][1] + ty1 * half_w)
        right_pts[-1] = (right_pts[-1][0] + tx1 * half_w, right_pts[-1][1] + ty1 * half_w)
    elif linecap == "round":
        ang_end = math.atan2(left_pts[-1][1] - p_end[1], left_pts[-1][0] - p_end[0])
        for s in range(1, 7):
            a = ang_end - math.pi * (s / 7.0)
            end_cap.append((p_end[0] + math.cos(a) * half_w, p_end[1] + math.sin(a) * half_w))
        ang_start = math.atan2(right_pts[0][1] - p_start[1], right_pts[0][0] - p_start[0])
        for s in range(1, 7):
            a = ang_start - math.pi * (s / 7.0)
            start_cap.append((p_start[0] + math.cos(a) * half_w, p_start[1] + math.sin(a) * half_w))

    return [left_pts + end_cap + list(reversed(right_pts)) + start_cap]


# ==============================================================================
# 3. NUKE CURVE TREE
# ==============================================================================

def _bezier_points(segments, to_nuke):
    """Build closed control points from a closed list of segments.

    The left tangent of a point comes from the second control point of the
    previous segment, which is why the segment list has to be closed.
    """
    points = []
    for index, segment in enumerate(segments):
        center = to_nuke(segment.start[0], segment.start[1])
        right = to_nuke(segment.control1[0], segment.control1[1])
        previous = segments[index - 1]
        left = to_nuke(previous.control2[0], previous.control2[1])
        points.append((
            center,
            (left[0] - center[0], left[1] - center[1]),
            (right[0] - center[0], right[1] - center[1]),
        ))
    return points

def _open_bezier_points(segments, to_nuke):
    """Control points for an open shape: one per segment plus its end."""
    points = []
    for index, segment in enumerate(segments):
        center = to_nuke(segment.start[0], segment.start[1])
        right = to_nuke(segment.control1[0], segment.control1[1])
        if index == 0:
            left = center
        else:
            previous = segments[index - 1]
            left = to_nuke(previous.control2[0], previous.control2[1])
        points.append((
            center,
            (left[0] - center[0], left[1] - center[1]),
            (right[0] - center[0], right[1] - center[1]),
        ))
    last = segments[-1]
    center = to_nuke(last.end[0], last.end[1])
    left = to_nuke(last.control2[0], last.control2[1])
    points.append((
        center,
        (left[0] - center[0], left[1] - center[1]),
        (0.0, 0.0),
    ))
    return points

def _polygon_points(polygon, to_nuke):
    """Build zero tangent control points from a polygon outline."""
    return [(to_nuke(x, y), (0.0, 0.0), (0.0, 0.0)) for x, y in polygon]

def _shape_descriptor(points, name, color_rgb, opacity, blend_mode=0.0,
                     open_width=None):
    return {"kind": "shape", "name": name, "points": points,
            "color": color_rgb, "opacity": opacity, "blend": blend_mode,
            "open_width": open_width}

def _layer_descriptor(name, opacity=1.0):
    return {"kind": "layer", "name": name, "opacity": opacity, "children": []}

# The tree is described first and built afterwards. Nuke's Layer.insert()
# leaves the curve knob in a state where creating another shape segfaults,
# so child order has to come from appending in the right order rather than
# from inserting at the front.
def _materialize(descriptor, parent_layer, curves_knob, open_shapes):
    # Nuke composites the last child of a layer first, while the descriptor
    # children are in paint order from bottom to top, so walk backwards.
    for child in reversed(descriptor["children"]):
        if child["kind"] == "layer":
            layer = rp.Layer(curves_knob)
            layer.name = child["name"]
            if child["opacity"] < 1.0:
                layer.getAttributes().set("opc", child["opacity"])
            _materialize(child, layer, curves_knob, open_shapes)
            parent_layer.append(layer)
            continue

        shape = rp.Shape(curves_knob)
        shape.name = child["name"]
        for center, left, right in child["points"]:
            point = rp.ShapeControlPoint()
            point.center.setPosition(center)
            point.leftTangent.setPosition(left)
            point.rightTangent.setPosition(right)
            shape.append(point)

        attributes = shape.getAttributes()
        attributes.set("opc", child["opacity"])
        # Feather off. A new control point leaves featherCenter at the
        # origin, which is an absolute position rather than an offset, so
        # an enabled feather throws its curve into the corner of the frame.
        attributes.set("fo", 0.0)
        if child["color"] is not None:
            attributes.set("r", child["color"][0])
            attributes.set("g", child["color"][1])
            attributes.set("b", child["color"][2])
        if child["blend"]:
            attributes.set("bm", child["blend"])
        if child["open_width"] is not None:
            open_shapes[shape.name] = child["open_width"]
        parent_layer.append(shape)


# ==============================================================================
# 4. CONVERSION INTO A NUKE ROTO NODE
# ==============================================================================

# Elements the walk skips entirely. Subtrees like defs carry content that
# only <use> references bring into the document.
_SKIPPED_TAGS = frozenset((
    "defs", "style", "title", "desc", "metadata", "clipPath", "mask",
))

# Style properties whose features cannot be converted, with the one message
# each. Checked in order, so the warning order stays stable.
_UNSUPPORTED_STYLE_PROPS = (
    (("clip-path", "mask"),
     "clipping and masking are not supported; shapes are not clipped"),
    (("filter",), "filters are not supported; the effect is omitted"),
)


class _Conversion:
    """State of one SVG walk: styles, ids, viewport, modes, naming, progress.

    Everything the walk and the emit functions need travels in here instead
    of being captured by closures, so they stay module-level and testable.
    """

    def __init__(self, root, viewport, hole_mode, stroke_mode, progress):
        self.viewport = viewport
        self.css_rules = _parse_css_styles(root)
        # Element lookup by id, used to resolve <use href="#...">
        self.id_map = {el.get("id"): el for el in root.iter() if el.get("id")}
        self.hole_mode = hole_mode
        self.stroke_mode = stroke_mode
        self.progress = progress
        self._counter = itertools.count(1)

    def unique_name(self, prefix):
        return "%s_%d" % (prefix, next(self._counter))


def _walk_use(conv, elem, parent_desc, cur_mat, style):
    href = elem.get("href") or elem.get("{http://www.w3.org/1999/xlink}href", "")
    ref_id = href.lstrip("#")
    if ref_id not in conv.id_map:
        return
    ux = _parse_length(elem.get("x"), 0.0, conv.viewport.svg_w)
    uy = _parse_length(elem.get("y"), 0.0, conv.viewport.svg_h)
    use_mat = _mat_mul(cur_mat, (1.0, 0.0, 0.0, 1.0, ux, uy))
    _walk_element(conv, conv.id_map[ref_id], parent_desc, use_mat, style)


def _walk_group(conv, elem, tag_name, parent_desc, cur_mat, style):
    if tag_name == "g":
        group_opacity = _to_float(style.get("opacity", 1.0), 1.0)
        target_desc = _layer_descriptor(
            elem.get("id") or conv.unique_name("Group"), group_opacity)
        parent_desc["children"].append(target_desc)
    else:
        target_desc = parent_desc
    for child in elem:
        _walk_element(conv, child, target_desc, cur_mat, style)


def _emit_shape(conv, elem, tag_name, parent_desc, cur_mat, style):
    """Convert one shape element: bake the transform, emit fill and stroke."""
    viewport = conv.viewport
    raw_subpaths = _shape_element_to_subpaths(
        tag_name, elem.attrib, viewport.svg_w, viewport.svg_h)
    if not raw_subpaths:
        return

    # Apply the accumulated transform to every segment
    subpaths_data = []
    for segments, is_closed in raw_subpaths:
        transformed = [
            CubicSeg(
                _mat_apply(cur_mat, segment.start),
                _mat_apply(cur_mat, segment.control1),
                _mat_apply(cur_mat, segment.control2),
                _mat_apply(cur_mat, segment.end),
            )
            for segment in segments
        ]
        subpaths_data.append({
            "segments": transformed,
            "closed": is_closed,
            "polygon": _sample_subpath_points(transformed, is_closed),
        })

    paint = _paint_values(style, viewport.svg_w, cur_mat)
    base_name = elem.get("id") or conv.unique_name("Path")
    conv.progress.step(base_name)
    children = parent_desc["children"]

    _emit_fill(conv, children, base_name, subpaths_data, style, paint)
    if conv.stroke_mode != "none":
        _emit_stroke(conv, children, base_name, subpaths_data, style, paint)


def _style_flag(style, name):
    """A style property as a stripped string, '' when unset."""
    return (style.get(name) or "").strip()


def _warn_unsupported_style(style):
    for props, message in _UNSUPPORTED_STYLE_PROPS:
        if any(style.get(prop) for prop in props):
            _warn(message)


def _walk_element(conv, elem, parent_desc, parent_mat, parent_style):
    tag_name = _local_tag(elem)
    if tag_name in _SKIPPED_TAGS:
        return

    unsupported = _UNSUPPORTED_TAGS.get(tag_name)
    if unsupported:
        _warn("%s; the element was skipped" % unsupported)
        return

    style = _get_computed_style(elem, parent_style, conv.css_rules)
    # display:none hides the whole subtree, visibility only this element,
    # because a child is allowed to switch it back to visible.
    if _style_flag(style, "display") == "none":
        return
    _warn_unsupported_style(style)

    cur_mat = _mat_mul(parent_mat, _parse_transform(elem.get("transform")))

    if tag_name == "use":
        _walk_use(conv, elem, parent_desc, cur_mat, style)
        return
    if tag_name in ("svg", "g", "a"):
        _walk_group(conv, elem, tag_name, parent_desc, cur_mat, style)
        return

    if _style_flag(style, "visibility") in ("hidden", "collapse"):
        return
    _emit_shape(conv, elem, tag_name, parent_desc, cur_mat, style)


def _enclosing_contour(contours, classification, index, painted, depth):
    """The painted contour one level above a hole, or None."""
    for candidate in painted:
        if (classification[candidate][1] == depth - 1
                and _point_in_poly(contours[index][0], contours[candidate])):
            return candidate
    return None


def _holes_by_parent(contours, classification, base_name):
    """Attach every hole to the painted contour one level above it."""
    painted = [index for index, (is_hole, _) in enumerate(classification)
               if not is_hole]
    holes_by_parent = {}
    for index, (is_hole, depth) in enumerate(classification):
        if not is_hole or len(contours[index]) < 3:
            continue
        parent = _enclosing_contour(contours, classification, index, painted, depth)
        if parent is None:
            _warn("%s: a hole has no enclosing contour and was dropped"
                  % base_name)
        else:
            holes_by_parent.setdefault(parent, []).append(index)
    return painted, holes_by_parent


def _contour_fills(conv, base_name, subpaths_data, contours, classification, paint):
    """One shape per painted region, with its holes walked into it, so a hole
    lets whatever is painted below show through."""
    painted, holes_by_parent = _holes_by_parent(contours, classification, base_name)
    order = sorted(painted, key=lambda item: classification[item][1])
    fills = []
    for position, index in enumerate(order):
        segments = _closed_segments(subpaths_data[index]["segments"])
        outer_positive = _signed_area(contours[index]) > 0
        holes = []
        for hole in holes_by_parent.get(index, []):
            hole_segments = _closed_segments(subpaths_data[hole]["segments"])
            flip = outer_positive == (_signed_area(contours[hole]) > 0)
            holes.append((hole_segments, flip))
        segments = _band_segments(segments, holes, contours)
        if len(segments) < 2:
            continue
        name = base_name if len(order) == 1 else "%s_%d" % (base_name, position + 1)
        fills.append(_shape_descriptor(
            _bezier_points(segments, conv.viewport.to_nuke), name,
            paint["fill_rgb"], paint["fill_opacity"]))
    return fills


def _subtract_fills(conv, base_name, subpaths_data, classification, paint):
    """Each contour is its own shape and a hole subtracts itself from
    everything already composited, so the contours run from the outermost
    one inwards."""
    order = sorted(range(len(subpaths_data)),
                   key=lambda index: classification[index][1])
    fills = []
    for position, index in enumerate(order):
        is_hole = classification[index][0]
        segments = _closed_segments(subpaths_data[index]["segments"])
        if len(segments) < 2:
            continue
        name = base_name if len(order) == 1 else "%s_%d" % (base_name, position + 1)
        fills.append(_shape_descriptor(
            _bezier_points(segments, conv.viewport.to_nuke), name,
            paint["fill_rgb"], paint["fill_opacity"],
            _HOLE_BLEND_MODE if is_hole else 0.0))

    if fills and any(is_hole for is_hole, _ in classification):
        container = _layer_descriptor("%s_Fill" % base_name)
        container["children"].extend(fills)
        return [container]
    return fills


def _emit_fill(conv, children, base_name, subpaths_data, style, paint):
    """Add the fill of one element, honouring the hole mode."""
    if paint["fill_rgb"] is None or paint["fill_opacity"] <= 0.0:
        return
    contours = [entry["polygon"] for entry in subpaths_data]
    fill_rule = (style.get("fill-rule") or "nonzero").strip().lower()
    classification = _classify_contours(contours, fill_rule)

    if _holes_overflow(contours, classification):
        consequence = ("the shape may fill incorrectly"
                       if conv.hole_mode == "contour"
                       else "the matte may go negative around it")
        _warn("%s: a hole is not fully inside its outline, so %s"
              % (base_name, consequence))

    if conv.hole_mode == "contour":
        children.extend(_contour_fills(
            conv, base_name, subpaths_data, contours, classification, paint))
    else:
        children.extend(_subtract_fills(
            conv, base_name, subpaths_data, classification, paint))


def _spline_strokes(conv, base_name, subpaths_data, paint):
    """The centreline straight from the SVG, drawn as an open spline with a
    width. The joins and caps are then Nuke's own, so the stroke options
    from the SVG are ignored."""
    stroke_shapes = []
    for index, entry in enumerate(subpaths_data):
        if not entry["segments"]:
            continue
        stroke_shapes.append(_shape_descriptor(
            _open_bezier_points(entry["segments"], conv.viewport.to_nuke),
            "%s_Stroke_%d" % (base_name, index + 1),
            paint["stroke_rgb"],
            paint["stroke_opacity"],
            open_width=paint["stroke_width"],
        ))
    return stroke_shapes


def _outline_strokes(conv, base_name, subpaths_data, style, paint):
    """Strokes expanded into filled outlines; a closed subpath becomes a ring."""
    linecap = style.get("stroke-linecap", "butt")
    linejoin = style.get("stroke-linejoin", "miter")
    miter_limit = _to_float(style.get("stroke-miterlimit", 4.0), 4.0)
    stroke_shapes = []
    for index, entry in enumerate(subpaths_data):
        polygon = entry["polygon"]
        if len(polygon) < 2:
            continue
        outlines = _build_stroke_polygons(
            polygon, paint["stroke_width"], entry["closed"],
            linecap=linecap, linejoin=linejoin, miter_limit=miter_limit)
        if not outlines:
            continue

        if len(outlines) == 1:
            outline = outlines[0]
        else:
            outer, inner = _order_ring(outlines)
            outline = _band_contour(outer, [inner], [outer, inner])

        stroke_shapes.append(_shape_descriptor(
            _polygon_points(outline, conv.viewport.to_nuke),
            "%s_Stroke_%d" % (base_name, index + 1),
            paint["stroke_rgb"],
            paint["stroke_opacity"],
        ))
    return stroke_shapes


def _emit_stroke(conv, children, base_name, subpaths_data, style, paint):
    """Add the stroke of one element, as an outline or as a spline."""
    if (paint["stroke_rgb"] is None or paint["stroke_width"] <= 0.0
            or paint["stroke_opacity"] <= 0.0):
        return
    dash_array = (style.get("stroke-dasharray") or "none").strip().lower()
    if dash_array not in ("none", ""):
        _warn("dashed strokes are not supported; the stroke is drawn solid")

    if conv.stroke_mode == "spline":
        stroke_shapes = _spline_strokes(conv, base_name, subpaths_data, paint)
    else:
        stroke_shapes = _outline_strokes(conv, base_name, subpaths_data, style, paint)

    if stroke_shapes:
        stroke_desc = _layer_descriptor("%s_Stroke" % base_name)
        stroke_desc["children"].extend(stroke_shapes)
        children.append(stroke_desc)


def _checked_mode(value, allowed, default, label):
    """Validate a mode option, warning and falling back when unknown."""
    if value not in allowed:
        _warn("unknown %s %r; using %r" % (label, value, default))
        return default
    return value


def _target_node(svg_path, node_class, reuse_selection):
    """Reuse the selected Roto, or create a new node labelled with the file."""
    selected = nuke.selectedNodes()
    if (reuse_selection and len(selected) == 1
            and selected[0].Class() in ("Roto", "RotoPaint")):
        return selected[0]
    if node_class not in ("Roto", "RotoPaint"):
        _warn("unknown node class %r; using Roto" % node_class)
        node_class = "Roto"
    node = nuke.createNode(node_class)
    node["label"].setValue("SVG: %s" % os.path.basename(svg_path))
    return node


def svg_to_nuke_roto(svg_path=None, node_class="Roto", fit_mode="none",
                     flip_y=True, reuse_selection=True,
                     hole_mode="subtract", stroke_mode="outline"):
    """Convert an SVG file into a Nuke Roto node and return the node.

    svg_path         file to read, a file dialog is shown when it is omitted
    node_class       "Roto" or "RotoPaint", ignored when reusing a selection
    fit_mode         "none" for one SVG unit per pixel, or "contain", "cover"
                     and "stretch" to map the viewBox onto the node format
    flip_y           mirror the Y axis, which SVG needs because it counts down
    reuse_selection  add shapes to the selected Roto instead of creating one
    stroke_mode      "outline" expands strokes into filled outlines;
                     "spline" keeps the centreline and draws it as an open
                     spline with a width, which is far lighter but leaves the
                     joins and caps to Nuke; "none" drops strokes entirely
    hole_mode        "contour" walks each hole into the contour that contains
                     it, so the hole shows whatever is painted below, which is
                     what an SVG does; "subtract" cuts holes with the minus
                     blend mode instead, which also removes everything
                     composited before them
    """
    if not svg_path:
        svg_path = nuke.getFilename("Select an SVG file", "*.svg")
        if not svg_path:
            return None

    _reset_warnings()
    hole_mode = _checked_mode(hole_mode, ("subtract", "contour"),
                              "subtract", "hole mode")
    stroke_mode = _checked_mode(stroke_mode, ("outline", "spline", "none"),
                                "outline", "stroke mode")
    root = ET.parse(svg_path).getroot()
    viewbox = _viewbox(root)

    node = _target_node(svg_path, node_class, reuse_selection)
    fmt = node.format() if node.format() else nuke.root().format()
    viewport = _Viewport(viewbox, root.get("preserveAspectRatio"),
                         float(fmt.width()), float(fmt.height()),
                         fit_mode, flip_y)

    progress = _Progress("DB SVG2Roto", _count_shape_elements(root))
    conv = _Conversion(root, viewport, hole_mode, stroke_mode, progress)

    root_descriptor = _layer_descriptor(os.path.basename(svg_path))
    root_style = _get_computed_style(root, {}, conv.css_rules)
    try:
        _walk_element(conv, root, root_descriptor, IDENTITY_MATRIX, root_style)
    finally:
        progress.finish()

    curves_knob = node["curves"]
    base_layer = rp.Layer(curves_knob)
    base_layer.name = root_descriptor["name"]
    open_shapes = {}
    _materialize(root_descriptor, base_layer, curves_knob, open_shapes)
    curves_knob.rootLayer.append(base_layer)
    _normalise_feather_curves(curves_knob, open_shapes)
    curves_knob.changed()
    return node


def svg_to_roto():
    """Menu entry point: pick a file, convert it and report problems."""
    try:
        node = svg_to_nuke_roto()
    except Exception as error:
        traceback.print_exc()
        nuke.message("DB SVG2Roto failed:\n\n%s" % error)
        return None

    if node is None:
        return None

    problems = get_warnings()
    if problems:
        nuke.message("DB SVG2Roto finished with %d warning(s):\n\n%s"
                     % (len(problems), "\n".join("- " + item for item in problems)))
    return node


if __name__ == "__main__":
    svg_to_roto()
