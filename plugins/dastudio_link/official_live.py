"""Official working-copy live link launcher. User selects and owns both files."""
from __future__ import annotations
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import ctypes,hashlib,os,shutil,socket,subprocess,time,uuid
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox
from PySide6.QtGui import QAction
from .live_sync import CadConnection
from .realtime_link import RealtimeLink

def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]

def tile_cad(pid,x,y,w,h):
    if os.name!='nt':return False
    u=ctypes.windll.user32
    cbtype=ctypes.WINFUNCTYPE(ctypes.c_bool,ctypes.c_void_p,ctypes.c_void_p)
    found=[]
    def enum(hwnd,_):
        p=ctypes.c_ulong();u.GetWindowThreadProcessId(hwnd,ctypes.byref(p))
        if p.value==pid and u.IsWindowVisible(hwnd) and u.GetWindowTextLengthW(hwnd):found.append(hwnd)
        return True
    u.EnumWindows(cbtype(enum),0)
    if found:u.ShowWindow(found[0],9);u.MoveWindow(found[0],int(x),int(y),int(w),int(h),True)
    return bool(found)

def _copy(source,dest):
    before=hashlib.sha256(source.read_bytes()).digest()
    created=False
    try:
        with source.open('rb') as r:
            with dest.open('xb') as w:
                created=True;shutil.copyfileobj(r,w)
        if hashlib.sha256(dest.read_bytes()).digest()!=before or hashlib.sha256(source.read_bytes()).digest()!=before:
            raise ValueError("원본 파일 변경 중입니다. 저장 후 다시 연결하세요.")
    except Exception:
        if created:dest.unlink(missing_ok=True)
        raise

def launch(window,cli,src=None):
    """User picks a source and a new working filename. Existing originals stay untouched."""
    if getattr(window,'_dastudio_session',None) is not None:
        QMessageBox.information(window,"DA Studio","이 창은 이미 연결 준비 중이거나 연결되어 있습니다. 다른 연결은 새 창에서 시작하세요.");return
    if src is None:
        txt,_=QFileDialog.getOpenFileName(window,"DA Studio 원본 도면 선택","","CAD (*.dwg *.dxf)")
        if not txt:return
        src=Path(txt)
    try:
        src=Path(src).resolve(strict=True)
        if not src.is_file() or src.suffix.lower() not in ('.dwg','.dxf'):raise ValueError("DWG/DXF 도면을 선택하세요.")
        txt,_=QFileDialog.getSaveFileName(window,"DA Studio 작업 사본 저장",str(src.with_name(src.stem+"-연동"+src.suffix)),f"CAD (*{src.suffix.lower()})")
        if not txt:return
        dest=Path(txt).resolve()
        if dest.suffix.lower()!=src.suffix.lower():dest=dest.with_suffix(src.suffix.lower())
        if dest==src or dest.exists():raise ValueError("새 작업 사본 이름을 선택하세요. 기존 파일은 변경하지 않습니다.")
        if not dest.parent.is_dir():raise ValueError("저장 폴더가 없습니다.")
        if src.stat().st_size>100*1024*1024:raise ValueError("100MB 이하 DWG/DXF만 연결할 수 있습니다.")
        run=dest.parent/(dest.stem+"-DAStudio-"+uuid.uuid4().hex[:8]);run.mkdir()
        _copy(src,dest)
    except Exception as e:QMessageBox.warning(window,"DA Studio",str(e));return
    session=Session(window,cli,dest,run);window._dastudio_session=session;session.start()

class Session:
    def __init__(self,w,cli,copy,run):
        self.w=w;self.cli=Path(cli);self.copy=copy;self.run=run;self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="DAStudioStart")
        self.link=None;self.cad=None;self.proc=None;self.cancelled=False;self.future=None
        self.timer=QTimer(w);self.timer.setInterval(150);self.timer.timeout.connect(self.poll)
        QApplication.instance().aboutToQuit.connect(self.disconnect)
    def start(self):
        self.w.statusBar().showMessage("DA Studio: DAcad 작업 사본 열기 준비 중…")
        self.future=self.pool.submit(self._start_cad);self.timer.start()
    def _start_cad(self):
        profile=self.run/'cad-profile';profile.mkdir()
        env=dict(os.environ,CADCRAFT_CONFIG_DIR=str(profile))
        for _ in range(10):
            port=free_port();token=Path(os.environ["LOCALAPPDATA"])/f'cadcraft-control-{port}.token'
            if not token.exists():break
        else:raise RuntimeError("연동 포트를 확보하지 못했습니다.")
        with (self.run/'CAD.log').open('w',encoding='utf8') as log:
            self.proc=subprocess.Popen([str(self.cli.parent/'DAcad.exe'),'--new-window','--control',str(port)],cwd=self.cli.parent,env=env,stdout=log,stderr=subprocess.STDOUT)
        for _ in range(100):
            if self.cancelled:raise RuntimeError("연동 취소")
            if token.exists():break
            if self.proc.poll() is not None:raise RuntimeError("DAcad 실행 실패")
            time.sleep(.2)
        else:raise RuntimeError("DAcad 연결 토큰 시간 초과")
        self.cad=CadConnection(port,token,self.copy);self.cad.trace=self.run/'rpc-timings.jsonl'
        for _ in range(50):
            try:self.cad.call('ping');break
            except Exception:time.sleep(.2)
        else:raise RuntimeError("DAcad 연결 실패")
        self.cad.call('app.open',{'path':str(self.copy)})
        # Click only the exact new working-copy tab, never dismiss other user prompts.
        for _ in range(30):
            if self.cancelled:raise RuntimeError("연동 취소")
            try:
                snap=self.cad.snapshot()
                if snap.info.get('running') is not True:return snap
            except RuntimeError:
                items=self.cad.call('ui.elements',{})
                if isinstance(items,dict):items=items.get('elements',[])
                for item in items:
                    if item.get('visible') and item.get('enabled') and item.get('label','').rstrip('*')==self.copy.name:
                        x,y,w,h=item['rect'];self.cad.call('ui.click',{'x':x+w/2,'y':y+h/2});break
            time.sleep(.3)
        raise RuntimeError("DAcad 작업 사본 탭을 확인하세요. 글꼴 변경 등 대화상자를 직접 완료한 후 다시 연결하세요.")
    def poll(self):
        if not self.future or not self.future.done():return
        self.timer.stop()
        try:
            if self.cancelled:return
            snap=self.future.result()
            if not self.cad.has_compact:raise RuntimeError("DAcad 1.7.1 정식 설치가 필요합니다.")
            area=self.w.screen().availableGeometry();half=area.width()//2
            tile_cad(self.proc.pid,area.x(),area.y(),half,area.height())
            self.w.setGeometry(area.x()+half,area.y(),area.width()-half,area.height())
            self.link=RealtimeLink(self.w,self.cad,self.run)
            self.link.preview(snap,initial=True)
            stop=QAction("연결 종료",self.w);self.link.toolbar.addAction(stop);stop.triggered.connect(self.disconnect)
            self.link.timer.start()
        except Exception as ex:
            QMessageBox.warning(self.w,"DA Studio",str(ex)+"\n작업 사본은 저장되어 있으며 DAcad에서 직접 열 수 있습니다.")
            self.disconnect()
        finally:self.pool.shutdown(wait=False,cancel_futures=True)
    def disconnect(self):
        self.cancelled=True;self.timer.stop()
        if self.link is not None:
            link=self.link;link.timer.stop();link.pool.shutdown(wait=False,cancel_futures=True);link.toolbar.hide()
            self.link=None
        self.pool.shutdown(wait=False,cancel_futures=True)
        if getattr(self.w,'_dastudio_session',None) is self:self.w._dastudio_session=None
        # Do not force close or automatically save DAcad: the user's edits may be unsaved.
        self.w.statusBar().showMessage("DA Studio 연결 종료. DAcad 작업 사본은 직접 저장하세요.",5000)
