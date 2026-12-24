"""GPL host bridge to the independent DA Studio process.

The protocol is neutral versioned UTF-8 JSON over stdin/stdout. No host modules,
geometry pointers, tokens, source paths or Python code cross the process boundary.
"""
from __future__ import annotations
from collections import deque
import hashlib
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from .update_addon import selected_engine, verified_engine

SCHEMA = "dastudio.engine.rpc.v1"
OPERATIONS = frozenset({
    "analyze", "normalize", "selective_status", "selective_compose",
    "analyze_scoped", "validate_levels", "registered_entities",
})
MAX_MESSAGE = 64 * 1024 * 1024
_SEQUENCE = itertools.count(1)
_RECORDS = deque(maxlen=150)
_LOCK = threading.Lock()


def _environment():
    # A PyInstaller children process has its own bundled runtime; never let
    # the frozen parent Python environment select modules for the independent EXE.
    env = {k:v for k,v in os.environ.items()
           if not k.upper().startswith(("PYTHON", "_PYI_", "_MEIPASS", "PYINSTALLER", "DASTUDIO_", "CADCRAFT_"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    if sys.platform == "win32":
        system_root = Path(env.get("SystemRoot", r"C:\Windows"))
        env["PATH"] = os.pathsep.join((str(system_root / "System32"), str(system_root)))
    return env


def engine_call(operation, params):
    if operation not in OPERATIONS or not isinstance(params, dict):
        raise ValueError("Unsupported DA Studio engine operation")
    selected = selected_engine()
    if selected is None:
        raise RuntimeError("DA Studio 엔진 서명·설치 파일을 확인할 수 없습니다. 도움말에서 DA Studio 업데이트를 실행해 주세요.")
    path = Path(selected["engine_path"])
    # Recheck signature and all exact files immediately before execution, never
    # switch versions mid-session, and never search PATH for an executable.
    current = verified_engine(path.parent, selected["version"])
    if current != selected:
        raise RuntimeError("DA Studio 엔진 파일이 변경되었습니다. 작업을 중단합니다.")
    request_id = next(_SEQUENCE)
    raw = json.dumps({"schema":SCHEMA,"id":request_id,"operation":operation,
                      "params":params},ensure_ascii=False,allow_nan=False,
                     separators=(",",":")).encode("utf-8")
    if len(raw) > MAX_MESSAGE:
        raise ValueError("DA Studio 엔진 요청이 너무 큽니다.")
    start = time.perf_counter()
    kwargs = {"cwd":str(path.parent),"env":_environment(),"stdin":subprocess.PIPE,
              "stdout":subprocess.PIPE,"stderr":subprocess.PIPE,"shell":False}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    process = subprocess.Popen([str(path)],**kwargs)
    success=False
    try:
        try:
            stdout, stderr = process.communicate(raw,timeout=90)
        except subprocess.TimeoutExpired as exc:
            process.kill()
            process.communicate()
            raise RuntimeError("DA Studio 엔진 작업 시간이 초과되었습니다.") from exc
        if len(stdout)>MAX_MESSAGE:
            raise RuntimeError("DA Studio 엔진 응답이 너무 큽니다.")
        try:
            answer=json.loads(stdout.decode("utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise RuntimeError("DA Studio 엔진의 응답 형식이 잘못되었습니다.") from exc
        if not isinstance(answer,dict) or answer.get("schema")!=SCHEMA or answer.get("id")!=request_id:
            raise RuntimeError("DA Studio 엔진 응답의 프로토콜이 일치하지 않습니다.")
        if process.returncode!=0 or answer.get("ok") is not True:
            error=answer.get("error",{})
            msg=error.get("message","") if isinstance(error,dict) else ""
            raise ValueError("DA Studio 엔진: "+str(msg)[:1000] if msg else "DA Studio 엔진 실행 실패")
        if "result" not in answer:
            raise RuntimeError("DA Studio 엔진 결과가 없습니다.")
        success=True
        return answer["result"]
    finally:
        # Keep no input/output geometry or credentials in diagnostics.
        record={"operation":operation,"process_id":process.pid,"elapsed_s":round(time.perf_counter()-start,4),
                "exit_code":process.returncode,"verified":success}
        with _LOCK:
            _RECORDS.append(record)


def engine_metadata():
    selected=selected_engine() or {"version":"unavailable","engine_path":None,"engine_sha256":None,"protocol":1}
    with _LOCK:
        records=list(_RECORDS)
    return {**selected,"engine_process_verified":any(r["verified"] for r in records),
            "module":str(Path(__file__).resolve()),"engine_processes":records}


def write_engine_proof(run):
    proof=engine_metadata()
    proof["host_glue"]=True
    path=Path(run)/"addon-version.json"
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding="utf8")
    tmp.replace(path)
