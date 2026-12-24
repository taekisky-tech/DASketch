"""Existing DASketch window advertisement; only authenticated CAD peer requests."""
import json,os,sys,time,uuid
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from .official_live import choose_peer

class SketchPeer:
    def __init__(self,window,get_cli,launch,*,exe=None):
        self.window=window;self.get_cli=get_cli;self.launch=launch
        self.exe=Path(exe or sys.executable).resolve()
        self.root=Path(os.environ["LOCALAPPDATA"])/"DAStudio"/"SketchPeers"
        self.root.mkdir(parents=True,exist_ok=True)
        self.id=uuid.uuid4().hex;self.nonce=uuid.uuid4().hex
        self.path=self.root/(self.id+".json")
        self.request=self.path.with_suffix(".connect")
        self.timer=QTimer(window);self.timer.setInterval(250)
        self.timer.timeout.connect(self.poll);self.timer.start()
        self.publish()
        QApplication.instance().aboutToQuit.connect(self.close)

    def publish(self):
        busy=any(getattr(self.window,name,None) is not None for name in ("_dastudio_session","_dastudio_parked_session","_dastudio_picker"))
        data={"protocol":1,"pid":os.getpid(),"exe":str(self.exe),"nonce":self.nonce,"state":"busy" if busy else "idle"}
        tmp=self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data,ensure_ascii=False),encoding="utf8")
        os.replace(tmp,self.path)

    def poll(self):
        try:
            self.publish()
            if not self.request.is_file():return
            claim=self.request.with_suffix(".claim")
            os.replace(self.request,claim)
            try:
                data=json.loads(claim.read_text(encoding="utf8"))
                if data.get("nonce")!=self.nonce or data.get("protocol")!=1:raise ValueError("invalid peer request")
                src=Path(data["source"]).resolve(strict=True);pid=int(data["cad_pid"]);port=int(data["cad_port"])
                if not src.is_file() or src.suffix.lower() not in (".dwg",".dxf"):raise ValueError("invalid drawing")
                if any(getattr(self.window,name,None) is not None for name in ("_dastudio_session","_dastudio_parked_session","_dastudio_picker")):
                    self.window.statusBar().showMessage("기존 DA Studio 연결을 종료하거나 재연결하세요. 새 창은 실행하지 않습니다.",8000)
                    return
                # Resolve and verify the exact CAD peer from the same local profile.
                cli=self.get_cli()
                if not cli:raise ValueError("DAcad 설치 경로 확인 필요")
                self.window.show();self.window.raise_();self.window.activateWindow()
                self.launch(src,requested=(pid,port))
            finally:claim.unlink(missing_ok=True)
        except (OSError,ValueError,TypeError,KeyError) as ex:
            self.window.statusBar().showMessage("DA Studio 연결 요청 확인 실패: "+str(ex),8000)

    def close(self):
        self.timer.stop()
        for p in (self.path,self.request,self.path.with_suffix(".claim"),self.path.with_suffix(".tmp")):
            try:p.unlink(missing_ok=True)
            except OSError:pass
