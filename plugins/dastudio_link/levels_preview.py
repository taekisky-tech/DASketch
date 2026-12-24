from __future__ import annotations
"""Building/floor preview from explicitly registered model windows.
No inferred 2D regions, no CAD writes, no cross-floor edits."""
import math,json,re
from pathlib import Path
from shapely.geometry import box
from PySide6.QtGui import QVector3D
from core.scene import Scene
from core.layers import Layer
from .complex_native import analyze_entities
from .engine_client import engine_call
from .fast_scene import build_delta



def validate(manifest):
    return engine_call("validate_levels",{"manifest":manifest})

def registered_entities(entities,window):
    return engine_call("registered_entities",{"entities":entities,"window":window})

def build_levels(snapshot,manifest,approved_by_floor=None):
    bs=validate(manifest);scene=Scene();rows=[];ids=set()
    for f in manifest['floors']:
        building=bs[f['building_id']];es=registered_entities(snapshot.entities,f['window_mm'])
        plan=analyze_entities(es,snapshot.layers,source_sha256=snapshot.fingerprint,origin_mm=f['origin_mm'])
        plan['assumptions_mm']['wall']=f['height_mm']
        if approved_by_floor is None:approved={}
        else:approved=approved_by_floor.get(f['id'],{})
        delta=build_delta(plan,approved)
        if not delta.scene.groups:raise ValueError('층 변환 결과 없음: '+f['name'])
        offset=building['offset_mm'];shift=QVector3D(offset[0]/1000,offset[1]/1000,f['z_mm']/1000)
        for group in delta.scene.groups:
            meta=group.ext['DAStudio'];gid=f['id']+':'+meta['id']
            if gid in ids:raise ValueError('중복 층 객체 ID')
            ids.add(gid)
            for vertex in list(group.mesh.vertices):group.mesh.move_vertex(vertex,shift)
            meta.update(id=gid,building_id=building['id'],floor_id=f['id'],sheet_key=f['sheet_key'],reference_only=True,editable='read-only')
            if meta.get('model_bounds_mm'):
                x,y,X,Y,z,Z=meta['model_bounds_mm']
                meta['model_bounds_mm']=[x+offset[0],y+offset[1],X+offset[0],Y+offset[1],z+f['z_mm'],Z+f['z_mm']]
            group.locked=True
            group.uid=gid;group.name=building['name']+'/'+f['name']+'/'+group.name
            layer=building['name']+'/'+f['name']+' | '+group.layer
            source=delta.scene.layer(group.layer)
            if scene.layer(layer) is None:scene.layers.append(Layer(layer,color=source.color,visible=source.visible,locked=source.locked,printable=source.printable))
            group.layer=layer;scene.groups.append(group)
        rows.append({'floor_id':f['id'],'sheet_key':f['sheet_key'],'z_mm':f['z_mm'],'height_mm':f['height_mm'],'entity_handles':[e['handle'] for e in es],'groups':len(delta.scene.groups),'review_count':delta.mapping['review_count'],'opening_count':delta.mapping['approved_opening_count']})
    return scene,rows
