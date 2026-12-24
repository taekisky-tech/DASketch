"""Review candidates, confirm dimensions, export a new preview and mapping."""
import json
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import QTimer
from pathlib import Path
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QSpinBox,QTableWidget,QTableWidgetItem,QComboBox,QPushButton,QDialogButtonBox,QFileDialog,QMessageBox
from .complex_native import analyze,build_preview
class ReviewDialog(QDialog):
 def __init__(self,plan,parent=None):
  super().__init__(parent);self.plan=plan
  self.setWindowTitle("기존 도면 자동 3D 변환 | 검토");self.resize(860,540)
  layout=QVBoxLayout(self)
  title=QLabel(f'원본 {plan["source_entity_count"]}개 요소 | 벽체 후보 {len(plan["walls"])} / 기둥 후보 {len(plan["columns"])} / 문·창 후보 {len(plan["openings"])} / 확인 필요 {len(plan["reviews"])}')
  title.setWordWrap(True);layout.addWidget(title)
  msg=QLabel("벽체/기둥은 기하학적 후보이며 원본의 모든 요소를 해석한 모델이 아닙니다. 문·창은 자동 제안을 확인한 뒤 선택하십시오. 미분류 요소는 주황색 2D 참조로 유지합니다. 아래 높이는 도면 외 별도 가정입니다.")
  msg.setWordWrap(True);layout.addWidget(msg)
  form=QFormLayout();self.heights={}
  for key,label in (("wall","벽체 높이 (mm)"),("door","문 높이 (mm)"),("window","창 높이 (mm)"),("sill","창 하단 높이 (mm)")):
   spin=QSpinBox();spin.setRange(0 if key=="sill" else 100,10000);spin.setValue(plan["assumptions_mm"][key]);spin.setEnabled(not plan.get("tagged_room") and not (plan.get("scope") and key=="wall"));form.addRow(label,spin);self.heights[key]=spin
  layout.addLayout(form)
  self.table=QTableWidget(len(plan["openings"]),5);self.table.setHorizontalHeaderLabels(["도면 핸들","레이어","후보 폭 (mm)","자동 제안","변환 승인"])
  self.table.verticalHeader().hide();self.selectors=[]
  for i,o in enumerate(plan["openings"]):
   xs,ys=zip(*o["polygon_mm"]);width=max(max(xs)-min(xs),max(ys)-min(ys))
   for j,txt in enumerate([", ".join(o["source_handles"]),", ".join(o["source_cad_layers"]),str(round(width,1)),("문" if o["role"]=="door" else "창")]):
    item=QTableWidgetItem(txt);item.setFlags(item.flags() & ~__import__("PySide6.QtCore",fromlist=["Qt"]).Qt.ItemIsEditable);self.table.setItem(i,j,item)
   c=QComboBox();c.addItem("2D 확인만","review");c.addItem("문","door");c.addItem("창","window");self.selectors.append(c);self.table.setCellWidget(i,4,c)
  self.table.resizeColumnsToContents();layout.addWidget(self.table)
  approve=QPushButton("자동 제안 모두 선택 (검토 후)");approve.clicked.connect(lambda: [c.setCurrentIndex(c.findData(o["role"])) for c,o in zip(self.selectors,plan["openings"])]);layout.addWidget(approve)
  buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);buttons.button(QDialogButtonBox.Ok).setText("새 IGZ 미리보기 생성");buttons.accepted.connect(self.valid_accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
 def valid_accept(self):
  vals={k:v.value() for k,v in self.heights.items()}
  if vals["door"]>=vals["wall"] or vals["sill"]+vals["window"]>=vals["wall"]:
   QMessageBox.warning(self,"높이 확인","문 높이와 창 상단 높이는 벽체보다 낮아야 합니다.");return
  self.plan["assumptions_mm"]=vals;self.accept()
 def approvals(self):return {o["id"]:c.currentData() for o,c in zip(self.plan["openings"],self.selectors)}
def convert_existing(window,src,dest,cli,approve_dialog=ReviewDialog):
 plan=analyze(src,cli);dialog=approve_dialog(plan,window)
 if dialog.exec()!=QDialog.Accepted:return None
 dest=Path(dest);mapping=dest.with_suffix(".dastudio-map.json")
 if dest.exists() or mapping.exists():raise ValueError("기존 IGZ 또는 연결 맵 파일은 덮어쓰지 않습니다.")
 result=build_preview(plan,dest,dialog.approvals())
 with mapping.open("x",encoding="utf8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
 if not window.open_path(dest):raise ValueError("생성한 IGZ를 열지 못했습니다.")
 window._on_zoom_extents()
 return result
def run_job(window,fn,done):
 if getattr(window,'_dastudio_preview_job',None) is not None:
  QMessageBox.information(window,"DA Studio","DA Studio 작업이 이미 진행 중입니다.");return
 pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="DAStudioPreview")
 future=pool.submit(fn);timer=QTimer(window)
 window._dastudio_preview_job=(pool,future,timer)
 window.statusBar().showMessage("DA Studio 엔진 작업 중…")
 def poll():
  if not future.done():return
  timer.stop();timer.deleteLater();pool.shutdown(wait=False,cancel_futures=True)
  window._dastudio_preview_job=None
  try:done(future.result())
  except Exception as ex:QMessageBox.warning(window,"DA Studio",str(ex))
 timer.timeout.connect(poll);timer.start(100)

def choose_existing(window,cli):
 src,_=QFileDialog.getOpenFileName(window,"기존 CAD 도면 선택","","CAD (*.dwg *.dxf)")
 if not src:return
 dest,_=QFileDialog.getSaveFileName(window,"새 미리보기 IGZ 이름",str(Path(src).with_name(Path(src).stem+"-3D.igz")),"DASketch (*.igz)")
 if not dest:return
 if not dest.lower().endswith(".igz"):dest+=".igz"
 dest=Path(dest);mapping=dest.with_suffix(".dastudio-map.json")
 if dest.exists() or mapping.exists():
  QMessageBox.warning(window,"DA Studio","새 IGZ/매핑 파일 이름을 입력하세요.");return
 def reviewed(plan):
  dialog=ReviewDialog(plan,window);dialog.setModal(False)
  window._dastudio_static_review=dialog
  def accepted(result):
   window._dastudio_static_review=None
   if result!=QDialog.Accepted:dialog.deleteLater();return
   approved=dialog.approvals();dialog.deleteLater()
   def build():
    result=build_preview(plan,dest,approved)
    with mapping.open("x",encoding="utf8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
    return result
   def opened(result):
    if not window.open_path(dest):raise ValueError("미리보기 IGZ 열기 실패")
    window._on_zoom_extents()
    QMessageBox.information(window,"DA Studio","기존 도면 3D 미리보기 완료. 원본 도면은 변경되지 않았습니다.")
   run_job(window,build,opened)
  dialog.finished.connect(accepted);dialog.show();dialog.raise_();dialog.activateWindow()
 run_job(window,lambda:analyze(src,cli),reviewed)
