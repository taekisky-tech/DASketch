from __future__ import annotations
import json, socket, hashlib, time, math, os
from pathlib import Path
from dataclasses import dataclass
from .saved_project import norm as normalize_document_path

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()

class CadConnection:
    def __init__(self,port,token_path,document):
        self.port=int(port);self.token=Path(token_path).read_text(encoding='utf-8-sig').strip()
        self.document=normalize_document_path(document)
        self.seq=0;self.sock=None;self.reader=None;self.has_compact=False;self._forward_only=False;self.trace=Path(document).parent/"rpc-timings.jsonl"
    def protect_forward_only(self):
        self._forward_only=True
    def call(self,method,params=None):
        if self._forward_only:
            # The link may inspect CAD and request view-only actions, but no
            # geometry patch, save, command input or generic CAD mutation.
            command=(params or {}).get("command")
            allowed=method in ("ping","drawing.inspect","engine.commands","cmdline.state","ui.elements") or (method=="engine.execute" and command in ("getvar","zoom.window")) or (method=="ui.menu.invoke" and command=="ui.dastudio.levels")
            if not allowed:raise RuntimeError("DA Studio 단방향: DASketch에서 DAcad 수정/저장을 실행할 수 없습니다.")
        t=time.perf_counter();self.seq+=1
        req={'id':self.seq,'token':self.token,'method':method,'params':params or {}}
        try:
            if self.sock is None:
                self.sock=socket.create_connection(('127.0.0.1',self.port),timeout=3);self.sock.settimeout(30);self.reader=self.sock.makefile('rb')
            self.sock.sendall((json.dumps(req,ensure_ascii=False)+'\n').encode());raw=self.reader.readline(32*1024*1024)
            if not raw:raise ConnectionError('DAcad control connection closed')
            r=json.loads(raw)
        except (OSError,ValueError):
            if self.reader:self.reader.close()
            if self.sock:self.sock.close()
            self.sock=None;self.reader=None
            raise
        if r.get('id')!=self.seq or not r.get('ok'):
            raise RuntimeError(f"DAcad: {method}: {r.get('error','invalid response')}")
        with self.trace.open("a",encoding="utf8") as f:f.write(json.dumps({"method":method,"command":(params or {}).get("command"),"s":time.perf_counter()-t})+"\n")
        return r['result']
    def execute(self,command,params=None):
        return self.call('engine.execute',{'command':command,'params':params or {}})
    def snapshot(self):
        a=self.call('drawing.inspect',{'entities':True,'limit':20001})
        path=a.get('path')
        if not path or normalize_document_path(path)!=self.document:
            raise RuntimeError('연결한 도면이 아닙니다. 연결 도면 탭을 선택하세요.')
        if a.get('space')!='Model' or a.get('blockEditor'):
            raise RuntimeError('모형 공간에서만 연동합니다.')
        self.has_compact='uid' in a and 'units' in a and 'running' in a
        units=a.get('units') if self.has_compact else self.execute('getvar',{'name':'INSUNITS'}).get('value')
        if units!=4:
            raise RuntimeError('mm 도면만 지원합니다.')
        es=a.get('entities',[])
        if len(es)>20000 or len(es)!=sum(a.get('counts',{}).values()):
            raise RuntimeError('도면 조회 한도 초과 또는 불완전한 데이터')
        if len({e['handle'] for e in es})!=len(es):raise RuntimeError('중복 객체 핸들')
        layers={l['name']:l for l in a['layers']}
        return Snapshot(es,layers,digest({'entities':sorted(es,key=lambda e:e['handle']),'layers':layers}),a)

@dataclass
class Snapshot:
    entities:list
    layers:dict
    fingerprint:str
    info:dict

def capture_scene(scene):
    # Capture actual world-space vertex/face topology and material rather than trusting bounds alone.
    from core.group import world_mesh
    records={}
    if len(scene.mesh.vertices) or len(scene.mesh.edges) or len(scene.mesh.faces):
        raise RuntimeError('연결 모델에 미연결 형상이 생겼습니다. 변경 보존을 위해 자동 연동을 중지합니다.')
    for g in scene.groups:
        md=g.ext.get('DAStudio',{})
        ident=md.get('id')
        if not ident or ident in records:raise RuntimeError('미연결 또는 중복 모델 객체')
        m=world_mesh(g)
        vs=list(m.vertices); lookup={id(v):i for i,v in enumerate(vs)}
        xyz=[tuple(round(float(x),6) for x in (v.position.x(),v.position.y(),v.position.z())) for v in vs]
        faces=[(tuple(lookup[id(v)] for v in f.loop),tuple(tuple(lookup[id(v)] for v in loop) for loop in f.hole_loops)) for f in m.faces]
        edges=[tuple(sorted(lookup[id(v)] for v in (e.v0,e.v1))) for e in m.edges] if m.edges else []
        # Model styling is protected: do not silently replace a user edit.
        attrs=[repr(f.attrs) for f in m.faces]
        records[ident]={'points':xyz,'faces':faces,'edges':edges,'attrs':attrs,'meta':md.copy(),'name':g.name,'layer':g.layer}
    return records

def changes(initial,current):
    if initial.keys()!=current.keys():raise RuntimeError('객체 추가·삭제는 아직 역연동하지 않습니다.')
    moved=[]
    for key,a in initial.items():
        b=current[key]
        for prop in ('faces','edges','attrs','name','layer','meta'):
            if a[prop]!=b[prop]:raise RuntimeError('형상·재질·속성 변경은 자동 역연동을 중지합니다.')
        x,y=a['points'],b['points']
        if len(x)!=len(y):raise RuntimeError('형상 변경은 아직 역연동하지 않습니다.')
        if x==y:continue
        if not x:raise RuntimeError('빈 모델 객체')
        delta=tuple(y[0][i]-x[0][i] for i in range(3))
        if any(abs((v[i]-u[i])-delta[i])>0.000005 for u,v in zip(x,y) for i in range(3)):
            raise RuntimeError('형상 늘리기·회전·크기 변경은 아직 역연동하지 않습니다.')
        if abs(delta[2])>0.000005:raise RuntimeError('XY 평면 이동만 역연동합니다.')
        moved.append((key,[round(delta[0]*1000,2),round(delta[1]*1000,2)]))
    if len(moved)>1:raise RuntimeError('한 번에 연결 객체 한 개만 이동하세요.')
    return moved

def box_overlap(a,b,tol=0.01):
    return min(a[2],b[2])-max(a[0],b[0])>tol and min(a[3],b[3])-max(a[1],b[1])>tol

def move_request(mapping,ident,delta,snapshot,plan=None):
    obj=next((o for o in mapping['objects'] if o['id']==ident),None)
    if obj is None or obj.get('editable')!='translate-only' or obj.get('role')!='column':
        raise RuntimeError('독립 기둥만 현재 역연동 가능합니다. 연결된 벽·문·창은 보호됩니다.')
    hs=list(obj['source_handles'])
    known={str(e['handle']):e for e in snapshot.entities}
    if not hs or len(hs)!=len(set(hs)) or not set(hs)<=known.keys():
        raise RuntimeError('CAD 객체 연결 정보가 바뀌었습니다.')
    if any(snapshot.layers[known[h]['layer']].get('locked') for h in hs):raise RuntimeError('잠긴 CAD 레이어')
    a=obj['source_bounds_mm']
    if len(a)!=4:raise RuntimeError('잘못된 연결 범위')
    b=[a[0]+delta[0],a[1]+delta[1],a[2]+delta[0],a[3]+delta[1]]
    if plan is None:raise RuntimeError('충돌 검사 정보 없음')
    from shapely.geometry import Polygon,box
    origin=plan['origin_mm']; candidate=box(b[0]-origin[0],b[1]-origin[1],b[2]-origin[0],b[3]-origin[1])
    for o in plan['walls']+plan['columns']+plan['openings']:
        if set(o['source_handles'])==set(hs):continue
        if candidate.distance(Polygon(o['polygon_mm']))<0.01:raise RuntimeError('이동 위치가 다른 건축 객체와 겹칩니다.')
    from shapely.geometry import LineString
    from .complex_native import points,WALL_NAMES,COL_NAMES,OPEN_NAMES
    for h,ent in plan['source_entities'].items():
        if h in hs or ent['layer'].upper() not in (WALL_NAMES|COL_NAMES|OPEN_NAMES):continue
        pts=[(x-origin[0],y-origin[1]) for x,y in points(ent['geometry'])]
        if len(pts)<2:continue
        if ent['geometry'].get('closed') and len(pts)>=3:pts.append(pts[0])
        shape=LineString(pts)
        if candidate.distance(shape)<.25:raise RuntimeError('이동 위치가 미분류 구조 형상과 겹칩니다.')
    return {'handles':hs,'delta':delta}

def reverse_move(cad,mapping,baseline,ident,delta,plan=None):
    if baseline.info.get('uid') is not None:
        import copy
        req=move_request(mapping,ident,delta,baseline,plan)
        expected=copy.deepcopy(baseline.entities)
        by={e['handle']:e for e in expected};edits=[]
        for handle in req['handles']:
            g=by[handle]['geometry']
            if g.get('type')!='lwPolyline':raise RuntimeError('독립 직사각 기둥만 원자적 이동 가능')
            for v in g['vertices']:v['p']['x']+=delta[0];v['p']['y']+=delta[1]
            edits.append({'handle':handle,'geometry':g})
        result=cad.execute('dastudio.geometry_patch',{'snapshot':baseline.entities,'edits':edits,'expected_path':baseline.info['path'],'expected_uid':baseline.info['uid']})
        new=cad.snapshot()
        def equal(a,b):
            if isinstance(a,(int,float)) and not isinstance(a,bool) and isinstance(b,(int,float)):return abs(a-b)<1e-6
            if isinstance(a,dict):return isinstance(b,dict) and a.keys()==b.keys() and all(equal(a[k],b[k]) for k in a)
            if isinstance(a,list):return isinstance(b,list) and len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
            return a==b
        actual={e['handle']:e for e in new.entities}
        if not result.get('atomic') or set(result.get('handles',[]))!=set(req['handles']) or actual.keys()!=by.keys() or any(not equal(by[h],actual[h]) for h in by):
            raise RuntimeError('원자적 CAD 이동 검증 실패. 사본 보존.')
        return new,result

    now=cad.snapshot()
    if now.fingerprint!=baseline.fingerprint:raise RuntimeError('2D와 3D가 동시에 변경되었습니다. 양쪽 원본 보존 후 연동 일시중지.')
    if cad.call('cmdline.state').get('running') is not None:raise RuntimeError('DAcad 명령 실행 중입니다.')
    req=move_request(mapping,ident,delta,now,plan)
    result=cad.execute('move',req)
    new=cad.snapshot()
    before={e['handle']:e for e in now.entities}; after={e['handle']:e for e in new.entities}
    changed={h for h in before.keys()&after.keys() if before[h]!=after[h]}
    if before.keys()!=after.keys() or changed!=set(req['handles']):
        raise RuntimeError('예상 외 CAD 변경 감지. 자동 연동을 중지했습니다. 현재 수정은 그대로 보존합니다.')
    # Verify native geometry translated exactly, not merely changed.
    def verify(a,b):
        if isinstance(a,dict):
            if not isinstance(b,dict) or a.keys()!=b.keys():return False
            if {'x','y'}<=a.keys() and isinstance(a['x'],(int,float)) and isinstance(a['y'],(int,float)):
                return abs(b['x']-a['x']-delta[0])<.001 and abs(b['y']-a['y']-delta[1])<.001 and all(a[k]==b[k] for k in a if k not in ('x','y'))
            return all(verify(a[k],b[k]) for k in a)
        if isinstance(a,list): return isinstance(b,list) and len(a)==len(b) and all(verify(x,y) for x,y in zip(a,b))
        return a==b
    if any(not verify(before[h]['geometry'],after[h]['geometry']) for h in changed):
        raise RuntimeError('좌표 이동 검증 실패. 현재 CAD 도면을 그대로 보존하고 연동을 중지합니다.')
    return new, result
