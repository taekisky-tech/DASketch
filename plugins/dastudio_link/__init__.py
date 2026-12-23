"""Independent DASketch / DAcad room conversion."""
import os, tempfile, shutil
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFileDialog,QMessageBox,QToolBar
from . import bridge
from .native_bridge import decode_native
from .wall_union import merge_tagged
REQUIRED="1.7.1"
SUPPORTED=("1.7.0","1.7.1")
def locate_cli():
 import winreg
 candidates=[]
 try:
  with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r"Software\DAcad") as k:
   candidates.append(Path(winreg.QueryValueEx(k,"InstallDirectory")[0]))
 except OSError: pass
 if os.environ.get("LOCALAPPDATA"):candidates.append(Path(os.environ["LOCALAPPDATA"])/"Programs"/"DAcad")
 for directory in candidates:
  try:
   cli=directory/"cadcraft-cli.exe"
   if directory.is_absolute() and cli.is_file() and (directory/"DAcad.exe").is_file() and (directory/"version.txt").read_text(encoding="utf-8-sig").strip()in SUPPORTED:return cli
  except (OSError,UnicodeError):pass
 return None
def convert_path(window,src,dest,cli):
 src=Path(src).resolve();dest=Path(dest).resolve()
 if not src.is_file() or src.suffix.lower() not in (".dwg",".dxf"):
  raise ValueError("DWG 또는 DXF 도면을 선택하세요.")
 if dest.suffix.lower()!=".igz" or dest.exists() or src==dest:
  raise ValueError("새 IGZ 이름을 선택하세요. 기존 파일은 덮어쓰지 않습니다.")
 with tempfile.TemporaryDirectory(prefix="dastudio-") as temp:
  try:
   w,o=decode_native(src,cli)
   raw=Path(temp)/"raw.igz";bridge.make_scene(w,o,raw)
   result=Path(temp)/"verified.igz";proof=merge_tagged(w,o,raw,result)
  except Exception as e:
   raise ValueError("지원 대상: DAcad "+REQUIRED+"의 DAStudio 방 자동 생성 도면(직교 벽 4개, 문 1개, 창 1개, mm 단위). 일반 도면이나 변형된 태그는 아직 자동 변환할 수 없습니다.") from e
  with result.open("rb") as rf:
   with dest.open("xb") as wf:shutil.copyfileobj(rf,wf)
 if not window.open_path(dest):raise ValueError("변환된 IGZ를 열지 못했습니다.")
 window._on_zoom_extents()
 return proof
def setup(app, get_cli=locate_cli):
 window=app.window
 toolbar=QToolBar("DAStudio | DAcad 연동",window);toolbar.setObjectName("DAStudioLinkToolbar");toolbar.setMovable(True);toolbar.setToolButtonStyle(Qt.ToolButtonTextOnly)
 existing=[t for t in window.findChildren(QToolBar) if t is not toolbar and window.toolBarArea(t)==Qt.TopToolBarArea]
 if existing:
  window.insertToolBar(existing[0],toolbar)
  window.insertToolBarBreak(existing[0])
 else:window.addToolBar(Qt.TopToolBarArea,toolbar)
 toolbar.show()
 action=QAction("DAcad 3D 변환",window);toolbar.addAction(action)
 refresh=QAction("DAcad 연결 확인",window);toolbar.addAction(refresh)
 complex_action=QAction("기존 도면 3D 미리보기",window);toolbar.addAction(complex_action)
 live_action=QAction("DA Studio 실시간 연동",window);toolbar.addAction(live_action)
 def check(notify=False):
  cli=get_cli();action.setEnabled(cli is not None);complex_action.setEnabled(cli is not None)
  msg="DAcad "+REQUIRED+" 연결됨" if cli else "DAcad "+REQUIRED+" 설치 후 연결 확인을 눌러주세요."
  action.setToolTip(msg)
  ready=bool(cli and (cli.parent/"version.txt").read_text(encoding="utf-8-sig").strip()==REQUIRED)
  live_action.setEnabled(ready);live_action.setToolTip("DAcad 1.7.1 필요" if not ready else "원본을 보존하는 작업 사본 연결")
  if notify:QMessageBox.information(window,"DAStudio",msg)
  return cli
 def choose():
  cli=check()
  if not cli:return
  src,_=QFileDialog.getOpenFileName(window,"DAcad 방 도면 선택","","CAD (*.dwg *.dxf)")
  if not src:return
  out,_=QFileDialog.getSaveFileName(window,"새 IGZ 저장",str(Path(src).with_suffix(".igz")),"DASketch (*.igz)")
  if not out:return
  if not out.lower().endswith(".igz"):out+=".igz"
  try:
   convert_path(window,src,out,cli);window.statusBar().showMessage("DAStudio 3D 변환 완료",5000)
  except Exception as e:QMessageBox.warning(window,"DAStudio",str(e))
 action.triggered.connect(choose)
 refresh.triggered.connect(lambda:check(True))
 def complex_choose():
  from .complex_ui import choose_existing
  cli=check()
  if cli:choose_existing(window,cli)
 complex_action.triggered.connect(complex_choose)
 def start_live(src=None):
  from .official_live import launch
  cli=check()
  if not cli or (cli.parent/"version.txt").read_text(encoding="utf-8-sig").strip()!=REQUIRED:
   QMessageBox.information(window,"DA Studio","실시간 연동에는 DAcad 1.7.1 설치가 필요합니다.");return
  launch(window,cli,src)
 live_action.triggered.connect(lambda:start_live())
 window._dastudio_launch=start_live
 check()
