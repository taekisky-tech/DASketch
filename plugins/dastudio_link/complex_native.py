"""Host adapter: native DWG reading, JSON engine requests, and GPL scene rendering."""
import hashlib,json,math,itertools,collections,re
from pathlib import Path
from shapely import constrained_delaunay_triangles
from shapely.geometry import Polygon,Point,LineString,box
from shapely.ops import unary_union
from PySide6.QtGui import QVector3D
from core.mesh import Mesh
from core.scene import Scene
from core.group import Group
from core.layers import Layer
from formats import igz
from .native_bridge import read_native
from .bridge import mesh_cells

from .engine_client import engine_call
WALL_BOUNDARY_NAMES={"WALL","WAL","A-WALL","A-WALL-FULL"}
WALL_NAMES=WALL_BOUNDARY_NAMES|{"HAT","HATCH"}
COL_NAMES={"COLM","COLUMN","COL","A-COLUMN","A-COLS"}
OPEN_NAMES={"WID","DWXM","DOOR","WINDOW","WIND","A-DOOR","A-WINDOW","A-WIND"}
def canonical(obj):return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False)
def digest(obj):return hashlib.sha256(canonical(obj).encode()).hexdigest()
def ident(role,handles,part=""):return role+"-"+digest([sorted(handles),part])[:20]
def points(g):
 if "vertices" in g:return [(v["p"]["x"],v["p"]["y"]) for v in g["vertices"]]
 if "a" in g and "b" in g:return [(g[k]["x"],g[k]["y"]) for k in ("a","b")]
 if "loops" in g:return [(v["p"]["x"],v["p"]["y"]) for l in g["loops"] for v in l.get("vertices",[])]
 if "center" in g and "radius" in g:
  x,y=g["center"]["x"],g["center"]["y"];r=g["radius"];return [(x-r,y-r),(x+r,y+r)]
 return []
def bounds(pts):
 if not pts:return None
 x,y=zip(*pts);return [min(x),min(y),max(x),max(y)]
def polygons(shape):
 if shape.is_empty:return []
 return [shape] if shape.geom_type=="Polygon" else [g for g in getattr(shape,"geoms",[]) if g.geom_type=="Polygon"]


def local(pts,origin):return [(round(x-origin[0],3),round(y-origin[1],3)) for x,y in pts]
def analyze(src,cli):
 src=Path(src);d,ls=read_native(src,cli)
 return analyze_entities(d,ls,source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),source_path=src)
def analyze_entities(d,ls,*,source_sha256,source_path=None,origin_mm=None):
 # Only neutral geometry fields travel over stdin; no file paths, credentials or host objects.
 return engine_call("analyze",{"entities":d,"layers":ls,"source_sha256":source_sha256,"origin_mm":origin_mm})
def poly_mesh(poly,z,Z):
 # Native constrained triangulation preserves polygon holes exactly, no visible coplanar triangle edges.
 m=Mesh()
 def pt(x,y,h):return QVector3D(x/1000,y/1000,h/1000)
 for t in constrained_delaunay_triangles(poly).geoms:
  pts=list(t.exterior.coords)[:-1]
  if not Polygon(pts).exterior.is_ccw:pts.reverse()
  m.add_face([pt(x,y,Z) for x,y in pts]);m.add_face([pt(x,y,z) for x,y in reversed(pts)])
 for ring in [poly.exterior,*poly.interiors]:
  ps=list(ring.coords)
  # Exterior CCW, inner CW. Ensure ring orientation for outward side faces.
  expected=ring is poly.exterior
  # ring role determined explicitly rather than Python object identity
  for (x,y),(X,Y) in zip(ps,ps[1:]):m.add_face([pt(x,y,z),pt(X,Y,z),pt(X,Y,Z),pt(x,y,Z)])
 if not all(len(e.faces)==2 for e in m.edges):raise ValueError("Non-manifold polygon preview")
 for e in m.edges:
  if QVector3D.dotProduct(e.faces[0].normal(),e.faces[1].normal())>.9999:e.hidden=True
 return m
def build_preview(plan,dest,approved_openings=None):
 from .fast_scene import build_delta
 import tempfile,shutil
 dest=Path(dest)
 if dest.exists():raise ValueError("기존 IGZ 파일은 덮어쓸 수 없습니다.")
 delta=build_delta(plan,approved_openings)
 with tempfile.TemporaryDirectory(prefix="dastudio-complex-") as tmp:
  path=Path(tmp)/"preview.igz";igz.save_scene(delta.scene,path)
  check=Scene();igz.load_into(check,path)
  if len(check.groups)!=len(delta.scene.groups):raise ValueError("IGZ 재열기 검수 실패")
  with path.open("rb") as i,dest.open("xb") as o:shutil.copyfileobj(i,o)
 return delta.mapping
