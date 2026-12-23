"""Read native DWG using the supported installed DAcad CLI."""
import subprocess, os, json, hashlib, tempfile, threading, queue
from pathlib import Path
from . import bridge

def read_native(path, cli):
 path=Path(path).resolve()
 if path.stat().st_size>100*1024*1024: raise ValueError("100MB 이하의 DWG/DXF만 지원합니다.")
 before=hashlib.sha256(path.read_bytes()).hexdigest()
 with tempfile.TemporaryDirectory(prefix="dastudio-cli-") as cfg:
  env=dict(os.environ,CADCRAFT_CONFIG_DIR=cfg)
  p=subprocess.Popen([str(cli),"mcp"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding="utf-8",env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
  lines=queue.Queue()
  def receive():
   try:
    for line in p.stdout: lines.put(line)
   finally: lines.put(None)
  threading.Thread(target=receive,daemon=True).start()
  i=0
  def rpc(method,params):
   nonlocal i
   i+=1;p.stdin.write(json.dumps({"jsonrpc":"2.0","id":i,"method":method,"params":params},ensure_ascii=False)+"\n");p.stdin.flush()
   line=lines.get(timeout=30)
   if not line:raise RuntimeError("DAcad 도면 읽기 실패")
   res=json.loads(line);assert "error" not in res and res.get("id")==i
   return res["result"]
  def call(name,args):
   r=rpc("tools/call",{"name":name,"arguments":args});assert not r.get("isError")
   return json.loads(r["content"][0]["text"])
  try:
   rpc("initialize",{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"DASketch","version":"1.3.0"}})
   p.stdin.write(json.dumps({"jsonrpc":"2.0","method":"notifications/initialized"})+"\n");p.stdin.flush()
   call("open",{"path":str(path)})
   units=call("execute",{"command":"getvar","params":{"name":"INSUNITS"}})
   assert units["value"]==4
   info=call("inspect_drawing",{"entities":False})
   layers={l["name"]:l for l in info["layers"]}
   es=[]
   while True:
    page=call("query_entities",{"limit":500,"offset":len(es)});es.extend(page["entities"])
    if len(es)>20000:raise ValueError("2만 개 이하의 도면 요소만 지원합니다.")
    if len(es)>=page["count"] or not page["entities"]:break
   assert hashlib.sha256(path.read_bytes()).hexdigest()==before
   return es,layers
  finally:
   p.stdin.close()
   try: p.wait(timeout=3)
   except subprocess.TimeoutExpired:
    p.kill();p.wait()
def rectangle(e):
 g=e["geometry"];assert g["type"]=="lwPolyline" and g["closed"] and len(g["vertices"])==4
 assert all(v["bulge"]==0 for v in g["vertices"]) and abs(g["elevation"])<1e-6
 pts=[(v["p"]["x"],v["p"]["y"]) for v in g["vertices"]]
 xs,ys=zip(*pts);b=(min(xs),min(ys),max(xs),max(ys))
 assert set(pts)=={(b[0],b[1]),(b[2],b[1]),(b[2],b[3]),(b[0],b[3])}
 return b
def decode_native(path, cli):
 es,layers=read_native(path, cli);w={};o={}
 for e in es:
  layer=e["layer"];m=bridge.WALL_RE.fullmatch(layer);n=bridge.OPEN_RE.fullmatch(layer)
  if not (m or n):continue
  l=layers[layer];visible=l.get("on",True) and not l.get("frozen",False)
  if m:
   k,height=m.groups();v=w.setdefault(k,{"height":int(height),"parts":[],"source_layer":layer,"source_visible":visible})
   assert v["height"]==int(height);v["parts"].append(rectangle(e))
  if n:
   k,wall,height,sill=n.groups();assert k not in o
   o[k]={"wall":wall,"height":int(height),"sill":int(sill),"bounds":rectangle(e),"source_layer":layer,"source_visible":visible}
 assert set(w)=={"W01","W02","W03","W04"} and set(o)=={"D01","N01"}
 for k,v in w.items():
  parts=v["parts"];b=(min(a[0] for a in parts),min(a[1] for a in parts),max(a[2] for a in parts),max(a[3] for a in parts));v["bounds"]=b
  x,y,X,Y=b;axis="x" if X-x>Y-y else "y";v["axis"]=axis;lo,hi=(x,X) if axis=="x" else (y,Y);t=Y-y if axis=="x" else X-x
  assert t>0 and t<=500;v["thickness"]=t
  ranges=[]
  for q in parts:
   assert (q[1],q[3])==(y,Y) if axis=="x" else (q[0],q[2])==(x,X)
   ranges.append((q[0],q[2]) if axis=="x" else (q[1],q[3]))
  for id,p in o.items():
   if p["wall"]!=k:continue
   q=p["bounds"];assert (q[1],q[3])==(y,Y) if axis=="x" else (q[0],q[2])==(x,X)
   a,A=(q[0],q[2]) if axis=="x" else (q[1],q[3]);assert lo<a<A<hi and 0<=p["sill"]<p["sill"]+p["height"]<v["height"];p["width"]=A-a;p["start"]=a;p["end"]=A
   ranges.append((a,A))
  ranges.sort();assert ranges[0][0]==lo and ranges[-1][1]==hi and all(a[1]==b[0] for a,b in zip(ranges,ranges[1:])),(k,ranges)
 return w,o
