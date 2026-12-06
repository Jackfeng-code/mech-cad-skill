"""Render STL parts in common assembly coordinates to a four-view PNG."""
import argparse
from pathlib import Path
import sys


def render(parts, out):
    import numpy as np
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    from matplotlib.patches import Patch

    count = len(parts)
    palette = (plt.get_cmap("tab20")(np.arange(count))[:, :3] if count <= 20
               else plt.get_cmap("hsv")(np.arange(count) / count)[:, :3])
    faces = np.concatenate([faces for _, faces in parts])
    colors = np.repeat(palette, [len(faces) for _, faces in parts], axis=0)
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
            projected = faces @ np.column_stack((right, up))
            depth_order = np.argsort(faces.mean(axis=1) @ toward_camera, kind="stable")
            intensity = 0.62 + 0.38 * np.abs(normals @ toward_camera)
            shaded = (colors * intensity[:, None])[depth_order]
            ax.add_collection(PolyCollection(projected[depth_order], facecolors=shaded,
                                             edgecolors="face", linewidths=0.2))
            ax.autoscale_view()
            ax.set_aspect("equal")
            ax.set_title(title)
            if xlabel:
                ax.set(xlabel=f"{xlabel} (mm)", ylabel=f"{ylabel} (mm)")
                ax.ticklabel_format(useOffset=False)
            else:
                ax.set_axis_off()
        handles = [Patch(facecolor=color, label=f"{i}: {path.name}")
                   for i, ((path, _), color) in enumerate(zip(parts, palette), 1)]
        fig.legend(handles=handles, loc="lower center", ncols=cols, frameon=False)
        fig.tight_layout(rect=(0, (0.26 * legend_rows + 0.15) / height, 1, 1))
        fig.savefig(out, format="png", dpi=160)
    finally:
        plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path, help="STLs in common coordinates, in mm")
    parser.add_argument("--out", required=True, type=Path, help="output PNG, relative to cwd")
    args = parser.parse_args()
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
        render(parts, Path.cwd() / args.out)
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
