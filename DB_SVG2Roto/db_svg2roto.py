import os
import re
import math
import xml.etree.ElementTree as ET
import nuke
import nuke.rotopaint as rp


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


# ==============================================================================
# 1. BUILT-IN SVG PARSER (STANDARD PYTHON ONLY, NO EXTERNAL DEPENDENCIES)
# ==============================================================================

NAMED_COLORS = {
    "black": (0, 0, 0), "white": (255, 255, 255), "red": (255, 0, 0),
    "lime": (0, 255, 0), "blue": (0, 0, 255), "yellow": (255, 255, 0),
    "cyan": (0, 255, 255), "aqua": (0, 255, 255), "magenta": (255, 0, 255),
    "fuchsia": (255, 0, 255), "silver": (192, 192, 192), "gray": (128, 128, 128),
    "grey": (128, 128, 128), "maroon": (128, 0, 0), "olive": (128, 128, 0),
    "green": (0, 128, 0), "purple": (128, 0, 128), "teal": (0, 128, 128),
    "navy": (0, 0, 128), "orange": (255, 165, 0), "pink": (255, 192, 203),
    "brown": (165, 42, 42), "gold": (255, 215, 0), "transparent": (0, 0, 0),
}


def _parse_color(color_str):
    """Return an (r, g, b, a) tuple in 0.0..1.0, or None for 'none'."""
    if not color_str:
        return None
    s = color_str.strip().lower()
    if s in ("none", ""):
        return None
    if s == "transparent":
        return (0.0, 0.0, 0.0, 0.0)
    if s in NAMED_COLORS:
        r, g, b = NAMED_COLORS[s]
        return (r / 255.0, g / 255.0, b / 255.0, 1.0)
    if s.startswith("#"):
        hex_val = s[1:]
        if len(hex_val) == 3:
            r, g, b = [int(c * 2, 16) / 255.0 for c in hex_val]
            return (r, g, b, 1.0)
        elif len(hex_val) == 4:
            r, g, b, a = [int(c * 2, 16) / 255.0 for c in hex_val]
            return (r, g, b, a)
        elif len(hex_val) == 6:
            r = int(hex_val[0:2], 16) / 255.0
            g = int(hex_val[2:4], 16) / 255.0
            b = int(hex_val[4:6], 16) / 255.0
            return (r, g, b, 1.0)
        elif len(hex_val) == 8:
            r = int(hex_val[0:2], 16) / 255.0
            g = int(hex_val[2:4], 16) / 255.0
            b = int(hex_val[4:6], 16) / 255.0
            a = int(hex_val[6:8], 16) / 255.0
            return (r, g, b, a)
    if s.startswith("rgb"):
        nums = [float(x.strip().rstrip("%")) for x in re.findall(r"[-+]?\d*\.?\d+%?", s)]
        if len(nums) >= 3:
            is_pct = "%" in s
            div = 100.0 if is_pct else 255.0
            r, g, b = nums[0] / div, nums[1] / div, nums[2] / div
            a = nums[3] if len(nums) >= 4 else 1.0
            return (r, g, b, a)
    return (0.0, 0.0, 0.0, 1.0)


def _parse_length(val_str, default=0.0, ref_size=100.0):
    """Parse a number with an optional unit (px, pt, mm, cm, in, %)."""
    if val_str is None:
        return default
    s = str(val_str).strip()
    if not s:
        return default
    m = re.match(r"^([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*([a-zA-Z%]*)$", s)
    if not m:
        return default
    num = float(m.group(1))
    unit = m.group(2).lower()
    factors = {
        "": 1.0, "px": 1.0, "pt": 1.333333, "pc": 16.0,
        "mm": 3.779528, "cm": 37.79528, "in": 96.0,
    }
    if unit == "%":
        return (num / 100.0) * ref_size
    return num * factors.get(unit, 1.0)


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


def _parse_transform(tf_str):
    """Parse transform='translate(...) rotate(...) scale(...) matrix(...)'."""
    if not tf_str:
        return IDENTITY_MATRIX
    mat = IDENTITY_MATRIX
    for func, args_str in re.findall(r"([a-zA-Z]+)\s*\(([^)]*)\)", tf_str):
        args = [float(x) for x in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", args_str)]
        if not args:
            continue
        f = func.lower()
        cur = IDENTITY_MATRIX
        if f == "matrix" and len(args) >= 6:
            cur = tuple(args[:6])
        elif f == "translate":
            tx = args[0]
            ty = args[1] if len(args) > 1 else 0.0
            cur = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif f == "scale":
            sx = args[0]
            sy = args[1] if len(args) > 1 else sx
            cur = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif f == "rotate":
            ang = math.radians(args[0])
            cos_a, sin_a = math.cos(ang), math.sin(ang)
            rot = (cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
            if len(args) >= 3:
                cx, cy = args[1], args[2]
                t1 = (1.0, 0.0, 0.0, 1.0, cx, cy)
                t2 = (1.0, 0.0, 0.0, 1.0, -cx, -cy)
                cur = _mat_mul(_mat_mul(t1, rot), t2)
            else:
                cur = rot
        elif f == "skewx":
            cur = (1.0, 0.0, math.tan(math.radians(args[0])), 1.0, 0.0, 0.0)
        elif f == "skewy":
            cur = (1.0, math.tan(math.radians(args[0])), 0.0, 1.0, 0.0, 0.0)
        mat = _mat_mul(mat, cur)
    return mat


def _parse_css_styles(root):
    """Collect simple tag, class and id rules from <style> blocks."""
    css_rules = {}
    for elem in root.iter():
        if elem.tag.split("}")[-1] == "style" and elem.text:
            text = re.sub(r"/\*.*?\*/", "", elem.text, flags=re.S)
            for selectors, body in re.findall(r"([^{]+)\{([^}]+)\}", text):
                props = {}
                for decl in body.split(";"):
                    if ":" in decl:
                        k, v = decl.split(":", 1)
                        props[k.strip()] = v.strip()
                for sel in selectors.split(","):
                    sel = sel.strip()
                    if sel:
                        css_rules.setdefault(sel, {}).update(props)
    return css_rules


def _get_computed_style(elem, parent_style, css_rules):
    """Build the effective style of an element from inheritance and CSS."""
    inherited_keys = {
        "fill", "fill-opacity", "stroke", "stroke-width", "stroke-opacity",
        "stroke-linecap", "stroke-linejoin", "stroke-miterlimit", "visibility", "display"
    }
    style = {k: v for k, v in parent_style.items() if k in inherited_keys}
    style["opacity"] = "1.0"

    tag_name = elem.tag.split("}")[-1]
    if tag_name in css_rules:
        style.update(css_rules[tag_name])

    cls_attr = elem.get("class", "")
    for cls_name in cls_attr.split():
        if "." + cls_name in css_rules:
            style.update(css_rules["." + cls_name])

    elem_id = elem.get("id", "")
    if elem_id and "#" + elem_id in css_rules:
        style.update(css_rules["#" + elem_id])

    for k, v in elem.attrib.items():
        if k != "style":
            style[k] = v

    inline_style = elem.get("style", "")
    if inline_style:
        for decl in inline_style.split(";"):
            if ":" in decl:
                k, v = decl.split(":", 1)
                style[k.strip()] = v.strip()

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
_NUMBER_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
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


def _parse_svg_path_d(d_str):
    """Parse the d attribute into [(segments, is_closed), ...].

    Malformed data never raises: parsing stops at the first problem and the
    geometry collected so far is kept, which matches SVG error processing.
    """
    scanner = _PathScanner(d_str)
    subpaths = []
    segments = []
    point = (0.0, 0.0)
    subpath_start = (0.0, 0.0)
    cubic_control = None
    quad_control = None
    command = None

    def finish(closed):
        if segments:
            subpaths.append((list(segments), closed))
            del segments[:]

    def read_pair(relative):
        x = scanner.read_number()
        y = scanner.read_number()
        if relative:
            return (point[0] + x, point[1] + y)
        return (x, y)

    try:
        while not scanner.at_end():
            position = scanner.pos
            letter = scanner.peek_command()

            if letter is not None:
                command = scanner.read_command()
            elif command is None:
                _warn("path data does not start with a moveto; the rest is ignored")
                break
            elif command in "Zz":
                _warn("unexpected data after closepath; the rest is ignored")
                break
            elif command == "M":
                command = "L"
            elif command == "m":
                command = "l"

            relative = command.islower()
            upper = command.upper()

            if upper == "Z":
                if segments and math.hypot(point[0] - subpath_start[0],
                                           point[1] - subpath_start[1]) > 1e-6:
                    segments.append(CubicSeg.from_line(point, subpath_start))
                finish(True)
                point = subpath_start
                cubic_control = None
                quad_control = None

            elif upper == "M":
                target = read_pair(relative)
                finish(False)
                point = target
                subpath_start = target
                cubic_control = None
                quad_control = None
                while scanner.next_is_number():
                    target = read_pair(relative)
                    segments.append(CubicSeg.from_line(point, target))
                    point = target

            elif upper == "L":
                while scanner.next_is_number():
                    target = read_pair(relative)
                    segments.append(CubicSeg.from_line(point, target))
                    point = target
                cubic_control = None
                quad_control = None

            elif upper == "H":
                while scanner.next_is_number():
                    x = scanner.read_number()
                    if relative:
                        x += point[0]
                    target = (x, point[1])
                    segments.append(CubicSeg.from_line(point, target))
                    point = target
                cubic_control = None
                quad_control = None

            elif upper == "V":
                while scanner.next_is_number():
                    y = scanner.read_number()
                    if relative:
                        y += point[1]
                    target = (point[0], y)
                    segments.append(CubicSeg.from_line(point, target))
                    point = target
                cubic_control = None
                quad_control = None

            elif upper == "C":
                while scanner.next_is_number():
                    control1 = read_pair(relative)
                    control2 = read_pair(relative)
                    target = read_pair(relative)
                    segments.append(CubicSeg(point, control1, control2, target))
                    point = target
                    cubic_control = control2
                    quad_control = None

            elif upper == "S":
                while scanner.next_is_number():
                    control2 = read_pair(relative)
                    target = read_pair(relative)
                    if cubic_control is None:
                        control1 = point
                    else:
                        control1 = (2.0 * point[0] - cubic_control[0],
                                    2.0 * point[1] - cubic_control[1])
                    segments.append(CubicSeg(point, control1, control2, target))
                    point = target
                    cubic_control = control2
                    quad_control = None

            elif upper == "Q":
                while scanner.next_is_number():
                    control = read_pair(relative)
                    target = read_pair(relative)
                    segments.append(CubicSeg.from_quad(point, control, target))
                    point = target
                    quad_control = control
                    cubic_control = None

            elif upper == "T":
                while scanner.next_is_number():
                    target = read_pair(relative)
                    if quad_control is None:
                        control = point
                    else:
                        control = (2.0 * point[0] - quad_control[0],
                                   2.0 * point[1] - quad_control[1])
                    segments.append(CubicSeg.from_quad(point, control, target))
                    point = target
                    quad_control = control
                    cubic_control = None

            elif upper == "A":
                while scanner.next_is_number():
                    radius_x = scanner.read_number()
                    radius_y = scanner.read_number()
                    rotation = scanner.read_number()
                    large_arc = scanner.read_flag()
                    sweep = scanner.read_flag()
                    target = read_pair(relative)
                    try:
                        segments.extend(_arc_to_cubics(
                            point, radius_x, radius_y, rotation,
                            large_arc, sweep, target))
                    except (ZeroDivisionError, ValueError) as error:
                        _warn("invalid arc parameters (%s); using a straight line" % error)
                        segments.append(CubicSeg.from_line(point, target))
                    point = target
                    cubic_control = None
                    quad_control = None

            else:
                _warn("unsupported path command %r; the rest is ignored" % command)
                break

            if scanner.pos == position:
                _warn("path data parser made no progress; the rest is ignored")
                break

    except _PathDataError as error:
        _warn("invalid path data: %s" % error)

    finish(False)
    return subpaths


def _shape_element_to_subpaths(tag_name, attrib, svg_w, svg_h):
    """Convert a primitive (<rect>, <circle>, <ellipse>, <line>, <polyline>, <polygon>) into subpaths."""
    if tag_name == "path":
        return _parse_svg_path_d(attrib.get("d", ""))

    elif tag_name == "rect":
        x = _parse_length(attrib.get("x"), 0.0, svg_w)
        y = _parse_length(attrib.get("y"), 0.0, svg_h)
        w = _parse_length(attrib.get("width"), 0.0, svg_w)
        h = _parse_length(attrib.get("height"), 0.0, svg_h)
        if w <= 0 or h <= 0:
            return []
        rx = _parse_length(attrib.get("rx"), -1.0, svg_w)
        ry = _parse_length(attrib.get("ry"), -1.0, svg_h)
        if rx < 0 and ry < 0:
            rx = ry = 0.0
        elif rx < 0:
            rx = ry
        elif ry < 0:
            ry = rx
        rx = min(rx, w * 0.5)
        ry = min(ry, h * 0.5)

        if rx == 0.0 and ry == 0.0:
            pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
            segs = [CubicSeg.from_line(pts[i], pts[(i + 1) % 4]) for i in range(4)]
            return [(segs, True)]
        else:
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

    elif tag_name == "circle":
        cx = _parse_length(attrib.get("cx"), 0.0, svg_w)
        cy = _parse_length(attrib.get("cy"), 0.0, svg_h)
        r = _parse_length(attrib.get("r"), 0.0, svg_w)
        if r <= 0:
            return []
        k = r * 0.552284749831
        segs = [
            CubicSeg((cx, cy - r), (cx + k, cy - r), (cx + r, cy - k), (cx + r, cy)),
            CubicSeg((cx + r, cy), (cx + r, cy + k), (cx + k, cy + r), (cx, cy + r)),
            CubicSeg((cx, cy + r), (cx - k, cy + r), (cx - r, cy + k), (cx - r, cy)),
            CubicSeg((cx - r, cy), (cx - r, cy - k), (cx - k, cy - r), (cx, cy - r)),
        ]
        return [(segs, True)]

    elif tag_name == "ellipse":
        cx = _parse_length(attrib.get("cx"), 0.0, svg_w)
        cy = _parse_length(attrib.get("cy"), 0.0, svg_h)
        rx = _parse_length(attrib.get("rx"), 0.0, svg_w)
        ry = _parse_length(attrib.get("ry"), 0.0, svg_h)
        if rx <= 0 or ry <= 0:
            return []
        kx = rx * 0.552284749831
        ky = ry * 0.552284749831
        segs = [
            CubicSeg((cx, cy - ry), (cx + kx, cy - ry), (cx + rx, cy - ky), (cx + rx, cy)),
            CubicSeg((cx + rx, cy), (cx + rx, cy + ky), (cx + kx, cy + ry), (cx, cy + ry)),
            CubicSeg((cx, cy + ry), (cx - kx, cy + ry), (cx - rx, cy + ky), (cx - rx, cy)),
            CubicSeg((cx - rx, cy), (cx - rx, cy - ky), (cx - kx, cy - ry), (cx, cy - ry)),
        ]
        return [(segs, True)]

    elif tag_name == "line":
        x1 = _parse_length(attrib.get("x1"), 0.0, svg_w)
        y1 = _parse_length(attrib.get("y1"), 0.0, svg_h)
        x2 = _parse_length(attrib.get("x2"), 0.0, svg_w)
        y2 = _parse_length(attrib.get("y2"), 0.0, svg_h)
        return [([CubicSeg.from_line((x1, y1), (x2, y2))], False)]

    elif tag_name in ("polyline", "polygon"):
        nums = [float(x) for x in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", attrib.get("points", ""))]
        pts = [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
        if len(pts) < 2:
            return []
        is_closed = (tag_name == "polygon")
        segs = [CubicSeg.from_line(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        if is_closed and math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]) > 1e-5:
            segs.append(CubicSeg.from_line(pts[-1], pts[0]))
        return [(segs, is_closed)]

    return []


# ==============================================================================
# 2. GEOMETRY FOR HOLES (XOR) AND STROKE OUTLINES
# ==============================================================================

# Shape blending mode that punches a hole: "minus" (A - B) in the Nuke merge
# enum. The order shapes are appended in matters just as much as the mode does,
# because Nuke composites elements from the last one in the list to the first.
_HOLE_BLEND_MODE = 12.0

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
        depth = 0
        winding = directions[index]
        for other, candidate in enumerate(polygons):
            if other == index or len(candidate) < 3:
                continue
            if _point_in_poly(polygon[0], candidate):
                depth += 1
                winding += directions[other]
        filled = (depth % 2 == 0) if fill_rule == "evenodd" else (winding != 0)
        classification.append((not filled, depth))
    return classification


def _bounds(points):
    """Return (min x, min y, max x, max y) for a polygon."""
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _holes_overflow(contours, classification):
    """True when a hole is not contained by the bounds of a painted contour.

    A hole is subtracted with the "minus" blend mode, which goes negative
    outside the contour it subtracts from, so this case is worth a warning.
    """
    painted = [_bounds(contour) for contour, (is_hole, _) in zip(contours, classification)
               if not is_hole and contour]
    if not painted:
        return False
    for contour, (is_hole, _) in zip(contours, classification):
        if not is_hole or not contour:
            continue
        left, bottom, right, top = _bounds(contour)
        if not any(left >= x0 and bottom >= y0 and right <= x1 and top <= y1
                   for x0, y0, x1, y1 in painted):
            return True
    return False


def _closed_segments(segments):
    """Return the segments with an explicit closing line, for filling."""
    if not segments:
        return []
    first = segments[0].start
    last = segments[-1].end
    if math.hypot(last[0] - first[0], last[1] - first[1]) > 1e-6:
        return list(segments) + [CubicSeg.from_line(last, first)]
    return list(segments)


def _order_ring(polygons):
    """Return (outer, inner) for the two loops of a closed stroke outline."""
    first, second = polygons[0], polygons[1]
    if abs(_signed_area(first)) >= abs(_signed_area(second)):
        return first, second
    return second, first


def _sample_subpath_points(segments, is_closed, steps_per_curve=12):
    pts = []
    for idx, seg in enumerate(segments):
        is_straight = (
            math.hypot(seg.control1[0] - seg.start[0], seg.control1[1] - seg.start[1]) < 1e-4 and
            math.hypot(seg.control2[0] - seg.end[0], seg.control2[1] - seg.end[1]) < 1e-4
        )
        if is_straight:
            if idx == 0:
                pts.append(seg.start)
            pts.append(seg.end)
        else:
            start_i = 0 if idx == 0 else 1
            for s in range(start_i, steps_per_curve + 1):
                pts.append(seg.point(s / float(steps_per_curve)))

    clean_pts = []
    for p in pts:
        if not clean_pts or math.hypot(p[0] - clean_pts[-1][0], p[1] - clean_pts[-1][1]) > 1e-4:
            clean_pts.append(p)

    if is_closed and len(clean_pts) > 2:
        if math.hypot(clean_pts[0][0] - clean_pts[-1][0], clean_pts[0][1] - clean_pts[-1][1]) < 1e-4:
            clean_pts.pop()
    return clean_pts


def _offset_polyline(pts, half_w, is_closed, linejoin="miter", miter_limit=4.0):
    n = len(pts)
    if n < 2:
        return [], []

    seg_normals = []
    seg_count = n if is_closed else n - 1
    for i in range(seg_count):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length < 1e-6:
            seg_normals.append((0.0, 0.0))
        else:
            seg_normals.append((-dy / length, dx / length))

    left_pts, right_pts = [], []
    for i in range(n):
        x, y = pts[i]
        if not is_closed and i == 0:
            nx, ny = seg_normals[0]
            left_pts.append((x + nx * half_w, y + ny * half_w))
            right_pts.append((x - nx * half_w, y - ny * half_w))
        elif not is_closed and i == n - 1:
            nx, ny = seg_normals[-1]
            left_pts.append((x + nx * half_w, y + ny * half_w))
            right_pts.append((x - nx * half_w, y - ny * half_w))
        else:
            n1 = seg_normals[(i - 1) % seg_count]
            n2 = seg_normals[i % seg_count]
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
            left_pts.append((x + bx * scale, y + by * scale))
            right_pts.append((x - bx * scale, y - by * scale))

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
# 3. CONVERSION INTO A NUKE ROTO NODE
# ==============================================================================

def svg_to_nuke_roto(svg_path=None, fit_mode="contain", flip_y=True, expand_strokes=True):
    """
    Standalone SVG -> Nuke Roto converter (no external libraries).
    """
    if not svg_path:
        svg_path = nuke.getFilename("Select an SVG file", "*.svg")
        if not svg_path:
            return

    _reset_warnings()
    tree = ET.parse(svg_path)
    root = tree.getroot()
    css_rules = _parse_css_styles(root)

    # Determine the viewBox and canvas size
    vb_str = root.get("viewBox") or root.get("viewbox")
    if vb_str:
        vb_nums = [float(x) for x in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", vb_str)]
        svg_x, svg_y, svg_w, svg_h = vb_nums[:4]
    else:
        svg_x, svg_y = 0.0, 0.0
        svg_w = _parse_length(root.get("width"), 1920.0, 1920.0)
        svg_h = _parse_length(root.get("height"), 1080.0, 1080.0)

    if root.get("width") and not vb_str:
        svg_w = _parse_length(root.get("width"), svg_w, svg_w)
    if root.get("height") and not vb_str:
        svg_h = _parse_length(root.get("height"), svg_h, svg_h)

    selected = nuke.selectedNodes()
    if selected and selected[0].Class() in ("Roto", "RotoPaint"):
        node = selected[0]
    else:
        node = nuke.createNode("Roto")

    fmt = node.format() if node.format() else nuke.root().format()
    target_w = float(fmt.width())
    target_h = float(fmt.height())

    if fit_mode == "contain":
        scale_x = scale_y = min(target_w / svg_w, target_h / svg_h)
        offset_x = (target_w - svg_w * scale_x) * 0.5
        offset_y = (target_h - svg_h * scale_y) * 0.5
    elif fit_mode == "stretch":
        scale_x = target_w / svg_w
        scale_y = target_h / svg_h
        offset_x, offset_y = 0.0, 0.0
    else:
        scale_x = scale_y = 1.0
        offset_x, offset_y = 0.0, 0.0

    def to_nuke_xy(x, y):
        nx = float(x) - svg_x
        ny = float(y) - svg_y
        if flip_y:
            ny = svg_h - ny
        return (nx * scale_x + offset_x, ny * scale_y + offset_y)

    curves_knob = node["curves"]
    root_layer = curves_knob.rootLayer

    base_layer = rp.Layer(curves_knob)
    base_layer.name = os.path.basename(svg_path)
    root_layer.append(base_layer)

    counter = [1]

    def unique_name(prefix):
        name = "%s_%d" % (prefix, counter[0])
        counter[0] += 1
        return name

    def make_shape(points, name, color_rgb, opacity, blend_mode=0.0):
        """Create a closed shape from [(center, left tangent, right tangent)]."""
        shape = rp.Shape(curves_knob)
        shape.name = name
        for center, left, right in points:
            point = rp.ShapeControlPoint()
            point.center.setPosition(center)
            point.leftTangent.setPosition(left)
            point.rightTangent.setPosition(right)
            shape.append(point)
        attributes = shape.getAttributes()
        attributes.set("opc", opacity)
        if color_rgb is not None:
            attributes.set("r", color_rgb[0])
            attributes.set("g", color_rgb[1])
            attributes.set("b", color_rgb[2])
        if blend_mode:
            attributes.set("bm", blend_mode)
        return shape

    def bezier_points(segments):
        """Build closed control points from a closed list of segments.

        The left tangent of a point comes from the second control point of the
        previous segment, which is why the segment list has to be closed.
        """
        points = []
        for index, segment in enumerate(segments):
            center = to_nuke_xy(segment.start[0], segment.start[1])
            right = to_nuke_xy(segment.control1[0], segment.control1[1])
            previous = segments[index - 1]
            left = to_nuke_xy(previous.control2[0], previous.control2[1])
            points.append((
                center,
                (left[0] - center[0], left[1] - center[1]),
                (right[0] - center[0], right[1] - center[1]),
            ))
        return points

    def polygon_points(polygon):
        """Build zero tangent control points from a polygon outline."""
        return [(to_nuke_xy(x, y), (0.0, 0.0), (0.0, 0.0)) for x, y in polygon]

    # Element lookup by id, used to resolve <use href="#...">
    id_map = {el.get("id"): el for el in root.iter() if el.get("id")}

    def walk_element(elem, parent_layer, parent_mat, parent_style):
        tag_name = elem.tag.split("}")[-1]
        if tag_name in ("defs", "style", "title", "desc", "metadata", "clipPath", "mask"):
            return

        style = _get_computed_style(elem, parent_style, css_rules)
        if style.get("visibility") == "hidden" or style.get("display") == "none":
            return

        local_mat = _parse_transform(elem.get("transform"))
        cur_mat = _mat_mul(parent_mat, local_mat)

        if tag_name == "use":
            href = elem.get("href") or elem.get("{http://www.w3.org/1999/xlink}href", "")
            ref_id = href.lstrip("#")
            if ref_id in id_map:
                ux = _parse_length(elem.get("x"), 0.0, svg_w)
                uy = _parse_length(elem.get("y"), 0.0, svg_h)
                use_mat = _mat_mul(cur_mat, (1.0, 0.0, 0.0, 1.0, ux, uy))
                walk_element(id_map[ref_id], parent_layer, use_mat, style)
            return

        if tag_name in ("svg", "g", "a"):
            if tag_name == "g":
                target_layer = rp.Layer(curves_knob)
                target_layer.name = elem.get("id") or unique_name("Group")
                try:
                    group_opacity = float(style.get("opacity", 1.0))
                    if group_opacity < 1.0:
                        target_layer.getAttributes().set("opc", group_opacity)
                except ValueError:
                    pass
                parent_layer.append(target_layer)
            else:
                target_layer = parent_layer

            for child in elem:
                walk_element(child, target_layer, cur_mat, style)
            return

        raw_subpaths = _shape_element_to_subpaths(tag_name, elem.attrib, svg_w, svg_h)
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

        try:
            base_op = float(style.get("opacity", 1.0))
        except ValueError:
            base_op = 1.0

        # SVG fills with black when no fill is specified
        fill_raw = style.get("fill", "black")
        fill_rgba = _parse_color(fill_raw)
        has_fill = fill_rgba is not None
        try:
            fill_op = float(style.get("fill-opacity", 1.0))
        except ValueError:
            fill_op = 1.0

        fill_rgb = fill_rgba[:3] if has_fill else None
        final_fill_op = base_op * fill_op * (fill_rgba[3] if has_fill else 0.0)

        stroke_raw = style.get("stroke", "none")
        stroke_rgba = _parse_color(stroke_raw)
        has_stroke = stroke_rgba is not None
        stroke_w_raw = _parse_length(style.get("stroke-width"), 1.0 if has_stroke else 0.0, svg_w)
        stroke_w = stroke_w_raw * _mat_scale_avg(cur_mat)
        try:
            stroke_op = float(style.get("stroke-opacity", 1.0))
        except ValueError:
            stroke_op = 1.0

        stroke_rgb = stroke_rgba[:3] if has_stroke else None
        final_stroke_op = base_op * stroke_op * (stroke_rgba[3] if has_stroke else 0.0)

        base_name = elem.get("id") or unique_name("Path")

        # 1. Fill
        if has_fill and final_fill_op > 0.0:
            contours = [entry["polygon"] for entry in subpaths_data]
            fill_rule = (style.get("fill-rule") or "nonzero").strip().lower()
            classification = _classify_contours(contours, fill_rule)

            if _holes_overflow(contours, classification):
                _warn("%s: a hole is not fully inside its outline, so the matte "
                      "may go negative around it" % base_name)

            if any(is_hole for is_hole, _ in classification):
                container = rp.Layer(curves_knob)
                container.name = "%s_Fill" % base_name
                parent_layer.append(container)
            else:
                container = parent_layer

            # Nuke composites from the last element in the list to the first,
            # so the outermost contour has to be appended last for a hole to
            # subtract from it rather than the other way round.
            order = sorted(range(len(subpaths_data)),
                           key=lambda index: -classification[index][1])
            for index in order:
                is_hole = classification[index][0]
                segments = _closed_segments(subpaths_data[index]["segments"])
                if len(segments) < 2:
                    continue
                name = base_name if len(subpaths_data) == 1 else "%s_%d" % (base_name, index + 1)
                container.append(make_shape(
                    bezier_points(segments),
                    name,
                    fill_rgb,
                    final_fill_op,
                    _HOLE_BLEND_MODE if is_hole else 0.0,
                ))

        # 2. Outline stroke
        if expand_strokes and has_stroke and stroke_w > 0.0 and final_stroke_op > 0.0:
            linecap = style.get("stroke-linecap", "butt")
            linejoin = style.get("stroke-linejoin", "miter")
            try:
                miter_limit = float(style.get("stroke-miterlimit", 4.0))
            except ValueError:
                miter_limit = 4.0

            stroke_container = rp.Layer(curves_knob)
            stroke_container.name = "%s_Stroke" % base_name
            parent_layer.append(stroke_container)

            for index, entry in enumerate(subpaths_data):
                polygon = entry["polygon"]
                if len(polygon) < 2:
                    continue
                outlines = _build_stroke_polygons(
                    polygon, stroke_w, entry["closed"],
                    linecap=linecap, linejoin=linejoin, miter_limit=miter_limit)
                if not outlines:
                    continue

                if len(outlines) == 1:
                    stroke_container.append(make_shape(
                        polygon_points(outlines[0]),
                        "%s_Stroke_%d" % (base_name, index + 1),
                        stroke_rgb, final_stroke_op))
                    continue

                outer, inner = _order_ring(outlines)
                ring_layer = rp.Layer(curves_knob)
                ring_layer.name = "%s_Ring_%d" % (base_name, index + 1)
                stroke_container.append(ring_layer)
                # The inner loop goes in first so it is composited last and
                # punches the ring out of the outer loop.
                ring_layer.append(make_shape(
                    polygon_points(inner),
                    "%s_Inner_%d" % (base_name, index + 1),
                    stroke_rgb, final_stroke_op, _HOLE_BLEND_MODE))
                ring_layer.append(make_shape(
                    polygon_points(outer),
                    "%s_Outer_%d" % (base_name, index + 1),
                    stroke_rgb, final_stroke_op))

    root_style = _get_computed_style(root, {}, css_rules)
    walk_element(root, base_layer, IDENTITY_MATRIX, root_style)
    curves_knob.changed()


if __name__ == "__main__":
    svg_to_nuke_roto(fit_mode="contain", expand_strokes=True)
