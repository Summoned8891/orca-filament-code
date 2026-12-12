"""Generate ready-to-use binary STL stamp Modifier templates for OrcaSlicer."""

from __future__ import annotations

import os
import struct


def write_box_stl(path: str, sx: float, sy: float, sz: float) -> None:
    hx, hy, hz = sx / 2.0, sy / 2.0, sz / 2.0
    v = [
        (-hx, -hy, -hz),
        (hx, -hy, -hz),
        (hx, hy, -hz),
        (-hx, hy, -hz),
        (-hx, -hy, hz),
        (hx, -hy, hz),
        (hx, hy, hz),
        (-hx, hy, hz),
    ]
    tris = [
        ((0, 0, -1), (0, 2, 1)),
        ((0, 0, -1), (0, 3, 2)),
        ((0, 0, 1), (4, 5, 6)),
        ((0, 0, 1), (4, 6, 7)),
        ((0, -1, 0), (0, 1, 5)),
        ((0, -1, 0), (0, 5, 4)),
        ((0, 1, 0), (2, 3, 7)),
        ((0, 1, 0), (2, 7, 6)),
        ((-1, 0, 0), (0, 4, 7)),
        ((-1, 0, 0), (0, 7, 3)),
        ((1, 0, 0), (1, 2, 6)),
        ((1, 0, 0), (1, 6, 5)),
    ]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        header = f"Filament Code Stamp {sx}x{sy}x{sz}mm".encode("ascii").ljust(80, b"\x00")[:80]
        f.write(header)
        f.write(struct.pack("<I", len(tris)))
        for normal, (a, b, c) in tris:
            f.write(struct.pack("<3f", *normal))
            f.write(struct.pack("<3f", *v[a]))
            f.write(struct.pack("<3f", *v[b]))
            f.write(struct.pack("<3f", *v[c]))
            f.write(struct.pack("<H", 0))


def main() -> None:
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stamps")
    write_box_stl(os.path.join(base, "FCODE.stl"), 24.0, 6.0, 0.6)
    write_box_stl(os.path.join(base, "FCODE_small.stl"), 16.0, 4.5, 0.6)
    write_box_stl(os.path.join(base, "FCODE_side.stl"), 24.0, 0.8, 6.0)
    print(f"Generated 3 STL stamps in {base}")


if __name__ == "__main__":
    main()
