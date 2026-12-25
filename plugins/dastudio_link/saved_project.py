"""Persist an explicitly paired working DWG and IGZ, never the source DWG."""
import json,os,shutil,uuid
from datetime import datetime
from pathlib import Path
from formats import igz
from .cad_units import ensure_mm

def registry():
    root=Path(os.environ["LOCALAPPDATA"])/"DAStudio"/"Projects"
    root.mkdir(parents=True,exist_ok=True);return root
def clean_path(p):
    s=os.path.realpath(p)
    if os.name=="nt":
        if s.lower().startswith("\\\\?\\unc\\"):s="\\\\"+s[8:]
        elif s.startswith("\\\\?\\"):s=s[4:]
    return s
def norm(p):return os.path.normcase(clean_path(p))
def atomic_json(path,data):
    tmp=path.with_name(path.name+"."+uuid.uuid4().hex+".tmp")
    with tmp.open("x",encoding="utf8") as f:
        json.dump(data,f,ensure_ascii=False,allow_nan=False);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)

class SavedProject:
    def __init__(self,source,copy,run,*,record=None,adopted=False):
        self.source=Path(source).resolve();self.copy=Path(copy).resolve();self.run=Path(run).resolve()
        self.adopted=adopted
        self.igz=self.copy.with_suffix(".igz")
        self.state=self.run/"project-state.json"
        self.record=Path(record) if record else registry()/(uuid.uuid4().hex+".json")
        if (self.source==self.copy and not self.adopted) or self.copy.parent!=self.run.parent:raise ValueError("프로젝트 작업 사본 경로 오류")
    @classmethod
    def find(cls,path):
        path=norm(path);matches=[]
        for f in registry().glob("*.json"):
            try:
                data=json.loads(f.read_text(encoding="utf8"))
                if data.get("schema")!=1 or path not in (norm(data["source"]),norm(data["copy"])):continue
                project=cls(data["source"],data["copy"],data["run"],record=f,adopted=bool(data.get("adopted",False)))
                if norm(data["igz"])!=norm(project.igz):raise ValueError("IGZ 경로 불일치")
                matches.append(project)
            except (OSError,KeyError,TypeError,json.JSONDecodeError):continue
        if len(matches)>1:
            exact=[p for p in matches if norm(p.copy)==path]
            if len(exact)==1:return exact[0]
            raise ValueError("기존 연동 프로젝트가 여러 개입니다. 작업 DWG를 선택하세요.")
        return matches[0] if matches else None
    def register(self):
        atomic_json(self.record,{"schema":1,"adopted":self.adopted,"source":str(self.source),"copy":str(self.copy),"run":str(self.run),"igz":str(self.igz)})
    def backup(self,label):
        directory=self.run/"backups";directory.mkdir(exist_ok=True)
        stamp=datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        for src in (self.copy,self.igz,self.state):
            if src.is_file():
                dest=directory/(f"{stamp}-{label}-"+src.name)
                with src.open("rb") as r,dest.open("xb") as w:shutil.copyfileobj(r,w)
                if dest.stat().st_size!=src.stat().st_size:raise IOError("프로젝트 백업 확인 실패")
    def checkpoint(self,link,backup=True):
        if link.doc is None or link.plan is None:return
        if not link.doc.same_file(self.igz):
            # Intentional floor previews and focused tabs are separate; never overwrite the main file.
            return
        if backup and self.igz.exists():self.backup("before-save")
        scene=ensure_mm(link.doc.viewport.scene)
        temp=self.igz.with_name(self.igz.stem+"."+uuid.uuid4().hex+".igz")
        igz.save_scene(scene,temp)
        if temp.stat().st_size==0:raise IOError("IGZ 저장 실패")
        os.replace(temp,self.igz)
        state={"schema":1,"plan":link.plan,"approved":link.approved,"recipes":link.recipes,
               "families":link.families,"revision":link.rev,"approved_by_floor":link.approved_by_floor,
               "mapping":link.mapping}
        atomic_json(self.state,state);self.register()
        link.doc.saved_version=scene.version
        if link.w._doc is link.doc:
            link.w._saved_version=scene.version;link.w._update_title()
    def prior_approvals(self,plan):
        from core.scene import Scene
        scene=Scene();igz.load_into(scene,self.igz)
        accepted={}
        for g in scene.groups:
            md=(g.ext or {}).get("DAStudio",{})
            role=md.get("role")
            if g.uid!=md.get("id") or role not in ("door_frame","window_frame","door_component","window_component"):continue
            matches=[o for o in plan["openings"] if set(o["source_handles"])==set(md.get("source_handles",[]))]
            if len(matches)!=1:raise ValueError("이전 IGZ 창호와 현재 DWG 창호가 일치하지 않습니다.")
            accepted[matches[0]["id"]]=role.removesuffix("_frame").removesuffix("_component")
        return accepted
    def read_state(self):
        if not all(p.is_file() for p in (self.copy,self.igz,self.state)):
            raise ValueError("기존 연동 DWG 또는 IGZ/연결 기록을 찾을 수 없습니다. 새 프로젝트를 자동 생성하지 않습니다.")
        state=json.loads(self.state.read_text(encoding="utf8"))
        if state.get("schema")!=1:raise ValueError("연결 기록 형식 오류")
        return state
