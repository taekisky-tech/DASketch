# SPDX-License-Identifier: GPL-3.0-or-later
"""Draw the original DASketch icon and generate the Windows multi-size ICO."""

import struct
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

ICON_DIR = Path(__file__).resolve().parents[1] / "resources" / "icons"
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def draw(size):
    canvas = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.transparent)
    with QPainter(canvas) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.scale(size / 128, size / 128)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#14243A"))
        painter.drawRoundedRect(2, 2, 124, 124, 25, 25)
        faces = (
            ("#ABF1D8", [(26, 48), (65, 25), (101, 46), (62, 70)]),
            ("#52C19C", [(26, 48), (62, 70), (62, 106), (26, 84)]),
            ("#219C83", [(62, 70), (101, 46), (101, 82), (62, 106)]),
        )
        painter.setPen(QPen(QColor("#14243A"), 3.5, Qt.SolidLine,
                            Qt.RoundCap, Qt.RoundJoin))
        for color, points in faces:
            painter.setBrush(QColor(color))
            painter.drawPolygon(QPolygonF([QPointF(*point) for point in points]))
        painter.setPen(QPen(QColor("#F3B876"), 7, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(57, 53), QPointF(77, 41))
    return canvas


def main():
    entries = []
    payloads = []
    count = len(SIZES) - 1
    offset = 6 + 16 * count
    for size in SIZES:
        path = ICON_DIR / f"dasketch_{size}.png"
        if not draw(size).save(str(path)):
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
