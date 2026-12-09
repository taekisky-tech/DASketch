# SPDX-License-Identifier: GPL-3.0-or-later
"""A lightweight startup screen that closes when the viewport draws."""

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QSplashScreen

from core.brand import APP_NAME
from core.version import __version__


def show_splash(icon) -> QSplashScreen:
    canvas = QPixmap(320, 270)
    canvas.fill(QColor("#071C36"))
    with QPainter(canvas) as painter:
        logo = QRect(60, 14, 200, 200)
        if icon.isNull():
            painter.setPen(QColor("#F5FAFC"))
            painter.setFont(QFont("Segoe UI", 28, QFont.Weight.DemiBold))
            painter.drawText(logo, Qt.AlignCenter, APP_NAME)
        else:
            icon.paint(painter, logo)
        painter.setPen(QColor("#D9FF31"))
        painter.setFont(QFont("Segoe UI", 11))
        painter.drawText(QRect(0, 224, 320, 25), Qt.AlignCenter, __version__)
    splash = QSplashScreen(canvas, Qt.WindowStaysOnTopHint)
    splash.show()
    return splash
