"""CAD-authoritative linear dimensions, separate from 3D geometry."""
import math
from PySide6.QtGui import QVector3D
from core.dimension import Dimension
from core.layers import Layer
LAYER="A-DIMENSION CAD 치수선"

def build_dimensions(scene,plan):
    source=plan.get("drawing_source_entities",plan["source_entities"])
    scope=plan.get("scope") or {}
    origin=plan["origin_mm"]
    supported=[];unsupported=[]
    def xyz(v):return QVector3D((float(v["x"])-origin[0])/1000,(float(v["y"])-origin[1])/1000,.003+float(v.get("z",0))/1000)
    for h in plan.get("drawing_handles",list(source)):
        item=source[h];g=item["geometry"]
        if g.get("type")!="dimension":continue
        try:
            kind=g.get("kind")
            axis=None
            if isinstance(kind,dict) and "linear" in kind:
                angle=float(kind["linear"].get("rotation",0))
                if abs(math.sin(angle))<1e-6:axis="x"
                elif abs(math.cos(angle))<1e-6:axis="y"
                else:raise ValueError("non-orthogonal linear")
            elif kind!="aligned" and not (isinstance(kind,dict) and "aligned" in kind):
                raise ValueError("unsupported dimension kind")
            a,b,q=xyz(g["p13"]),xyz(g["p14"]),xyz(g["defpt"])
            if (a-b).length()<1e-7:raise ValueError("zero length")
            if axis=="x":off=QVector3D(0,q.y()-a.y(),0)
            elif axis=="y":off=QVector3D(q.x()-a.x(),0,0)
            else:off=Dimension.offset_for_cursor(a,b,q)
            text=g.get("text") or None
            d=Dimension(a,b,off,layer=LAYER,text=text,axis=axis)
            if d.value()<1e-7:raise ValueError("zero measurement")
            measured=g.get("measurement")
            # DXF/DWG group 42 is a cached raw measurement, NOT an explicit
            # dimension text override or a display-unit scale. In-memory CAD
            # STRETCH/grip edits can update p13/p14 while group 42 is stale.
            # Measure from the live definition points and keep real CAD text,
            # including <> placeholders and explicit literal overrides.
            if isinstance(measured,(int,float)) and measured>0 and abs(d.value()*1000-measured)>.25:
                old_value=str(round(measured,3)).removesuffix(".0")
                legacy=old_value if text is None else text.replace("<>",old_value)
                if legacy!=text:
                    # Allows repair of previous 1.3.4 IGZ labels, without
                    # replacing independently edited CAD-derived annotations.
                    d._legacy_stale_text=legacy
            d.cad_source_id=f'{scope.get("floor_id","model")}:{h}'
            d.cad_source_fingerprint=item["fingerprint"]
            scene.dimensions.append(d);supported.append(h)
        except (KeyError,TypeError,ValueError,OverflowError):unsupported.append(h)
    if supported and scene.layer(LAYER) is None:
        scene.layers.append(Layer(LAYER,color=(.26,.49,.68)))
    return supported,unsupported

def merge_dimensions(scene,generated):
    # Unlinked dimensions, including manually drawn 3D dimensions, are untouched.
    local=[d for d in scene.dimensions if not getattr(d,"cad_source_id",None)]
    old={d.cad_source_id:d for d in scene.dimensions if getattr(d,"cad_source_id",None)}
    out=[]
    for d in generated:
        if not getattr(d,"cad_source_id",None):continue
        prev=old.get(d.cad_source_id)
        if prev and prev.cad_source_fingerprint==d.cad_source_fingerprint:
            if needs_label_repair(prev,d):
                prev.text=d.text
            out.append(prev)
        else:
            out.append(d)
    scene.dimensions[:]=local+out


def needs_label_repair(previous, generated):
    # Old builds copied the stale raw measurement into text. Repair only
    # that exact legacy artifact; explicit user text remains untouched.
    return (hasattr(generated,"_legacy_stale_text") and
            previous.cad_source_fingerprint==generated.cad_source_fingerprint and
            previous.text==generated._legacy_stale_text and
            previous.text!=generated.text)


def stale_label_repairs(scene, plan):
    from core.scene import Scene
    expected=Scene()
    build_dimensions(expected,plan)
    generated={d.cad_source_id:d for d in expected.dimensions}
    return [(d,generated[d.cad_source_id].text) for d in scene.dimensions
            if getattr(d,"cad_source_id",None) in generated and
            needs_label_repair(d,generated[d.cad_source_id])]
