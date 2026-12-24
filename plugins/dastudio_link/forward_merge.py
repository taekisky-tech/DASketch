"""CAD-authoritative forward refresh which never erases unrelated Sketch work."""
def managed_groups(scene,recipes):
    groups={}
    for g in scene.groups:
        gid=(g.ext or {}).get("DAStudio",{}).get("id")
        if gid in recipes and g.uid==gid:
            if gid in groups:raise RuntimeError("연결 객체 ID 중복: 기존 3D 작업본을 보존합니다.")
            groups[gid]=g
    return groups

def apply_forward(scene,delta,previous,recipes):
    # Resolve original group identity with UID fallback (e.g. normal Sketch undo).
    # Copied user groups with new UIDs and raw model geometry do not belong to CAD.
    live=list(scene.groups);by_identity={id(g):g for g in live};found={}
    for key in recipes:
        prior=previous.get(key)
        if prior is not None and id(prior) in by_identity:
            found[key]=prior;continue
        candidates=[g for g in live if g.uid==key and (g.ext or {}).get("DAStudio",{}).get("id")==key]
        if len(candidates)>1:raise RuntimeError("연결 객체 ID가 중복되어 CAD 갱신을 중지했습니다. 기존 3D 모델 보존.")
        if candidates:found[key]=candidates[0]
    # A CAD-generated group that has been locally deleted stays deleted while
    # its CAD recipe is unchanged. A changed CAD recipe is authoritative.
    generated=list(delta.scene.groups)
    managed_ids={id(g) for g in found.values()}
    locals_=[g for g in live if id(g) not in managed_ids]
    final=[];new_managed={};metadata=[]
    for g in generated:
        key=g.ext["DAStudio"]["id"]
        if key in delta.reused:
            if key not in found:continue
            old=found[key]
            if old.layer==g.layer:
                # Only refresh DA metadata, never the user-defined name/mesh/material.
                metadata.append((old,g.ext["DAStudio"]))
            final.append(old);new_managed[key]=old
        else:
            # If a user copied a generated UID exactly, do not insert a duplicate.
            if any(other.uid==g.uid for other in locals_):
                raise RuntimeError("3D 독립 복사본 UID가 CAD 객체와 중복됩니다. 기존 작업본 보존.")
            final.append(g);new_managed[key]=g
    if len({id(g) for g in [*final,*locals_]})!=len(final)+len(locals_):raise RuntimeError("중복 3D 그룹")
    for ly in delta.scene.layers:
        if scene.layer(ly.name) is None:scene.layers.append(ly)
    for old,md in metadata:old.ext={**(old.ext or {}),"DAStudio":md}
    # Root mesh, unlinked groups, custom layers, scene views and user materials
    # remain untouched. Generated changed groups are replaced, not CAD-written.
    scene.groups[:]=[*final,*locals_]
    from .cad_dimensions import merge_dimensions
    merge_dimensions(scene,delta.scene.dimensions)
    scene.clear_selection();scene.version+=1
    return new_managed,{"reused":len(delta.reused & found.keys()),"rebuilt":len(delta.rebuilt),"removed":len(set(found)-set(delta.recipes)),"local_groups_preserved":len(locals_),"local_deleted_preserved":len(delta.reused-found.keys())}
