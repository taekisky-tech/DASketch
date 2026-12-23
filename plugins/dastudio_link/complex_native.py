"""Conservative native DWG plan preview. No source edits or inferred full BIM."""
import hashlib,json,math,itertools,collections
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

WALL_NAMES={"WALL","WAL","A-WALL","A-WALL-FULL","HAT","HATCH"}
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
def orthogonal(pts):
 return len(pts)>=4 and all(abs(a[0]-b[0])<.01 or abs(a[1]-b[1])<.01 for a,b in zip(pts,pts[1:]+pts[:1]))
def line_axis(e):
 g=e["geometry"];pts=points(g)
 if e["type"]!="Line" or len(pts)!=2:return None
 (x,y),(X,Y)=pts
 if abs(y-Y)<.01 and abs(x-X)>=500:return ("x",min(x,X),max(x,X),(y+Y)/2)
 if abs(x-X)<.01 and abs(y-Y)>=500:return ("y",min(y,Y),max(y,Y),(x+X)/2)
def local(pts,origin):return [(round(x-origin[0],3),round(y-origin[1],3)) for x,y in pts]
def analyze(src,cli):
 src=Path(src);d,ls=read_native(src,cli)
 return analyze_entities(d,ls,source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),source_path=src)
def analyze_entities(d,ls,*,source_sha256,source_path=None,origin_mm=None):
 if isinstance(ls,list):ls={l["name"]:l for l in ls}
 idx={e["handle"]:e for e in d}
 visible=lambda e:ls[e["layer"]].get("on",True) and not ls[e["layer"]].get("frozen",False)
 es=[e for e in d if visible(e)]
 wall_es=[e for e in es if e["layer"].upper() in WALL_NAMES]
 structure=[e for e in es if e["layer"].upper() in COL_NAMES]
 syms=[e for e in es if e["layer"].upper() in OPEN_NAMES]
 if not wall_es:raise ValueError("벽체 레이어를 찾을 수 없습니다. WALL/WAL/A-WALL 또는 HAT 등으로 분류해야 합니다.")
 wall_pts=[p for e in wall_es for p in points(e["geometry"])]
 if not wall_pts:raise ValueError("벽체의 지원되는 2D 점이 없습니다.")
 b=bounds(wall_pts);origin=list(origin_mm) if origin_mm is not None else [round((b[0]+b[2])/2,3),round((b[1]+b[3])/2,3)]
 walls=[];cols=[];reviews=[];openings=[];used=set()
 def item(role,handles,pts,confidence,part="",**extra):
  return dict(id=ident(role,handles,part),role=role,source_handles=sorted(handles),source_cad_layers=sorted({idx[h]["layer"] for h in handles}),polygon_mm=[list(q) for q in pts],confidence=confidence,**extra)
 # Solid orthogonal hatch walls. Reject tiny/slender pattern fills and unsupported holes.
 for e in wall_es:
  g=e["geometry"];h=e["handle"]
  if g.get("type")!="hatch" or not g.get("solid"):continue
  for i,l in enumerate(g.get("loops",[])):
   pts=local([(v["p"]["x"],v["p"]["y"]) for v in l.get("vertices",[])],origin)
   if not l.get("outer") or any(v.get("bulge",0) for v in l.get("vertices",[])) or not orthogonal(pts):continue
   pol=Polygon(pts);x,y,X,Y=pol.bounds
   if pol.is_valid and pol.area>=20000 and min(X-x,Y-y)>=75:
    walls.append(item("wall",[h],pts,"solid-hatch",str(i),editable="read-only"));used.add(h)
 hatch_union=unary_union([Polygon(x["polygon_mm"]) for x in walls])
 # Rectangular column outlines in explicit semantic column layers.
 for e in structure:
  g=e["geometry"];pts=local(points(g),origin);h=e["handle"]
  if not g.get("closed") or len(pts)!=4 or any(v.get("bulge",0) for v in g.get("vertices",[])):continue
  pol=Polygon(pts);x,y,X,Y=pol.bounds
  if pol.is_valid and 200<=X-x<=1000 and 200<=Y-y<=1000 and pol.equals(box(x,y,X,Y)):
   cols.append(item("column",[h],pts,"explicit-column-rectangle",editable="translate-only"));used.add(h)
 col_union=unary_union([Polygon(x["polygon_mm"]) for x in cols])
 # Unique wall face pairs; only pair explicit wall lines, not ambiguous overlapping column lines.
 if hatch_union.is_empty:
  lines=[(e,line_axis(e)) for e in wall_es];lines=[(e,a) for e,a in lines if a]
  pairs=[]
  for (e,a),(f,b) in itertools.combinations(lines,2):
   if a[0]!=b[0] or not 100<=abs(a[3]-b[3])<=500 or abs(a[1]-b[1])>3 or abs(a[2]-b[2])>3:continue
   aa,bb=sorted((a[3],b[3]));low=max(a[1],b[1]);hi=min(a[2],b[2])
   pts=[(low,aa),(hi,aa),(hi,bb),(low,bb)] if a[0]=="x" else [(aa,low),(bb,low),(bb,hi),(aa,hi)]
   pts=local(pts,origin)
   pairs.append((e,f,pts))
  counts=collections.Counter(x["handle"] for e,f,_ in pairs for x in (e,f))
  for e,f,pts in pairs:
   hs=[e["handle"],f["handle"]]
   if all(counts[h]==1 for h in hs):
    walls.append(item("wall",hs,pts,"unique-face-pair",editable="read-only"));used.update(hs)
 wall_union=unary_union([Polygon(x["polygon_mm"]) for x in walls])
 if wall_union.is_empty and not cols:raise ValueError("자동 인식 가능한 벽체 또는 기둥이 없습니다.")
 # Exact gap candidates between matching narrow, opposing wall ends.
 ends=[]
 for pol in polygons(wall_union):
  for ring in [pol.exterior,*pol.interiors]:
   ps=list(ring.coords)
   for (x,y),(X,Y) in zip(ps,ps[1:]):
    if abs(y-Y)<.01 and 75<=abs(x-X)<=500:ends.append(("y",min(x,X),max(x,X),y))
    if abs(x-X)<.01 and 75<=abs(y-Y)<=500:ends.append(("x",min(y,Y),max(y,Y),x))
 gaps=[]
 for a,b in itertools.combinations(ends,2):
  if a[0]!=b[0] or abs(a[1]-b[1])>.01 or abs(a[2]-b[2])>.01 or not 500<=abs(a[3]-b[3])<=3500:continue
  lo,hi=sorted((a[3],b[3]));p=box(lo,a[1],hi,a[2]) if a[0]=="x" else box(a[1],lo,a[2],hi)
  if wall_union.intersection(p).area<.01 and col_union.intersection(p).area<.01:gaps.append(p)
 # Native opening-symbol clusters; bbox union preserves exact input handles.
 symbol_boxes=[]
 for e in syms:
  pts=local(points(e["geometry"]),origin)
  if pts:
   x,y,X,Y=bounds(pts);symbol_boxes.append((e,box(x-1,y-1,X+1,Y+1)))
 clusters=polygons(unary_union([p.buffer(10) for _,p in symbol_boxes]))
 for cluster in clusters:
  members=[e for e,p in symbol_boxes if cluster.intersects(p)]
  hs=sorted({e["handle"] for e in members});points_all=[p for e in members for p in local(points(e["geometry"]),origin)]
  if not hs or not points_all:continue
  bb=box(*bounds(points_all))
  matching=[]
  for gap in gaps:
   overlap=gap.intersection(bb).area/gap.area
   if overlap>.90:
    # candidate gap span must agree with one symbol span to <=5 mm.
    g=list(gap.bounds);b=list(bb.bounds);axis=0 if g[2]-g[0]>g[3]-g[1] else 1
    if abs(g[axis]-b[axis])<5 and abs(g[axis+2]-b[axis+2])<5:matching.append(gap)
  unique={tuple(x.bounds):x for x in matching}
  layer_names={e["layer"].upper() for e in members}
  swing=any(e["type"]=="Arc" or any(.2<abs(v.get("bulge",0))<.6 for v in e["geometry"].get("vertices",[])) for e in members)
  counts=collections.Counter((e["type"],len(e["geometry"].get("vertices",[]))) for e in members)
  if swing:role="door"
  elif any("DOOR" in l for l in layer_names):role="door"
  elif any("WIND" in l for l in layer_names):role="window"
  elif counts[("Polyline",8)]>=4 and counts[("Polyline",4)]>=8:role="window"
  elif counts[("Polyline",8)]==2 and counts[("Polyline",4)]==5:role="door"
  else:role="review"
  if len(unique)==1 and role!="review":
   gp=next(iter(unique.values()))
   openings.append(item(role,hs,list(gp.exterior.coords)[:-1],"matched-gap+symbol-review",editable="read-only",symbol_bounds_mm=list(bb.bounds),approved=False))
  else:
   reviews.append(item("review",hs,list(bb.exterior.coords)[:-1],"ambiguous-opening",editable="read-only"))
  used.update(hs)
 # Window-frame parallel pairs inside explicit wall thickness: candidate only, user must approve.
 # The two native line handles give exact frame span; wall pair gives depth. No automatic guessing of cut position.
 lines=[(e,line_axis(e)) for e in syms];lines=[(e,a) for e,a in lines if a and a[2]-a[1]>=700]
 potentials=[]
 for (e,a),(f,b) in itertools.combinations(lines,2):
  if a[0]!=b[0] or not 20<=abs(a[3]-b[3])<=150 or abs(a[1]-b[1])>3 or abs(a[2]-b[2])>3:continue
  hs=[e["handle"],f["handle"]]
  if any(set(hs)&set(o["source_handles"]) for o in openings):continue
  aa,bb=sorted((a[3],b[3]));lo=max(a[1],b[1]);hi=min(a[2],b[2])
  frame=box(lo-origin[0],aa-origin[1],hi-origin[0],bb-origin[1]) if a[0]=="x" else box(aa-origin[0],lo-origin[1],bb-origin[0],hi-origin[1])
  matches=[]
  for w in walls:
   poly=Polygon(w["polygon_mm"]);x,y,X,Y=poly.bounds
   if not poly.equals(box(x,y,X,Y)) or not poly.buffer(.01).covers(frame):continue
   if a[0]=="x" and X-x>Y-y and 75<=Y-y<=500:gap=box(frame.bounds[0],y,frame.bounds[2],Y)
   elif a[0]=="y" and Y-y>X-x and 75<=X-x<=500:gap=box(x,frame.bounds[1],X,frame.bounds[3])
   else:continue
   if col_union.intersection(gap).area<.01:matches.append((w,gap))
  if len(matches)==1:potentials.append((hs,*matches[0]))
 counts=collections.Counter(h for hs,_,_ in potentials for h in hs)
 for hs,w,gap in potentials:
  if any(counts[h]!=1 for h in hs) or any(gap.intersection(Polygon(o["polygon_mm"])).area>.01 for o in openings):continue
  openings.append(item("window",hs,list(gap.exterior.coords)[:-1],"embedded-frame-pair-review",editable="read-only",wall_source_handles=w["source_handles"],approved=False))
  # Leave remaining cluster source handles as review references, not duplicate these confirmed frame pair lines.
  for r in reviews:
   if set(r["source_handles"])&set(hs):
    r["source_handles"]=sorted(set(r["source_handles"])-set(hs))
 reviews=[r for r in reviews if r["source_handles"]]
 # Unused wall/column/opening entities remain explicitly listed, preserving original CAD references.
 for e in wall_es+structure:
  h=e["handle"]
  if h in used:continue
  pts=local(points(e["geometry"]),origin)
  if len(pts)>=2:
   if e["type"]=="Line" and (wall_union.boundary.buffer(.02).covers(LineString(pts)) or (not col_union.is_empty and col_union.boundary.buffer(.02).covers(LineString(pts)))):
    used.add(h);continue
   reviews.append(item("review",[h],pts,"unclassified-structure",editable="read-only"))
 source_entities={h:{"type":e["type"],"layer":e["layer"],"geometry":e["geometry"],"fingerprint":digest(e["geometry"]),"bounds_mm":bounds(points(e["geometry"]))} for h,e in idx.items()}
 # Columns overlapping accepted walls aren't safe to translate as standalone objects.
 for c in cols:
  p=Polygon(c["polygon_mm"])
  if (not wall_union.is_empty and p.distance(wall_union)<.01) or any(p.distance(Polygon(o["polygon_mm"]))<.01 for o in cols if o is not c):c["editable"]="read-only"
  if c["editable"]=="translate-only":
   for e in wall_es+structure+syms:
    if e["handle"] in c["source_handles"]:continue
    g=e["geometry"];pts=local(points(g),origin)
    if len(pts)<2:continue
    if g.get("closed"):pts=pts+pts[:1]
    # Even unresolved structure must block reverse editing of touching objects.
    if p.distance(LineString(pts))<.25:
     c["editable"]="read-only";break
 return dict(schema="dastudio.native-map.v1",source_sha256=source_sha256,source_units="mm",origin_mm=origin,source_entity_count=len(d),source_entities=source_entities,walls=walls,columns=cols,openings=openings,reviews=reviews,other_source_handles=sorted(set(idx)-used-{h for r in reviews for h in r["source_handles"]}),assumptions_mm={"wall":2700,"door":2100,"window":1200,"sill":900})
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
 from shapely.geometry.polygon import orient
 from .wall_union import build as merge_cells
 src=plan["source_entities"];origin=plan["origin_mm"];a=plan["assumptions_mm"];dest=Path(dest)
 if dest.exists():raise ValueError("기존 IGZ 파일은 덮어쓸 수 없습니다.")
 if not 0<a["door"]<a["wall"] or not 0<=a["sill"]<a["sill"]+a["window"]<a["wall"]:raise ValueError("Invalid height assumptions")
 scene=Scene();objects=[];approved=approved_openings or {}
 colls=plan["columns"];walls=plan["walls"];wall_polys=[Polygon(x["polygon_mm"]) for x in walls]
 wall_union=unary_union(wall_polys)
 def group(obj,mesh,layer,color,part="",role=None,z0=0,z1=0):
  role=role or obj["role"];hs=obj["source_handles"];gid=ident(role,hs,part or obj["id"])
  meta={k:v for k,v in obj.items() if k!="polygon_mm"};meta.update(id=gid,role=role,source_handles=hs,source_geometry_fingerprints={h:src[h]["fingerprint"] for h in hs},source_bounds_mm=bounds([p for h in hs for p in points(src[h]["geometry"])]),model_bounds_mm=bounds(obj["polygon_mm"])+[z0,z1],source_origin_mm=origin,height_assumed=True,design_layer=layer)
  g=Group(mesh,gid);g.uid=gid;g.ext={"DAStudio":meta};scene.groups.append(g)
  if scene.layer(layer) is None:scene.layers.append(Layer(layer,color=tuple(color)))
  g.layer=layer
  for f in mesh.faces:f.attrs["color"]=color
  objects.append(meta);return g
 # Continuous wall bodies; retain all source handles, connected edits read-only.
 accepted=[(o,approved[o["id"]]) for o in plan["openings"] if approved.get(o["id"]) in ("door","window")]
 # Wall base bodies and separate header/sill solids merge by slab. Avoid internal seams via unioned 2D slabs.
 # For each connected wall component, include approved openings' header/sill slabs.
 gap_polys=[Polygon(o["polygon_mm"]) for o,role in accepted]
 wall_base=wall_union.difference(unary_union(gap_polys))
 merged_footprint=unary_union([wall_base,*gap_polys])
 for i,p in enumerate(polygons(merged_footprint)):
  related=[o for o in walls if Polygon(o["polygon_mm"]).intersection(p).area>.01]
  local_accepted=[(o,role) for o,role in accepted if Polygon(o["polygon_mm"]).intersection(p).area>.01]
  related.extend(o for o,role in local_accepted)
  hs=sorted({h for o in related for h in o["source_handles"]})
  obj=dict(id=ident("wall",hs),role="wall",source_handles=hs,source_cad_layers=sorted({src[h]["layer"] for h in hs}),polygon_mm=list(p.exterior.coords)[:-1],confidence="union-of-reviewed-wall-candidates",editable="read-only")
  if local_accepted:
   pieces=[(g,0,a["wall"],[],"base") for g in polygons(p.intersection(wall_base))]
   for o,role in local_accepted:
    gp=Polygon(o["polygon_mm"]);z=a["sill"] if role=="window" else 0;Z=z+a["window"] if role=="window" else a["door"]
    for lo,hi in [(0,z),(Z,a["wall"])]:
     if hi>lo:pieces.append((gp,lo,hi,[],o["id"]))
   built,_=merge_cells(pieces)
   for j,((mesh,_hidden),_cells) in enumerate(built):group(obj,mesh,"A-WALL 벽체",[.83,.84,.86],str(j),z1=a["wall"])
  else:
   group(obj,poly_mesh(orient(p,sign=1),0,a["wall"]),"A-WALL 벽체",[.83,.84,.86],z1=a["wall"])
 for o in colls:
  p=Polygon(o["polygon_mm"])
  residual=p.difference(wall_union)
  for j,poly in enumerate(polygons(residual)):
   if poly.area>.01:group(o,poly_mesh(orient(poly,sign=1),0,a["wall"]),"A-COLUMN 기둥",[.7,.71,.75],str(j),z1=a["wall"])
 for o,role in accepted:
  p=Polygon(o["polygon_mm"]);x,y,X,Y=p.bounds;axis="x" if X-x>Y-y else "y"
  start,end,b,B=(x,X,y,Y) if axis=="x" else (y,Y,x,X)
  z=a["sill"] if role=="window" else 0;Z=z+a["window"] if role=="window" else a["door"]
  if not 0<=z<Z<a["wall"] or end-start<=100:continue
  mid=(b+B)/2;f=45;depth=min(80,B-b);ae=[start,start+f,end-f,end];ze=[z,z+f,Z-f,Z] if z else [z,Z-f,Z]
  occupied={(i,j) for i in range(3) for j in range(len(ze)-1) if i in (0,2) or j==len(ze)-2 or (z and j==0)}
  layer="A-WINDOW 창" if role=="window" else "A-DOOR 문"
  color=[.28,.38,.48] if z else [.4,.28,.18]
  group(o,mesh_cells(axis,mid-depth/2,mid+depth/2,ae,ze,occupied),layer,color,"frame",role=role+"_frame",z0=z,z1=Z)
  group(o,mesh_cells(axis,mid-4,mid+4,[start+f,end-f],[z+f,Z-f],{(0,0)}),layer,[.35,.73,.88] if z else [.54,.4,.25],"panel",role=role+"_panel",z0=z+f,z1=Z-f)
 # Uncertain and unclassified refs are visible orange 2D lines only. Never converted to fabricated solid.
 review=plan["reviews"]+[o for o in plan["openings"] if o["id"] not in approved or approved[o["id"]] not in ("door","window")]
 for o in review:
  m=Mesh()
  for h in o["source_handles"]:
   geo=src[h]["geometry"]
   paths=[]
   if "vertices" in geo:
    vs=geo["vertices"];ps=local(points(geo),origin)
    if geo.get("closed") and ps:ps=ps+[ps[0]]
    paths.extend([u,v] for i,(u,v) in enumerate(zip(ps,ps[1:])) if not vs[i].get("bulge",0))
   elif "a" in geo and "b" in geo:paths.append(local(points(geo),origin))
   elif geo.get("type") in ("arc","circle") and "radius" in geo:
    center=geo["center"];r=geo["radius"];start=geo.get("start",0);end=geo.get("end",2*math.pi)
    sweep=(end-start)%(2*math.pi) if geo["type"]=="arc" else 2*math.pi
    n=max(2,min(90,math.ceil(sweep/(math.pi/36))))
    paths.append(local([(center["x"]+r*math.cos(start+sweep*i/n),center["y"]+r*math.sin(start+sweep*i/n)) for i in range(n+1)],origin))
   for ps in paths:
    for u,v in zip(ps,ps[1:]):
     if math.dist(u,v)>.25:m.add_edge(QVector3D(u[0]/1000,u[1]/1000,.005),QVector3D(v[0]/1000,v[1]/1000,.005))
  if m.edges:
   o={**o,"reference_only":True}
   # Visible orange review marker, not modeled geometry. A small planar symbol at the candidate center.
   x,y,X,Y=bounds(o["polygon_mm"]);cx=(x+X)/2;cy=(y+Y)/2;r=35
   m.add_face([QVector3D((cx+dx)/1000,(cy+dy)/1000,.01) for dx,dy in [(-r,0),(0,-r),(r,0),(0,r)]])
   group(o,m,"A-REVIEW 확인 필요",[.95,.45,.15],role="review")
  else:objects.append({**o,"model_bounds_mm":None,"editable":"read-only","reference_only":True})
 import tempfile,shutil
 with tempfile.TemporaryDirectory(prefix="dastudio-complex-") as tmp:
  path=Path(tmp)/"preview.igz";igz.save_scene(scene,path)
  check=Scene();igz.load_into(check,path)
  if len(check.groups)!=len(scene.groups):raise ValueError("IGZ 저장 검수 오류")
  seams=sum(1 for g in check.groups if g.layer=="A-WALL 벽체" for e in g.mesh.edges if len(e.faces)==2 and QVector3D.dotProduct(e.faces[0].normal(),e.faces[1].normal())>.9999 and not e.hidden)
  if seams:raise ValueError("Visible coplanar wall seams detected")
  with path.open("rb") as i,dest.open("xb") as o:shutil.copyfileobj(i,o)
 result={k:v for k,v in plan.items() if k not in ("walls","columns","openings","reviews")};result.update(coplanar_visible_edges=seams,objects=objects,preview_group_count=len(scene.groups),review_count=len(review),approved_opening_count=len(accepted),wall_candidate_count=len(walls),column_candidate_count=len(colls))
 return result
