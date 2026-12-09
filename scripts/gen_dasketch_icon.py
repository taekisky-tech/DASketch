# SPDX-License-Identifier: GPL-3.0-or-later
"""Package the supplied DASketch logo as PNG sizes and a Windows ICO."""

import struct
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

ICON_DIR = Path(__file__).resolve().parents[1] / "resources" / "icons"
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def main():
    source = QImage(str(ICON_DIR / "dasketch-logo.png"))
    if source.isNull() or source.width() != source.height():
        raise ValueError("DASketch needs a readable square logo PNG")
    entries = []
    payloads = []
    count = sum(size <= 256 for size in SIZES)
    offset = 6 + 16 * count
    for size in SIZES:
        path = ICON_DIR / f"dasketch_{size}.png"
        icon = source.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if not icon.save(str(path)):
            raise OSError(f"Could not write {path}")
        if size <= 256:
            payload = path.read_bytes()
            entries.append(struct.pack("<BBBBHHII", size % 256, size % 256,
                                       0, 0, 1, 32, len(payload), offset))
            payloads.append(payload)
            offset += len(payload)
    data = struct.pack("<HHH", 0, 1, count) + b"".join(entries + payloads)
    (ICON_DIR / "dasketch.ico").write_bytes(data)


if __name__ == "__main__":
    main()
