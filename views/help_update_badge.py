"""Trailing half-height UP marks for Help menu update commands."""
from __future__ import annotations
import os,sys,time,json,threading,subprocess
from pathlib import Path
from PySide6.QtCore import QObject,Signal,Slot,QRectF,Qt,QByteArray
from PySide6.QtGui import QPainter,QIcon
from PySide6.QtWidgets import QProxyStyle,QStyle,QStyleOptionMenuItem
from PySide6.QtSvg import QSvgRenderer

_SVG=b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#b737f4"/><stop offset="1" stop-color="#20e9fa"/></linearGradient></defs><path fill="url(#g)" d="M23 1 10 24H17V45Q17 49 13 49Q9 49 9 45V28H0V52Q0 64 13 64Q26 64 26 52V24H36ZM38 28H50Q64 28 64 41Q64 53 51 53H47V64H38ZM47 36V45H50Q55 45 55 40Q55 36 50 36Z" fill-rule="evenodd"/></svg>"""
class HelpBadgeStyle(QProxyStyle):
    def __init__(self,menu):
        super().__init__()
        self.setParent(menu);self.menu=menu
        self.svg=QSvgRenderer(QByteArray(_SVG),self)
    def marked(self,option):
        for action in self.menu.actions():
            if action.property("update_available") and option.text==action.text():
                return action
        return None
    @staticmethod
    def parts(action):
        prefix=action.property("update_prefix") or action.text()
        return prefix,action.text()[len(prefix):]
    def sizeFromContents(self,kind,option,size,widget=None):
        result=super().sizeFromContents(kind,option,size,widget)
        if kind==QStyle.CT_MenuItem and isinstance(option,QStyleOptionMenuItem) and self.marked(option):
            result.setWidth(result.width()+round(option.fontMetrics.height()*.5)+14)
        return result
    def drawControl(self,element,option,painter,widget=None):
        if element==QStyle.CE_MenuItem and isinstance(option,QStyleOptionMenuItem):
            action=self.marked(option)
            if action:
                prefix,suffix=self.parts(action)
                clone=QStyleOptionMenuItem(option);mark=max(1.,option.fontMetrics.height()*.5)
                gap=" "
                while option.fontMetrics.horizontalAdvance(gap)<mark+12:gap+=" "
                clone.text=prefix+gap+suffix.lstrip()
                super().drawControl(element,clone,painter,widget)
                # Qt menu text starts after its check/icon column and frame margin.
                left=option.rect.x()+max(option.maxIconWidth,0)+10
                x=left+option.fontMetrics.horizontalAdvance(prefix)+3
                self.svg.render(painter,QRectF(x,option.rect.center().y()-mark*.5,mark,mark))
                return
        super().drawControl(element,option,painter,widget)

class HelpUpdateBadges(QObject):
    result=Signal(str,object,object)
    def __init__(self,window,menu):
        super().__init__(window);self.window=window;self.menu=menu;self.actions={};self.last=float("-inf");self.busy=False
        self.style=HelpBadgeStyle(menu);menu.setStyle(self.style)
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
        if key=="studio":
            action.setText(prefix+(" v"+str(current).removeprefix("v") if current and parse_version(str(current)) else ""))
        action.setProperty("update_available",bool(current and available and is_newer(str(available),str(current))))
        action.setToolTip(action.text()+((" · 새 버전 v"+str(available).removeprefix("v")) if action.property("update_available") else ""))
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
