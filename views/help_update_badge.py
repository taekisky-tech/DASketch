"""Trailing half-height UP marks for Help menu update commands."""
from __future__ import annotations
import os,sys,time,json,threading,subprocess
from pathlib import Path
from PySide6.QtCore import QObject,Signal,Slot,QRectF,Qt,QByteArray
from PySide6.QtGui import QPainter,QIcon
from PySide6.QtWidgets import QMenu,QStyle,QStyleOptionMenuItem
from PySide6.QtSvg import QSvgRenderer

_SVG=b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#b737f4"/><stop offset="1" stop-color="#20e9fa"/></linearGradient></defs><path fill="url(#g)" d="M23 1 10 24H17V45Q17 49 13 49Q9 49 9 45V28H0V52Q0 64 13 64Q26 64 26 52V24H36ZM38 28H50Q64 28 64 41Q64 53 51 53H47V64H38ZM47 36V45H50Q55 45 55 40Q55 36 50 36Z" fill-rule="evenodd"/></svg>"""
class HelpBadgeMenu(QMenu):
    """Use the application's normal menu style; decorate only update rows.

    A per-menu proxy style can take a native Windows popup out of the
    application's theme and produce invisible menu text. Never replace the
    menu's style or palette. Only paint the small SVG after Qt draws the menu.
    """
    def __init__(self, title, parent=None):
        super().__init__(title, parent)
        self.svg = QSvgRenderer(QByteArray(_SVG), self)

    def paintEvent(self, event):
        super().paintEvent(event)
        marked = [a for a in self.actions() if a.isVisible() and
                  a.property("update_available")]
        if not marked:
            return
        painter = QPainter(self)
        try:
            for action in marked:
                rect = self.actionGeometry(action)
                if rect.isEmpty():
                    continue
                option = QStyleOptionMenuItem()
                self.initStyleOption(option, action)
                mark = max(1.0, option.fontMetrics.height() * .5)
                prefix = action.property("update_prefix") or action.text()
                style = self.style()
                # Fusion reserves a native check/icon column even when every
                # action has no icon; stylesheet menus use a narrower column.
                if style.metaObject().className() == "QStyleSheetStyle":
                    left = rect.x() + max(option.maxIconWidth, 0) + 14
                else:
                    icon_width = style.pixelMetric(QStyle.PM_SmallIconSize, option, self)
                    left = rect.x() + max(option.maxIconWidth, icon_width) + 12
                x = left + option.fontMetrics.horizontalAdvance(prefix) + 5
                # Keep the badge inside the reserved text gap and menu row.
                self.svg.render(painter, QRectF(x, rect.center().y() - mark*.5, mark, mark))
        finally:
            painter.end()


class HelpUpdateBadges(QObject):
    result=Signal(str,object,object)
    def __init__(self,window,menu):
        super().__init__(window);self.window=window;self.menu=menu;self.actions={};self.last=float("-inf");self.busy=False
        menu.aboutToShow.connect(self.refresh);self.result.connect(self.apply,Qt.QueuedConnection)
    def register(self,key,action,prefix,current=None):
        self.actions[key]=action;action.setProperty("update_prefix",prefix);action.setProperty("update_available",False)
        self.apply(key,current,None)
    @Slot(str,object,object)
    def apply(self,key,current,available):
        from core.update_check import is_newer,parse_version
        action=self.actions.get(key)
        if action is None:return
        prefix=action.property("update_prefix")
        available_now = bool(current and available and is_newer(str(available),str(current)))
        suffix = " v"+str(current).removeprefix("v") if key=="studio" and current and parse_version(str(current)) else ""
        action.setProperty("update_available", available_now)
        # NBSPs reserve a native text-layout gap for the overlay without
        # changing QAction dispatch, shortcut, theme or menu geometry logic.
        gap = "\u00a0" * 7 if available_now else ""
        action.setText(prefix + gap + suffix)
        action.setAccessibleName(prefix + suffix) if hasattr(action, "setAccessibleName") else None
        action.setToolTip(prefix+suffix+((" · 새 버전 v"+str(available).removeprefix("v")) if action.property("update_available") else ""))
        self.menu.updateGeometry();self.menu.update()
    def refresh(self):
        if self.busy or time.monotonic()-self.last<300 or os.environ.get("DASTUDIO_ISOLATED_PAIR")=="1":return
        self.last=time.monotonic();self.busy=True
        def work():
            from core.version import __version__
            from core.update_check import fetch_latest
            try:
                try:remote=fetch_latest().version
                except Exception:remote=None
                self.result.emit("sketch",__version__,remote)
                try:
                    from plugins.dastudio_link.update_addon import selected_version,_installed_exe
                    current=selected_version();available=None
                    exe=Path(sys.executable).resolve()
                    updater=exe.parent/"DAStudioAddonUpdater.exe"
                    if sys.platform=="win32" and _installed_exe(exe) and updater.is_file():
                        run=subprocess.run([str(updater),"--installed","--inspect"],capture_output=True,timeout=25,creationflags=0x08000000)
                        if run.returncode==0 and len(run.stdout)<16384:
                            data=json.loads(run.stdout.decode("utf8"));available=data.get("available")
                    self.result.emit("studio",current,available)
                except Exception:
                    pass
            finally:self.busy=False
        threading.Thread(target=work,daemon=True).start()

def install(window,menu):
    badges=HelpUpdateBadges(window,menu);window._help_update_badges=badges;return badges
