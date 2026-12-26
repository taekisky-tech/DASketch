"""Independent DASketch / DAcad room conversion."""
import os, tempfile, shutil, sys, json
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFileDialog,QMessageBox,QToolBar
from .update_addon import selected_version,open_update,compatible_cad,compatible_pair,HOST_VERSION
DASTUDIO_ADDON_VERSION=selected_version()
from .toolbar_icons import configure,decorate
REQUIRED="1.7.2+"

def cad_version(cli):
 try:return (Path(cli).parent/"version.txt").read_text(encoding="utf-8-sig").strip()
 except (OSError,UnicodeError):return ""
def locate_cli():
 import winreg
 candidates=[]
 if getattr(sys,'frozen',False):
  exe=Path(sys.executable).resolve()
  if len(exe.parents)>=4 and exe.parent.name==HOST_VERSION and exe.parents[1].name=='versions' and exe.parents[2].name=='DASketch':
   root=exe.parents[3];marker=root/'DAStudio-pair.json'
   if marker.is_file():
    try:
     cfg=json.loads(marker.read_text(encoding='utf-8-sig'));directory=root/'DAcad';cli=directory/'cadcraft-cli.exe'
     if cfg.get('mode')=='isolated-test' and compatible_pair(cfg) and cfg.get('sketch_version')==HOST_VERSION and cli.is_file() and (directory/'DAcad.exe').is_file() and (directory/'portable.txt').is_file() and cad_version(cli)==cfg.get('cad_version'):return cli
    except (OSError,ValueError):pass
    return None

 try:
  with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r"Software\DAcad") as k:
   candidates.append(Path(winreg.QueryValueEx(k,"InstallDirectory")[0]))
 except OSError: pass
 if os.environ.get("LOCALAPPDATA"):candidates.append(Path(os.environ["LOCALAPPDATA"])/"Programs"/"DAcad")
 for directory in candidates:
  try:
   cli=directory/"cadcraft-cli.exe"
   if directory.is_absolute() and cli.is_file() and (directory/"DAcad.exe").is_file() and (compatible_cad(cad_version(cli)) or cad_version(cli) in ("1.7.0","1.7.1")):return cli
  except (OSError,UnicodeError):pass
 return None
def write_tagged_preview(src,dest,cli):
 from .complex_native import analyze,build_preview
 src=Path(src).resolve();dest=Path(dest).resolve()
 if not src.is_file() or src.suffix.lower() not in (".dwg",".dxf"):
  raise ValueError("DWG 또는 DXF 파일을 선택하세요.")
 if dest.suffix.lower()!=".igz" or dest.exists() or src==dest:
  raise ValueError("새 IGZ 이름을 정하세요. 원본 파일은 덮어쓰지 않습니다.")
 plan=analyze(src,cli)
 if not plan.get("tagged_room"):
  raise ValueError("DA Studio 방 자동 생성 도면만 변환할 수 있습니다. 기존 도면 3D 미리보기를 사용하세요.")
 return build_preview(plan,dest,{o["id"]:o["role"] for o in plan["openings"]})

def convert_path(window,src,dest,cli):
 proof=write_tagged_preview(src,dest,cli)
 if not window.open_path(Path(dest)):raise ValueError("변환한 IGZ 열기 실패")
 window._on_zoom_extents()
 return proof

def setup(app, get_cli=locate_cli):
 window=app.window
 toolbar=QToolBar("DA Studio",window);toolbar.setObjectName("DAStudioLinkToolbar");configure(toolbar)
 existing=[t for t in window.findChildren(QToolBar) if t is not toolbar and window.toolBarArea(t)==Qt.TopToolBarArea]
 if existing:
  window.insertToolBar(existing[0],toolbar)
  window.insertToolBarBreak(existing[0])
 else:window.addToolBar(Qt.TopToolBarArea,toolbar)
 toolbar.show();window._dastudio_toolbar=toolbar
 action=QAction("DAcad 3D 변환",window);toolbar.addAction(decorate(action,"convert"))
 refresh=QAction("DAcad 연결 확인",window)
 refresh.setStatusTip("설치된 DAcad의 연결 가능 여부와 버전을 확인합니다.")
 toolbar.addAction(decorate(refresh,"check",refresh.text()+"\n"+refresh.statusTip()))
 complex_action=QAction("기존 도면 3D 미리보기",window)
 complex_action.setStatusTip("기존 DWG/DXF 도면의 벽체·문·창을 분석하고 3D 변환 전 검토합니다.")
 toolbar.addAction(decorate(complex_action,"preview",complex_action.text()+"\n"+complex_action.statusTip()))
 live_action=QAction("DA Studio 연결",window);toolbar.addAction(decorate(live_action,"link"))
 help_menu=getattr(window,'_dastudio_help_menu',None)
 if help_menu is not None:
  update_action=QAction("DA Studio 업데이트",window)
  update_action.setObjectName("dastudio_check_updates")
  badges=getattr(window,"_help_update_badges",None)
  if badges:badges.register("studio",update_action,"DA Studio 업데이트",selected_version())
  elif selected_version()!="unavailable":update_action.setText("DA Studio 업데이트 v"+selected_version())
  update_action.setStatusTip("DA Studio 부가기능만 업데이트합니다.")
  update_action.triggered.connect(lambda:open_update(window))
  about=next((a for a in help_menu.actions() if a.objectName()=="dasketch_about"),None)
  help_menu.insertAction(about,update_action) if about is not None else help_menu.addAction(update_action)
 def check(notify=False):
  cli=get_cli();action.setEnabled(cli is not None);complex_action.setEnabled(cli is not None)
  msg="DAcad "+REQUIRED+" 연결됨" if cli else "DAcad "+REQUIRED+" 설치 후 연결 확인을 눌러주세요."
  action.setToolTip("DAcad 3D 변환 · "+msg)
  ready=bool(cli and compatible_cad(cad_version(cli)))
  live_action.setEnabled(ready);live_action.setToolTip("DAcad 1.7.2+ 필요" if not ready else "원본을 보존하는 작업 사본 연결")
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
  from .complex_ui import run_job
  def opened(_):
   if not window.open_path(Path(out)):raise ValueError("변환한 IGZ 열기 실패")
   window._on_zoom_extents();window.statusBar().showMessage("DAStudio 3D 변환 완료",5000)
  run_job(window,lambda:write_tagged_preview(src,out,cli),opened)
 action.triggered.connect(choose)
 refresh.triggered.connect(lambda:check(True))
 def complex_choose():
  from .complex_ui import choose_existing
  cli=check()
  if cli:choose_existing(window,cli)
 complex_action.triggered.connect(complex_choose)
 def start_live(src=None,requested=None):
  from .official_live import launch
  cli=check()
  if not cli or not compatible_cad(cad_version(cli)):
   QMessageBox.information(window,"DA Studio","DA Studio 연결에는 DAcad 1.7.2+ 설치가 필요합니다.");return
  launch(window,cli,src,requested=requested)
 live_action.triggered.connect(lambda:start_live())
 window._dastudio_launch=start_live
 if os.name=="nt" and getattr(sys,"frozen",False):
  from .sketch_peer import SketchPeer
  window._dastudio_sketch_peer=SketchPeer(window,get_cli,start_live)
 check()
