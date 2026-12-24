"""Official working-copy live link launcher. User selects and owns both files."""
from __future__ import annotations
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import ctypes,hashlib,os,shutil,socket,subprocess,time,uuid,json
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox,QDialog
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from .live_sync import CadConnection
from .update_addon import compatible_cad,PROTOCOL
from .realtime_link import RealtimeLink
from .saved_project import SavedProject,clean_path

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

class ExistingCad:
    def __init__(self,pid):
        self.pid=int(pid)
    def poll(self):
        # Query process liveness without subprocess launch or a blocking socket call.
        if os.name!='nt':return None
        from ctypes import wintypes
        k=ctypes.WinDLL('kernel32',use_last_error=True)
        k.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
        k.OpenProcess.restype=wintypes.HANDLE
        k.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)]
        k.CloseHandle.argtypes=[wintypes.HANDLE]
        h=k.OpenProcess(0x1000,False,self.pid)
        if not h:return 1
        code=wintypes.DWORD()
        try:return None if k.GetExitCodeProcess(h,ctypes.byref(code)) and code.value==259 else code.value
        finally:k.CloseHandle(h)

def verify_peer_image(pid, cli):
    """Match the live OS process image to the selected installed CAD executable."""
    from ctypes import wintypes
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    k.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    k.OpenProcess.restype=wintypes.HANDLE
    k.QueryFullProcessImageNameW.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
    k.QueryFullProcessImageNameW.restype=wintypes.BOOL
    k.CloseHandle.argtypes=[wintypes.HANDLE]
    h=k.OpenProcess(0x1000,False,pid)
    if not h:raise ValueError("Cannot query CAD peer executable")
    try:
        buf=ctypes.create_unicode_buffer(32768);size=wintypes.DWORD(len(buf))
        if not k.QueryFullProcessImageNameW(h,0,buf,ctypes.byref(size)) or not os.path.samefile(buf.value,Path(cli).parent/"DAcad.exe"):
            raise ValueError("Unregistered CAD peer executable")
    finally:k.CloseHandle(h)


def peer_folder():return Path(os.environ['LOCALAPPDATA'])/'DAStudio'/'CadPeers'

def choose_peer(source,trace,cli,requested=None):
    """Reuse exactly the authenticated CAD peer whose active DWG is the source."""
    def read_peer(path):
        data=json.loads(path.read_text(encoding='utf8'))
        peer=ExistingCad(data['pid']);port=int(data['port'])
        if path.stem!=str(peer.pid) or not 1<=port<=65535 or peer.poll() is not None:
            raise ValueError('invalid CAD peer')
        version=(Path(cli).parent/'version.txt').read_text(encoding='utf-8-sig').strip()
        if not compatible_cad(version) or (data.get('protocol')!=PROTOCOL and not (version=='1.7.2' and 'protocol' not in data)):
            raise ValueError("Incompatible CAD peer protocol")
        verify_peer_image(peer.pid,cli)
        return peer,port
    pid,port=requested if requested is not None else (os.environ.get('DASTUDIO_EXISTING_CAD_PID'),os.environ.get('DASTUDIO_EXISTING_CAD_PORT'))
    if pid or port:
        try:
            peer,actual=read_peer(peer_folder()/f'{int(pid)}.json')
            if actual!=int(port):raise ValueError('wrong CAD peer port')
            return peer,actual
        except (OSError,ValueError,TypeError,KeyError):
            raise RuntimeError('연결을 요청한 DAcad가 종료되었거나 연결 정보가 변경되었습니다. DAcad에서 다시 연결하세요.')
    candidates=[]
    for f in peer_folder().glob('*.json'):
        if not f.stem.isdecimal():continue
        connection=None
        try:
            peer,port=read_peer(f)
            token=Path(os.environ["LOCALAPPDATA"])/f'cadcraft-control-{port}.token'
            connection=CadConnection(port,token,source);connection.trace=Path(trace);connection.protect_forward_only()
            info=connection.call('drawing.inspect',{'entities':False})
            if info.get('path') and os.path.samefile(info['path'],source):
                candidates.append((peer,port))
        except (OSError,ValueError,RuntimeError,KeyError):continue
        finally:
            if connection is not None:
                if connection.reader:connection.reader.close()
                if connection.sock:connection.sock.close()
    if len(candidates)==1:return candidates[0]
    if len(candidates)>1:raise RuntimeError('같은 도면이 여러 DAcad 창에 열려 있습니다. 원하는 DAcad 메뉴에서 연결하세요.')
    raise RuntimeError('선택한 원본 도면을 DAcad에서 먼저 여세요. DAcad를 추가로 실행하지 않습니다.')

def launch(window,cli,src=None,requested=None):
    """User picks a source and a new working filename. Existing originals stay untouched."""
    if getattr(window,'_dastudio_session',None) is not None:
        QMessageBox.information(window,"DA Studio","이 창은 이미 연결 준비 중이거나 연결되어 있습니다. 다른 연결은 새 창에서 시작하세요.");return
    parked=getattr(window,'_dastudio_parked_session',None)
    if parked is not None:
        # The normal Connect action is a resume while the existing peer and linked document live.
        if parked.proc is not None and parked.proc.poll() is None and parked.link is not None and parked.link.doc in window._documents:
            if src is None or Path(src).resolve() in (parked.source.resolve(),parked.copy.resolve()):
                parked.resume();return
            QMessageBox.information(window,"DA Studio","기존 연결 작업본이 남아 있습니다. 기존 창을 재연결하거나 다른 창에서 새 연결을 시작하세요.");return
        parked.disconnect()
    if getattr(window,'_dastudio_picker',None) is not None:
        picker=window._dastudio_picker;picker.show();picker.raise_();picker.activateWindow();return
    if src is None:
        pick_file(window,'DA Studio 원본 도면 선택','',False,'CAD (*.dwg *.dxf)',lambda text:launch(window,cli,Path(text),requested=requested))
        return
    try:
        src=Path(clean_path(Path(src).resolve(strict=True)))
        if not src.is_file() or src.suffix.lower() not in ('.dwg','.dxf'):raise ValueError("DWG/DXF 도면을 선택하세요.")
        project=SavedProject.find(src)
        if project is not None:
            project.read_state();project.backup("reconnect")
            session=Session(window,cli,project.copy,project.run,source=project.source,requested=requested,project=project,resume_project=True)
            window._dastudio_session=session;session.start();return
        # A pre-update linked working drawing has no new-format registry. Offer
        # one explicit migration, never silently overwrite or guess its 3D file.
        legacy_dirs=[d for d in src.parent.glob(src.stem+"-DAStudio-*") if d.is_dir() and any(d.glob("mapping-*.json"))]
        if src.with_suffix(".igz").is_file() or legacy_dirs:
            same=src.with_suffix(".igz")
            candidates=[p for d in legacy_dirs for p in d.glob("연결종료-보존-*.igz")]
            existing=same if same.is_file() else (max(candidates,key=lambda f:f.stat().st_mtime) if candidates else next((d/"linked-0001.igz" for d in legacy_dirs if (d/"linked-0001.igz").is_file()),None))
            answer=QMessageBox.question(window,"기존 연동 프로젝트","이 DWG와 이전에 저장한 IGZ를 계속 사용하시겠습니까?\n처음 한 번만 기존 IGZ를 선택합니다. 원본은 백업합니다.")
            if answer==QMessageBox.Yes:
                pick_file(window,"기존 DASketch IGZ 선택",str(existing or src.with_suffix(".igz")),False,"DASketch (*.igz)",lambda text:adopt_copy(window,cli,src,text,requested))
                return
        pick_file(window,'DA Studio 작업 사본 저장' ,str(src.with_name(src.stem+"-연동"+src.suffix)),True,f"CAD (*{src.suffix.lower()})",lambda text:connect_copy(window,cli,src,text,requested=requested))
    except Exception as e:QMessageBox.warning(window,"DA Studio",str(e))

def pick_file(window,title,path,save,filters,callback):
    # The standard native dialog can become hidden behind a top-level CAD or
    # Sketch window while still disabling the main window. Use a modeless Qt
    # dialog, explicitly visible in the taskbar/window stack, not a nested exec.
    dialog=QFileDialog(window,title)
    dialog.setOption(QFileDialog.DontUseNativeDialog,True)
    dialog.setWindowModality(Qt.NonModal);dialog.setModal(False)
    dialog.setNameFilter(filters)
    dialog.setAcceptMode(QFileDialog.AcceptSave if save else QFileDialog.AcceptOpen)
    dialog.setFileMode(QFileDialog.AnyFile if save else QFileDialog.ExistingFile)
    if path:
        p=Path(path);dialog.setDirectory(str(p.parent));dialog.selectFile(p.name)
    window._dastudio_picker=dialog
    def finished(result):
        window._dastudio_picker=None
        files=dialog.selectedFiles()
        if result==QDialog.Accepted and files:callback(files[0])
        dialog.deleteLater()
    dialog.finished.connect(finished)
    dialog.show();dialog.raise_();dialog.activateWindow()

def connect_copy(window,cli,src,txt,requested=None):
    try:
        dest=Path(txt).resolve()
        if dest.suffix.lower()!=src.suffix.lower():dest=dest.with_suffix(src.suffix.lower())
        if dest.with_suffix(".igz").exists():raise ValueError("동일 이름의 기존 IGZ가 있습니다. 새 프로젝트는 다른 이름으로 지정하세요.")
        if dest==src or dest.exists():raise ValueError("새 작업 사본 이름을 선택하세요. 기존 파일은 변경하지 않습니다.")
        if not dest.parent.is_dir():raise ValueError("저장 폴더가 없습니다.")
        if src.stat().st_size>100*1024*1024:raise ValueError("100MB 이하 DWG/DXF만 연결할 수 있습니다.")
        run=dest.parent/(dest.stem+"-DAStudio-"+uuid.uuid4().hex[:8]);run.mkdir()
        _copy(src,dest)
    except Exception as e:QMessageBox.warning(window,"DA Studio",str(e));return
    project=SavedProject(src,dest,run)
    session=Session(window,cli,dest,run,source=src,requested=requested,project=project);window._dastudio_session=session;session.start()

def adopt_copy(window,cli,src,txt,requested=None):
    try:
        selected=Path(txt).resolve(strict=True);same=src.with_suffix(".igz")
        if selected.suffix.lower()!=".igz" or not selected.is_file():raise ValueError("기존 IGZ 파일을 선택하세요.")
        # Existing IGZ is never overwritten by adoption. If selected elsewhere,
        # make a named working copy beside the selected DAcad working DWG.
        if same.exists() and not os.path.samefile(selected,same):raise ValueError("같은 이름의 IGZ가 있습니다. 이 파일을 선택하거나 별도 작업 이름을 사용하세요.")
        run=src.parent/(src.stem+"-DAStudio-"+uuid.uuid4().hex[:8]);run.mkdir()
        project=SavedProject(src,src,run,adopted=True)
        if not same.exists():_copy(selected,same)
        project.backup("legacy-adopt")
        session=Session(window,cli,src,run,source=src,requested=requested,project=project,adopt_project=True)
        window._dastudio_session=session;session.start()
    except Exception as ex:QMessageBox.warning(window,"DA Studio",str(ex))

class Session:
    def __init__(self,w,cli,copy,run,source=None,requested=None,project=None,resume_project=False,adopt_project=False):
        self.requested=requested;self.project=project;self.resume_project=resume_project;self.adopt_project=adopt_project
        self.w=w;self.cli=Path(cli);self.copy=Path(copy);self.source=Path(source) if source is not None else self.copy;self.run=Path(run);self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="DAStudioStart")
        self.link=None;self.cad=None;self.proc=None;self.cancelled=False;self.future=None;self.disconnect_pending=False
        self.parked=False;self.lease_path=None;self.lease_request=None;self.last_lease_touch=0.
        self.pointer=None;self.review=None;self.start_phase="connect";self.op_future=None;self.op_done=None

        self.lifecycle=QTimer(w);self.lifecycle.setInterval(500);self.lifecycle.timeout.connect(self.check_lifecycle)
        self.timer=QTimer(w);self.timer.setInterval(150);self.timer.timeout.connect(self.poll)
        QApplication.instance().aboutToQuit.connect(self.disconnect)
    def start(self):
        self.w.statusBar().showMessage("DA Studio: DAcad 작업 사본 열기 준비 중…")
        self.future=self.pool.submit(self._start_cad);self.timer.start()
    def _start_cad(self):
        # Both installed and isolated hosts reuse the existing CAD process.
        probe=self.copy if self.resume_project and self.requested is None else self.source
        if self.resume_project and self.requested is None:
            try:self.proc,port=choose_peer(probe,self.run/'peer-probe.jsonl',self.cli,self.requested)
            except RuntimeError:self.proc,port=choose_peer(self.source,self.run/'peer-probe.jsonl',self.cli,self.requested)
        else:self.proc,port=choose_peer(probe,self.run/'peer-probe.jsonl',self.cli,self.requested)
        self.pointer=peer_folder()/f'{self.proc.pid}.run.json'
        token=Path(os.environ["LOCALAPPDATA"])/f'cadcraft-control-{port}.token'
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
        if self.cancelled:raise RuntimeError('연결 취소')
        info=self.cad.call('drawing.inspect',{'entities':False})
        if not all(k in info for k in ('uid','units','running')):
            raise RuntimeError('Unsupported CAD control protocol')
        if info.get('running') or info.get('dirty') or info.get('blockEditor'):
            raise RuntimeError('DAcad에서 현재 명령을 완료하고 도면을 저장하세요.')
        if not info.get('path') or not any(os.path.samefile(info['path'],p) for p in ([self.source,self.copy] if self.resume_project else [self.source])):
            raise RuntimeError('DAcad에서 연결을 요청한 원본 도면을 먼저 활성화하고 다시 연결하세요.')
        if self.pointer.exists():
            try:
                old=json.loads(self.pointer.read_text(encoding='utf8'))
                if ExistingCad(old['sketch_pid']).poll() is None:
                    raise RuntimeError('이미 연결된 창이 있습니다. 기존 창에서 재연결하세요.')
                self.pointer.unlink()
            except (OSError,ValueError,KeyError,TypeError):
                raise RuntimeError('기존 비활성 연결 상태를 확인할 수 없습니다. 잠시 후 다시 시도하세요.')
        data={'run':str(self.run.resolve()),'sketch_pid':os.getpid()}
        try:
            with self.pointer.open('x',encoding='utf8') as f:
                json.dump(data,f,ensure_ascii=False)
        except FileExistsError:
            raise RuntimeError('다른 DASketch 창이 먼저 연결되었습니다. 기존 창을 확인하세요.')
        if not os.path.samefile(info['path'],self.copy):self.cad.call('app.open',{'path':str(self.copy)})
        # Click only the exact new working-copy tab, never dismiss other user prompts.
        for _ in range(30):
            if self.cancelled:raise RuntimeError("연동 취소")
            try:
                snap=self.cad.snapshot()
            except RuntimeError:
                items=self.cad.call('ui.elements',{})
                if isinstance(items,dict):items=items.get('elements',[])
                for item in items:
                    if item.get('visible') and item.get('enabled') and item.get('label','').rstrip('*')==self.copy.name:
                        x,y,w,h=item['rect'];self.cad.call('ui.click',{'x':x+w/2,'y':y+h/2});break
            else:
                if snap.info.get('running') is not True:
                    from .complex_native import analyze_entities
                    from .selective_sync import normalize
                    plan=normalize(analyze_entities(snap.entities,snap.layers,source_sha256=snap.fingerprint,source_path=self.cad.document))
                    commands=self.cad.call('engine.commands')
                    return snap,plan,commands
            time.sleep(.3)
        raise RuntimeError("DAcad 작업 사본 탭을 확인하세요. 글꼴 변경 등 대화상자를 직접 완료한 후 다시 연결하세요.")
    def poll(self):
        if not self.future or not self.future.done():return
        self.timer.stop()
        if self.cancelled:return
        try:
            if self.start_phase=='connect':
                self.initial_snap,self.initial_plan,self.initial_commands=self.future.result()
                if not self.cad.has_compact:raise RuntimeError("DAcad 1.7.2+ 정식 설치가 필요합니다.")
                if self.adopt_project:
                    from .fast_scene import build_delta
                    self.initial_approvals=self.project.prior_approvals(self.initial_plan)
                    self.start_phase="adopt-build";self.future=self.pool.submit(build_delta,self.initial_plan,self.initial_approvals);self.timer.start();return
                if self.resume_project:
                    self.link=RealtimeLink(self.w,self.cad,self.run);self.link.project=self.project
                    self.link.restore_project(self.initial_snap,self.project.read_state())
                    self.link.disconnect_callback=self.confirm_disconnect;self.link.disconnect_action.setEnabled(True)
                    self.clear_requests();self.write_active();self.publish_lease('active')
                    self.start_phase='restored';self.link.timer.start();self.lifecycle.start()
                    return
                from .complex_ui import ReviewDialog
                self.review=ReviewDialog(self.initial_plan,self.w)
                self.review.setWindowModality(Qt.NonModal);self.review.setModal(False)
                self.review.finished.connect(self.finish_review)
                self.review.show();self.review.raise_();self.review.activateWindow()
                self.w.statusBar().showMessage('DA Studio: 변환 검토 창에서 확인하세요. 창 이동 및 종료 가능')
                return
            delta=self.future.result()
            self.link=RealtimeLink(self.w,self.cad,self.run);self.link.project=self.project
            if self.adopt_project:
                self.link.adopt_project(self.initial_snap,self.initial_plan,self.initial_approvals,delta)
            else:self.link.preview(self.initial_snap,initial=True,plan_override=self.initial_plan,approvals_override=self.initial_approvals,delta_override=delta,commands_override=self.initial_commands)
            self.link.disconnect_callback=self.confirm_disconnect
            self.link.disconnect_action.setEnabled(True)
            self.write_active();self.publish_lease('active')
            self.link.timer.start();self.lifecycle.start()
            self.w.statusBar().showMessage('DA Studio 연결 완료 · 두 창은 자유롭게 이동할 수 있습니다.',6000)
        except Exception as ex:
            self.w.statusBar().showMessage('DA Studio 연결 실패: '+str(ex),12000)
            self.disconnect()
            QMessageBox.warning(self.w,"DA Studio",str(ex)+"\n작업 사본은 저장되어 있으며 DAcad에서 직접 열 수 있습니다.")
        finally:
            if self.start_phase not in ('connect','adopt-build') or self.cancelled or (self.start_phase=='adopt-build' and self.future.done()):self.pool.shutdown(wait=False,cancel_futures=True)
    def finish_review(self,result):
        if self.cancelled:return
        dialog=self.review;self.review=None
        if result!=QDialog.Accepted:
            self.disconnect();return
        self.initial_approvals=dialog.approvals()
        from .fast_scene import build_delta
        self.start_phase='build';self.future=self.pool.submit(build_delta,self.initial_plan,self.initial_approvals)
        self.timer.start()
        self.w.statusBar().showMessage('DA Studio: 3D 모델 생성 중…')
    def write_active(self):
        (self.run/'manual-active.json').write_text(json.dumps({'path':str(self.copy),'uid':self.link.baseline.info.get('uid'),'direction':'cad-to-sketch'},ensure_ascii=False),encoding='utf8')
    def publish_lease(self,state):
        folder=Path(os.environ['LOCALAPPDATA'])/'DAStudio'/'Sessions';folder.mkdir(parents=True,exist_ok=True)
        if self.lease_path is None:
            self.lease_path=folder/(uuid.uuid4().hex+'.json')
            self.lease_request=self.lease_path.with_suffix('.reconnect')
        data={'source':str(self.source.resolve()),'copy':str(self.copy.resolve()),'pid':os.getpid(),'cad_pid':self.proc.pid,'uid':self.link.baseline.info.get('uid'),'state':state}
        tmp=self.lease_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf8');os.replace(tmp,self.lease_path)
        self.last_lease_touch=time.monotonic()
    def touch_lease(self):
        if self.lease_path and time.monotonic()-self.last_lease_touch>1:
            try:os.utime(self.lease_path,None)
            except OSError:return
            self.last_lease_touch=time.monotonic()
    def clear_requests(self):
        for name in ('manual-sync.request','manual-selective-sync.request','manual-disconnect.request','manual-levels.request'):
            (self.run/name).unlink(missing_ok=True)
        for p in self.run.glob('manual-focus-L*.request'):p.unlink(missing_ok=True)
    def park(self):
        if self.link is None or self.link.future is not None:return
        # Stop geometry synchronization but deliberately retain the actual peers, document,
        # native connection, baseline, approval decisions and any preserved staged change.
        self.link.timer.stop();self.clear_requests()
        (self.run/'manual-active.json').unlink(missing_ok=True)
        self.parked=True;self.disconnect_pending=False
        self.link.park_toolbar()
        if getattr(self.w,'_dastudio_session',None) is self:self.w._dastudio_session=None
        self.w._dastudio_parked_session=self
        self.publish_lease('parked');self.lifecycle.start()
        self.w.statusBar().showMessage("DA Studio 연결 종료. 기존 창을 그대로 유지합니다. 연결 버튼으로 재연결하세요.",5000)
    def bring_to_front(self):
        if self.link.doc not in self.w._documents:return
        self.w.activate_document(self.link.doc);self.w.show();self.w.raise_();self.w.activateWindow()
    def resume(self):
        if not self.parked:return
        if self.link is None or self.proc is None or self.proc.poll() is not None or self.link.doc not in self.w._documents:
            self.disconnect();return
        if self.op_future is not None:return
        self.op_future=self.link.pool.submit(self.cad.snapshot)
        self.op_done=self.finish_resume
        self.w.statusBar().showMessage('기존 연결 확인 중…')
    def finish_resume(self,future):
        if self.cancelled or not self.parked:return
        try:
            snap=future.result()
            if snap.info.get('uid')!=self.link.baseline.info.get('uid') or snap.info.get('running'):
                raise RuntimeError('기존 DAcad 작업 도면 탭에서 명령을 완료하세요.')
        except Exception as ex:
            self.w.statusBar().showMessage('재연결 대기: '+str(ex),8000);return
        if self.project is not None:self.project.backup('reconnect');self.project.checkpoint(self.link,backup=False)
        self.clear_requests();self.write_active()
        self.parked=False;self.w._dastudio_session=self
        if getattr(self.w,'_dastudio_parked_session',None) is self:self.w._dastudio_parked_session=None
        self.publish_lease('active')
        self.link.resume_toolbar();self.bring_to_front()
        self.link.timer.start()
        self.link.log('기존 작업본 재연결 완료 · DAcad 수정만 2D → 3D 동기화합니다.')
    def preserve_link(self):
        from formats import igz
        link=self.link
        if link.doc not in self.w._documents:return
        if self.project is not None and link.doc.same_file(self.project.igz):
            self.project.checkpoint(link);link.log('기존 연동 IGZ 저장 및 백업 완료');return
        out=self.run/f"연결종료-보존-{datetime.now().strftime('%H%M%S%f')}.igz"
        igz.save_scene(link.doc.viewport.scene,out)
        if not out.is_file() or out.stat().st_size==0:raise RuntimeError("3D 검수본 저장 실패")
        link.log('3D 작업본 보존: '+out.name)
    def confirm_disconnect(self):
        link=self.link
        if link is None:self.disconnect();return
        if link.future is not None:
            link.log('동기화 진행 중입니다. 완료 후 연결 종료하세요.');return
        # No implicit CAD save or geometry synchronization, even on disconnect.
        try:self.preserve_link()
        except Exception as ex:link.log('3D 작업본 보존 실패: '+str(ex));return
        self.park()
        self.w.statusBar().showMessage('연결 종료 · 3D 작업본 보존 · DAcad는 직접 저장하세요.',6000)
    def check_lifecycle(self):
        link=self.link
        if link is None:return
        self.touch_lease()
        if self.op_future is not None:
            if not self.op_future.done():return
            future,done=self.op_future,self.op_done;self.op_future=None;self.op_done=None
            done(future)
            if self.cancelled:return
        cad_closed=self.proc is not None and self.proc.poll() is not None
        sketch_closed=link.doc not in self.w._documents
        if self.parked:
            if cad_closed or sketch_closed:
                if cad_closed and not sketch_closed:
                    try:self.preserve_link()
                    except Exception:pass
                self.disconnect();return
            if self.lease_request and self.lease_request.exists():
                self.lease_request.unlink(missing_ok=True);self.resume()
            return
        if self.lease_request and self.lease_request.exists():
            self.lease_request.unlink(missing_ok=True)
            if not cad_closed and not sketch_closed:self.bring_to_front()
        # Only process/tab liveness is polled. No geometry snapshot until an explicit command.
        cad_closed=self.proc is not None and self.proc.poll() is not None
        sketch_closed=link.doc not in self.w._documents
        if (cad_closed or sketch_closed) and link.future is None:
            if cad_closed and not sketch_closed:
                try:self.preserve_link()
                except Exception as ex:link.log('3D 보존 확인 필요: '+str(ex));return
            self.disconnect()
    def disconnect(self):
        (self.run/'manual-active.json').unlink(missing_ok=True)
        self.cancelled=True;self.timer.stop();self.lifecycle.stop();self.disconnect_pending=False
        if self.review is not None:
            dialog=self.review;self.review=None;dialog.close()
        if self.pointer is not None:
            try:
                meta=json.loads(self.pointer.read_text(encoding='utf8'))
                if meta.get('run')==str(self.run.resolve()) and meta.get('sketch_pid')==os.getpid():self.pointer.unlink(missing_ok=True)
            except (OSError,ValueError):pass
        self.parked=False
        if self.lease_path:self.lease_path.unlink(missing_ok=True)
        if self.lease_request:self.lease_request.unlink(missing_ok=True)
        if getattr(self.w,'_dastudio_parked_session',None) is self:self.w._dastudio_parked_session=None

        if self.link is not None:
            link=self.link;link.timer.stop();link.pool.shutdown(wait=False,cancel_futures=True);link.restore_toolbar()
            self.link=None
        self.pool.shutdown(wait=False,cancel_futures=True)
        if getattr(self.w,'_dastudio_session',None) is self:self.w._dastudio_session=None
        # Do not force close or automatically save DAcad: the user's edits may be unsaved.
        self.w.statusBar().showMessage("DA Studio 연결 종료. DAcad 작업 사본은 직접 저장하세요.",5000)

