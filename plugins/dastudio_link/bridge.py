"""DAStudio tagged room geometry."""
import re
from PySide6.QtGui import QVector3D
from core.scene import Scene
from core.mesh import Mesh
from core.group import Group, world_mesh
from formats import igz
from .layer_link import tag_group, apply_source_visibility
WALL_RE=re.compile(r"DA_(W\d\d)_H(\d+)")
OPEN_RE=re.compile(r"DA_(D\d\d|N\d\d)_(W\d\d)_H(\d+)_S(\d+)")
def add_group(scene,name,mesh,meta,color):
 g=Group(mesh,name);g.ext={"DAStudio":meta}
 for face in mesh.faces:face.attrs["color"]=color
 scene.groups.append(g)
 tag_group(scene,g)
 return g
def point(axis,a,b,z):return QVector3D(*(q/1000 for q in ((a,b,z) if axis=="x" else (b,a,z))))
def mesh_cells(axis,b0,b1,ae,ze,occupied):
 m=Mesh()
 # Each cell has six faces, emit only exterior faces. Subdivided but closed.
 for i,j in sorted(occupied):
  a,A=ae[i],ae[i+1];z,Z=ze[j],ze[j+1]
  p=[point(axis,x,y,h) for h in (z,Z) for x,y in [(a,b0),(A,b0),(A,b1),(a,b1)]]
  for neighbor,ix in [((i,j-1),(3,2,1,0)),((i,j+1),(4,5,6,7)),(None,(0,1,5,4)),((i+1,j),(1,2,6,5)),(None,(2,3,7,6)),((i-1,j),(3,0,4,7))]:
   if neighbor is None or neighbor not in occupied:
    face=[p[k] for k in ix]
    if axis=="y":face.reverse()
    m.add_face(face)
 assert all(len(e.faces)==2 for e in m.edges), "non-manifold boundary"
 for e in m.edges:
  if QVector3D.dotProduct(e.faces[0].normal(),e.faces[1].normal())>.9999:
   e.hidden=True
 return m
def make_scene(w,o,path):
 from .cad_units import ensure_mm
 s=ensure_mm(Scene())
 expected={}
 for k,v in w.items():
  x,y,X,Y=v["bounds"];axis=v["axis"];a,A,b,B=(x,X,y,Y) if axis=="x" else (y,Y,x,X)
  openings=[(id,p) for id,p in o.items() if p["wall"]==k]
  ae=sorted({a,A,*[q for id,p in openings for q in (p["start"],p["end"])]})
  ze=sorted({0,v["height"],*[q for id,p in openings for q in (p["sill"],p["sill"]+p["height"])]})
  filled={(i,j) for i in range(len(ae)-1) for j in range(len(ze)-1) if not any(p["start"]<=(ae[i]+ae[i+1])/2<=p["end"] and p["sill"]<=(ze[j]+ze[j+1])/2<=p["sill"]+p["height"] for id,p in openings)}
  m=mesh_cells(axis,b,B,ae,ze,filled)
  gross=(A-a)*(B-b)*v["height"];removed=sum(p["width"]*p["height"]*(B-b) for id,p in openings)
  expected[k]=(gross-removed)/1e9
  cellvol=sum((ae[i+1]-ae[i])*(ze[j+1]-ze[j])*(B-b) for i,j in filled)/1e9
  assert abs(expected[k]-cellvol)<1e-8
  g=add_group(s,k,m,{"id":k,"role":"wall","height_mm":v["height"],"thickness_mm":v["thickness"],"openings":[id for id,p in openings]},[.83,.85,.88])
 # Model distinct frames and door leaf/window glass. Door leaf shown open, window glass translucent color.
 for k,p in o.items():
  v=w[p["wall"]];axis=v["axis"];x,y,X,Y=v["bounds"];b,B=(y,Y) if axis=="x" else (x,X);a,A=p["start"],p["end"];z,Z=p["sill"],p["sill"]+p["height"]
  # Narrow frame inside the void; profile 45 mm, door lacks threshold.
  ae=[a,a+45,A-45,A];ze=[z,z+45,Z-45,Z] if z else [z,Z-45,Z]
  occupied={(i,j) for i in range(3) for j in range(len(ze)-1) if i in (0,2) or j==len(ze)-2 or (z and j==0)}
  fm=mesh_cells(axis,b,B,ae,ze,occupied)
  add_group(s,k,fm,{"id":k,"role":"door_frame" if z==0 else "window_frame","width_mm":p["width"],"height_mm":p["height"],"sill_mm":z,"wall_id":p["wall"]},[.4,.28,.18] if z==0 else [.28,.38,.48])
  if not z:
   # Open door leaf in plan: hinge at the left jamb, leaf extends into the room.
   leaf=mesh_cells(axis,B,B+p["width"]-90,[a+45,a+80],[z+20,Z-45],{(0,0)})
   add_group(s,k+"_LEAF",leaf,{"id":k+"_LEAF","role":"door_leaf","open_angle_deg":90},[.54,.4,.25])
  if z:
   glass=mesh_cells(axis,(b+B)/2-4,(b+B)/2+4,[a+45,A-45],[z+45,Z-45],{(0,0)})
   add_group(s,k+"_GLASS",glass,{"id":k+"_GLASS","role":"window_glazing"},[.35,.73,.88])
 # Keep source CAD identity/visibility for each semantic group, including leaf/glazing.
 for group in s.groups:
  meta=group.ext["DAStudio"]
  source=w.get(group.name) or o.get(group.name.split("_")[0])
  assert source is not None
  meta["source_cad_layer"]=source["source_layer"]
  meta["source_visible"]=source["source_visible"]
 apply_source_visibility(s)
 igz.save_scene(s,path)
 r=Scene();igz.load_into(r,path)
 assert len(r.groups)==8
 groups={g.name:g for g in r.groups}
 for k,v in w.items():
  g=groups[k];m=world_mesh(g)
  assert len(m.faces)>0 and all(len(e.faces)==2 for e in m.edges)
  assert g.ext["DAStudio"]["id"]==k
  # Signed volume from independently read-back face triangles, all in native metres.
  volume=0
  for f in m.faces:
   vs=f.vertices
   for i in range(1,len(vs)-1):
    u,vv,ww=vs[0],vs[i],vs[i+1];volume+=QVector3D.dotProduct(u,QVector3D.crossProduct(vv,ww))/6
  assert abs(abs(volume)-expected[k])<.00005,(k,volume,expected[k])
 for k,p in o.items():
  g=groups[k];meta=g.ext["DAStudio"];assert meta["width_mm"]==p["width"] and meta["height_mm"]==p["height"] and meta["sill_mm"]==p["sill"]
  m=world_mesh(g);assert all(len(e.faces)==2 for e in m.edges)
  pts=[v.position for v in m.vertices];axis=w[p["wall"]]["axis"]
  xs=[(v.x() if axis=="x" else v.y())*1000 for v in pts];zs=[v.z()*1000 for v in pts]
  assert abs(min(xs)-p["start"])<.01 and abs(max(xs)-p["end"])<.01 and abs(min(zs)-p["sill"])<.01 and abs(max(zs)-(p["sill"]+p["height"]))<.01
 return expected
