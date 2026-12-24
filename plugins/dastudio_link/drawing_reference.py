"""Read-only 2D CAD reference layer from visible original line geometry."""
import math
from PySide6.QtGui import QVector3D
from core.mesh import Mesh
LAYER="A-DRAWING 2D 도면"
COLOR=[.26,.49,.68]
def xy(p):return float(p["x"]),float(p["y"])
def arc_points(c,r,start,sweep):
    n=max(2,min(360,math.ceil(abs(sweep)/(math.pi/36))))
    return [(c[0]+r*math.cos(start+sweep*i/n),c[1]+r*math.sin(start+sweep*i/n)) for i in range(n+1)]
def poly_paths(vs,closed):
    if not vs:return []
    pairs=list(zip(vs,vs[1:]))+([(vs[-1],vs[0])] if closed else [])
    out=[]
    for a,b in pairs:
        u,v=xy(a["p"]),xy(b["p"]);bulge=float(a.get("bulge",0))
        L=math.dist(u,v)
        if L<.001:continue
        if abs(bulge)<1e-9:out.append([u,v]);continue
        # Exact circular bulge center; sampled edges are display-only.
        dx,dy=(v[0]-u[0])/L,(v[1]-u[1])/L
        offset=L*(1-bulge*bulge)/(4*bulge)
        c=((u[0]+v[0])/2-dy*offset,(u[1]+v[1])/2+dx*offset)
        radius=math.dist(c,u);theta=4*math.atan(bulge)
        row=arc_points(c,radius,math.atan2(u[1]-c[1],u[0]-c[0]),theta);row[0]=u;row[-1]=v
        out.append(row)
    return out
def paths(g):
    t=g.get("type")
    if t=="line":return [[xy(g["a"]),xy(g["b"])]]
    if t=="lwPolyline":return poly_paths(g.get("vertices",[]),g.get("closed",False))
    if t=="hatch":
        return [p for l in g.get("loops",[]) for p in poly_paths(l.get("vertices",[]),True)]
    if t in ("arc","circle") and g.get("radius",0)>0:
        start=g.get("start",0);sweep=(g.get("end",0)-start)%(2*math.pi) if t=="arc" else 2*math.pi
        if sweep<=1e-8:return []
        return [arc_points(xy(g["center"]),g["radius"],start,sweep)]
    # Do not invent unsupported block internals, text glyphs or dimension styles.
    return []
def prepare(plan):
    src=plan.get("drawing_source_entities",plan["source_entities"]);origin=plan["origin_mm"]
    supported=[];omitted=[];segments=[];dedup=set()
    for h in plan.get("drawing_handles",list(src)):
        g=src[h]["geometry"];ps=paths(g)
        local=[]
        for row in ps:
            for a,b in zip(row,row[1:]):
                u=(round(a[0]-origin[0],3),round(a[1]-origin[1],3));v=(round(b[0]-origin[0],3),round(b[1]-origin[1],3))
                if math.dist(u,v)<.25:continue
                key=tuple(sorted((u,v)))
                if key not in dedup:dedup.add(key);local.append((u,v))
        if ps:supported.append(h)
        else:omitted.append(h)
        segments.extend(local)
    return supported,omitted,segments
def make_mesh(segments):
    m=Mesh()
    for u,v in segments:
        try:m.add_edge(QVector3D(u[0]/1000,u[1]/1000,.002),QVector3D(v[0]/1000,v[1]/1000,.002))
        except ValueError as e:
            if "endpoints weld to one vertex" not in str(e):raise
    return m
