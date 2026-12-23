"""Non-blocking CAD/3D revision synchronization for dedicated DA Studio working copies."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import time,json,traceback
from PySide6.QtWidgets import QToolBar,QLabel,QDialog,QMessageBox
from PySide6.QtGui import QAction
from PySide6.QtCore import QTimer,Qt
from .fast_scene import build_delta,apply_delta
from .connected_dialog import EditDialog,frame_info
from .connected_reverse import apply_connected_edit,prepare_connected_edit
from .incremental_plan import prepare
from .live_sync import capture_scene,changes,reverse_move
from .complex_native import analyze_entities
from .complex_ui import ReviewDialog
from formats import igz
from views.headless import open_quietly

class RealtimeLink:
    def __init__(self,w,cad,run,qa=False):
        self.w=w;self.cad=cad;self.run=Path(run);self.qa=qa
        self.baseline=None;self.scene_base=None;self.plan=None;self.mapping=None
        self.recipes={};self.families={};self.rev=0;self.doc=None;self.approved={};self.paused=False;self.busy=False;self.content_base=None
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='DAStudioLink')
        self.future=None;self.phase=None;self.pending_version=None;self.last_poll=0;self.timings=[]
        toolbar=QToolBar('DA Studio 실시간 연동',w);toolbar.setObjectName('DAStudioRealtimeToolbar')
        w.addToolBar(Qt.TopToolBarArea,toolbar);self.status=QLabel('연동 준비');toolbar.addWidget(self.status)
        self.pause_action=QAction('연동 일시중지',w);self.pause_action.setCheckable(True);toolbar.addAction(self.pause_action);self.pause_action.toggled.connect(self.set_pause)
        self.sync_action=QAction('지금 확인',w);toolbar.addAction(self.sync_action);self.sync_action.triggered.connect(self.tick)
        self.connected_action=QAction('벽·문·창 수정',w);toolbar.addAction(self.connected_action);self.connected_action.triggered.connect(self.open_connected_dialog)
        self.export_action=QAction('연동 검수본 저장',w);toolbar.addAction(self.export_action);self.export_action.triggered.connect(self.export)
        toolbar.show();self.toolbar=toolbar
        self.timer=QTimer(w);self.timer.setInterval(100);self.timer.timeout.connect(self.tick)
    def log(self,msg):
        self.status.setText(msg);self.w.statusBar().showMessage(msg,6000)
        with (self.run/'history.log').open('a',encoding='utf-8') as f:f.write(datetime.now().isoformat()+' '+msg+'\n')
    def set_pause(self,on):
        self.paused=on
        self.log('연동 일시중지 (양쪽 변경 보존)' if on else '연동 재개')
    def stop(self,msg):
        self.pause_action.setChecked(True);self.log('연동 중지: '+str(msg))
    def preview(self,snap,initial=False):
        assert initial
        t=time.perf_counter()
        plan=analyze_entities(snap.entities,snap.layers,source_sha256=snap.fingerprint,source_path=self.cad.document)
        if self.qa:self.approved={o['id']:o['role'] for o in plan['openings']}
        else:
            dialog=ReviewDialog(plan,self.w)
            if dialog.exec()!=QDialog.Accepted:raise RuntimeError('변환 검토 취소')
            self.approved=dialog.approvals()
        d=build_delta(plan,self.approved)
        out=self.run/'linked-0001.igz';igz.save_scene(d.scene,out)
        if not open_quietly(self.w,out):raise RuntimeError('IGZ 열기 실패')
        self.doc=self.w._doc;self.w._on_zoom_extents()
        self._commit(snap,plan,d,{'mode':'initial','elapsed_s':time.perf_counter()-t,'geometry_s':d.seconds},'initial',{'reused':0,'rebuilt':len(d.rebuilt),'removed':0})
    def _commit(self,snap,plan,d,stats,direction,change):
        self.rev+=1;self.baseline=snap;self.plan=plan;self.mapping=d.mapping
        self.recipes=d.recipes;self.families=d.wall_families
        self.scene_base=capture_scene(self.w.viewport.scene);self.content_base=self.w.viewport.scene.content_version
        stats={**stats,**change,'revision':self.rev,'direction':direction}
        self.timings.append(stats)
        (self.run/'timings.json').write_text(json.dumps(self.timings,ensure_ascii=False,indent=1),encoding='utf8')
        (self.run/f'mapping-{self.rev:04}.json').write_text(json.dumps(self.mapping,ensure_ascii=False,indent=1),encoding='utf8')
        self.log(f'{direction} | 변경 {change["rebuilt"]}개 · 유지 {change["reused"]}개 · 확인 필요 {self.mapping["review_count"]}개')
        self.w.layers_dock.on_scene_changed()
    def _read(self):
        if not self.cad.has_compact and self.cad.call('cmdline.state').get('running') is not None:return None
        snap=self.cad.snapshot()
        if snap.info.get('running') is True:return None
        return snap
    def _prepare(self,current):
        return prepare(current,self.plan,self.mapping,self.baseline,self.approved,self.recipes,self.families,self.cad.document)
    def _connected(self,ident,operation):
        after,detail=apply_connected_edit(self.cad,self.mapping,self.plan,self.baseline,ident,operation)
        plan=detail.pop('plan');plan['source_sha256']=after.fingerprint
        approved=dict(self.approved)
        for old,new in detail.get('approval_alias',{}).items():
            if old in approved:approved[new]=approved.pop(old)
        result=build_delta(plan,approved,self.recipes,self.families)
        return after,plan,result,{'mode':'connected-native-patch','geometry_s':result.seconds,'edit':detail},approved
    def _reverse(self,ident,delta):
        info=next((x for x in frame_info(self.mapping,self.plan) if x['frame']['id']==ident),None)
        if info:
            axis=info['axis']
            if abs(delta[1-axis])>.01:raise RuntimeError('창호는 벽 방향으로만 이동할 수 있습니다.')
            return self._connected(ident,{'kind':'opening','new_width_mm':info['width'],'shift_mm':delta[axis]})
        after,_=reverse_move(self.cad,self.mapping,self.baseline,ident,delta,self.plan)
        return (after,*self._prepare(after))
    def open_connected_dialog(self):
        if self.baseline is None or self.paused or self.busy:
            QMessageBox.information(self.w,'DA Studio','연동이 진행 중이거나 정지되어 있습니다. 상태를 확인하세요.');return
        self.timer.stop()
        try:
            if self.future is not None:
                if not self.future.done():
                    QMessageBox.information(self.w,'DA Studio','CAD 응답을 기다리는 중입니다. 잠시 후 다시 클릭하세요.');return
                self.tick()
            if self.future is not None or self.busy or self.paused:return
            version=self.w.viewport.scene.content_version;fingerprint=self.baseline.fingerprint
            selected_id=None
            for g in self.w.viewport.scene.groups:
                try:
                    if g in self.w.viewport.scene.selection:selected_id=g.ext.get('DAStudio',{}).get('id');break
                except TypeError:break
            dialog=EditDialog(self.mapping,self.plan,self.w,selected_id)
            if dialog.exec()==QDialog.Accepted and dialog.payload:
                if version!=self.w.viewport.scene.content_version or fingerprint!=self.baseline.fingerprint:
                    raise RuntimeError('연결 모델이 변경되었습니다. 다시 선택하십시오.')
                self.request_connected(*dialog.payload)
        except Exception as ex:QMessageBox.warning(self.w,'DA Studio',str(ex))
        finally:self.timer.start()
    def request_connected(self,ident,operation):
        if self.future is not None or self.busy or self.paused:raise RuntimeError('연동 진행 중 또는 정지 상태입니다.')
        if self.w._doc is not self.doc or self.w.viewport.scene.content_version!=self.content_base:
            raise RuntimeError('연결된 3D 모델의 기존 편집을 확인하세요.')
        self.pending_version=self.w.viewport.scene.content_version;self.started=time.perf_counter()
        self._submit('connected',self._connected,ident,operation);self.status.setText('벽·창호 연결 수정 중…')
    def _submit(self,phase,func,*args):
        self.future=self.pool.submit(func,*args);self.phase=phase;self.busy=phase!='read'
    def tick(self):
        if self.baseline is None:return
        if self.future is None:
            if self.paused:return
            if self.w._doc is not self.doc:self.stop('연결한 3D 문서 탭을 선택하세요.');return
            if time.perf_counter()-self.last_poll<.25:return
            self.last_poll=time.perf_counter();self._submit('read',self._read);return
        if not self.future.done():return
        job=self.future;phase=self.phase;self.future=None;self.phase=None;self.busy=False
        try:
            result=job.result()
            if self.paused:return
            if self.w._doc is not self.doc:self.stop('연결한 3D 문서 탭을 선택하세요.');return
            vp=self.w.viewport;scene=vp.scene
            if phase=='read':
                if result is None:return
                current=result;changed=current.fingerprint!=self.baseline.fingerprint
                sketch=scene.content_version!=self.content_base
                if changed and sketch: self.stop('2D·3D 양쪽 변경 충돌. 자동 덮어쓰기 하지 않습니다.');return
                if not changed and not sketch:return
                self.pending_version=scene.content_version;self.started=time.perf_counter()
                if changed:
                    self._submit('forward',lambda: (current,*self._prepare(current)))
                    self.status.setText('2D 변경 반영 중…')
                else:
                    records=capture_scene(scene)
                    moved=changes(self.scene_base,records)
                    if not moved:self.stop('지원되지 않는 3D 편집을 보존합니다.');return
                    ident,delta=moved[0];self.pending_delta=delta
                    self._submit('reverse',self._reverse,ident,delta)
                    self.status.setText('3D 변경 반영 중…')
                return
            if scene.content_version!=self.pending_version:
                self.stop('갱신 도중 추가 편집 감지. 수정 내용 보존.');return
            current,plan,delta,stats=result[:4]
            approved_new=result[4] if len(result)>4 else None
            # All model geometry has been built off the GUI thread; merge only changed group objects.
            started=time.perf_counter()
            vp.setUpdatesEnabled(False)
            try:
                change=apply_delta(scene,delta)
                vp.history.clear();vp.inference.reset()
            finally:vp.setUpdatesEnabled(True)
            vp.update()
            stats['gui_apply_s']=time.perf_counter()-started
            stats['elapsed_s']=time.perf_counter()-self.started
            if approved_new is not None:self.approved=approved_new
            direction='2D → 3D' if phase=='forward' else '3D → 2D'
            self._commit(current,plan,delta,stats,direction,change)
        except Exception as ex:
            (self.run/'link-error.log').write_text(traceback.format_exc(),encoding='utf8')
            self.stop(ex)
    def export(self):
        p=self.run/f'검수-{datetime.now().strftime("%H%M%S%f")}.igz'
        try:igz.save_scene(self.w.viewport.scene,p);self.log('검수본 저장: '+p.name)
        except Exception as ex:self.log(str(ex))
    def close(self):
        self.timer.stop();self.pool.shutdown(wait=True,cancel_futures=True)
