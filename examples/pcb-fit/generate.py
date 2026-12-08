"""Rebuild the four synthetic fixtures in mm. Requires build123d."""
from pathlib import Path

from build123d import Axis, Solid, export_step, export_stl

HERE = Path(__file__).resolve().parent
OUT = HERE / "models"
BOARD_WIDTH = 46.0
BOARD_DEPTH = 30.0
BOARD_THICKNESS = 1.6


def block(x_size, y_size, height, z0, radius=0):
    shape = Solid.make_box(x_size, y_size, height)
    if radius:
        shape = shape.fillet(radius, shape.edges().filter_by(Axis.Z))
    return shape.translate((-x_size / 2, -y_size / 2, z0))


def board():
    shape = block(BOARD_WIDTH, BOARD_DEPTH, BOARD_THICKNESS, 5)
    for x in (-18, 18):
        for y in (-10, 10):
            bore = Solid.make_cylinder(1.6, 4).translate((x, y, 4))
            shape = shape.cut(bore)
    return shape


def tray(inner_width):
    shell = block(51, 40, 13, 0, 3.0)
    pocket = block(inner_width, 36, 13, 2, 1.5)
    notch = block(12, 6, 7, 7.8).translate((0, -19, 0))
    return shell.cut(pocket).cut(notch)


def save(name, part):
    if not part.is_valid or len(part.solids()) != 1:
        raise ValueError(f"Expected one valid solid for {name}")
    if not export_step(part, OUT / f"{name}.step"):
        raise RuntimeError(f"Could not export {name}.step")
    if not export_stl(part, OUT / f"{name}.stl", tolerance=0.02, angular_tolerance=0.25):
        raise RuntimeError(f"Could not export {name}.stl")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    save("board", board())
    for name, width in [("tight", 45.6), ("touch", 46.0), ("clear", 46.6)]:
        save(name, tray(width))
        print(f"{name}: {(width-BOARD_WIDTH)/2:+.2f} mm nominal X gap per side")
