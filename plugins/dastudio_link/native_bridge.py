"""Read native DWG using the supported installed DAcad CLI."""
import subprocess, os, json, hashlib, tempfile, threading, queue
from pathlib import Path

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
