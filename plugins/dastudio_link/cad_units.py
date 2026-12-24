"""DA Studio documents display mm; geometry remains in native metres."""
def ensure_mm(scene):
    model=dict(scene.units or {})
    precision=model.get("precision",0) if model.get("length")=="mm" else 0
    scene.units={**model,"length":"mm","precision":precision}
    style=dict(scene.dimension_style)
    decimals=style.get("decimals",precision) if style.get("units")=="mm" else precision
    scene.dimension_style={**style,"units":"mm","decimals":decimals}
    return scene
