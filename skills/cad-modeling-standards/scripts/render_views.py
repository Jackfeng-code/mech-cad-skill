"""Render STL parts in common assembly coordinates to a four-view PNG."""
import argparse
from math import isfinite
from pathlib import Path
import sys

PALETTE = ("#587991", "#a2adb7", "#af7957", "#a09485",
           "#497977", "#97646a", "#7b845f", "#776780")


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
    return projected[chosen[:, None] // 3, corners[chosen % 3]]


def draw_depth_layers(ax, projected, shaded, segments):
    import numpy as np
    from matplotlib.collections import LineCollection, PolyCollection

    face_depth = projected[:, :, 2].mean(axis=1)
    edge_depth = segments[:, :, 2].mean(axis=1)
    depth = projected[:, :, 2]
    boundaries = np.linspace(depth.min(), depth.max(), 33)[1:-1]
    face_order = np.argsort(face_depth, kind="stable")
    edge_order = np.argsort(edge_depth, kind="stable")
    face_splits = np.split(face_order, np.searchsorted(face_depth[face_order], boundaries))
    edge_splits = np.split(edge_order, np.searchsorted(edge_depth[edge_order], boundaries))
    # Equal zorder preserves insertion order across both types of collection.
    for faces, edges in zip(face_splits, edge_splits):
        if faces.size:
            ax.add_collection(PolyCollection(projected[faces, :, :2], facecolors=shaded[faces],
                                             edgecolors="face", linewidths=0.2, zorder=1))
        if edges.size:
            ax.add_collection(LineCollection(segments[edges, :, :2], colors="#1f2933",
                                             linewidths=0.4, alpha=0.75, zorder=1), autolim=False)


def render(parts, out, section=None):
    import numpy as np
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgb
    from matplotlib.patches import Patch

    count = len(parts)
    palette = np.array([to_rgb(PALETTE[i % len(PALETTE)]) for i in range(count)])
    faces = np.concatenate([faces for _, faces in parts])
    owners = np.repeat(np.arange(count), [len(faces) for _, faces in parts])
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
    views = [
        ("Front", (1, 0, 0), (0, 0, 1), "X", "Z"),
        ("Top", (1, 0, 0), (0, 1, 0), "X", "Y"),
        ("Right", (0, 1, 0), (0, 0, 1), "Y", "Z"),
        ("Isometric", (1, 1, 0), (-1, 1, 2), "", ""),
    ]
    cols = min(4, count)
    legend_rows = (count + cols - 1) // cols
    height = 8 + 0.34 * legend_rows
    fig, axes = plt.subplots(2, 2, figsize=(11, height))
    try:
        for ax, (title, right, up, xlabel, ylabel) in zip(axes.flat, views):
            right = np.asarray(right, dtype=float)
            up = np.asarray(up, dtype=float)
            right /= np.linalg.norm(right)
            up /= np.linalg.norm(up)
            toward_camera = np.cross(right, up)
            mask = (normals @ toward_camera) > 1e-9
            if not np.any(mask):
                mask[:] = True
            visible_faces, visible_colors, visible_normals = faces[mask], colors[mask], normals[mask]
            projected = visible_faces @ np.column_stack((right, up, toward_camera))
            intensity = 0.62 + 0.38 * np.abs(visible_normals @ toward_camera)
            shaded = visible_colors * intensity[:, None]
            segments = feature_segments(vertex_ids[mask], projected, visible_normals)
            draw_depth_layers(ax, projected, shaded, segments)
            ax.autoscale_view()
            ax.set_aspect("equal")
            ax.set_title(title + suffix)
            if xlabel:
                ax.set(xlabel=f"{xlabel} (mm)", ylabel=f"{ylabel} (mm)")
                ax.ticklabel_format(useOffset=False)
            else:
                ax.set_axis_off()
        handles = [Patch(facecolor=color, label=f"{i}: {path.name}")
                   for i, ((path, _), color) in enumerate(zip(parts, palette), 1)]
        fig.legend(handles=handles, loc="lower center", ncols=cols, frameon=False)
        fig.tight_layout(rect=(0, (0.26 * legend_rows + 0.15) / height, 1, 1))
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out, format="png", dpi=160)
    finally:
        plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path, help="STLs in common coordinates, in mm")
    parser.add_argument("--out", required=True, type=Path, help="output PNG, relative to cwd")
    parser.add_argument("--section", type=parse_section, metavar="AXIS=VALUE",
                        help="clip triangles to coordinates >= VALUE, or <= VALUE with -AXIS=VALUE")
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
        render(parts, Path.cwd() / args.out, args.section)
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
