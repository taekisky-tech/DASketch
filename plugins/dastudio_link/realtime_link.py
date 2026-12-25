"""Non-blocking CAD/3D revision synchronization for dedicated DA Studio working copies."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import time,json,traceback
from PySide6.QtWidgets import QToolBar,QLabel,QDialog,QMessageBox
from PySide6.QtGui import QAction
from PySide6.QtCore import QTimer,Qt
from .fast_scene import build_delta
from .cad_units import ensure_mm
from .forward_merge import managed_groups,apply_forward
from .opening_components import legacy_candidates,migrate as migrate_openings,adoption_recipes
from .toolbar_icons import configure,decorate
from .selective_sync import ALL,CATEGORIES,SelectiveDialog,checked_labels,normalize,status as category_status,compose
from .complex_native import analyze_entities
from .engine_client import write_engine_proof
from .complex_ui import ReviewDialog
from formats import igz
from views.headless import open_quietly

class RealtimeLink:
    def __init__(self,w,cad,run,qa=False):
        self.w=w;self.cad=cad;self.cad.protect_forward_only();self.run=Path(run);self.qa=qa
        self.managed={};self.last_sync_ok=False;self.local_modified=False;self.project=None
        from . import DASTUDIO_ADDON_VERSION
        self.addon_version=DASTUDIO_ADDON_VERSION
        write_engine_proof(self.run)
        self.last_selection=set(ALL);self.selection_dialog=None;self.latest_raw_plan=None;self.latest_raw_fingerprint=None;self.requested_selection=None;self.require_saved=False
        self.baseline=None;self.scene_base=None;self.plan=None;self.mapping=None
        self.recipes={};self.families={};self.rev=0;self.doc=None;self.approved={};self.paused=False;self.busy=False;self.content_base=None
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='DAStudioLink')
        self.future=None;self.phase=None;self.pending_version=None;self.last_poll=0;self.timings=[]
        self.staged=None;self.staged_version=None;self.commit_uncertain=False;self.request_id=0;self.expected_after=None
        self.preview_doc=None;self.preview_version=None;self.approved_by_floor={};self.focus_doc=None;self.focus_version=None
        toolbar=getattr(w,'_dastudio_toolbar',None)
        self.shared_toolbar=toolbar is not None
        if toolbar is None:
            toolbar=QToolBar('DA Studio',w);toolbar.setObjectName('DAStudioRealtimeToolbar')
            w.addToolBarBreak(Qt.TopToolBarArea);w.addToolBar(Qt.TopToolBarArea,toolbar)
        configure(toolbar)
        self.idle_actions=list(toolbar.actions())
        for action in self.idle_actions:action.setVisible(False)
        self.active_actions=[]
        def add(text,key,fn=None,enabled=True,tip=None):
            action=decorate(QAction(text,w),key,tip);action.setEnabled(enabled)
            if fn:action.triggered.connect(fn)
            toolbar.addAction(action);self.active_actions.append(action);return action
        self.disconnect_action=add('연결 종료','unlink',lambda:getattr(self,'disconnect_callback',lambda:None)(),False)
        self.sync_action=add('2D → 3D 동기화','sync',lambda:self.request_sync(),tip='현재 연결 범위 전체 동기화')
        self.selective_action=add('2D → 3D 선택 동기화','check',lambda:self.request_sync(selective=True),tip='필요할 때만 벽·문·창·기둥·바닥·도면 선택')
        self.levels_action=add('층 관리','levels',self.open_levels,tip='DAcad에서 연결 대상 및 층 관리 열기')
        self.history_action=add('변경 내역','history',self.open_history)
        self.pause_action=add('연동 일시중지','pause');self.pause_action.setCheckable(True);self.pause_action.toggled.connect(self.set_pause)
        self.export_action=add('연동 검수본 저장','export',self.export)
        self.status=QLabel('2D → 3D 단방향 연결 준비');self.status_action=toolbar.addWidget(self.status)
        self.active_actions.append(self.status_action);toolbar.show();self.toolbar=toolbar
        self.timer=QTimer(w);self.timer.setInterval(100);self.timer.timeout.connect(self.tick)
    def park_toolbar(self):
        if self.selection_dialog is not None:self.selection_dialog.reject()
        # Keep the same QAction objects and linked state for a later reconnection.
        for action in self.active_actions:action.setVisible(False)
        if self.shared_toolbar:
            for action in self.idle_actions:
                action.setVisible(True)
                if action.text() in ('DA Studio 연결','DA Studio 재연결'):
                    action.setText('DA Studio 재연결');action.setToolTip('기존 연결 작업본과 실행된 프로그램 재사용')
        else:self.toolbar.hide()
    def resume_toolbar(self):
        for action in self.idle_actions:action.setVisible(False)
        for action in self.active_actions:action.setVisible(True)
        self.toolbar.show()
    def restore_toolbar(self):
        if self.selection_dialog is not None:self.selection_dialog.reject()
        if self.shared_toolbar:
            for action in self.active_actions:
                self.toolbar.removeAction(action);action.deleteLater()
            for action in self.idle_actions:
                action.setVisible(True)
                if action.text()=="DA Studio 재연결":action.setText("DA Studio 연결");action.setToolTip("새 작업 사본 연결")
        else:self.toolbar.hide()
    def open_slab(self):
        self.log('바닥판 및 건축벽 수정은 DAcad에서 실행하세요. DASketch 편집은 3D 작업본에만 유지됩니다.')
    def open_levels(self):
        if self.future is not None or self.staged is not None or self.commit_uncertain:
            QMessageBox.information(self.w,'DA Studio','동기화를 먼저 완료하세요.');return
        try:
            self.cad.call('ui.menu.invoke',{'command':'ui.dastudio.levels'})
            self.w.statusBar().showMessage('DAcad 화면에서 층 관리 창을 확인하세요.',6000)
        except Exception as ex:QMessageBox.warning(self.w,'DA Studio',str(ex))
    def open_history(self):
        from PySide6.QtWidgets import QVBoxLayout,QPlainTextEdit,QDialogButtonBox
        dialog=QDialog(self.w);dialog.setWindowTitle('DA Studio 변경 내역');dialog.resize(630,420)
        layout=QVBoxLayout(dialog);field=QPlainTextEdit(dialog);field.setReadOnly(True)
        path=self.run/'history.log';field.setPlainText(path.read_text(encoding='utf8') if path.exists() else '변경 내역 없음')
        layout.addWidget(field);buttons=QDialogButtonBox(QDialogButtonBox.Close);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        dialog.exec()
    def log(self,msg):
        self.status.setText(msg);self.w.statusBar().showMessage(msg,6000)
        with (self.run/'history.log').open('a',encoding='utf-8') as f:f.write(datetime.now().isoformat()+' '+msg+'\n')
    def set_pause(self,on):
        self.paused=on
        self.log('연동 일시중지 (작업본 보존)' if on else '2D → 3D 수동 동기화 대기')
        self.sync_action.setEnabled(not on and not self.commit_uncertain)
        self.selective_action.setEnabled(not on and not self.commit_uncertain)
    def stop(self,msg):
        self.pause_action.setChecked(True);self.log('연동 중지: '+str(msg))
    def preview(self,snap,initial=False,plan_override=None,approvals_override=None,delta_override=None,commands_override=None):
        assert initial
        t=time.perf_counter()
        plan=plan_override if plan_override is not None else normalize(analyze_entities(snap.entities,snap.layers,source_sha256=snap.fingerprint,source_path=self.cad.document))
        if approvals_override is not None:self.approved=approvals_override
        elif self.qa:self.approved={o['id']:o['role'] for o in plan['openings']}
        else:
            dialog=ReviewDialog(plan,self.w)
            if dialog.exec()!=QDialog.Accepted:raise RuntimeError('변환 검토 취소')
            self.approved=dialog.approvals()
        d=delta_override if delta_override is not None else build_delta(plan,self.approved)
        out=self.project.igz if self.project is not None else self.run/'linked-0001.igz'
        if out.exists():raise RuntimeError('기존 IGZ를 덮어쓰지 않습니다.')
        igz.save_scene(d.scene,out)
        if not open_quietly(self.w,out):raise RuntimeError('IGZ 열기 실패')
        self.doc=self.w._doc;self.w._on_zoom_extents()
        self.managed=managed_groups(self.w.viewport.scene,d.recipes)
        self.local_modified=False
        self.latest_raw_plan=plan;self.latest_raw_fingerprint=snap.fingerprint
        self._commit(snap,plan,d,{'mode':'initial','elapsed_s':time.perf_counter()-t,'geometry_s':d.seconds},'2D → 3D 최초 연결',{'reused':0,'rebuilt':len(d.rebuilt),'removed':0})
    def adopt_project(self,snap,plan,approvals,delta):
        from core.scene import Scene
        check=Scene();igz.load_into(check,self.project.igz)
        actual={g.uid:g for g in check.groups if (g.ext or {}).get("DAStudio",{}).get("id")==g.uid}
        expected={g.uid:g for g in delta.scene.groups}
        expected,prior_recipes=adoption_recipes(actual,expected,delta.recipes)
        structural=lambda g:g.ext["DAStudio"].get("role") not in ("drawing_reference","review")
        required=[uid for uid,g in expected.items() if structural(g)]
        unexpected=[uid for uid,g in actual.items() if structural(g) and uid not in expected]
        if unexpected or any(uid not in actual or actual[uid].ext["DAStudio"].get("source_geometry_fingerprints")!=expected[uid].ext["DAStudio"].get("source_geometry_fingerprints") for uid in required):
            raise ValueError("이전 IGZ와 현재 DWG의 연동 객체가 다릅니다. 기존 3D 작업본과 백업은 보존했습니다. 동일했던 DWG/IGZ를 선택하세요.")
        if not open_quietly(self.w,self.project.igz):raise RuntimeError("기존 IGZ 열기 실패")
        self.doc=self.w._doc;scene=ensure_mm(self.doc.viewport.scene)
        from .cad_dimensions import merge_dimensions
        for layer in delta.scene.layers:
            if scene.layer(layer.name) is None:scene.layers.append(layer)
        merge_dimensions(scene,delta.scene.dimensions);scene.version+=1
        self.plan=plan;self.approved=approvals;self.recipes=prior_recipes;self.families=delta.wall_families;self.rev=1;self.mapping=delta.mapping
        self.recipes,self.mapping,_=migrate_openings(scene,plan,approvals,self.recipes,self.mapping,ALL)
        self.baseline=snap;self.latest_raw_plan=plan;self.latest_raw_fingerprint=snap.fingerprint
        self.managed=managed_groups(scene,self.recipes);self.content_base=scene.content_version;self.last_sync_ok=True
        self.project.checkpoint(self,backup=False)
        self.log("이전 연동 DWG/IGZ 이어서 작업 등록 완료 · 원본 백업")
    def restore_project(self,snap,state):
        # Load the one paired IGZ as-is, including its independent Sketch edits.
        if not open_quietly(self.w,self.project.igz):raise RuntimeError("기존 IGZ 열기 실패")
        self.doc=self.w._doc;ensure_mm(self.doc.viewport.scene)
        self.plan=state["plan"];self.approved=state["approved"];self.recipes=state["recipes"];self.families=state["families"];self.rev=state["revision"]
        self.mapping=state.get("mapping");self.approved_by_floor=state.get("approved_by_floor",{})
        self.baseline=snap;self.latest_raw_plan=None;self.latest_raw_fingerprint=None
        self.managed=managed_groups(self.doc.viewport.scene,self.recipes)
        self.content_base=self.doc.viewport.scene.content_version
        self.last_sync_ok=True
        self.log("기존 DWG/IGZ 재연결 · 백업 완료")
    def _commit(self,snap,plan,d,stats,direction,change):
        self.rev+=1;self.baseline=snap;self.plan=plan;self.mapping=d.mapping
        if plan.get('scope'):self.approved_by_floor[plan['scope']['floor_id']]=dict(self.approved)
        self.recipes=d.recipes;self.families=d.wall_families
        self.content_base=self.w.viewport.scene.content_version
        stats={**stats,**change,'revision':self.rev,'direction':direction}
        self.timings.append(stats)
        (self.run/'timings.json').write_text(json.dumps(self.timings,ensure_ascii=False,indent=1),encoding='utf8')
        (self.run/f'mapping-{self.rev:04}.json').write_text(json.dumps(self.mapping,ensure_ascii=False,indent=1),encoding='utf8')
        if plan.get('scope'):direction=plan['scope']['name']+' | '+direction
        pending=plan.get('selective_sync',{}).get('pending',[])
        suffix=(' · 대기: '+checked_labels(pending)) if pending else ' · 3D 수정 CAD 미반영'
        self.log(f'{direction} | 변경 {change["rebuilt"]}개 · 유지 {change["reused"]}개'+suffix)
        self._save_selective(plan.get('selective_sync',{}))
        self.w.layers_dock.on_scene_changed()
        if self.project is not None:
            self.project.checkpoint(self,backup=self.rev>1)
            if self.doc.same_file(self.project.igz):
                self.log(('DWG · IGZ 저장 완료' if self.require_saved else 'IGZ 저장 완료')+' · 3D 동기화 완료')
    def _read(self):
        if not self.cad.has_compact and self.cad.call('cmdline.state').get('running') is not None:return None
        snap=self.cad.snapshot()
        if snap.info.get('running') is True:return None
        return snap
    def _save_selective(self,info):
        write_engine_proof(self.run)
        path=self.run/'selective-state.json'
        payload={**info,'selected':sorted(self.last_selection),'last_seen_fingerprint':self.latest_raw_fingerprint,'revision':self.rev}
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf8');tmp.replace(path)
    def _read_latest(self):
        current=self._read()
        if current is None:return None
        if self.require_saved and current.info.get('dirty') is not False:
            raise RuntimeError('DWG 저장 이후 CAD가 변경되었습니다. 다시 동기화하세요.')
        if current.info.get('uid')!=self.baseline.info.get('uid'):raise RuntimeError('연결한 DAcad 도면 탭을 선택하세요.')
        scoped=(self.latest_raw_plan or self.plan).get('scope')
        scope_changed=False
        if scoped:
            files=sorted(self.run.glob('levels-*.json'))
            if files:
                manifest=json.loads(files[-1].read_text(encoding='utf8'))
                row=next((f for f in manifest['floors'] if f['id']==scoped['floor_id']),None)
                if row is None:raise RuntimeError('기존 층 등록을 찾을 수 없습니다.')
                scope_changed=manifest['revision']!=scoped.get('revision')
        if current.fingerprint==self.latest_raw_fingerprint and self.latest_raw_plan is not None and not scope_changed:
            latest=self.latest_raw_plan
        else:
            from .level_scope import reanalyze
            if scope_changed:
                from .level_scope import analyze_scoped
                p=analyze_scoped(current.entities,current.layers,current.fingerprint,{**row,'floor_id':row['id'],'revision':manifest['revision']})
            else:p=reanalyze(self.latest_raw_plan or self.plan,current.entities,current.layers,current.fingerprint,self.cad.document)
            if not p.get('tagged_room') and not p.get('scope'):p['assumptions_mm']=dict(self.plan['assumptions_mm'])
            latest=normalize(p)
        # Launch independent recognition/status only in this worker; GUI displays the resulting checks.
        return current,latest,category_status(self.plan,self.approved,latest)
    def _prepare_selected(self,current,latest,chosen):
        verified=self._read()
        if verified is None or (self.require_saved and verified.info.get('dirty') is not False) or verified.fingerprint!=current.fingerprint or verified.info.get('uid')!=current.info.get('uid'):
            raise RuntimeError('체크하는 동안 DAcad 도면이 변경되었습니다. 다시 동기화하세요.')
        p,a,applied,pending,blocked=compose(self.plan,self.approved,latest,chosen)
        stats={'mode':'selective','applied':applied,'pending':pending,'blocked':blocked}
        delta=build_delta(p,a,self.recipes,self.families) if applied else None
        if delta is not None:stats['geometry_s']=delta.seconds
        return current,p,delta,stats,a
    def _start_selected(self,current,latest,chosen,report):
        if self.w._doc is not self.doc or self.w.viewport.scene.content_version!=self.pending_version:
            self.log('체크하는 동안 3D 편집이 변경되었습니다. 다시 동기화하세요.');return
        self.last_selection=set(chosen)&ALL
        if not self.last_selection:
            self.log('체크된 항목 없음 · 기존 모델 유지');return
        self.local_modified=self.local_modified or self.w.viewport.scene.content_version!=self.content_base
        if legacy_candidates(self.plan,self.approved,self.recipes,self.last_selection):
            scene=self.w.viewport.scene
            if scene.edit_group is not None:
                self.log("컴포넌트 편집을 마친 후 동기화하세요.");return
            self._backup_scene("before-opening-components")
            self.recipes,self.mapping,count=migrate_openings(scene,self.plan,self.approved,self.recipes,self.mapping,self.last_selection)
            self.managed=managed_groups(scene,self.recipes)
            self.pending_version=scene.content_version
            self.w.layers_dock.on_scene_changed();self.w.viewport.update()
            self.log(f"기존 문·창 {count}개 컴포넌트로 정리")
        if not any(report[k]['pending'] for k in self.last_selection):
            scene=self.w.viewport.scene;old_unit=dict(scene.units);old_style=dict(scene.dimension_style)
            from .cad_dimensions import stale_label_repairs
            repairs=stale_label_repairs(scene,self.plan) if "drawing" in self.last_selection else []
            if repairs:
                self._backup_scene("before-dimension-label-repair")
            ensure_mm(scene)
            for dim,text in repairs:
                dim.text=text
            if repairs or old_unit!=scene.units or old_style!=scene.dimension_style:
                scene.version+=1;self.content_base=scene.content_version
                self.w.viewport.update()
            # A full sync is also an explicit save of local 3D work, even
            # if CAD geometry hasn't changed. Never create another IGZ.
            if self.project is not None and self.doc.same_file(self.project.igz):
                if self.doc.saved_version!=scene.version or not self.project.igz.is_file():
                    self.project.checkpoint(self)
                # The local edit has been saved; do not keep showing it as unsaved.
                self.content_base=scene.content_version
            pending=[k for k in CATEGORIES if report[k]['pending']]
            self.last_sync_ok=True;self.baseline=current
            self._save_selective({'applied':[],'pending':pending,'blocked':{}})
            label=f'CAD 치수 표시 {len(repairs)}개 복구' if repairs else '선택 항목 변경 없음'
            if self.require_saved:label+=' · DWG · IGZ 저장 완료'
            self.log(label+' · 3D 수정 CAD 미반영'+(' · 대기: '+checked_labels(pending) if pending else ''));return
        backup=self._backup_scene('before-selective')
        self.started=time.perf_counter();self._submit('forward',self._prepare_selected,current,latest,self.last_selection)
        self.log('선택 동기화 중: '+checked_labels(self.last_selection)+' · 3D 백업 '+backup.name)
    def _choose_sync(self,current,latest,states):
        if self.requested_selection is not None:
            chosen=self.requested_selection;self.requested_selection=None
            self._start_selected(current,latest,chosen,states);return
        dialog=SelectiveDialog(states,self.last_selection,self.w);self.selection_dialog=dialog
        def finished(result):
            self.selection_dialog=None
            if result==QDialog.Accepted:
                try:self._start_selected(current,latest,dialog.chosen(),states)
                except Exception as ex:self.log('선택 동기화 실패: '+str(ex))
            else:self.log('선택 동기화 취소 · 기존 3D 유지')
            dialog.deleteLater()
        dialog.finished.connect(finished)
        self.w.show();self.w.raise_();self.w.activateWindow()
        dialog.show();dialog.raise_();dialog.activateWindow()
        self.log('동기화할 항목을 체크하세요.')
    def request_connected(self,*args,**kwargs):
        raise RuntimeError("DA Studio 단방향: DAcad에서만 연결 벽·문·창·바닥판을 수정하세요. 일반 DASketch 편집은 3D 작업본에만 유지됩니다.")
    def open_connected_dialog(self):
        self.log("연결 객체의 CAD 수정은 DAcad에서만 가능합니다.")
    def _connected(self,*args,**kwargs):return self.request_connected()
    def _reverse(self,*args,**kwargs):return self.request_connected()
    def request_reconcile(self):
        self.log("단방향 연결에는 3D → 2D 역연동 또는 복구 재적용이 없습니다.")
    def request_sync(self,selected=None,*,selective=False,require_saved=False):
        if self.selection_dialog is not None:
            self.selection_dialog.raise_();self.selection_dialog.activateWindow();return
        if self.baseline is None or self.future is not None or self.paused or self.commit_uncertain:return
        if selective and selected is None:self.requested_selection=None
        elif selected is None or isinstance(selected,bool):self.requested_selection=set(ALL)
        else:self.requested_selection=set(selected)
        if self.w._doc is not self.doc:self.stop('연결한 3D 문서 탭을 선택하세요.');return
        if require_saved and (self.project is None or not self.doc.same_file(self.project.igz)):
            self.log('DWG 저장 완료 · 연결된 기존 IGZ 작업 탭에서 다시 동기화하세요.');return
        self.require_saved=require_saved
        self.request_id+=1
        self.last_sync_ok=False
        self.pending_version=self.w.viewport.scene.content_version
        self.started=time.perf_counter()
        self._submit('read',self._read_latest)
        self.log('DAcad 변경 및 DA Studio 엔진 확인 중…')
    def _levels_preview(self):
        from .levels_preview import build_levels
        files=sorted(self.run.glob('levels-*.json'))
        if not files:raise RuntimeError('층 등록 정보 없음')
        manifest=json.loads(files[-1].read_text(encoding='utf-8'))
        snap=self._read()
        if snap is None:raise RuntimeError('CAD 명령을 먼저 완료하세요.')
        scene,rows=build_levels(snap,manifest,self.approved_by_floor)
        return scene,rows,manifest
    def _load_focus(self,floor_id):
        from .level_scope import focus_plan
        files=sorted(self.run.glob('levels-*.json'))
        if not files:raise RuntimeError('층 등록 정보 없음')
        manifest=json.loads(files[-1].read_text(encoding='utf8'))
        snap=self._read()
        if snap is None:raise RuntimeError('CAD 명령을 먼저 완료하세요.')
        if snap.info.get('uid')!=self.baseline.info.get('uid'):raise RuntimeError('연결한 CAD 도면이 변경되었습니다.')
        return snap,normalize(focus_plan(snap,manifest,floor_id))
    def request_focus(self,floor_id):
        scene=self.w.viewport.scene
        connected=self.w._doc is self.doc and not self.paused
        preview=self.w._doc is self.preview_doc and scene.content_version==self.preview_version
        if self.future is not None or self.selection_dialog is not None or self.commit_uncertain or self.staged is not None or not (connected or preview):
            self.log('미동기화 수정 또는 연결 상태 먼저 확인 · 층 전환하지 않음');return
        self.focus_doc=self.w._doc;self.focus_version=scene.content_version
        self._submit('focus',self._load_focus,floor_id);self.log('선택 층 연결 준비 중…')
    def _backup_scene(self,label):
        out=self.run/f'backup-{self.rev:04}-{self.request_id:04}-{label}-{datetime.now().strftime("%H%M%S%f")}.igz'
        igz.save_scene(self.w.viewport.scene,out)
        if not out.is_file() or out.stat().st_size==0:raise RuntimeError("3D 백업에 실패하여 동기화를 중지했습니다.")
        return out
    def _apply_local(self,scene,delta):
        vp=self.w.viewport;vp.setUpdatesEnabled(False)
        try:
            self.managed,change=apply_forward(scene,delta,self.managed,self.recipes)
            ensure_mm(scene)
            vp.history.clear();vp.inference.reset()
        finally:vp.setUpdatesEnabled(True)
        vp.update();self.w.layers_dock.on_scene_changed()
        return change
    def _submit(self,phase,func,*args):
        self.future=self.pool.submit(func,*args);self.phase=phase;self.busy=phase!='read'
    def tick(self):
        if self.baseline is None:return
        if self.future is None:
            if not self.paused and self.w._doc is self.doc and self.w.viewport.scene.content_version!=self.content_base:
                self.local_modified=True
                if '3D 로컬 수정' not in self.status.text():self.status.setText('3D 로컬 수정 · DAcad에는 반영하지 않음')
            disconnect=self.run/'manual-disconnect.request'
            if disconnect.is_file():
                try:disconnect.unlink()
                except OSError:return
                callback=getattr(self,'disconnect_callback',None)
                if callback:callback()
                return
            if self.selection_dialog is not None:
                marker=next((self.run/name for name in ('manual-sync.request','manual-selective-sync.request') if (self.run/name).is_file()),None)
                if marker is not None:
                    try:marker.unlink()
                    except OSError:return
                    self.selection_dialog.raise_();self.selection_dialog.activateWindow()
                return
            pending=sorted(self.run.glob('manual-focus-L*.request'))
            if pending:
                marker=pending[0];fid=marker.name.removeprefix('manual-focus-').removesuffix('.request')
                try:marker.unlink()
                except OSError:return
                self.request_focus(fid);return
            levels=self.run/'manual-levels.request'
            if levels.is_file():
                try:levels.unlink()
                except OSError:return
                if not self.paused and self.w._doc is self.doc:
                    self._submit('levels',self._levels_preview);self.log('층 구성 검토 미리보기 생성 중…')
                else:self.log('연결한 3D 도면을 선택하세요.')
                return
            marker=next((self.run/name for name in ('manual-sync.request','manual-selective-sync.request') if (self.run/name).is_file()),None)
            if marker is not None and not self.paused:
                try:
                    saved=marker.name=='manual-sync.request' and marker.read_bytes()==b'saved-request'
                    marker.unlink()
                except OSError:return
                self.request_sync(selective=marker.name=='manual-selective-sync.request',require_saved=saved)
            return
        if not self.future.done():return
        job=self.future;phase=self.phase;self.future=None;self.phase=None;self.busy=False
        try:
            result=job.result()
            if phase=='focus':
                if self.w._doc is not self.focus_doc or self.w.viewport.scene.content_version!=self.focus_version:
                    self.log('층 전환 중 다른 편집 감지 · 기존 작업본 유지');return
                snap,plan=result;fid=plan['scope']['floor_id']
                if self.qa:approved={o['id']:o['role'] for o in plan['openings']}
                else:
                    dialog=ReviewDialog(plan,self.w)
                    if dialog.exec()!=QDialog.Accepted:self.log('층 편집 취소 · 기존 연결 유지');return
                    approved=dialog.approvals()
                if self.w._doc is self.doc:self._backup_scene('focus-switch')
                delta=build_delta(plan,approved)
                out=self.run/f"focus-{fid}-{self.rev+1:04}.igz"
                if out.exists():raise RuntimeError('동일한 층 편집본이 이미 있습니다.')
                igz.save_scene(delta.scene,out)
                if not open_quietly(self.w,out):raise RuntimeError('층 편집용 IGZ 열기 실패')
                self.doc=self.w._doc;self.approved=approved;self.preview_doc=None;self.preview_version=None
                self.managed=managed_groups(self.w.viewport.scene,delta.recipes);self.local_modified=False
                self.pause_action.setChecked(False);self.paused=False;self.sync_action.setEnabled(True)
                self.w._on_zoom_extents()
                self.latest_raw_plan=plan;self.latest_raw_fingerprint=snap.fingerprint
                self._commit(snap,plan,delta,{'mode':'focused-floor','geometry_s':delta.seconds},'층 선택',{'rebuilt':len(delta.rebuilt),'reused':0,'removed':0})
                try:
                    current=self.cad.snapshot()
                    if current.info.get('uid')==snap.info.get('uid') and not current.info.get('running'):
                        x,y,X,Y=plan['scope']['window_mm']
                        self.cad.execute('zoom.window',{'mode':'window','p1':[x,y],'p2':[X,Y]})
                except Exception:pass
                return
            if self.w._doc is not self.doc:self.log('연결한 3D 문서 탭을 선택하세요.');return
            scene=self.w.viewport.scene
            if phase=='levels':
                level_scene,rows,manifest=result
                out=self.run/f'building-preview-{manifest["revision"]:08}.igz'
                if out.exists():raise RuntimeError('동일 층 미리보기 파일이 이미 존재합니다.')
                igz.save_scene(level_scene,out)
                (self.run/f'building-preview-{manifest["revision"]:08}.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
                self.pause_action.setChecked(True)
                if not open_quietly(self.w,out):raise RuntimeError('층 미리보기 열기 실패')
                self.w._on_zoom_extents();self.preview_doc=self.w._doc;self.preview_version=self.w.viewport.scene.content_version
                self.log('층 구성 참고 모델 · 기존 3D 작업본 보존');return
            if self.paused:self.log('일시중지 중 · 다시 연결 후 동기화하세요.');return
            if phase=='read':
                if result is None:self.log('DAcad 명령 완료 후 다시 동기화하세요.');return
                current,latest,states=result
                self.latest_raw_plan=latest;self.latest_raw_fingerprint=current.fingerprint
                if scene.content_version!=self.pending_version:
                    self.log('검토 중 3D 편집됨 · 기존 작업본 유지, 다시 동기화하세요.');return
                self._choose_sync(current,latest,states);return
            if phase!='forward':raise RuntimeError('단방향 동기화 외 작업 차단')
            if scene.content_version!=self.pending_version:
                self.log('갱신 도중 3D 편집됨 · 작업본 유지, 다시 동기화하세요.');return
            current,plan,delta,stats,approved=result
            if delta is None:
                self.baseline=current;self.last_sync_ok=True;self._save_selective(plan.get('selective_sync',{}))
                self.log('반영 없음 · 대기: '+checked_labels(stats['pending'])+(' · '+ '; '.join(stats['blocked'].values()) if stats['blocked'] else ''));return
            started=time.perf_counter();change=self._apply_local(scene,delta)
            stats['gui_apply_s']=time.perf_counter()-started;stats['elapsed_s']=time.perf_counter()-self.started
            self.approved=approved
            self._commit(current,plan,delta,stats,'2D → 3D 전체 동기화' if self.last_selection==ALL else '2D → 3D 선택 동기화',change);self.last_sync_ok=True
        except Exception as ex:
            (self.run/'link-error.log').write_text(traceback.format_exc(),encoding='utf8')
            self.log('2D → 3D 동기화 중지 · 3D 작업본 보존: '+str(ex))
    def export(self):
        p=self.run/f'검수-{datetime.now().strftime("%H%M%S%f")}.igz'
        try:igz.save_scene(self.doc.viewport.scene,p);self.log('검수본 저장: '+p.name)
        except Exception as ex:self.log(str(ex))
    def close(self):
        self.timer.stop();self.pool.shutdown(wait=True,cancel_futures=True)
