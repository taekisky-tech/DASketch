from __future__ import annotations
"""Building/floor preview from explicitly registered model windows.
No inferred 2D regions, no CAD writes, no cross-floor edits."""
import math,json,re
from pathlib import Path
from shapely.geometry import box
from PySide6.QtGui import QVector3D,QMatrix4x4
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
    from .cad_units import ensure_mm
    bs=validate(manifest);scene=ensure_mm(Scene());rows=[];ids=set()
    for f in manifest['floors']:
        building=bs[f['building_id']];es=registered_entities(snapshot.entities,f['window_mm'])
        from .level_scope import analyze_scoped
        plan=analyze_scoped(es,snapshot.layers,snapshot.fingerprint,{**f,'floor_id':f['id'],'revision':manifest['revision']})
        if approved_by_floor is None:approved={}
        else:approved=approved_by_floor.get(f['id'],{})
        delta=build_delta(plan,approved)
        if not delta.scene.groups:raise ValueError('층 변환 결과 없음: '+f['name'])
        offset=building['offset_mm'];shift=QVector3D(offset[0]/1000,offset[1]/1000,f['z_mm']/1000)
        for group in delta.scene.groups:
            meta=group.ext['DAStudio'];gid=f['id']+':'+meta['id']
            if gid in ids:raise ValueError('중복 층 객체 ID')
            ids.add(gid)
            if group.xform is not None:
                transform=QMatrix4x4();transform.translate(shift);group.xform=transform*group.xform
            else:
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
        for dim in delta.scene.dimensions:
            dim.a=dim.a+shift;dim.b=dim.b+shift
            source=delta.scene.layer(dim.layer)
            layer=building["name"]+"/"+f["name"]+" | "+dim.layer
            if scene.layer(layer) is None:scene.layers.append(Layer(layer,color=source.color,visible=source.visible,locked=source.locked,printable=source.printable))
            dim.layer=layer;dim.cad_source_id=f["id"]+":"+dim.cad_source_id;scene.dimensions.append(dim)
        rows.append({'floor_id':f['id'],'sheet_key':f['sheet_key'],'z_mm':f['z_mm'],'height_mm':f['height_mm'],'entity_handles':[e['handle'] for e in es],'groups':len(delta.scene.groups),'review_count':delta.mapping['review_count'],'opening_count':delta.mapping['approved_opening_count']})
    return scene,rows
