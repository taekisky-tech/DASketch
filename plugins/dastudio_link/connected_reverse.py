"""Connected reverse editing prototype: geometry-proven opening/adjacent wall length only."""
from __future__ import annotations
import copy,math,json,hashlib
from pathlib import Path
from shapely.geometry import Polygon,box,LineString
from shapely.ops import unary_union
from .complex_native import analyze_entities,digest,WALL_NAMES,COL_NAMES,OPEN_NAMES,points
TOL=.02

def _xy(v):
 return [float(v["x"]),float(v["y"])]
def _coords(g):
 if g["type"]=="line":return [g["a"],g["b"]]
 if g["type"]=="lwPolyline":return [v["p"] for v in g["vertices"]]
 if g["type"]=="hatch":return [v["p"] for l in g["loops"] for v in l["vertices"]]
 return []
def _curved(g):
 return any(abs(v.get("bulge",0))>1e-9 for v in g.get("vertices",[]))
def _near(a,b):return abs(a-b)<TOL
def _opening_for(mapping,plan,ident):
 obj=next((o for o in mapping["objects"] if o["id"]==ident),None)
 if not obj or obj["role"] not in ("door_frame","window_frame"):raise ValueError("승인된 문/창 프레임 그룹만 선택할 수 있습니다.")
 hs=set(obj["source_handles"])
 candidates=[o for o in plan["openings"] if set(o["source_handles"])==hs]
 if len(candidates)!=1:raise ValueError("원본 개구부와 유일하게 연결되지 않았습니다.")
 return obj,candidates[0]
def prepare_connected_edit(mapping,plan,baseline,ident,operation):
 """Return fully preflighted geometry write set plus predicted plan/approval alias."""
 if plan["source_units"]!="mm":raise ValueError("mm only")
 kind=operation.get("kind")
 if kind=="opening":
  obj,o=_opening_for(mapping,plan,ident)
 elif kind=="wall_length":
  wall=next((x for x in mapping["objects"] if x["id"]==ident),None)
  if not wall or wall["role"]!="wall":raise ValueError("연결 벽체 그룹을 선택하세요.")
  obj,o=_opening_for(mapping,plan,operation["opening_id"])
  if not set(o["source_handles"])<=set(wall["source_handles"]):raise ValueError("선택한 벽체의 연결 개구부가 아닙니다.")
 else:raise ValueError("연결 개구부 폭/위치 및 인접 벽 길이만 지원합니다.")
 if o["confidence"]!="matched-gap+symbol-review":raise ValueError("실제 해치 벽 개구부가 확인된 경우만 역수정합니다.")
 poly=Polygon(o["polygon_mm"])
 x,y,X,Y=poly.bounds;axis=0 if X-x>Y-y else 1
 low,high,t0,t1=(x,X,y,Y) if axis==0 else(y,Y,x,X)
 origin=plan["origin_mm"];lo=low+origin[axis];hi=high+origin[axis];t0+=origin[1-axis];t1+=origin[1-axis]
 old_width=hi-lo
 if kind=="opening":
  width=float(operation.get("new_width_mm",old_width));shift=float(operation.get("shift_mm",0))
  L=lo+shift;H=L+width
 else:
  delta=float(operation["delta_mm"]);side=operation["side"]
  if side not in ("start","end"):raise ValueError("start/end required")
  L=lo+delta if side=="start" else lo;H=hi-delta if side=="end" else hi;width=H-L
 if not all(math.isfinite(z) for z in [L,H,width]) or not 500<=width<=3500 or max(abs(L-lo),abs(H-hi))>500 or (_near(L,lo) and _near(H,hi)):
  raise ValueError("개구 폭 500~3500 mm, 한쪽 이동 최대 500 mm, 실제 변경만 지원합니다.")
 source={e["handle"]:e for e in baseline.entities}
 symbol=set(o["source_handles"])
 if not symbol<=source.keys():raise ValueError("기준 CAD 핸들 변경")
 if any(source[h]["geometry"]["type"] not in ("line","lwPolyline") for h in symbol):raise ValueError("일반 곡선 기호 폭/이동은 지원하지 않습니다.")
 if not _near(width,old_width) and any(_curved(source[h]["geometry"]) for h in symbol):raise ValueError("곡선 여닫이문은 폭 변경 대신 위치 이동만 지원합니다.")
 # No collision with other approved/unapproved openings or column/wall overlap after rebuild.
 proposed=box(L-origin[axis],t0-origin[1-axis],H-origin[axis],t1-origin[1-axis]) if axis==0 else box(t0-origin[1-axis],L-origin[axis],t1-origin[1-axis],H-origin[axis])
 for item in plan["openings"]+plan["columns"]:
  if item["id"]!=o["id"] and proposed.distance(Polygon(item["polygon_mm"]))<100:raise ValueError("변경한 개구부와 인접 개구부/기둥의 여유가 100mm 미만입니다.")
 # Every jamb corner must be backed by actual non-associative solid hatch and boundary line.
 hatch_corners=set();line_corners=set();edits=[]
 def jamb(v):
  pt=_xy(v);a,t=pt[axis],pt[1-axis]
  if not t0-TOL<=t<=t1+TOL:return None
  side=0 if _near(a,lo) else 1 if _near(a,hi) else None
  if side is None:return None
  corner=(side,0 if _near(t,t0) else 1 if _near(t,t1) else -1)
  return (L-lo if side==0 else H-hi,corner)
 def move(v,d):
  k="x" if axis==0 else "y";v[k]=float(v[k])+d
 def symbol_delta(q):
  if _near(width,old_width):return L-lo
  # Preserve jamb/frame end profiles: first/last 100mm translate, center deforms.
  margin=min(100.,old_width*.20,width*.20)
  if q<=lo+margin:return L-lo
  if q>=hi-margin:return H-hi
  t=(q-(lo+margin))/(old_width-2*margin)
  return (L-lo)*(1-t)+(H-hi)*t
 for h,e in source.items():
  g=e["geometry"];ng=copy.deepcopy(g);layer=e["layer"].upper()
  if h in symbol:
   for v in _coords(ng):move(v,symbol_delta(_xy(v)[axis]))
  elif layer in WALL_NAMES and g["type"] in ("hatch","line","lwPolyline"):
   for v in _coords(ng):
    match=jamb(v)
    if match is None:continue
    delta,corner=match
    if g["type"]=="hatch":
     if g.get("associative") or not g.get("solid") or any(l.get("sources") or not l.get("outer") or any(t.get("bulge",0) for t in l["vertices"]) for l in g["loops"]):
      raise ValueError("연관 해치/비직교 해치 미지원")
     hatch_corners.add(corner)
    else:
     if _curved(g):raise ValueError("곡선 벽체 미지원")
     line_corners.add(corner)
    move(v,delta)
  elif g["type"]=="dimension":
   for key in ("p13","p14","defpt","text_mid"):
    v=g.get(key)
    if isinstance(v,dict) and (hit:=jamb(v)) and abs(hit[0])>TOL:raise ValueError("치수 연결 확인 필요: 치수 기준점 자동 변경 미지원")
  # Unapproved openings touching moving jamb are not assumed connected.
  elif layer in (OPEN_NAMES|COL_NAMES):
   for v in _coords(g):
    if (hit:=jamb(v)) and abs(hit[0])>TOL:raise ValueError("인접 미분류 기호/기둥 연결 충돌")
  if ng!=g:
   if baseline.layers[e["layer"]].get("locked"):raise ValueError("잠긴 레이어 변경 불가")
   edits.append({"handle":h,"geometry":ng})
 corners={(0,0),(0,1),(1,0),(1,1)}
 if not corners<=hatch_corners or not corners<=line_corners:raise ValueError(f"양쪽 벽의 해치/선 경계 4개 끝점 일치 불가 ({hatch_corners}/{line_corners})")
 if not any(e["handle"] not in symbol for e in edits):raise ValueError("벽체 경계가 포함되지 않았습니다.")
 synthetic=copy.deepcopy(baseline.entities);ix={e["handle"]:e for e in synthetic}
 for e in edits:ix[e["handle"]]["geometry"]=e["geometry"]
 # Validate all affected hatch polygons BEFORE commit. Orthogonal closed loops, no collapse,
 # no self intersections, no overlaps between previously distinct wall footprints.
 for edit in edits:
  if edit["geometry"]["type"]=="hatch":
   for l in edit["geometry"]["loops"]:
    p=Polygon([_xy(v["p"]) for v in l["vertices"]])
    if not p.is_valid or p.area<20000:raise ValueError("벽체 해치 교차/붕괴")
 revised=analyze_entities(synthetic,baseline.layers,source_sha256=digest(synthetic),origin_mm=origin)
 oldwalls={w["id"]:w for w in plan["walls"]};newwalls={w["id"]:w for w in revised["walls"]}
 if oldwalls.keys()!=newwalls.keys():raise ValueError("기존 벽 후보 소실/변경")
 polys=[Polygon(w["polygon_mm"]) for w in revised["walls"]]
 union=unary_union(polys)
 if sum(p.area for p in polys)-union.area>1 or union.intersection(proposed).area>1:raise ValueError("벽체 겹침 또는 새 개구부 폐쇄")
 old_opens={w["id"]:w for w in plan["openings"]};new_opens={w["id"]:w for w in revised["openings"]}
 if old_opens.keys()!=new_opens.keys() or o["id"] not in new_opens:raise ValueError("개구부 자동 재인식 실패")
 target=new_opens[o["id"]]
 if Polygon(target["polygon_mm"]).symmetric_difference(proposed).area>1:raise ValueError("새 개구 치수가 예상값과 다릅니다.")
 for id,other in old_opens.items():
  if id!=o["id"] and other["polygon_mm"]!=new_opens[id]["polygon_mm"]:raise ValueError("다른 개구부가 변경되었습니다.")
 revised["assumptions_mm"]=plan["assumptions_mm"]
 return {"edits":edits,"predicted":synthetic,"plan":revised,"opening_id":o["id"],"approval_alias":{o["id"]:target["id"]},"old_width_mm":old_width,"new_width_mm":width,"new_start_mm":L,"old_start_mm":lo,"affected_handles":sorted(e["handle"] for e in edits)}
def apply_connected_edit(cad,mapping,plan,baseline,ident,operation):
 pre=prepare_connected_edit(mapping,plan,baseline,ident,operation)
 # Guarded candidate has a single atomic path/UID/idle/full entity snapshot check.
 info=baseline.info
 if info.get("uid") is not None:
  result=cad.execute("dastudio.geometry_patch",{"snapshot":baseline.entities,"edits":pre["edits"],"expected_path":info["path"],"expected_uid":info["uid"]})
 else:
  # First isolated test binary only: retain full preflight and idle RPCs.
  now=cad.snapshot()
  if now.fingerprint!=baseline.fingerprint:raise RuntimeError("2D 동시 변경으로 역수정 중단")
  if now.info.get("path")!=info.get("path") or cad.call("cmdline.state").get("running") is not None:raise RuntimeError("DAcad 도면/명령 상태 변경")
  result=cad.execute("dastudio.geometry_patch",{"snapshot":now.entities,"edits":pre["edits"]})
 after=cad.snapshot()
 def equal(a,b):
  if isinstance(a,(float,int)) and isinstance(b,(float,int)):return abs(a-b)<1e-6
  if type(a)!=type(b):return False
  if isinstance(a,list):return len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
  if isinstance(a,dict):return a.keys()==b.keys() and all(equal(a[k],b[k]) for k in a)
  return a==b
 desired={e["handle"]:e for e in pre["predicted"]};actual={e["handle"]:e for e in after.entities}
 if not result.get("atomic") or set(result["handles"])!=set(pre["affected_handles"]) or desired.keys()!=actual.keys() or any(not equal(desired[h],actual[h]) for h in desired):
  raise RuntimeError("Native CAD readback differs from preflight. Automatic link stopped; retain undo and review current copy.")
 return after,{"approval_alias":pre["approval_alias"],"old_width_mm":pre["old_width_mm"],"new_width_mm":pre["new_width_mm"],"old_start_mm":pre["old_start_mm"],"new_start_mm":pre["new_start_mm"],"affected_handles":pre["affected_handles"],"operation":operation,"plan":pre["plan"]}
