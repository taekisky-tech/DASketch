"""DA Studio vector icons: crisp at toolbar scale, no external assets."""
from PySide6.QtCore import QByteArray, Qt, QSize
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QToolBar

SHAPES={
"link": '<path d="M10 8l3-3a4 4 0 016 6l-3 3M14 16l-3 3a4 4 0 01-6-6l3-3M9 15l6-6"/>',
"unlink": '<path d="M10 7l3-3a4 4 0 016 6l-2 2M14 17l-3 3a4 4 0 01-6-6l2-2M4 4l16 16" stroke="#d06052"/>',
"sync": '<path d="M3 7h7v10H3zM10 12h11m-4-4 4 4-4 4" stroke="#368cbe"/>',
"edit": '<path d="M3 20V5h18v15H3M7 20V11h5v9M16 9h5v5h-5z"/><path d="M14 18l6-6 2 2-6 6-3 1z" stroke="#3989bd"/>',
"levels": '<path d="M4 20h16M6 18V5h12v13M6 10h12M6 14h12M10 7h4M10 12h4M10 16h4"/>',
"slab": '<path d="M3 12l10-6 8 5-10 6zM3 12v4l8 5 10-6v-4M11 17v4" fill="#9ec6de"/>',
"history": '<circle cx="12" cy="12" r="8"/><path d="M12 6v7l4 2M3 4v5h5"/>',
"recover": '<path d="M4 12l8-8 8 8-8 8z"/><path d="M8 12l3 3 5-6" stroke="#2e9767"/>',
"pause": '<path d="M8 5v14M16 5v14" stroke-width="4" stroke="#ca8b3b"/>',
"export": '<path d="M5 4h10l4 4v12H5zM15 4v5h4M12 8v8m-3-3 3 3 3-3"/>',
"convert": '<path d="M3 18h8V8H3zM14 9l4-3 4 3v7l-4 3-4-3zM14 9l4 3 4-3M18 12v7" stroke="#3989bd"/>',
"check": '<circle cx="12" cy="12" r="8"/><path d="M8 12l3 3 5-6" stroke="#2e9767"/>',
"preview": '<path d="M2 12q10-14 20 0-10 14-20 0z"/><circle cx="12" cy="12" r="4" stroke="#3989bd"/>',
}
def icon(key):
    svg='<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"><g fill="none" stroke="#647e92" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'+SHAPES[key]+'</g></svg>'
    result=QIcon()
    for size in (24,48):
        pix=QPixmap(size,size);pix.fill(Qt.transparent)
        painter=QPainter(pix);QSvgRenderer(QByteArray(svg.encode())).render(painter);painter.end()
        result.addPixmap(pix)
    return result

def decorate(action,key,tip=None):
    action.setIcon(icon(key));action.setToolTip(tip or action.text())
    return action

def configure(toolbar):
    toolbar.setMovable(True);toolbar.setFloatable(True)
    toolbar.setIconSize(QSize(24,24));toolbar.setToolButtonStyle(Qt.ToolButtonIconOnly)
    return toolbar
