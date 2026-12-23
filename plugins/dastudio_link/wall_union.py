"""Orthogonal continuous-wall union; strips/headers/sills only.
No duplicate interior faces. Coplanar edges hidden. Face-connected components separate."""
import collections,hashlib
from PySide6.QtGui import QVector3D
from core.mesh import Mesh
from core.scene import Scene
from core.group import Group,world_mesh
from formats import igz
from shapely.geometry import Point,box
from shapely.ops import unary_union
def build(pieces):
 xs=sorted({v[0] for poly,*_ in pieces for v in poly.exterior.coords})
 ys=sorted({v[1] for poly,*_ in pieces for v in poly.exterior.coords})
 zs=sorted({z for _,a,b,*_ in pieces for z in (a,b)})
 cells=set()
 for k,(z,Z) in enumerate(zip(zs,zs[1:])):
  slab=unary_union([poly for poly,a,b,*_ in pieces if a<=(z+Z)/2<b])
  for i,(x,X) in enumerate(zip(xs,xs[1:])):
   for j,(y,Y) in enumerate(zip(ys,ys[1:])):
    if slab.covers(Point((x+X)/2,(y+Y)/2)):
     cells.add((i,j,k))
 volume=sum((xs[i+1]-xs[i])*(ys[j+1]-ys[j])*(zs[k+1]-zs[k]) for i,j,k in cells)/1e9
 expected=sum(poly.area*(b-a) for poly,a,b,*_ in pieces)/1e9
 assert abs(expected-volume)<1e-9,(expected,volume)
 adj=[((0,0,-1),(3,2,1,0)),((0,0,1),(4,5,6,7)),((0,-1,0),(0,1,5,4)),((1,0,0),(1,2,6,5)),((0,1,0),(2,3,7,6)),((-1,0,0),(3,0,4,7))]
 remaining=set(cells);components=[]
 while remaining:
  a=remaining.pop();stack=[a];comp={a}
  while stack:
   i,j,k=stack.pop()
   for (di,dj,dk),_ in adj:
    n=(i+di,j+dj,k+dk)
    if n in remaining:remaining.remove(n);comp.add(n);stack.append(n)
  components.append(comp)
 components.sort(key=min)
 def pt(x,y,z):return QVector3D(x/1000,y/1000,z/1000)
 def mesh(comp):
  m=Mesh()
  for i,j,k in sorted(comp):
   x,X,y,Y,z,Z=xs[i],xs[i+1],ys[j],ys[j+1],zs[k],zs[k+1]
   v=[pt(x,y,z),pt(X,y,z),pt(X,Y,z),pt(x,Y,z),pt(x,y,Z),pt(X,y,Z),pt(X,Y,Z),pt(x,Y,Z)]
   for (di,dj,dk),ix in adj:
    if (i+di,j+dj,k+dk) not in comp:
     f=m.add_face([v[n] for n in ix]);f.attrs["color"]=[.83,.84,.86]
  assert all(len(e.faces)==2 for e in m.edges),collections.Counter(len(e.faces) for e in m.edges)
  hidden=0
  for e in m.edges:
   if QVector3D.dotProduct(e.faces[0].normal(),e.faces[1].normal())>.99999:
    e.hidden=True;hidden+=1
  return m,hidden

 return [(mesh(comp),comp) for comp in components],expected
def merge_tagged(walls,openings,source,destination):
 """Input validated tagged-room footprint and native IGZ. Preserve nonwall groups."""
 s=Scene();igz.load_into(s,source)
 old=[g for g in s.groups if g.layer=="A-WALL 벽체"]
 assert len(old)==len(walls)
 pieces=[]
 for k,w in walls.items():
  for i,b in enumerate(w["parts"]):
   pieces.append((box(*b),0,w["height"],[w["source_layer"]],f"{k}:{i}"))
 for k,o in openings.items():
  h=walls[o["wall"]]["height"];z=o["sill"];Z=z+o["height"]
  for a,b,n in ((0,z,"sill"),(Z,h,"header")):
   if b>a:pieces.append((box(*o["bounds"]),a,b,[o["source_layer"]],k+":"+n))
 built,expected=build(pieces)
 other=[g for g in s.groups if g not in old]
 ids={g.uid:g.name for g in other};s.groups[:]=other
 metadata=[{"id":id,"source_layers":layers,"z_mm":[a,b],"boundary_mm":list(poly.exterior.coords)} for poly,a,b,layers,id in pieces]
 for i,((m,hidden),comp) in enumerate(built,1):
  g=Group(m,f"WALL-CONTINUOUS-{i:02}");g.layer="A-WALL 벽체"
  g.ext={"DAStudio":{"id":g.name,"role":"wall","design_layer":g.layer,"source_geometry":metadata,"join_method":"external faces only; coplanar edges hidden"}}
  s.groups.append(g)
 assert not destination.exists()
 igz.save_scene(s,destination)
 reopened=Scene();igz.load_into(reopened,destination)
 assert {g.uid:g.name for g in reopened.groups if g.layer!="A-WALL 벽체"}==ids
 volume=0.;seams=0
 for g in reopened.groups:
  if g.layer!="A-WALL 벽체":continue
  m=world_mesh(g);assert all(len(e.faces)==2 for e in m.edges)
  for e in m.edges:
   if QVector3D.dotProduct(e.faces[0].normal(),e.faces[1].normal())>.99999:seams+=int(not e.hidden)
  for f in m.faces:
   v=f.vertices
   for i in range(1,len(v)-1):volume+=QVector3D.dotProduct(v[0],QVector3D.crossProduct(v[i],v[i+1]))/6
 assert seams==0 and abs(abs(volume)-expected)<.0005
 return {"continuous_wall_groups":len(built),"wall_volume_m3":expected,"other_groups_preserved":len(ids),"coplanar_visible_edges":seams}