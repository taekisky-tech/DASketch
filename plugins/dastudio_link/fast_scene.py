"""Incremental DA Studio scene construction. Geometry recipe cache never owns mutable live meshes."""
from __future__ import annotations
import math,time
from dataclasses import dataclass
from PySide6.QtGui import QVector3D
from core.mesh import Mesh
from core.scene import Scene
from core.group import Group
from core.layers import Layer
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from .complex_native import (
    ident,digest,points,bounds,local,polygons,poly_mesh,mesh_cells
)
from .wall_union import build as merge_cells
from .opening_components import opening_descriptor, key as component_key, child as opening_child, component as opening_component

def pk(p):return p.normalize().wkb_hex
def fp(x):return digest(x)

@dataclass
class Delta:
    scene:Scene
    mapping:dict
    recipes:dict
    wall_families:dict
    reused:set
    rebuilt:set
    seconds:float

def build_delta(plan,approved_openings=None,prior_recipes=None,prior_families=None):
    t=time.perf_counter()
    old=prior_recipes or {};oldfam=prior_families or {};new={};newfam={};reused=set();rebuilt=set()
    src=plan['source_entities'];origin=plan['origin_mm'];a=plan['assumptions_mm']
    if not 0<a['door']<a['wall'] or not 0<=a['sill']<a['sill']+a['window']<a['wall']:
        raise ValueError('Invalid height assumptions')
    from .cad_units import ensure_mm
    scene=ensure_mm(Scene());objects=[];approved=approved_openings or {}
    walls=plan['walls'];colls=plan['columns'];wall_union=unary_union([Polygon(x['polygon_mm']) for x in walls])
    def group(obj,maker,layer,color,part='',role=None,z0=0,z1=0,recipe=None,source_override=None):
        geo_src=source_override if source_override is not None else src
        role=role or obj['role'];hs=obj['source_handles'];gid=ident(role,hs,part or obj['id'])
        if gid in new:raise ValueError('duplicate group identity')
        key=fp([recipe,role,layer,color,part,z0,z1,origin])
        meta={k:v for k,v in obj.items() if k!='polygon_mm'}
        meta.update(id=gid,role=role,source_handles=hs,source_geometry_fingerprints={h:geo_src[h]['fingerprint'] for h in hs},source_bounds_mm=bounds([p for h in hs for p in points(geo_src[h]['geometry'])]),model_bounds_mm=bounds(obj['polygon_mm'])+[z0,z1],source_origin_mm=origin,height_assumed=True,design_layer=layer)
        if plan.get('scope'):meta.update(floor_id=plan['scope']['floor_id'],building_id=plan['scope']['building_id'],sheet_key=plan['scope']['sheet_key'])
        if old.get(gid)==key:
            m=Mesh();reused.add(gid)
        else:
            m=maker();rebuilt.add(gid)
            if layer=='A-WALL 벽체':
                if any(len(e.faces)==2 and QVector3D.dotProduct(e.faces[0].normal(),e.faces[1].normal())>.9999 and not e.hidden for e in m.edges):
                    raise ValueError('Visible coplanar wall seams detected')
        new[gid]=key
        g=Group(m,gid);g.uid=gid;g.ext={'DAStudio':meta};scene.groups.append(g)
        if scene.layer(layer) is None:scene.layers.append(Layer(layer,color=tuple(color)))
        g.layer=layer
        for f in m.faces:f.attrs['color']=color
        objects.append(meta);return g
    def heights(o,role):
        v=o.get("height_override")
        if v and v.get("role")==role:return v["base_mm"],v["base_mm"]+v["height_mm"]
        z=a["sill"] if role=="window" else 0
        return z,z+a[role]
    def wall_bounds(o):
        v=o.get("height_override")
        return (v["base_mm"],v["base_mm"]+v["height_mm"]) if v else (0,a["wall"])
    def host_bounds(o):
        gp=Polygon(o["polygon_mm"])
        related=[w for w in walls if Polygon(w["polygon_mm"]).distance(gp)<=.051]
        if o.get("room_wall_id"):
            related=[w for w in related if w.get("wall_id")==o["room_wall_id"]] or related
        if not related:return 0,a["wall"]
        values=[wall_bounds(w) for w in related]
        return max(v[0] for v in values),min(v[1] for v in values)
    accepted=[(o,approved[o['id']]) for o in plan['openings'] if approved.get(o['id']) in ('door','window')]
    gap_polys=[Polygon(o['polygon_mm']) for o,role in accepted]
    if 'wall_gap_envelope' in plan:
        envelope=unary_union([wall_union,*[Polygon(p) for p in plan['wall_gap_envelope']]])
        deferred=[Polygon(o['polygon_mm']) for o in plan['openings'] if approved.get(o['id']) not in ('door','window') and o.get('confidence') in ('matched-gap+symbol-review','explicit-tagged-room-opening')]
        wall_base=envelope.difference(unary_union([*gap_polys,*deferred]))
    else:
        wall_base=wall_union.difference(unary_union(gap_polys))
    merged_footprint=unary_union([wall_base,*gap_polys])
    # A native hatch can contain several disconnected regions with the same handle.
    # Use a deterministic component ordinal only for repeated source-handle sets.
    from collections import Counter
    components=[]
    for p in sorted(polygons(merged_footprint),key=lambda g:(tuple(g.bounds),pk(g))):
        related=[o for o in walls if Polygon(o['polygon_mm']).intersection(p).area>.01]
        la=[(o,role) for o,role in accepted if Polygon(o['polygon_mm']).intersection(p).area>.01]
        related.extend(o for o,role in la);hs=sorted({h for o in related for h in o['source_handles']})
        components.append((p,la,hs))
    multiplicity=Counter(tuple(hs) for _,_,hs in components)
    sequence=Counter()
    for p,la,hs in components:
        source_key=tuple(hs);ordinal=sequence[source_key];sequence[source_key]+=1
        token=f'component-{ordinal}' if multiplicity[source_key]>1 else ''
        part_for=lambda j:f'{token}:{j}' if token else str(j)
        obj=dict(id=ident('wall',hs,token),role='wall',source_handles=hs,source_cad_layers=sorted({src[h]['layer'] for h in hs}),polygon_mm=list(p.exterior.coords)[:-1],confidence='union-of-reviewed-wall-candidates',editable='read-only')
        relevant=[o for o in walls if Polygon(o['polygon_mm']).intersection(p).area>.01]
        override=any(o.get('height_override') for o in relevant) or any(o.get('height_override') for o,role in la)
        if la or override:
            # Subregions with different elevations are unioned by vertical slices.
            if override:
                spec=[]
                for w in relevant:
                    lo,hi=wall_bounds(w)
                    for g in polygons(Polygon(w['polygon_mm']).intersection(p).intersection(wall_base)):
                        if g.area>.01:spec.append((g,lo,hi,[],w['id']))
            else:
                footprints=list(polygons(p.intersection(wall_base)))
                spec=[(g,0,a['wall'],[],'base') for g in footprints]
            for o,role in la:
                gp=Polygon(o['polygon_mm']);z,Z=heights(o,role);bottom,top=host_bounds(o)
                if not bottom<=z<Z<top:raise ValueError('문·창 높이가 연결된 벽체 밖입니다: '+o['id'])
                for lo,hi in [(bottom,z),(Z,top)]:
                    if hi>lo:spec.append((gp,lo,hi,[],o['id']))
            if not spec:raise ValueError('벽체 높이 영역 없음')
            zmin=min(v[1] for v in spec);zmax=max(v[2] for v in spec)
            family=fp([obj['id'],pk(p),[(pk(g),lo,hi) for g,lo,hi,_,_ in spec],origin])
            count=oldfam.get(family)
            known=count is not None and all(ident('wall',hs,part_for(j)) in old for j in range(count))
            if known:
                pieces=None
            else:
                built,_=merge_cells(spec);pieces=[mesh for ((mesh,_hidden),_cells) in built];count=len(pieces)
            newfam[family]=count
            for j in range(count):
                def maker(j=j):
                    if pieces is None:raise RuntimeError('cache miss with no mesh builder')
                    return pieces[j]
                group(obj,maker,'A-WALL 벽체',[.83,.84,.86],part_for(j),z0=zmin,z1=zmax,recipe=[family,j])
        else:
            group(obj,lambda:poly_mesh(orient(p,sign=1),0,a['wall']),'A-WALL 벽체',[.83,.84,.86],z1=a['wall'],recipe=pk(p))
    for o in colls:
        p=Polygon(o['polygon_mm']);residual=p.difference(wall_union)
        for j,poly in enumerate(polygons(residual)):
            if poly.area>.01:
                group(o,lambda:poly_mesh(orient(poly,sign=1),0,a['wall']),'A-COLUMN 기둥',[.7,.71,.75],str(j),z1=a['wall'],recipe=pk(poly))
    for o,role in accepted:
        p=Polygon(o['polygon_mm']);x,y,X,Y=p.bounds;axis='x' if X-x>Y-y else 'y'
        start,end,b,B=(x,X,y,Y) if axis=='x' else (y,Y,x,X)
        z,Z=heights(o,role);bottom,top=host_bounds(o)
        if not bottom<=z<Z<top:raise ValueError('문·창 높이가 연결된 벽체 밖입니다: '+o['id'])
        if end-start<=100:continue
        mid=(b+B)/2;f=45;depth=min(80,B-b);ae=[start,start+f,end-f,end];ze=[z,z+f,Z-f,Z] if role=='window' else [z,Z-f,Z]
        occupied={(i,j) for i in range(3) for j in range(len(ze)-1) if i in (0,2) or j==len(ze)-2 or (role=='window' and j==0)}
        layer='A-WINDOW 창' if role=='window' else 'A-DOOR 문'
        color=[.28,.38,.48] if role=='window' else [.4,.28,.18]
        recipe=[axis,start,end,b,B,z,Z]
        meta,parts,layer=opening_descriptor(plan,o,role,recipe,z,Z)
        gid=meta["id"];ck=component_key(meta)
        # An unchecked category in a legacy selective sync remains flat
        # until that category is explicitly migrated.
        if gid not in old and all(m["id"] in old for m,_,_ in parts):
            group(o,lambda:mesh_cells(axis,mid-depth/2,mid+depth/2,ae,ze,occupied),layer,color,'frame',role=role+'_frame',z0=z,z1=Z,recipe=recipe)
            group(o,lambda:mesh_cells(axis,mid-4,mid+4,[start+f,end-f],[z+f,Z-f],{(0,0)}),layer,[.35,.73,.88] if role=='window' else [.54,.4,.25],'panel',role=role+'_panel',z0=z+f,z1=Z-f,recipe=recipe)
            continue
        if gid in new:raise ValueError("duplicate opening component identity")
        if old.get(gid)==ck:
            g=opening_component(meta,[],layer);reused.add(gid)
        else:
            fm=mesh_cells(axis,mid-depth/2,mid+depth/2,ae,ze,occupied)
            pm=mesh_cells(axis,mid-4,mid+4,[start+f,end-f],[z+f,Z-f],{(0,0)})
            g=opening_component(meta,[opening_child(m,mesh,c) for (m,_,c),mesh in zip(parts,(fm,pm))],layer)
            rebuilt.add(gid)
        new[gid]=ck;scene.groups.append(g);objects.append(meta)
        if scene.layer(layer) is None:scene.layers.append(Layer(layer,color=tuple(color)))
    for slab in plan.get('floors',[]):
        poly=orient(Polygon(slab['polygon_mm']),sign=1)
        z1=slab['top_mm'];z0=z1-slab['thickness_mm']
        group(slab,lambda:poly_mesh(poly,z0,z1),'A-FLOOR 바닥판',[.68,.70,.72],z0=z0,z1=z1,recipe=[pk(poly),z0,z1])
    review=plan['reviews']+[o for o in plan['openings'] if o['id'] not in approved or approved[o['id']] not in ('door','window')]
    for o in review:
        recipe=[o['polygon_mm'],[(h,src[h]['fingerprint']) for h in o['source_handles']]]
        ro={**o,'reference_only':True}
        gid=ident('review',o['source_handles'],o['id'])
        # Only reuse those that had renderable geometry in previous build.
        key=fp([recipe,'review','A-REVIEW 확인 필요',[.95,.45,.15],'',0,0,origin])
        if old.get(gid)==key:
            group(ro,lambda:Mesh(),'A-REVIEW 확인 필요',[.95,.45,.15],role='review',recipe=recipe);continue
        m=Mesh()
        for h in o['source_handles']:
            geo=src[h]['geometry'];paths=[]
            if 'vertices' in geo:
                vs=geo['vertices'];ps=local(points(geo),origin)
                if geo.get('closed') and ps:ps=ps+[ps[0]]
                paths.extend([u,v] for i,(u,v) in enumerate(zip(ps,ps[1:])) if not vs[i].get('bulge',0))
            elif 'a' in geo and 'b' in geo:paths.append(local(points(geo),origin))
            elif geo.get('type') in ('arc','circle') and 'radius' in geo:
                center=geo['center'];r=geo['radius'];start=geo.get('start',0);end=geo.get('end',2*math.pi)
                sweep=(end-start)%(2*math.pi) if geo['type']=='arc' else 2*math.pi
                n=max(2,min(90,math.ceil(sweep/(math.pi/36))))
                paths.append(local([(center['x']+r*math.cos(start+sweep*i/n),center['y']+r*math.sin(start+sweep*i/n)) for i in range(n+1)],origin))
            for ps in paths:
                for u,v in zip(ps,ps[1:]):
                    if math.dist(u,v)>.25:m.add_edge(QVector3D(u[0]/1000,u[1]/1000,.005),QVector3D(v[0]/1000,v[1]/1000,.005))
        if m.edges:
            x,y,X,Y=bounds(o['polygon_mm']);cx=(x+X)/2;cy=(y+Y)/2;r=35
            m.add_face([QVector3D((cx+dx)/1000,(cy+dy)/1000,.01) for dx,dy in [(-r,0),(0,-r),(r,0),(0,r)]])
            group(ro,lambda:m,'A-REVIEW 확인 필요',[.95,.45,.15],role='review',recipe=recipe)
        else:objects.append({**o,'model_bounds_mm':None,'editable':'read-only','reference_only':True})
    # Source drawing is a separate locked, non-printing 2D overlay; never a wall or a reverse-edit target.
    from .drawing_reference import LAYER,COLOR,prepare as drawing_prepare,make_mesh
    supported,omitted,segments=drawing_prepare(plan)
    drawing_src=plan.get('drawing_source_entities',src)
    if segments:
        hs=sorted(supported);ps=[p for seg in segments for p in seg]
        ref=dict(id=ident('drawing_reference',hs),role='drawing_reference',source_handles=hs,source_cad_layers=sorted({drawing_src[h]['layer'] for h in hs}),polygon_mm=ps,confidence='native-2d-reference',editable='read-only',reference_only=True)
        recipe=[(h,drawing_src[h]['fingerprint']) for h in hs]
        g=group(ref,lambda:make_mesh(segments),LAYER,COLOR,recipe=recipe,z0=2,z1=2,source_override=drawing_src)
        g.name='2D 원본 도면 참조';g.locked=True
        ly=scene.layer(LAYER);ly.locked=True;ly.printable=False
    result={k:v for k,v in plan.items() if k not in ('walls','columns','openings','reviews')}
    from .cad_dimensions import build_dimensions
    dims,unsupported_dims=build_dimensions(scene,plan)
    result.update(cad_dimension_handles=dims,cad_dimension_unsupported_handles=unsupported_dims)
    result.update(drawing_reference_layer=LAYER,drawing_reference_handles=supported,drawing_reference_unsupported_handles=omitted,drawing_reference_segment_count=len(segments))
    result.update(coplanar_visible_edges=0,objects=objects,preview_group_count=len(scene.groups),review_count=len(review),approved_opening_count=len(accepted),wall_candidate_count=len(walls),column_candidate_count=len(colls))
    return Delta(scene,result,new,newfam,reused,rebuilt,time.perf_counter()-t)

def apply_delta(scene,delta):
    """GUI-thread only. Old scene is not changed until a complete candidate validates."""
    old={g.ext['DAStudio']['id']:g for g in scene.groups}
    if not delta.reused<=old.keys():raise RuntimeError('cached group missing from live scene')
    final=[];meta_updates=[]
    for g in delta.scene.groups:
        ident=g.ext['DAStudio']['id']
        if ident in delta.reused:
            kept=old[ident]
            if kept.layer!=g.layer:raise RuntimeError('cached layer mismatch')
            final.append(kept);meta_updates.append((kept,g.ext))
        else:
            final.append(g)
    if len({id(g) for g in final})!=len(final):raise RuntimeError('duplicate group')
    # Preserve existing layer settings for unchanged layers. Add only new ones.
    for ly in delta.scene.layers:
        if scene.layer(ly.name) is None:scene.layers.append(ly)
    for g,ext in meta_updates:g.ext=ext
    scene.groups[:]=final
    scene.clear_selection()
    scene.version+=1
    return {'reused':len(delta.reused),'rebuilt':len(delta.rebuilt),'removed':len(old.keys()-set(delta.recipes))}
