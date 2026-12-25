"""DAStudio category tags. Native DASketch layers, not group names.
One semantic layer per building role; raw inner geometry remains on Layer 0.
Source identifiers are retained separately in extension metadata.
"""
from core.layers import Layer
ROLES = {
    "wall": "A-WALL 벽체",
    "column": "A-COLUMN 기둥",
    "door_component": "A-DOOR 문",
    "window_component": "A-WINDOW 창",
    "door_frame": "A-DOOR 문",
    "door_leaf": "A-DOOR 문",
    "window_frame": "A-WINDOW 창",
    "window_glass": "A-WINDOW 창",
    "window_glazing": "A-WINDOW 창",
    "visual_floor_only": "A-FLOOR 바닥",
}
COLORS = {
    "A-WALL 벽체": (.86,.82,.74),
    "A-COLUMN 기둥": (.60,.65,.72),
    "A-DOOR 문": (.64,.42,.23),
    "A-WINDOW 창": (.29,.68,.88),
    "A-FLOOR 바닥": (.78,.70,.48),
}
def tag_group(scene, group):
    ext = group.ext["DAStudio"]
    name = ROLES.get(ext.get("role"), "A-REVIEW 미분류")
    if scene.layer(name) is None:
        scene.layers.append(Layer(name,color=COLORS.get(name,(.9,.4,.25))))
    group.layer=name
    ext["design_layer"]=name
def apply_source_visibility(scene):
    for layer in scene.layers:
        matches = [g.ext["DAStudio"].get("source_visible") for g in scene.groups if g.layer==layer.name]
        if matches and all(v is False for v in matches):
            layer.visible=False
def summarize(scene):
    return {ly.name:{"visible":ly.visible,"locked":ly.locked,
        "objects":[g.name for g in scene.groups if g.layer==ly.name]}
        for ly in scene.layers if any(g.layer==ly.name for g in scene.groups)}