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
            # Explicit measurement scale discrepancies are not silently changed.
            if isinstance(measured,(int,float)) and measured>0 and abs(d.value()*1000-measured)>.25:
                d.text=(str(round(measured,3)).removesuffix(".0") if text is None else text.replace("<>",str(round(measured,3)).removesuffix(".0")))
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
        out.append(prev if prev and prev.cad_source_fingerprint==d.cad_source_fingerprint else d)
    scene.dimensions[:]=local+out
