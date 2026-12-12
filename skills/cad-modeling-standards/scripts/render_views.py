"""Render STL parts in common assembly coordinates to four-view, dual-isometric, or exploded PNGs."""
import argparse
import json
from math import cos, isfinite, radians, sin
from pathlib import Path
import re
import sys

PALETTE = ("#587991", "#a2adb7", "#af7957", "#a09485",
           "#497977", "#97646a", "#7b845f", "#776780")

# Stepped industrial semantic palette: preserves clear role grouping while distinguishing adjacent parts.
SEMANTIC_PALETTE = {
    "structure": ("Structure", ("#3B4252", "#D0D7DE", "#4E6E8E", "#64748B", "#94A3B8")),
    "end_effector": ("End effector", ("#1F8A70", "#D97736", "#2A9D8F")),
    "crank": ("Crank / linkage", ("#D97736", "#E09F3E", "#C86D3B")),
    "drive": ("Drive", ("#262A32",)),
    "hardware": ("Hardware", ("#B8C2CC",)),
}

# Representative swatch used when roles are grouped in a clean summary legend.
SEMANTIC_LEGEND_SWATCH = {
    "structure": "#4E6E8E",
    "end_effector": "#1F8A70",
    "crank": "#D97736",
    "drive": "#262A32",
    "hardware": "#B8C2CC",
}

ROLE_KEYWORDS = (
    ("structure", {"frame", "bracket", "mount", "seat", "housing", "holder", "fork", "deck", "support", "cover", "cap"}),
    ("hardware", {"metal", "hardware", "fastener", "fasteners", "screw", "screws", "bolt", "bolts",
                  "nut", "nuts", "bearing", "bearings", "shaft", "horn", "washer", "washers",
                  "shim", "spacer", "pivot", "pin", "pins", "rod", "follower", "bushing", "coupler", "spline"}),
    ("drive", {"drive", "servo", "servomotor", "motor", "stepper", "actuator", "mg996r", "sg90", "mg90s", "sts3215", "nema17"}),
    ("crank", {"crank", "linkage", "pinion", "rack", "gear"}),
    ("end_effector", {"effector", "gripper", "jaw", "finger", "claw"}),
)

ANCHOR_KEYWORDS = {"base", "housing", "frame", "chassis", "pedestal"}
SYMMETRIC_SUFFIX_RE = re.compile(r"_(?:left|right|l|r)$")


def part_role(path):
    words = set(re.findall(r"[a-z0-9]+", path.stem.casefold()))
    # An enclosing or supporting feature takes precedence over its mating part.
    return next((role for role, keywords in ROLE_KEYWORDS if words & keywords), "structure")


def symmetric_group_key(path):
    """Return a shared key for symmetric left/right part pairs (stripping optional numeric prefix & side suffix)."""
    stem = path.stem.casefold()
    stripped = SYMMETRIC_SUFFIX_RE.sub("", stem)
    if stripped == stem:
        return None
    return re.sub(r"^\d+_", "", stripped)


def part_style(paths, palette_mode, clean=False, *, numbered=False):
    roles = []
    if palette_mode == "semantic":
        roles = [part_role(path) for path in paths]
        role_counts = {}
        symmetric_colors = {}
        colors = []
        for path, role in zip(paths, roles):
            steps = SEMANTIC_PALETTE[role][1]
            sym_key = symmetric_group_key(path)
            if sym_key is not None and (role, sym_key) in symmetric_colors:
                color = symmetric_colors[(role, sym_key)]
            else:
                idx = role_counts.get(role, 0)
                color = steps[idx % len(steps)]
                role_counts[role] = idx + 1
                if sym_key is not None:
                    symmetric_colors[(role, sym_key)] = color
            colors.append(color)
    else:
        colors = [PALETTE[i % len(PALETTE)] for i in range(len(paths))]

    if numbered:
        legend = [(f"{i}: {path.stem}", color) for i, (path, color) in enumerate(zip(paths, colors), 1)]
    elif roles and (clean or len(paths) > 12):
        present = set(roles)
        legend = [(title, SEMANTIC_LEGEND_SWATCH[role])
                  for role, (title, _) in SEMANTIC_PALETTE.items() if role in present]
    else:
        legend = [(f"{i}: {path.name}", color) for i, (path, color) in enumerate(zip(paths, colors), 1)]
    return colors, legend


def legend_columns(legend, clean=False, fig_width=11.0):
    if not legend:
        return 1
    max_label = max(len(label) for label, _ in legend)
    capacity = int(round(fig_width * 10.0))
    max_by_width = max(1, capacity // max(max_label + 6, 1))
    cap = 5 if (clean or fig_width >= 13.0) else 4
    return min(cap, len(legend), max_by_width)


def parse_section(value):
    axis, separator, offset = value.strip().lower().partition("=")
    negative = axis.startswith("-")
    name = axis[1:] if negative else axis
    try:
        if separator and name in ("x", "y", "z"):
            level = float(offset)
            if isfinite(level):
                return "xyz".index(name), level, negative
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected AXIS=VALUE or -AXIS=VALUE with x, y or z and a finite value")


def positive_float(value):
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a positive number") from None
    if not isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("expected a finite positive number")
    return number


def camera_basis(az_deg, el_deg):
    """Build a right-handed (right, up, toward_camera) basis where az=0 looks from -Y (Front) and +Z is world up."""
    import numpy as np

    az = radians(az_deg)
    el = radians(el_deg)
    toward_camera = np.array([sin(az) * cos(el), -cos(az) * cos(el), sin(el)], dtype=float)
    toward_camera /= np.linalg.norm(toward_camera)
    world_up = np.array([0.0, 0.0, 1.0])
    right = np.cross(world_up, toward_camera)
    norm_r = np.linalg.norm(right)
    if norm_r < 1e-9:
        right = np.array([1.0, 0.0, 0.0])
    else:
        right /= norm_r
    up = np.cross(toward_camera, right)
    up /= np.linalg.norm(up)
    return right, up, toward_camera


def shade_faces(visible_colors, visible_normals, right, up, toward_camera):
    """Dual-light hemisphere shading (studio key + cool bottom/side fill + subtle Blinn-Phong specular)."""
    import numpy as np

    key_dir = 0.38 * right + 0.56 * up + 0.74 * toward_camera
    key_dir /= np.linalg.norm(key_dir)
    fill_dir = -0.45 * right - 0.55 * up + 0.70 * toward_camera
    fill_dir /= np.linalg.norm(fill_dir)
    half_vec = key_dir + toward_camera
    half_vec /= np.linalg.norm(half_vec)

    ndotl_key = np.clip(visible_normals @ key_dir, 0.0, 1.0)
    ndotl_fill = np.clip(visible_normals @ fill_dir, 0.0, 1.0)
    hemi = 0.5 + 0.5 * (visible_normals @ up)

    ambient = 0.34 + 0.08 * hemi
    key_term = 0.50 * ndotl_key
    cool_fill = np.array([0.88, 0.94, 1.04]) * (0.18 * ndotl_fill)[:, None]
    spec = (np.clip(visible_normals @ half_vec, 0.0, 1.0) ** 28) * 0.16

    lit = visible_colors * ((ambient + key_term)[:, None] + cool_fill) + spec[:, None]
    return np.clip(lit, 0.0, 1.0)


def orthogonal_path(start, end):
    """Build an axis-aligned polyline from start to end without diagonal shortcuts."""
    import numpy as np

    pts = [np.asarray(start, dtype=float)]
    cur = pts[0].copy()
    delta = np.asarray(end, dtype=float) - cur
    # Order steps Z -> X -> Y for clean vertical lift then lateral separation.
    for axis in (2, 0, 1):
        if abs(delta[axis]) > 1e-6:
            cur = cur.copy()
            cur[axis] += delta[axis]
            pts.append(cur)
    return pts


def resolve_explode_plan(parts, plan_path):
    """Resolve hierarchical per-part offsets and orthogonal trace paths from an explode plan JSON."""
    import numpy as np

    path = Path(plan_path)
    if not path.is_file():
        raise ValueError(f"explode plan not found: {plan_path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"invalid explode plan JSON: {exc}") from None

    view_cfg = raw.get("view", {}) if isinstance(raw, dict) else {}
    raw_parts = raw.get("parts", raw) if isinstance(raw, dict) else raw
    spec_by_key = {}
    if isinstance(raw_parts, dict):
        for name, cfg in raw_parts.items():
            if not isinstance(cfg, dict):
                raise ValueError(f"explode plan entry for {name!r} must be a JSON object")
            spec_by_key[str(name).casefold()] = cfg
    elif isinstance(raw_parts, list):
        for item in raw_parts:
            if not isinstance(item, dict) or "part" not in item:
                raise ValueError("explode plan list items must be objects with a 'part' key")
            spec_by_key[str(item["part"]).casefold()] = item
    else:
        raise ValueError("explode plan must be a JSON object or list")

    # Map every input part by both filename and stem (case-insensitive).
    lookup = {}
    stems = []
    for idx, (p, _) in enumerate(parts):
        stems.append(p.stem)
        lookup[p.name.casefold()] = idx
        lookup[p.stem.casefold()] = idx

    local_offsets = [np.zeros(3, dtype=float) for _ in parts]
    parents = [None for _ in parts]
    traces_enabled = [True for _ in parts]

    for idx, (p, _) in enumerate(parts):
        cfg = spec_by_key.get(p.name.casefold()) or spec_by_key.get(p.stem.casefold())
        if cfg is None:
            continue
        off = cfg.get("offset_mm", [0.0, 0.0, 0.0])
        if not isinstance(off, (list, tuple)) or len(off) != 3 or not all(isfinite(float(v)) for v in off):
            raise ValueError(f"invalid offset_mm for {p.name}: expected 3 finite numbers")
        local_offsets[idx] = np.array([float(v) for v in off], dtype=float)
        traces_enabled[idx] = bool(cfg.get("trace", True))
        parent_ref = cfg.get("parent")
        if parent_ref is not None:
            pkey = str(parent_ref).casefold()
            if pkey not in lookup:
                raise ValueError(f"explode plan parent {parent_ref!r} for {p.name} not found in input STLs")
            parents[idx] = lookup[pkey]

    # Resolve cumulative parent-child offsets with cycle detection.
    total_offsets = [None for _ in parts]

    def resolve_index(i, visiting):
        if total_offsets[i] is not None:
            return total_offsets[i]
        if i in visiting:
            raise ValueError(f"cyclic parent reference in explode plan involving {stems[i]!r}")
        visiting.add(i)
        parent_idx = parents[i]
        base = resolve_index(parent_idx, visiting) if parent_idx is not None else np.zeros(3, dtype=float)
        total_offsets[i] = base + local_offsets[i]
        visiting.remove(i)
        return total_offsets[i]

    for i in range(len(parts)):
        resolve_index(i, set())

    trace_polylines = []
    for i, (_, faces) in enumerate(parts):
        if not traces_enabled[i] or np.linalg.norm(local_offsets[i]) <= 1e-6:
            continue
        anchor = faces.reshape(-1, 3).mean(axis=0)
        parent_off = total_offsets[parents[i]] if parents[i] is not None else np.zeros(3, dtype=float)
        start = anchor + parent_off
        end = anchor + total_offsets[i]
        trace_polylines.append(orthogonal_path(start, end))

    az_deg = float(view_cfg.get("az_deg", 45.0))
    el_deg = float(view_cfg.get("el_deg", 28.0))
    return total_offsets, trace_polylines, (az_deg, el_deg)


def compute_auto_explode(parts, factor):
    """Compute orthogonal-axis-snapped explosion offsets relative to a fixed anchor/base part."""
    import numpy as np

    boxes = []
    centers = []
    volumes = []
    for _, faces in parts:
        pts = faces.reshape(-1, 3)
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        boxes.append((lo, hi))
        centers.append(0.5 * (lo + hi))
        ext = np.maximum(hi - lo, 1e-3)
        volumes.append(float(ext[0] * ext[1] * ext[2]))

    all_lo = np.min([b[0] for b in boxes], axis=0)
    all_hi = np.max([b[1] for b in boxes], axis=0)
    asm_span = np.maximum(all_hi - all_lo, 1.0)

    # Pick anchor part: prefer base/housing/frame keyword, then lowest min_Z, then largest volume.
    def anchor_key(i):
        words = set(re.findall(r"[a-z0-9]+", parts[i][0].stem.casefold()))
        has_kw = 0 if (words & ANCHOR_KEYWORDS) else 1
        return (has_kw, round(float(boxes[i][0][2]), 1), -volumes[i])

    anchor_idx = min(range(len(parts)), key=anchor_key)
    anchor_lo, anchor_hi = boxes[anchor_idx]
    anchor_center = centers[anchor_idx]

    # Snap every non-anchor part strictly to its dominant principal orthogonal axis (+/-X, +/-Y, +/-Z).
    groups = {}
    for i in range(len(parts)):
        if i == anchor_idx:
            continue
        delta = centers[i] - anchor_center
        axis = int(np.argmax(np.abs(delta)))
        if abs(delta[axis]) < 1e-6:
            axis, sign = 2, 1
        else:
            sign = 1 if delta[axis] >= 0 else -1
        groups.setdefault((axis, sign), []).append(i)

    offsets = [np.zeros(3, dtype=float) for _ in parts]
    trace_polylines = []
    for (axis, sign), indices in groups.items():
        # Walk outward along the principal axis so exploded parts never overlap along that axis.
        indices.sort(key=lambda idx: sign * centers[idx][axis])
        gap = factor * max(10.0, 0.22 * float(asm_span[axis]))
        frontier = float(anchor_hi[axis] if sign > 0 else anchor_lo[axis])
        for idx in indices:
            lo_i, hi_i = float(boxes[idx][0][axis]), float(boxes[idx][1][axis])
            if sign > 0:
                desired_lo = frontier + gap
                shift = max(gap, desired_lo - lo_i)
                frontier = hi_i + shift
            else:
                desired_hi = frontier - gap
                shift = min(-gap, desired_hi - hi_i)
                frontier = lo_i + shift
            off = np.zeros(3, dtype=float)
            off[axis] = shift
            offsets[idx] = off
            anchor_pt = centers[idx]
            trace_polylines.append([anchor_pt, anchor_pt + off])

    return offsets, trace_polylines, (45.0, 28.0)


def clip_triangles(faces, owners, axis, level, negative):
    """Clip to the selected half-space, keeping winding and part ownership."""
    import numpy as np

    signed = faces[:, :, axis] - level
    if negative:
        signed = -signed
    inside = signed >= 0
    count = inside.sum(axis=1)
    triangles = [faces[count == 3]]
    identifiers = [owners[count == 3]]

    def intersect(kept, rejected, d_kept, d_rejected):
        # Interpolate from the retained endpoint on both faces sharing an edge.
        fraction = d_kept / (d_kept - d_rejected)
        point = kept + fraction[:, None] * (rejected - kept)
        point[:, axis] = level
        return point

    for retained in (1, 2):
        rows = np.flatnonzero(count == retained)
        if rows.size == 0:
            continue
        pivot = (inside[rows] if retained == 1 else ~inside[rows]).argmax(axis=1)
        columns = (pivot[:, None] + np.arange(3)) % 3
        a, b, c = faces[rows[:, None], columns].transpose(1, 0, 2)
        da, db, dc = signed[rows[:, None], columns].T
        if retained == 1:
            ab, ac = intersect(a, b, da, db), intersect(a, c, da, dc)
            pieces = (np.stack((a, ab, ac), axis=1),)
        else:
            ab, ac = intersect(b, a, db, da), intersect(c, a, dc, da)
            pieces = (np.stack((ab, b, c), axis=1), np.stack((ab, c, ac), axis=1))
        for piece in pieces:
            # Vertices on the clipping plane can leave a point or an edge only.
            area_vector = np.cross(piece[:, 1] - piece[:, 0], piece[:, 2] - piece[:, 0])
            nondegenerate = np.any(area_vector != 0, axis=1)
            triangles.append(piece[nondegenerate])
            identifiers.append(owners[rows[nondegenerate]])
    return np.concatenate(triangles), np.concatenate(identifiers)


def feature_segments(vertex_ids, projected, normals):
    """Return boundary and crease segments from the camera-facing triangles."""
    import numpy as np

    corners = np.array([[0, 1], [1, 2], [2, 0]])
    edges = np.sort(vertex_ids[:, corners].reshape(-1, 2), axis=1)
    order = np.lexsort((edges[:, 1], edges[:, 0]))
    edges = edges[order]
    starts = np.r_[0, 1 + np.flatnonzero(np.any(edges[1:] != edges[:-1], axis=1))]
    counts = np.diff(np.r_[starts, len(edges)])
    draw = counts != 2  # Includes boundaries and ambiguous nonmanifold edges.
    paired = starts[counts == 2]
    dot = np.einsum("ij,ij->i", normals[order[paired] // 3],
                    normals[order[paired + 1] // 3])
    draw[counts == 2] = dot < np.cos(np.deg2rad(28))
    chosen = order[starts[draw]]
    # Incident faces own the stroke on either side of a visible crease.
    second = np.where(counts[draw] == 2, order[np.minimum(starts[draw] + 1, len(order) - 1)] // 3, -1)
    incidents = np.column_stack((chosen // 3, second))
    return projected[chosen[:, None] // 3, corners[chosen % 3]], incidents


def pixel_batches(counts):
    """Yield bounded batches of primitive indices and offsets within each primitive."""
    import numpy as np

    ends = np.cumsum(counts)
    total = int(ends[-1]) if ends.size else 0
    for start in range(0, total, 131_072):
        flat = np.arange(start, min(start + 131_072, total))
        index = np.searchsorted(ends, flat, side="right")
        yield index, flat - (ends[index] - counts[index])


def raster_faces(triangles, width, height):
    """Rasterize at integer pixel centers and retain the winning face per pixel."""
    import numpy as np

    z_buf = np.full(width * height, -np.inf)
    face_buf = np.full(width * height, -1, dtype=np.intp)
    a = triangles[:, 0]
    ab, ac = triangles[:, 1] - a, triangles[:, 2] - a
    area = ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]
    low = np.maximum(np.ceil(triangles[:, :, :2].min(axis=1)).astype(int), 0)
    high = np.minimum(np.floor(triangles[:, :, :2].max(axis=1)).astype(int), (width - 1, height - 1))
    sizes = (high - low + 1).clip(min=0)
    counts = np.prod(sizes, axis=1)
    counts[area == 0] = 0
    for face, offset in pixel_batches(counts):
        x = low[face, 0] + offset % sizes[face, 0]
        y = low[face, 1] + offset // sizes[face, 0]
        dx, dy = x - a[face, 0], y - a[face, 1]
        u = (dx * ac[face, 1] - dy * ac[face, 0]) / area[face]
        v = (ab[face, 0] * dy - ab[face, 1] * dx) / area[face]
        inside = (u >= -1e-10) & (v >= -1e-10) & (u + v <= 1 + 1e-10)
        face = face[inside]
        pixel = y[inside] * width + x[inside]
        depth = a[face, 2] + u[inside] * ab[face, 2] + v[inside] * ac[face, 2]
        face_buf[pixel[depth > z_buf[pixel]]] = -1
        np.maximum.at(z_buf, pixel, depth)
        nearest = depth == z_buf[pixel]
        np.maximum.at(face_buf, pixel[nearest], face[nearest])
    return z_buf, face_buf


def raster_edges(segments, incidents, z_buf, face_buf, width, height, bias):
    """Sample a narrow stroke along each segment and depth-test its coverage."""
    import numpy as np

    opacity = np.zeros_like(z_buf)
    start = segments[:, 0]
    delta = segments[:, 1] - start
    lengths_squared = (delta[:, :2] ** 2).sum(axis=1)
    steps = np.maximum(np.ceil(2 * np.abs(delta[:, :2]).max(axis=1)).astype(int), 1)
    neighbors = np.array([[0, 0], [1, 0], [0, 1], [1, 1]])
    for edge, offset in pixel_batches(steps + 1):
        sample = start[edge, :2] + (offset / steps[edge])[:, None] * delta[edge, :2]
        pixels = (np.floor(sample).astype(int)[:, None, :] + neighbors).reshape(-1, 2)
        edge = np.repeat(edge, len(neighbors))
        on_screen = np.all((pixels >= 0) & (pixels < (width, height)), axis=1)
        xy, edge = pixels[on_screen], edge[on_screen]
        direction = delta[edge, :2]
        relative = xy - start[edge, :2]
        along = np.divide((relative * direction).sum(axis=1), lengths_squared[edge],
                          out=np.zeros(len(edge)), where=lengths_squared[edge] > 0).clip(0, 1)
        distance = np.linalg.norm(relative - along[:, None] * direction, axis=1)
        alpha = (1.05 - distance).clip(0, 0.75)
        pixel = xy[:, 1] * width + xy[:, 0]
        depth = start[edge, 2] + along * delta[edge, 2]
        # On its own near face, a stroke spans pixels on either side of the true edge.
        # Elsewhere use the same depth buffer as the surfaces to hide back edges.
        own_face = np.any(incidents[edge] == face_buf[pixel, None], axis=1)
        visible = own_face | (depth + bias >= z_buf[pixel])
        np.maximum.at(opacity, pixel[visible], alpha[visible])
    return opacity


def draw_depth_layers(ax, projected, shaded, segments, incidents):
    import numpy as np

    xmin, xmax = ax.get_xlim()
    ymin, ymax = ax.get_ylim()
    bounds = ax.get_window_extent()
    width, height = max(1, round(bounds.width)), max(1, round(bounds.height))
    origin = np.array([xmin, ymin])
    scale = np.array([width / (xmax - xmin), height / (ymax - ymin)])
    # Center depth about the part so the bias depends on its size, not its datum.
    depth_origin = projected[:, :, 2].min()

    def to_pixels(vertices):
        pixels = vertices.copy()
        pixels[..., :2] = (vertices[..., :2] - origin) * scale - 0.5
        pixels[..., 2] -= depth_origin
        return pixels

    z_buf, face_buf = raster_faces(to_pixels(projected), width, height)
    color_buf = np.empty((height * width, 3))
    color_buf[:] = ax.get_facecolor()[:3]
    filled = face_buf >= 0
    color_buf[filled] = shaded[face_buf[filled]]
    bias = max(1e-9, np.ptp(projected[:, :, 2]) * 1e-9)
    opacity = raster_edges(to_pixels(segments), incidents, z_buf, face_buf, width, height, bias)
    edged = opacity > 0
    stroke = np.array([31, 41, 51]) / 255
    color_buf[edged] += opacity[edged, None] * (stroke - color_buf[edged])
    image = np.rint(color_buf.reshape(height, width, 3) * 255).astype(np.uint8)
    ax.imshow(image, extent=(xmin, xmax, ymin, ymax), origin="lower", interpolation="nearest", zorder=1)


def draw_magnetic_balloons(ax, part_anchors_2d, xlim, ylim):
    """Draw ISO 6433 / SolidWorks magnetic-line numbered callout balloons along left and right margins."""
    import numpy as np

    xmin, xmax = xlim
    ymin, ymax = ylim
    span_x = max(xmax - xmin, 1.0)
    span_y = max(ymax - ymin, 1.0)
    mid_x = 0.5 * (xmin + xmax)

    left_items = []
    right_items = []
    for number, (px, py) in part_anchors_2d:
        (left_items if px < mid_x else right_items).append((number, px, py))

    # Balance columns slightly if one side is heavily skewed, while preserving spatial side preference.
    left_items.sort(key=lambda item: item[2], reverse=True)
    right_items.sort(key=lambda item: item[2], reverse=True)

    pad_x = 0.24 * span_x
    elbow_x = 0.08 * span_x
    x_left = xmin - 0.16 * span_x
    x_right = xmax + 0.16 * span_x
    pad_y = 0.06 * span_y
    ax.set_xlim(xmin - pad_x, xmax + pad_x)
    ax.set_ylim(ymin - pad_y, ymax + pad_y)

    def _segments_cross(p1, p2, p3, p4):
        def ccw(a, b, c):
            return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        d1, d2 = ccw(p1, p2, p3), ccw(p1, p2, p4)
        d3, d4 = ccw(p3, p4, p1), ccw(p3, p4, p2)
        return ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0))

    def place_column(items, x_col, side):
        if not items:
            return
        n = len(items)
        if n == 1:
            ys = [items[0][2]]
        else:
            lo_y = ymin + 0.02 * span_y
            hi_y = ymax - 0.02 * span_y
            ys = list(np.linspace(hi_y, lo_y, n))
        kx = x_col + (elbow_x if side == "left" else -elbow_x)
        # Iteratively swap any two balloon slots whose angled leader segments intersect.
        ordered = list(items)
        for _ in range(n * 2):
            swapped = False
            for i in range(n):
                for j in range(i + 1, n):
                    a_pt, b_pt = (ordered[i][1], ordered[i][2]), (ordered[j][1], ordered[j][2])
                    if _segments_cross(a_pt, (kx, ys[i]), b_pt, (kx, ys[j])):
                        ordered[i], ordered[j] = ordered[j], ordered[i]
                        swapped = True
            if not swapped:
                break
        for (number, px, py), by in zip(ordered, ys):
            ax.plot([px, kx, x_col], [py, by, by], color="#475569", linewidth=0.85, zorder=4)
            ax.scatter([px], [py], s=14, facecolor="#334155", edgecolor="white", linewidth=0.6, zorder=5)
            ax.text(
                x_col, by, str(number),
                ha="center", va="center", fontsize=8.5, fontweight="bold", color="#1E293B",
                bbox={"boxstyle": "circle,pad=0.28", "facecolor": "white", "edgecolor": "#334155", "linewidth": 0.95},
                zorder=6,
            )

    place_column(left_items, x_left, "left")
    place_column(right_items, x_right, "right")


def render(parts, out, section=None, *, palette_mode="semantic", clean=False,
           dual_iso=False, explode_factor=None, explode_plan=None):
    import numpy as np
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgb
    from matplotlib.patches import Patch

    exploded = explode_plan is not None or explode_factor is not None
    if exploded and section is not None:
        raise ValueError("--section cannot be combined with --explode or --explode-plan")
    if exploded and dual_iso:
        raise ValueError("--dual-iso cannot be combined with --explode or --explode-plan")

    trace_polylines = []
    explode_view = (45.0, 28.0)
    working_parts = parts
    if explode_plan is not None:
        offsets, trace_polylines, explode_view = resolve_explode_plan(parts, explode_plan)
        working_parts = [(path, faces + off) for (path, faces), off in zip(parts, offsets)]
    elif explode_factor is not None:
        offsets, trace_polylines, explode_view = compute_auto_explode(parts, explode_factor)
        working_parts = [(path, faces + off) for (path, faces), off in zip(parts, offsets)]

    count = len(working_parts)
    use_clean = clean or dual_iso or exploded
    part_colors, legend = part_style(
        [path for path, _ in working_parts],
        palette_mode,
        clean=use_clean,
        numbered=exploded,
    )
    palette = np.array([to_rgb(color) for color in part_colors])
    faces = np.concatenate([faces for _, faces in working_parts])
    owners = np.repeat(np.arange(count), [len(faces) for _, faces in working_parts])
    suffix = ""
    if section is not None:
        axis, level, negative = section
        comparison = "<=" if negative else ">="
        condition = f"{'xyz'[axis]}{comparison}{level:g}"
        faces, owners = clip_triangles(faces, owners, axis, level, negative)
        if not faces.size:
            raise ValueError(f"section {condition} removed all triangles")
        suffix = f" (section {condition})"
    colors = palette[owners]
    # Keep coincident vertices of different parts separate when finding seams.
    keys = np.column_stack((faces.reshape(-1, 3), np.repeat(owners, 3)))
    _, vertex_ids = np.unique(keys, axis=0, return_inverse=True)
    vertex_ids = vertex_ids.reshape(-1, 3)
    normals = np.cross(faces[:, 1] - faces[:, 0], faces[:, 2] - faces[:, 0])
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    normals /= np.where(lengths > 0, lengths, 1)

    if exploded:
        right, up, _ = camera_basis(*explode_view)
        views = [("Exploded Assembly View", right, up, "", "")]
        fig_width = 14.0
        dpi = 180
    elif dual_iso:
        r_front, u_front, _ = camera_basis(45.0, 28.0)
        r_rear, u_rear, _ = camera_basis(225.0, 28.0)
        views = [
            ("Front-Right Isometric", r_front, u_front, "", ""),
            ("Rear-Left Isometric", r_rear, u_rear, "", ""),
        ]
        fig_width = 13.5
        dpi = 180
    else:
        views = [
            ("Front", (1, 0, 0), (0, 0, 1), "X", "Z"),
            ("Top", (1, 0, 0), (0, 1, 0), "X", "Y"),
            ("Right", (0, 1, 0), (0, 0, 1), "Y", "Z"),
            ("Isometric", (1, 1, 0), (-1, 1, 2), "", ""),
        ]
        fig_width = 11.0
        dpi = 160

    cols = legend_columns(legend, clean=use_clean and not exploded, fig_width=fig_width)
    legend_rows = (len(legend) + cols - 1) // cols
    base_height = 8.4 if exploded else 6.6 if dual_iso else (7.2 if clean else 8.0)
    height = base_height + 0.34 * legend_rows
    bottom = (0.28 * legend_rows + 0.16) / height

    if exploded:
        fig = plt.figure(figsize=(fig_width, height), dpi=dpi, facecolor="white")
        grid = fig.add_gridspec(1, 1, left=0.03, right=0.97, top=0.935, bottom=bottom + 0.025)
        axes = [fig.add_subplot(grid[0, 0])]
    elif dual_iso:
        fig = plt.figure(figsize=(fig_width, height), dpi=dpi, facecolor="white")
        grid = fig.add_gridspec(1, 2, left=0.025, right=0.975, top=0.92, bottom=bottom + 0.025, wspace=0.06)
        axes = [fig.add_subplot(grid[0, 0]), fig.add_subplot(grid[0, 1])]
    elif clean:
        fig = plt.figure(figsize=(fig_width, height), dpi=dpi, facecolor="white")
        grid = fig.add_gridspec(3, 2, width_ratios=(1, 2.05), left=0.034, right=0.975,
                                top=0.935 if suffix else 0.945, bottom=bottom + 0.025,
                                wspace=0.11, hspace=0.24)
        axes = [fig.add_subplot(grid[row, 0]) for row in range(3)]
        axes.append(fig.add_subplot(grid[:, 1]))
        if suffix:
            fig.suptitle(suffix.strip()[1:-1].capitalize() + " mm", y=0.989, fontsize=12, color="#334454")
    else:
        fig, axes = plt.subplots(2, 2, figsize=(fig_width, height), dpi=dpi)
        axes = axes.flat

    try:
        layers = []
        for ax, (title, right, up, xlabel, ylabel) in zip(axes, views):
            right = np.asarray(right, dtype=float)
            up = np.asarray(up, dtype=float)
            right /= np.linalg.norm(right)
            up /= np.linalg.norm(up)
            toward_camera = np.cross(right, up)
            proj_mat = np.column_stack((right, up, toward_camera))
            mask = (normals @ toward_camera) > 1e-9
            if not np.any(mask):
                mask[:] = True
            visible_faces, visible_colors, visible_normals = faces[mask], colors[mask], normals[mask]
            projected = visible_faces @ proj_mat
            shaded = shade_faces(visible_colors, visible_normals, right, up, toward_camera)
            segments, incidents = feature_segments(vertex_ids[mask], projected, visible_normals)
            layers.append((ax, projected, shaded, segments, incidents))
            ax.update_datalim(projected[:, :, :2].reshape(-1, 2))
            if exploded and trace_polylines:
                for poly in trace_polylines:
                    pts2 = np.asarray(poly, dtype=float) @ proj_mat[:, :2]
                    ax.update_datalim(pts2)
            ax.autoscale_view()
            ax.set_aspect("equal")
            if use_clean:
                ax.set_facecolor("white")
                ax.set_title(title, fontsize=13 if (dual_iso or exploded or not xlabel) else 11,
                             color="#1E293B", fontweight="semibold" if (dual_iso or exploded) else "normal", pad=6)
                ax.set_axis_off()
            elif xlabel:
                ax.set_title(title + suffix)
                ax.set(xlabel=f"{xlabel} (mm)", ylabel=f"{ylabel} (mm)")
                ax.ticklabel_format(useOffset=False)
            else:
                ax.set_title(title + suffix)
                ax.set_axis_off()

            if exploded:
                xlim, ylim = ax.get_xlim(), ax.get_ylim()
                for poly in trace_polylines:
                    pts2 = np.asarray(poly, dtype=float) @ proj_mat[:, :2]
                    ax.plot(pts2[:, 0], pts2[:, 1], linestyle=(0, (4, 3)), linewidth=0.95,
                            color="#64748B", alpha=0.82, zorder=2)
                anchors = []
                for idx, (_, pfaces) in enumerate(working_parts, 1):
                    c3 = pfaces.reshape(-1, 3).mean(axis=0)
                    c2 = c3 @ proj_mat[:, :2]
                    anchors.append((idx, (float(c2[0]), float(c2[1]))))
                draw_magnetic_balloons(ax, anchors, xlim, ylim)

        handles = [Patch(facecolor=color, edgecolor="#475569", linewidth=0.4, label=label) for label, color in legend]
        fig.legend(handles=handles, loc="lower center", ncols=cols, frameon=False,
                   fontsize=8.5 if exploded else 9.5)
        if not use_clean:
            fig.tight_layout(rect=(0, bottom, 1, 1))
        for layer in layers:
            layer[0].apply_aspect()
            draw_depth_layers(*layer)
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out, format="png", dpi=dpi)
    finally:
        plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path, help="STLs in common coordinates, in mm")
    parser.add_argument("--out", required=True, type=Path, help="output PNG, relative to cwd")
    parser.add_argument("--section", type=parse_section, metavar="AXIS=VALUE",
                        help="clip triangles to coordinates >= VALUE, or <= VALUE with -AXIS=VALUE")
    parser.add_argument("--palette", choices=("semantic", "indexed"), default="semantic",
                        help="stepped semantic part roles or the original indexed colors (default: semantic)")
    parser.add_argument("--clean", action="store_true", help="white presentation layout with an enlarged isometric view")
    parser.add_argument("--dual-iso", action="store_true",
                        help="render side-by-side front-right and rear-left isometric views")
    explode_group = parser.add_mutually_exclusive_group()
    explode_group.add_argument("--explode", type=positive_float, metavar="FACTOR",
                               help="auto orthogonal-axis exploded view (e.g. 0.45)")
    explode_group.add_argument("--explode-plan", type=Path, metavar="PLAN_JSON",
                               help="precise hierarchical coaxial exploded view from a JSON plan")
    argv = sys.argv[1:]
    # argparse otherwise treats values such as -z=45 as a new option.
    for i in range(len(argv) - 1, 0, -1):
        if argv[i - 1] == "--section" and argv[i].startswith("-") and not argv[i].startswith("--"):
            argv[i - 1:i + 1] = ["--section=" + argv[i]]
    args = parser.parse_args(argv)
    if args.out.suffix.lower() != ".png":
        parser.error("--out must end in .png")
    try:
        import numpy as np
        import matplotlib  # Check the optional dependency before reading any model.
    except ImportError as exc:
        print(f"REVIEW: four-view rendering requires NumPy and Matplotlib ({exc})", file=sys.stderr)
        return 2

    from check import read_stl, resolve_input

    parts = []
    try:
        for path in args.files:
            if path.suffix.lower() != ".stl":
                raise ValueError(f"{path.name}: expected STL")
            faces = read_stl(resolve_input(path))
            if not faces.size or not np.isfinite(faces).all():
                raise ValueError(f"{path.name}: empty or nonfinite mesh")
            parts.append((path, faces))
        render(parts, Path.cwd() / args.out, args.section, palette_mode=args.palette, clean=args.clean,
               dual_iso=args.dual_iso, explode_factor=args.explode, explode_plan=args.explode_plan)
    except (OSError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    except ImportError as exc:
        print(f"REVIEW: Matplotlib rendering unavailable ({exc})", file=sys.stderr)
        return 2
    print(f"PASS: wrote {args.out.name} ({len(parts)} part(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
