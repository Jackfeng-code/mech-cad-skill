"""Static, per-part checks in mm. NumPy required. SciPy and STEP backends optional."""
import argparse
from contextlib import contextmanager, redirect_stdout
from itertools import combinations, product
import json
from math import isfinite
import os
from pathlib import Path
import struct
import sys

try:
    import numpy as np
except ImportError:
    np = None

ROOT = Path(__file__).resolve().parents[1]
EPS = 1e-6  # Numerical guard in mm, never a clearance allowance.
STL_WELD_MM = 1e-5  # Edge topology only.
MAX_TRIANGLE_PAIRS = 2_000_000
MAX_WALL_FACES = 50_000
MAX_WALL_SAMPLES = 1000
WALL_CLUSTER_RADIUS_MM = 5.0
WALL_TOP_K = 5
WALL_RAY_OFFSET = 1e-4  # mm, added back to each measured ray distance
CNC_DEFAULT_WALL_MM = 0.8
CONNECTIVITY_GAP_MM = 2.0
OVERHANG_MIN_AREA_MM2 = 4.0
OVERHANG_MIN_SPAN_MM = 4.0
STEP_BACKEND_HINT = "STEP needs optional build123d or cadquery"
PASS, FAIL, REVIEW = "PASS", "FAIL", "REVIEW"
EXIT_CODES = {PASS: 0, FAIL: 1, REVIEW: 2}


def read_stl(path, *, allow_multi_solid=False):
    data = path.read_bytes()
    if len(data) >= 84:
        count = struct.unpack_from("<I", data, 80)[0]
        if len(data) == 84 + 50 * count:
            dtype = np.dtype([("n", "<3f4"), ("v", "<f4", (3, 3)), ("a", "<u2")])
            return np.frombuffer(data, dtype, count, 84)["v"].astype(float)
    lines = iter(line.strip().split() for line in data.decode("utf-8-sig", errors="replace").lower().splitlines()
                 if line.strip())
    faces = []
    if next(lines, [""])[0] != "solid":
        raise ValueError("bad STL header")
    for line in lines:
        if line[0] == "endsolid":
            nxt = next(lines, None)
            if nxt is None:
                return np.asarray(faces, dtype=float)
            if allow_multi_solid and nxt[0] == "solid":
                continue
            raise ValueError("export one solid per STL")
        if line[:2] != ["facet", "normal"] or next(lines, []) != ["outer", "loop"]:
            raise ValueError("bad STL facet")
        face = []
        for _ in range(3):
            row = next(lines, [])
            if len(row) != 4 or row[0] != "vertex":
                raise ValueError("bad STL vertex")
            face.append(list(map(float, row[1:])))
        if next(lines, []) != ["endloop"] or next(lines, []) != ["endfacet"]:
            raise ValueError("truncated STL facet")
        faces.append(face)
    raise ValueError("missing endsolid")


def face_neighbors(edges, face_count):
    # Closed, paired edges give the dual graph of the surface triangles.
    order = np.lexsort(edges.T[::-1]).reshape(-1, 2)
    neighbors = np.empty(len(edges), dtype=np.intp)
    neighbors[order[:, 0]] = order[:, 1] % face_count
    neighbors[order[:, 1]] = order[:, 0] % face_count
    return neighbors.reshape(3, face_count).T


def shell_count(edges, face_count, neighbors=None):
    if neighbors is None:
        neighbors = face_neighbors(edges, face_count)
    seen = np.zeros(face_count, dtype=bool)
    count = 0
    for first in range(face_count):
        if seen[first]:
            continue
        count += 1
        seen[first] = True
        stack = [first]
        while stack:
            for other in neighbors[stack.pop()]:
                if not seen[other]:
                    seen[other] = True
                    stack.append(other)
    return count


def analyze_overhangs(tri, normals, areas, lo, neighbors):
    """Group steep downward faces into connected patches and filter tiny hole-top noise using strict AND."""
    off_bed = tri[:, :, 2].max(1) > lo[2] + EPS
    steep_mask = off_bed & (normals[:, 2] < -np.sqrt(0.5) - 1e-9)
    raw_faces = int(np.sum(steep_mask))
    if raw_faces == 0:
        return {
            "overhang_faces": 0,
            "raw_overhang_faces": 0,
            "significant_overhang_faces": 0,
            "overhang_patches": 0,
            "max_overhang_area_mm2": 0.0,
            "max_overhang_span_mm": 0.0,
        }, False

    seen = np.zeros(len(tri), dtype=bool)
    significant_faces = 0
    total_patches = 0
    max_area = 0.0
    max_span = 0.0
    for first in np.flatnonzero(steep_mask):
        if seen[first]:
            continue
        total_patches += 1
        seen[first] = True
        stack = [int(first)]
        patch = [int(first)]
        while stack:
            for other in neighbors[stack.pop()]:
                if steep_mask[other] and not seen[other]:
                    seen[other] = True
                    stack.append(int(other))
                    patch.append(int(other))
        patch_idx = np.asarray(patch, dtype=np.intp)
        patch_area = float(areas[patch_idx].sum())
        patch_verts = tri[patch_idx].reshape(-1, 3)
        patch_span = float(np.linalg.norm(patch_verts.max(0) - patch_verts.min(0)))
        if patch_area > max_area:
            max_area = patch_area
        if patch_span > max_span:
            max_span = patch_span
        # Strict AND: only downgrade when BOTH area and span are below thresholds.
        if not (patch_area < OVERHANG_MIN_AREA_MM2 and patch_span < OVERHANG_MIN_SPAN_MM):
            significant_faces += len(patch)

    metrics = {
        "overhang_faces": significant_faces,
        "raw_overhang_faces": raw_faces,
        "significant_overhang_faces": significant_faces,
        "overhang_patches": total_patches,
        "max_overhang_area_mm2": max_area,
        "max_overhang_span_mm": max_span,
    }
    return metrics, significant_faces > 0


def resolve_input(path):
    local = Path.cwd() / path
    return local if path.is_absolute() or local.exists() else ROOT / path


def weld_vertex_ids(vertices):
    """Group nearby vertices by distance, including across grid boundaries."""
    offsets = tuple(product((-1, 0, 1), repeat=3))
    cells = np.floor((vertices - vertices.min(0)) / STL_WELD_MM)
    buckets = {}
    ids = np.empty(len(vertices), dtype=np.intp)
    for i, (x, y, z) in enumerate(cells):
        key = (int(x), int(y), int(z))
        best, distance = i, STL_WELD_MM ** 2
        for dx, dy, dz in offsets:
            for candidate in buckets.get((key[0] + dx, key[1] + dy, key[2] + dz), ()):
                delta = vertices[i] - vertices[candidate]
                squared = np.dot(delta, delta)
                if squared <= distance:
                    best, distance = candidate, squared
        ids[i] = best
        if best == i:
            buckets.setdefault(key, []).append(i)
    return ids


def paired_edges(ids):
    edges = np.vstack([ids[:, [0, 1]], ids[:, [1, 2]], ids[:, [2, 0]]])
    if np.any(edges[:, 0] == edges[:, 1]):
        return None
    undirected = np.sort(edges, axis=1)
    _, counts = np.unique(undirected, axis=0, return_counts=True)
    if np.any(counts != 2) or len(np.unique(edges, axis=0)) != len(edges):
        return None
    return undirected


def mesh_info(tri, fdm):
    if not tri.size or not np.isfinite(tri).all():
        raise ValueError("empty or nonfinite mesh")
    vertices, ids = np.unique(tri.reshape(-1, 3), axis=0, return_inverse=True)
    ids = ids.reshape(-1, 3)
    lo, hi = vertices.min(0), vertices.max(0)
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    if np.any(lengths <= 1e-12):
        raise ValueError("degenerate face")
    edges = paired_edges(ids)
    welded = edges is None
    if welded:
        edges = paired_edges(weld_vertex_ids(vertices)[ids])
    if edges is None:
        raise ValueError("open, nonmanifold or inconsistently oriented edges")
    neighbors = face_neighbors(edges, len(tri))
    shells = shell_count(edges, len(tri), neighbors=neighbors)
    if shells != 1:
        raise ValueError(f"multiple disconnected shells={shells}")
    volume = np.einsum("ij,ij->", tri[:, 0] - lo, normals) / 6
    if volume <= 0:
        raise ValueError("nonpositive signed volume, check winding")
    areas = 0.5 * lengths
    normals /= lengths[:, None]
    # Each outward triangle plane must support the entire part. Limit quadratic work.
    offsets = np.einsum("ij,ij->i", normals, tri[:, 0] - lo)
    convex = len(vertices) * len(tri) <= 4_000_000
    if convex:
        convex = bool(np.all(normals @ (vertices - lo).T <= offsets[:, None] + 1e-9))
    planes = (normals, offsets) if convex else None
    summary = f"faces={len(tri)} edges=closed convex={'yes' if convex else 'unverified'}"
    metrics = {"faces": len(tri), "edges": "closed", "convex": "yes" if convex else "unverified"}
    if welded:
        summary += f" topology_weld_mm={STL_WELD_MM:g}"
        metrics["topology_weld_mm"] = STL_WELD_MM
    alert = False
    if fdm:
        ov_metrics, ov_alert = analyze_overhangs(tri, normals, areas, lo, neighbors)
        summary += f" overhang_faces={ov_metrics['overhang_faces']}"
        if ov_metrics["raw_overhang_faces"] != ov_metrics["overhang_faces"]:
            summary += f" raw_overhang_faces={ov_metrics['raw_overhang_faces']}"
        alert |= ov_alert
        metrics.update(ov_metrics)
    return lo, hi, planes, summary, alert, (tri, vertices, normals), metrics


def obstacle_mesh_info(tri):
    if not tri.size or not np.isfinite(tri).all():
        raise ValueError("empty or nonfinite obstacle mesh")
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    valid = lengths > 1e-12
    if not np.any(valid):
        raise ValueError("obstacle mesh has only degenerate faces")
    tri = tri[valid]
    normals = normals[valid] / lengths[valid, None]
    vertices, ids = np.unique(tri.reshape(-1, 3), axis=0, return_inverse=True)
    ids = ids.reshape(-1, 3)
    edges = paired_edges(ids)
    if edges is None:
        edges = paired_edges(weld_vertex_ids(vertices)[ids])
    closed = edges is not None
    lo, hi = vertices.min(0), vertices.max(0)
    summary = (f"obstacle STL faces={len(tri)} closed=yes" if closed
               else f"obstacle STL faces={len(tri)} closed=no (non-closed mesh; interior containment unchecked)")
    metrics = {"faces": len(tri), "obstacle": True, "closed": closed}
    return lo, hi, None, summary, not closed, (tri, vertices, normals), metrics


def load_step(path, fdm):
    try:
        import build123d as bd
    except ImportError:
        try:
            import cadquery as cq
        except ImportError:
            raise RuntimeError("STEP needs optional build123d or cadquery, export STL in mm") from None
        solids = cq.importers.importStep(str(path)).solids().vals()
        if len(solids) != 1 or not solids[0].isValid() or solids[0].Volume() <= 0:
            raise ValueError("expected one valid STEP solid per file")
        box = solids[0].BoundingBox()
        low, high = (box.xmin, box.ymin, box.zmin), (box.xmax, box.ymax, box.zmax)
    else:
        solids = bd.import_step(str(path)).solids()
        if len(solids) != 1 or not solids[0].is_valid or solids[0].volume <= 0:
            raise ValueError("expected one valid STEP solid per file")
        box = solids[0].bounding_box()
        low, high = tuple(box.min), tuple(box.max)
    return (np.array(low), np.array(high), solids[0].wrapped,
            "STEP valid" + (" overhang_unchecked" if fdm else ""), fdm, None, {"valid": True})


def load_step_obstacle(path):
    try:
        import build123d as bd
    except ImportError:
        try:
            import cadquery as cq
        except ImportError:
            raise RuntimeError("STEP needs optional build123d or cadquery, export STL in mm") from None
        raw_solids = cq.importers.importStep(str(path)).solids().vals()
        entries = []
        for solid in raw_solids:
            if solid.isValid() and solid.Volume() > 0:
                box = solid.BoundingBox()
                entries.append((np.array((box.xmin, box.ymin, box.zmin)),
                                np.array((box.xmax, box.ymax, box.zmax)),
                                solid.wrapped))
    else:
        raw_solids = bd.import_step(str(path)).solids()
        entries = []
        for solid in raw_solids:
            if solid.is_valid and solid.volume > 0:
                box = solid.bounding_box()
                entries.append((np.array(tuple(box.min)),
                                np.array(tuple(box.max)),
                                solid.wrapped))
    if not entries:
        raise ValueError("obstacle STEP contains no valid positive-volume solids")
    low = np.min([item[0] for item in entries], axis=0)
    high = np.max([item[1] for item in entries], axis=0)
    summary = f"obstacle STEP solids={len(entries)}"
    return (low, high, entries, summary, False, None, {"valid": True, "solids": len(entries), "obstacle": True})


def load(path, fdm):
    if not path.is_file():
        raise ValueError("file missing")
    if path.suffix.lower() == ".stl":
        return mesh_info(read_stl(path), fdm)
    if path.suffix.lower() not in (".step", ".stp"):
        raise ValueError("expected STL or STEP")
    return load_step(path, fdm)


def load_obstacle(path):
    if not path.is_file():
        raise ValueError("file missing")
    if path.suffix.lower() == ".stl":
        return obstacle_mesh_info(read_stl(path, allow_multi_solid=True))
    if path.suffix.lower() not in (".step", ".stp"):
        raise ValueError("expected STL or STEP")
    return load_step_obstacle(path)


def triangles_touch(a, b, normal_a, normal_b):
    # SAT includes in-plane axes for coplanar triangles.
    ea, eb = np.roll(a, -1, axis=0) - a, np.roll(b, -1, axis=0) - b
    axes = np.vstack((normal_a, normal_b, np.cross(ea[:, None], eb).reshape(-1, 3),
                      np.cross(normal_a, ea), np.cross(normal_b, eb)))
    lengths = np.linalg.norm(axes, axis=1)
    axes = axes[lengths > 1e-12] / lengths[lengths > 1e-12, None]
    pa, pb = (a - a[0]) @ axes.T, (b - a[0]) @ axes.T
    separated = (pa.max(0) < pb.min(0) - EPS) | (pb.max(0) < pa.min(0) - EPS)
    if separated.any():
        return False, False
    for start, target, normal in ((a, b, normal_b), (b, a, normal_a)):
        distances = (start - target[0]) @ normal
        for i, j in ((0, 1), (1, 2), (2, 0)):
            di, dj = distances[i], distances[j]
            if min(di, dj) >= -EPS or max(di, dj) <= EPS:
                continue
            point = start[i] + (start[j] - start[i]) * (di / (di - dj))
            edges = np.roll(target, -1, axis=0) - target
            side = np.cross(edges, point - target) @ normal
            if np.all(side > EPS * np.linalg.norm(edges, axis=1)):
                return True, True
    return True, False


def inside_mesh(point, faces, normals, low, high):
    # Exclude boundary points before using the closed surface's solid angle.
    candidates = np.all((point >= low - EPS) & (point <= high + EPS), axis=1)
    local, n = faces[candidates], normals[candidates]
    close = np.abs(np.einsum("ij,ij->i", point - local[:, 0], n)) <= EPS
    local, n = local[close], n[close]
    edges = np.roll(local, -1, axis=1) - local
    side = np.einsum("ijk,ik->ij", np.cross(edges, point - local), n)
    if np.any(np.all(side >= -EPS * np.linalg.norm(edges, axis=2), axis=1)):
        return False
    a, b, c = (faces - point).transpose(1, 0, 2)
    la, lb, lc = np.linalg.norm(faces - point, axis=2).T
    numerator = np.einsum("ij,ij->i", a, np.cross(b, c))
    denominator = (la * lb * lc + np.einsum("ij,ij->i", a, b) * lc
                   + np.einsum("ij,ij->i", b, c) * la
                   + np.einsum("ij,ij->i", c, a) * lb)
    return abs(np.arctan2(numerator, denominator).sum()) > np.pi


def mesh_pair(a, b):
    ta, va, na = a[5]
    tb, vb, nb = b[5]
    overlap_low = np.maximum(a[0], b[0]) - EPS
    overlap_high = np.minimum(a[1], b[1]) + EPS
    loa, hia = ta.min(1), ta.max(1)
    lob, hib = tb.min(1), tb.max(1)
    mask_a = np.all((hia >= overlap_low) & (loa <= overlap_high), axis=1)
    mask_b = np.all((hib >= overlap_low) & (lob <= overlap_high), axis=1)
    sub_ta, sub_tb = ta[mask_a], tb[mask_b]
    if len(sub_ta) * len(sub_tb) > MAX_TRIANGLE_PAIRS:
        return REVIEW, "STL narrow phase skipped, triangle pair limit exceeded"
    sub_na, sub_nb = na[mask_a], nb[mask_b]
    sub_loa, sub_hia = loa[mask_a], hia[mask_a]
    sub_lob, sub_hib = lob[mask_b], hib[mask_b]
    contact = False
    for i, face in enumerate(sub_ta):
        candidates = np.flatnonzero(np.all(
            (sub_hia[i] >= sub_lob - EPS) & (sub_hib >= sub_loa[i] - EPS), axis=1))
        for j in candidates:
            touching, crossing = triangles_touch(face, sub_tb[j], sub_na[i], sub_nb[j])
            if crossing:
                return FAIL, "STL interference, transverse triangle crossing"
            contact |= touching
    # Point containment uses solid angles and requires the target mesh to be closed.
    closed_a = a[6].get("closed", True)
    closed_b = b[6].get("closed", True)
    for points, target, normals, low, high, target_closed in (
        (np.vstack((va, ta.mean(1))), tb, nb, lob, hib, closed_b),
        (np.vstack((vb, tb.mean(1))), ta, na, loa, hia, closed_a),
    ):
        if not target_closed:
            continue
        lo, hi = low.min(0), high.max(0)
        for point in points[np.all((points > lo + EPS) & (points < hi - EPS), axis=1)]:
            if inside_mesh(point, target, normals, low, high):
                return FAIL, "STL interference, surface sample inside other solid"
    if contact:
        if closed_a and closed_b:
            # Coincident outward facets facing the same way bound a shared interior.
            # A witness must be strictly inside both solids, including its source.
            for faces, face_normals, source, normals, low, high, target, other, other_low, other_high in (
                (sub_ta, sub_na, ta, na, loa, hia, tb, nb, lob, hib),
                (sub_tb, sub_nb, tb, nb, lob, hib, ta, na, loa, hia),
            ):
                for point in faces.mean(1) - 8 * EPS * face_normals:
                    if (inside_mesh(point, target, other, other_low, other_high)
                            and inside_mesh(point, source, normals, low, high)):
                        return FAIL, "STL interference, common interior sample"
            return REVIEW, "STL contact or ambiguous boundary intersection"
        return REVIEW, "STL contact with non-closed obstacle; interior containment unchecked"
    if not (closed_a and closed_b):
        return REVIEW, "STL non-closed obstacle; triangle crossing clear, interior containment unchecked"
    return PASS, "STL separated, narrow phase clear"



def step_pair(a, b):
    # Both optional STEP importers wrap the same OCCT shape types.
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    common = BRepAlgoAPI_Common(a, b)
    if not common.IsDone():
        return REVIEW, "STEP intersection solver inconclusive", {}
    props = GProp_GProps()
    shape = common.Shape()
    if not shape.IsNull():
        BRepGProp.VolumeProperties_s(shape, props)
    volume = props.Mass()
    if not np.isfinite(volume):
        return REVIEW, "STEP common volume is nonfinite", {}
    if volume > 1e-9:
        return FAIL, f"STEP interference volume_mm3={volume:.6g}", {"volume_mm3": volume}
    distance = BRepExtrema_DistShapeShape(a, b)
    if not distance.IsDone():
        return REVIEW, "STEP distance solver inconclusive", {}
    gap = distance.Value()
    if not np.isfinite(gap):
        return REVIEW, "STEP minimum distance is nonfinite", {}
    metrics = {"minimum_distance_mm": gap}
    if gap > EPS:
        return PASS, f"STEP separated minimum_distance_mm={gap:.6g}", metrics
    return REVIEW, f"STEP contact or near contact minimum_distance_mm={gap:.6g}", metrics


def step_multi_pair(part_a, part_b):
    """Check single- or multi-solid STEP parts using per-solid AABB pre-filtering."""
    solids_a = part_a[2] if isinstance(part_a[2], list) else [(part_a[0], part_a[1], part_a[2])]
    solids_b = part_b[2] if isinstance(part_b[2], list) else [(part_b[0], part_b[1], part_b[2])]
    total_volume = 0.0
    hit_solids = 0
    review_reason = None
    min_gap = np.inf
    exact_gap = False
    for a_lo, a_hi, a_solid in solids_a:
        for b_lo, b_hi, b_solid in solids_b:
            span = np.minimum(a_hi, b_hi) - np.maximum(a_lo, b_lo)
            if span.min() < -EPS:
                gap = float(np.linalg.norm(span.clip(max=0)))
                if gap < min_gap:
                    min_gap = gap
                continue
            state, reason, metrics = step_pair(a_solid, b_solid)
            if state == FAIL:
                hit_solids += 1
                total_volume += float(metrics.get("volume_mm3", 0.0))
            elif state == REVIEW:
                if review_reason is None:
                    review_reason = reason
                if "minimum_distance_mm" in metrics and metrics["minimum_distance_mm"] < min_gap:
                    min_gap = float(metrics["minimum_distance_mm"])
                    exact_gap = True
            elif "minimum_distance_mm" in metrics and metrics["minimum_distance_mm"] < min_gap:
                min_gap = float(metrics["minimum_distance_mm"])
                exact_gap = True
    if hit_solids > 0:
        return (FAIL, f"STEP interference volume_mm3={total_volume:.6g} obstacle_solids_hit={hit_solids}",
                {"volume_mm3": total_volume, "obstacle_solids_hit": hit_solids})
    if review_reason is not None:
        metrics = {"minimum_distance_mm": min_gap} if isfinite(min_gap) and exact_gap else {}
        return REVIEW, review_reason, metrics
    if isfinite(min_gap):
        key = "minimum_distance_mm" if exact_gap else "gap_lower_bound_mm"
        return PASS, f"STEP separated {key}={min_gap:.6g}", {key: min_gap}
    return PASS, "STEP separated", {}


def pair(a, b):
    span = np.minimum(a[1], b[1]) - np.maximum(a[0], b[0])
    if span.min() < -EPS:
        gap = np.linalg.norm(span.clip(max=0))
        return PASS, f"AABB separated gap_lower_bound_mm={gap:.6g}", {"gap_lower_bound_mm": gap}
    if a[5] is None and b[5] is None:
        if isinstance(a[2], list) or isinstance(b[2], list):
            return step_multi_pair(a, b)
        return step_pair(a[2], b[2])
    if span.min() <= EPS:
        return REVIEW, "AABB contact or near contact", {}
    pa, pb = a[2], b[2]
    if a[5] is not None and b[5] is not None and (pa is None or pb is None):
        return (*mesh_pair(a, b), {})
    if (a[5] is None) != (b[5] is None):
        return REVIEW, "AABB overlap only, narrow phase unavailable", {}
    try:
        from scipy.optimize import linprog
    except ImportError:
        return (*mesh_pair(a, b), {})
    # Largest ball shared by two convex polyhedra. Signed radius < 0 means separated.
    normals = np.vstack((pa[0], pb[0]))
    rhs = np.r_[pa[1], pb[1] + pb[0] @ (b[0] - a[0])]
    result = linprog([0, 0, 0, -1], A_ub=np.c_[normals, np.ones(len(rhs))],
                     b_ub=rhs, bounds=(None, None), method="highs")
    if not result.success:
        return REVIEW, "convex solver inconclusive", {}
    radius = result.x[3]
    if radius > EPS:
        return FAIL, f"convex interference shared_ball_radius_mm={radius:.6g}", {"shared_ball_radius_mm": radius}
    if radius < -EPS:
        return PASS, "convex separated despite AABB overlap", {}
    return REVIEW, "convex contact or near contact", {}


def measure_wall(faces, normals, *, max_samples=MAX_WALL_SAMPLES, top_k=WALL_TOP_K,
                 cluster_radius=WALL_CLUSTER_RADIUS_MM):
    """Sample inward rays on a closed mesh and report global minimum plus spatially deduplicated thin regions."""
    count = len(faces)
    samples = np.linspace(0, count - 1, min(count, max_samples), dtype=int)
    points = faces[samples].mean(axis=1)
    edge1 = faces[:, 1] - faces[:, 0]
    edge2 = faces[:, 2] - faces[:, 0]
    hits_list = []
    for batch in range(0, len(samples), 8):
        indices = samples[batch:batch + 8]
        centroids = points[batch:batch + 8]
        ray = -normals[indices]
        origins = centroids + WALL_RAY_OFFSET * ray

        # Batched Möller–Trumbore intersection, with memory bounded per batch.
        p = np.cross(ray[:, None, :], edge2)
        det = np.einsum("fj,bfj->bf", edge1, p)
        valid_det = np.abs(det) > 1e-12
        inverse = np.divide(1, det, out=np.zeros_like(det), where=valid_det)
        delta = origins[:, None, :] - faces[:, 0]
        u = np.einsum("bfj,bfj->bf", delta, p) * inverse
        q = np.cross(delta, edge1)
        v = np.einsum("bj,bfj->bf", ray, q) * inverse
        distance = np.einsum("fj,bfj->bf", edge2, q) * inverse
        hits = valid_det & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (distance > EPS)
        hits[np.arange(len(indices)), indices] = False
        distance[~hits] = np.inf
        nearest = distance.min(axis=1)

        # Qualify the first exit only. A farther parallel face may be across a void.
        opposing = np.einsum("bj,fj->bf", normals[indices], normals) < -0.7
        first = hits & (distance <= nearest[:, None] + EPS) & opposing
        distances = np.min(distance, axis=1, where=first, initial=np.inf) + WALL_RAY_OFFSET
        for d, pt in zip(distances, centroids):
            if isfinite(d):
                hits_list.append((float(d), pt))
    if not hits_list:
        return None
    hits_list.sort(key=lambda item: item[0])
    radius_sq = cluster_radius ** 2
    regions = []
    chosen_pts = []
    for d, pt in hits_list:
        if all(float(np.dot(pt - prev, pt - prev)) >= radius_sq for prev in chosen_pts):
            chosen_pts.append(pt)
            regions.append({"wall_mm": d, "at_mm": pt.tolist()})
            if len(regions) >= top_k:
                break
    best, location = hits_list[0]
    return best, location, regions, len(samples)


def positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def positive(value):
    number = float(value)
    if not isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("expected finite positive mm")
    return number


def json_metric(value):
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {k: json_metric(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_metric(item) for item in value]
    value = float(value)
    return value if isfinite(value) else None


def file_format_group(path):
    suffix = path.suffix.lower()
    if suffix == ".stl":
        return "stl"
    if suffix in (".step", ".stp"):
        return "step"
    return suffix


def write_json_report(args, status, checks, checked=(), unchecked=(), *, backend_skipped=False):
    print(json.dumps({
        "schema_version": 1,
        "status": status,
        "exit_code": EXIT_CODES[status],
        "backend_skipped": bool(backend_skipped),
        "inputs": [str(path) for path in args.files] if args else [],
        "process": args.process if args else None,
        "material": args.material if args else None,
        "checks": checks,
        "checked": sorted(checked),
        "unchecked": sorted(unchecked),
    }, allow_nan=False))


class CheckParser(argparse.ArgumentParser):
    def __init__(self, json_output):
        super().__init__(description=__doc__)
        self.json_output = json_output
        self.parsed = None

    def error(self, message):
        if not self.json_output:
            super().error(message)
        write_json_report(self.parsed, REVIEW, [{
            "status": REVIEW, "target": [], "category": "arguments", "detail": message, "metrics": {},
        }])
        self.exit(EXIT_CODES[REVIEW])


@contextmanager
def backend_diagnostics():
    # OCCT can print directly to the native stdout file descriptor.
    with redirect_stdout(sys.stderr):
        saved = os.dup(1)
        try:
            os.dup2(sys.stderr.fileno(), 1)
            yield
        finally:
            os.dup2(saved, 1)
            os.close(saved)


def main():
    options = sys.argv[1:]
    end = options.index("--") if "--" in options else len(options)
    json_requested = any(arg.partition("=")[0] in ("--j", "--js", "--jso", "--json") for arg in options[:end])
    if np is None and not json_requested:
        print("REVIEW: NumPy required (no packages installed automatically)")
        return 2
    parser = CheckParser(json_requested)
    parser.add_argument("files", nargs="+", type=Path, help="relative to cwd first, then skill root, or absolute")
    parser.add_argument("--process", choices=["FDM", "CNC"])
    parser.add_argument("--material")
    parser.add_argument("--wall", type=positive, help="declared minimum wall in mm")
    parser.add_argument("--measure-wall", action="store_true", help="sample STL wall thickness")
    parser.add_argument("--wall-samples", type=positive_int, default=MAX_WALL_SAMPLES,
                        help=f"maximum faces sampled per STL for wall thickness (default: {MAX_WALL_SAMPLES})")
    parser.add_argument("--width", type=positive, help="extrusion line width in mm")
    parser.add_argument("--loaded", action="store_true")
    parser.add_argument("--z-tension", action="store_true")
    parser.add_argument("--corner", type=float, nargs=2, metavar=("INNER_R", "TOOL_R"))
    parser.add_argument("--fit", type=positive, nargs=3, metavar=("HOLE_MIN", "SHAFT_MAX", "C_REQUIRED"))
    parser.add_argument("--obstacle", nargs="+", action="extend", default=[], type=Path, metavar="FILE",
                        help="read-only reference parts (may be multi-solid/multi-shell) for interference only")
    parser.add_argument("--json", action="store_true", help="write one JSON report to stdout")
    args = parser.parse_args()
    parser.parsed = args
    if np is None:
        write_json_report(args, REVIEW, [{
            "status": REVIEW, "target": [], "category": "dependency",
            "detail": "NumPy required (no packages installed automatically)", "metrics": {},
        }])
        return EXIT_CODES[REVIEW]
    if bool(args.process) != bool(args.material and args.material.strip()):
        parser.error("specify process and material together")
    if args.obstacle:
        design_formats = {file_format_group(path) for path in args.files}
        obstacle_formats = {file_format_group(path) for path in args.obstacle}
        if not (design_formats <= {"stl", "step"} and obstacle_formats <= {"stl", "step"}
                and len(design_formats | obstacle_formats) == 1):
            parser.error("design files and --obstacle files must use the same geometry format (STL with STL, or STEP with STEP)")
    fdm = args.process == "FDM"
    if not fdm and (args.width or args.loaded or args.z_tension or (args.wall and not args.measure_wall)):
        parser.error("wall and layer options require FDM")
    if args.loaded and not (args.wall or args.measure_wall):
        parser.error("--loaded requires --wall or --measure-wall")
    if args.corner and (args.process != "CNC" or not np.isfinite(args.corner).all()
                        or args.corner[0] < 0 or args.corner[1] <= 0):
        parser.error("use CNC with nonnegative inner R and positive tool R")
    if args.json:
        with backend_diagnostics():
            status, records, checked, unchecked, backend_skipped = run_checks(args)
        write_json_report(args, status, records, checked, unchecked, backend_skipped=backend_skipped)
    else:
        status, _, checked, unchecked, backend_skipped = run_checks(args)
        if backend_skipped:
            print("WARNING BACKEND_SKIPPED: STEP inputs were not checked because build123d/cadquery is unavailable.",
                  file=sys.stderr)
        print("RESULT", status, "checked=" + ",".join(sorted(checked or {"none"})),
              "unchecked=" + ",".join(sorted(unchecked)))
    return EXIT_CODES[status]


def run_checks(args):
    fdm = args.process == "FDM"
    states = []
    records = []
    checked = set()
    unchecked = {"motion", "tool_access", "strength", "mesh_self_intersection", "wall_extraction"}
    for name, available in (("declared_wall", args.wall), ("declared_fit", args.fit),
                            ("declared_corner", args.corner)):
        (checked if available else unchecked).add(name)
    if args.z_tension:
        checked.add("declared_z_tension")
    if not args.json and fdm and len(args.files) > 1:
        print("NOTE FDM overhang uses each STL local min_Z as its own bed plane")

    def report(state, category, detail, target=(), **metrics):
        states.append(state)
        if args.json:
            records.append({"status": state, "target": list(target), "category": category, "detail": detail,
                            "metrics": {name: json_metric(value) for name, value in metrics.items()}})
        else:
            print(state, detail)

    if not args.json:
        print("scope=static units=mm", args.process or "geometry-only", *([args.material] if args.material else []))
    fdm_wall_limit = (4 if args.loaded else 3) * (args.width or 0.4) if fdm else None
    cnc_wall_limit = CNC_DEFAULT_WALL_MM if (args.process == "CNC" and args.wall is None) else None
    if args.wall and fdm:
        report(FAIL if args.wall + 1e-10 < fdm_wall_limit else PASS, "declared_wall",
               f"declared wall={args.wall:g} minimum={fdm_wall_limit:g}",
               declared_wall_mm=args.wall, minimum_mm=fdm_wall_limit)
    if args.z_tension:
        report(REVIEW, "declared_z_tension", "declared Z tension, check layer strength")
    if args.corner:
        r, tool = args.corner
        state = FAIL if r < tool else REVIEW if r < 1.1 * tool else PASS
        report(state, "declared_corner", f"declared inner_R={r:g} tool_R={tool:g}",
               inner_radius_mm=r, tool_radius_mm=tool)
    if args.fit:
        hole, shaft, required = args.fit
        report(FAIL if hole - shaft + 1e-10 < required else PASS, "declared_fit",
               f"declared diametral_Cmin={hole-shaft:.6g} required={required:g}",
               diametral_cmin_mm=hole-shaft, required_mm=required)
    parts = []
    obstacles = []
    walls_measured = 0
    backend_skipped = False
    for i, path in enumerate(args.files, 1):
        label = f"{i}:{path.name}"
        target = (label,)
        if args.measure_wall and path.suffix.lower() in (".step", ".stp"):
            report(REVIEW, "wall_measurement", f"{label} wall measurement only supports STL", target)
        try:
            part = load(resolve_input(path), fdm)
        except (ValueError, OSError) as exc:
            checked.add(f"geometry_for_{i}")
            if len(args.files) + len(args.obstacle) > 1:
                unchecked.add(f"pairing_for_{i}")
            report(FAIL, "geometry", f"{label} {exc}", target)
        except Exception as exc:  # Optional CAD kernel or unavailable backend.
            unchecked.add(f"geometry_for_{i}")
            if len(args.files) + len(args.obstacle) > 1:
                unchecked.add(f"pairing_for_{i}")
            is_skipped = STEP_BACKEND_HINT in str(exc)
            backend_skipped |= is_skipped
            prefix = "BACKEND_SKIPPED: " if is_skipped else ""
            report(REVIEW, "geometry", f"{label} {prefix}{exc}", target)
        else:
            report(REVIEW if part[4] else PASS, "geometry", f"{label} {part[3]}", target, **part[6])
            checked.add(f"geometry_for_{i}")
            if fdm:
                (checked if part[5] is not None else unchecked).add(f"overhang_for_{i}")
            parts.append((label, part))
            if args.measure_wall and part[5] is not None:
                faces, _, normals = part[5]
                if len(faces) > MAX_WALL_FACES:
                    report(REVIEW, "wall_measurement", f"{label} wall measurement skipped: face budget {MAX_WALL_FACES} exceeded",
                           target, faces=len(faces), max_faces=MAX_WALL_FACES)
                    continue
                measurement = measure_wall(faces, normals, max_samples=args.wall_samples)
                if measurement is None:
                    report(REVIEW, "wall_measurement", f"{label} wall measurement found no opposing parallel wall", target)
                    continue
                walls_measured += 1
                thickness, point, thin_regions, sample_count = measurement
                xyz = ", ".join(f"{coordinate:.6g}" for coordinate in point)
                detail = f"{label} measured_min_wall_mm={thickness:.6g} at_mm=({xyz})"
                thresholds = [(name, limit) for name, limit in (
                    ("FDM_minimum_mm", fdm_wall_limit),
                    ("CNC_minimum_mm", cnc_wall_limit),
                    ("declared_wall_mm", args.wall),
                ) if limit is not None]
                metrics = {"measured_min_wall_mm": thickness, "at_mm": point.tolist(),
                           "thin_regions": thin_regions, "wall_samples": sample_count}
                if not thresholds:
                    report(PASS, "wall_measurement", detail, target, **metrics)
                for name, limit in thresholds:
                    report(FAIL if thickness < limit - EPS else PASS, "wall_measurement",
                           f"{detail} {name}={limit:g}", target, **metrics, **{name: limit})
    if args.measure_wall and walls_measured == len(args.files):
        unchecked.remove("wall_extraction")
        checked.add("wall_extraction")

    for j, path in enumerate(args.obstacle, 1):
        label = f"obs{j}:{path.name}"
        target = (label,)
        try:
            obs = load_obstacle(resolve_input(path))
        except (ValueError, OSError) as exc:
            checked.add(f"obstacle_for_{j}")
            unchecked.add(f"pairing_for_obs{j}")
            report(FAIL, "obstacle", f"{label} {exc}", target)
        except Exception as exc:  # Optional CAD kernel or unavailable backend.
            unchecked.add(f"obstacle_for_{j}")
            unchecked.add(f"pairing_for_obs{j}")
            is_skipped = STEP_BACKEND_HINT in str(exc)
            backend_skipped |= is_skipped
            prefix = "BACKEND_SKIPPED: " if is_skipped else ""
            report(REVIEW, "obstacle", f"{label} {prefix}{exc}", target)
        else:
            report(REVIEW if obs[4] else PASS, "obstacle", f"{label} {obs[3]}", target, **obs[6])
            checked.add(f"obstacle_for_{j}")
            obstacles.append((label, obs))

    def pair_gap(metrics):
        if "minimum_distance_mm" in metrics:
            return float(metrics["minimum_distance_mm"])
        if "gap_lower_bound_mm" in metrics:
            return float(metrics["gap_lower_bound_mm"])
        return 0.0

    design_min_gap = {label: np.inf for label, _ in parts}
    obstacle_min_gap = {label: np.inf for label, _ in obstacles}

    for (x, a), (y, b) in combinations(parts, 2):
        try:
            state, reason, metrics = pair(a, b)
        except Exception as exc:
            state, reason, metrics = REVIEW, f"solver error {exc}", {}
        pair_id = f"pair_{x.split(':')[0]}_{y.split(':')[0]}"
        checked.add(pair_id)
        if state == REVIEW:
            unchecked.add(f"{pair_id}_resolution")
        report(state, "pair", f"{x} <> {y} {reason}", (x, y), **metrics)
        gap = pair_gap(metrics)
        design_min_gap[x] = min(design_min_gap[x], gap)
        design_min_gap[y] = min(design_min_gap[y], gap)

    for x, a in parts:
        for y, b in obstacles:
            try:
                state, reason, metrics = pair(a, b)
            except Exception as exc:
                state, reason, metrics = REVIEW, f"solver error {exc}", {}
            pair_id = f"pair_{x.split(':')[0]}_{y.split(':')[0]}"
            checked.add(pair_id)
            if state == REVIEW:
                unchecked.add(f"{pair_id}_resolution")
            report(state, "pair", f"{x} <> {y} {reason}", (x, y), **metrics)
            gap = pair_gap(metrics)
            design_min_gap[x] = min(design_min_gap[x], gap)
            obstacle_min_gap[y] = min(obstacle_min_gap[y], gap)

    # Bidirectional assembly connectivity check: catch isolated design parts and floating obstacles.
    if parts and (len(parts) + len(obstacles)) >= 2:
        checked.add("assembly_connectivity")
        for label, gap in design_min_gap.items():
            if isfinite(gap) and gap > CONNECTIVITY_GAP_MM + EPS:
                report(REVIEW, "assembly_connectivity",
                       f"{label} isolated/floating min_gap_mm={gap:.6g} threshold_mm={CONNECTIVITY_GAP_MM:g}",
                       (label,), min_gap_mm=gap, threshold_mm=CONNECTIVITY_GAP_MM)
        for label, gap in obstacle_min_gap.items():
            if isfinite(gap) and gap > CONNECTIVITY_GAP_MM + EPS:
                report(REVIEW, "assembly_connectivity",
                       f"{label} obstacle isolated/floating from design parts min_gap_mm={gap:.6g} threshold_mm={CONNECTIVITY_GAP_MM:g}",
                       (label,), min_gap_mm=gap, threshold_mm=CONNECTIVITY_GAP_MM)

    status = FAIL if FAIL in states else REVIEW if REVIEW in states else PASS
    return status, records, checked, unchecked, backend_skipped


if __name__ == "__main__":
    sys.exit(main())
