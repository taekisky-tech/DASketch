from __future__ import annotations
import copy,time
from pathlib import Path
from .live_sync import Snapshot,move_request,digest as snap_digest
from .complex_native import analyze_entities,points,bounds,digest
from .fast_scene import build_delta

def pure_xy(a,b):
    if a.get('type')!='lwPolyline' or b.get('type')!='lwPolyline':return None
    va=a.get('vertices',[]);vb=b.get('vertices',[])
    if not va or len(va)!=len(vb):return None
    dx=vb[0]['p']['x']-va[0]['p']['x'];dy=vb[0]['p']['y']-va[0]['p']['y']
    expect=copy.deepcopy(a)
    for v in expect['vertices']:v['p']['x']+=dx;v['p']['y']+=dy
    def eq(x,y):
        if isinstance(x,dict):return isinstance(y,dict) and x.keys()==y.keys() and all(eq(x[k],y[k]) for k in x)
        if isinstance(x,list):return isinstance(y,list) and len(x)==len(y) and all(eq(a,b) for a,b in zip(x,y))
        if isinstance(x,(int,float)) and not isinstance(x,bool):return isinstance(y,(int,float)) and abs(x-y)<1e-6
        return x==y
    return [dx,dy] if eq(expect,b) else None

def try_column_plan(old_plan,mapping,baseline,current):
    if baseline.layers!=current.layers:return None
    x={e['handle']:e for e in baseline.entities};y={e['handle']:e for e in current.entities}
    if x.keys()!=y.keys():return None
    changed={h for h in x if x[h]!=y[h]}
    if len(changed)!=1:return None
    h=next(iter(changed));a=x[h];b=y[h]
    if any(a[k]!=b[k] for k in a if k!='geometry'):return None
    delta=pure_xy(a['geometry'],b['geometry'])
    if delta is None:return None
    target=next((o for o in mapping['objects'] if o.get('editable')=='translate-only' and o.get('role')=='column' and o['source_handles']==[h]),None)
    if not target:return None
    try:move_request(mapping,target['id'],delta,baseline,old_plan)
    except RuntimeError:return None
    plan=copy.deepcopy(old_plan)
    src=plan['source_entities'][h]
    src['geometry']=b['geometry'];src['bounds_mm']=bounds(points(b['geometry']));src['fingerprint']=digest(b['geometry'])
    col=next((o for o in plan['columns'] if o['source_handles']==[h]),None)
    if not col:return None
    # Use source local coordinates to avoid accumulating float rounding after repeated edits.
    origin=plan['origin_mm'];col['polygon_mm']=[[round(x-origin[0],3),round(y-origin[1],3)] for x,y in points(b['geometry'])]
    plan['source_sha256']=current.fingerprint
    return plan

def prepare(current,old_plan,mapping,baseline,approved,recipes,families,document):
    start=time.perf_counter()
    plan=try_column_plan(old_plan,mapping,baseline,current) if old_plan is not None else None
    mode='fast-column'
    if plan is None:
        mode='semantic-analysis'
        plan=analyze_entities(current.entities,current.layers,source_sha256=current.fingerprint,source_path=document,origin_mm=old_plan['origin_mm'] if old_plan else None)
        if old_plan:plan['assumptions_mm']=old_plan['assumptions_mm']
    analyzed=time.perf_counter()-start
    d=build_delta(plan,approved,recipes,families)
    return plan,d,{'mode':mode,'analysis_s':analyzed,'geometry_s':d.seconds}
