"""One selectable/editable native component for each synchronized opening."""
from __future__ import annotations

from PySide6.QtGui import QMatrix4x4
from core.group import Group
from core.mesh import Mesh
from .complex_native import ident,digest,points,bounds

def opening_descriptor(plan,o,role,recipe,z,Z):
    hs=o["source_handles"];origin=plan["origin_mm"];src=plan["source_entities"]
    layer="A-WINDOW 창" if role=="window" else "A-DOOR 문"
    fc=[.28,.38,.48] if role=="window" else [.4,.28,.18]
    pc=[.35,.73,.88] if role=="window" else [.54,.4,.25]
    common={k:v for k,v in o.items() if k!="polygon_mm"}
    common.update(source_handles=hs,source_geometry_fingerprints={h:src[h]["fingerprint"] for h in hs},
                  source_bounds_mm=bounds([p for h in hs for p in points(src[h]["geometry"])]),
                  source_origin_mm=origin,height_assumed=True,design_layer=layer)
    if plan.get("scope"):
        common.update(floor_id=plan["scope"]["floor_id"],building_id=plan["scope"]["building_id"],sheet_key=plan["scope"]["sheet_key"])
    bb=bounds(o["polygon_mm"])
    parts=[]
    for part,color,z0,z1 in [("frame",fc,z,Z),("panel",pc,z+45,Z-45)]:
        pr=role+"_"+part;pid=ident(pr,hs,part)
        key=digest([recipe,pr,layer,color,part,z0,z1,origin])
        meta={**common,"id":pid,"role":pr,"model_bounds_mm":bb+[z0,z1]}
        parts.append((meta,key,color))
    gid=ident(role+"_component",hs,o["id"])
    width=max(bb[2]-bb[0],bb[3]-bb[1]);label="창" if role=="window" else "문"
    meta={**common,"id":gid,"role":role+"_component","model_bounds_mm":bb+[z,Z],
          "component_name":f"{label} {width:g}×{Z-z:g}","part_recipes":{m["id"]:k for m,k,_ in parts}}
    return meta,parts,layer

def key(meta):
    return digest(["opening-component-v1",sorted(meta["part_recipes"].items())])

def child(meta,mesh,color):
    name="프레임" if meta["role"].endswith("_frame") else ("유리" if meta["role"].startswith("window") else "문짝")
    g=Group(mesh,name);g.uid=meta["id"];g.ext={"DAStudio":meta}
    for face in mesh.faces:face.attrs["color"]=color
    return g

def component(meta,children,layer):
    g=Group(Mesh(),meta["component_name"]);g.uid=meta["id"];g.ext={"DAStudio":meta};g.layer=layer
    g.definition=meta["component_name"]+"_"+g.uid[-6:]
    x,y,X,Y,z,Z=meta["model_bounds_mm"]
    center=((x+X)/2000.,(y+Y)/2000.,z/1000.)
    pos=QMatrix4x4();pos.translate(*center)
    inv=QMatrix4x4();inv.translate(*(-v for v in center))
    for part in children:
        if part.xform is None:
            part.xform=inv;part.component=False
        else:
            part.xform=inv*part.xform
    g.adopt(children);g.xform=pos;g.component=True
    return g

def legacy_candidates(plan,approved,recipes,selected):
    out=[]
    for o in plan["openings"]:
        role=approved.get(o["id"])
        if role not in ("door","window") or role not in selected:continue
        hs=o["source_handles"]
        ids=[ident(role+"_frame",hs,"frame"),ident(role+"_panel",hs,"panel")]
        if not all(i in recipes for i in ids):continue
        gid=ident(role+"_component",hs,o["id"])
        if gid in recipes:raise RuntimeError("창호 컴포넌트와 이전 부품 ID가 동시에 존재합니다.")
        v=o.get("height_override")
        a=plan["assumptions_mm"];z=v["base_mm"] if v and v.get("role")==role else a["sill"] if role=="window" else 0
        Z=z+(v["height_mm"] if v and v.get("role")==role else a[role])
        x,y,X,Y=bounds(o["polygon_mm"]);axis="x" if X-x>Y-y else "y"
        start,end,b,B=(x,X,y,Y) if axis=="x" else (y,Y,x,X)
        meta,_,layer=opening_descriptor(plan,o,role,[axis,start,end,b,B,z,Z],z,Z)
        # The saved recipe is authoritative: a locally deleted part stays
        # deleted, and a subsequent real CAD geometry change rebuilds it.
        meta["part_recipes"]={i:recipes[i] for i in ids}
        out.append((meta,ids,layer))
    return out

def migrate(scene,plan,approved,recipes,mapping,selected):
    candidates=legacy_candidates(plan,approved,recipes,selected)
    if not candidates:return recipes,mapping,0
    if scene.edit_group is not None:raise RuntimeError("컴포넌트 편집을 마친 후 동기화하세요.")
    actual={}
    for g in scene.groups:
        md=(g.ext or {}).get("DAStudio",{})
        if g.uid==md.get("id"):
            if g.uid in actual:raise RuntimeError("창호 객체 ID 중복: 기존 작업본을 보존합니다.")
            actual[g.uid]=g
    for meta,ids,_ in candidates:
        if meta["id"] in actual:raise RuntimeError("창호 컴포넌트 ID가 이미 존재합니다.")
    updated=dict(recipes);new_objects=[];removed=set()
    for meta,ids,layer in candidates:
        pieces=[actual[i] for i in ids if i in actual]
        # A locally deleted frame or panel is not recreated. A copied group
        # with another UID remains independent, untouched at the root.
        if pieces:
            at=min(scene.groups.index(g) for g in pieces)
            parent=component(meta,pieces,layer)
            for g in pieces:scene.groups.remove(g)
            scene.groups.insert(at,parent)
        for i in ids:updated.pop(i,None);removed.add(i)
        updated[meta["id"]]=key(meta);new_objects.append(meta);removed.add(meta["id"])
    mapping=dict(mapping or {})
    mapping["objects"]=[o for o in mapping.get("objects",[]) if o.get("id") not in removed]+new_objects
    mapping["preview_group_count"]=len(updated)
    scene.clear_selection();scene.version+=1
    return updated,mapping,len(candidates)

def adoption_recipes(actual,expected,recipes):
    """Old unregistered IGZs may still be flat, compared against exact part
    identities before conversion. Never adopt a mismatched or partial pair."""
    expanded=dict(expected);prior=dict(recipes)
    for uid,g in expected.items():
        md=(g.ext or {}).get("DAStudio",{})
        parts=md.get("part_recipes")
        if not parts or uid in actual:continue
        candidates={c.uid:c for c in g.children}
        if set(candidates)!=set(parts) or any(i not in actual for i in parts):continue
        expanded.pop(uid);expanded.update(candidates)
        prior.pop(uid,None);prior.update(parts)
    return expanded,prior

