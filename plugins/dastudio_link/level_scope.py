
from __future__ import annotations
from .levels_preview import validate,registered_entities
from .complex_native import analyze_entities
from .engine_client import engine_call

def focus_plan(snapshot,manifest,floor_id):
    validate(manifest)
    f=next((x for x in manifest['floors'] if x['id']==floor_id),None)
    if f is None:raise ValueError('등록된 층 ID가 아닙니다.')
    scope={**f,'floor_id':f['id'],'revision':manifest['revision']}
    return analyze_scoped(snapshot.entities,snapshot.layers,snapshot.fingerprint,scope)

def analyze_scoped(entities,layers,sha,scope):
    return engine_call("analyze_scoped",{"entities":entities,"layers":layers,"source_sha256":sha,"scope":scope})

def reanalyze(plan,entities,layers,sha,document=None):
    if plan and plan.get('scope'):return analyze_scoped(entities,layers,sha,plan['scope'])
    return analyze_entities(entities,layers,source_sha256=sha,source_path=document,origin_mm=plan['origin_mm'] if plan else None)

def guard_handles(plan,handles):
    if plan.get('scope') and not set(handles)<=set(plan['source_entities']):
        raise ValueError('선택한 층 범위를 벗어난 연결 객체는 변경하지 않습니다.')

