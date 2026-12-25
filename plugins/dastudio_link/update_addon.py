"""Stable host verification of independently installed signed DA Studio engine."""
import base64
import hashlib
import hmac
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from core.version import __version__ as HOST_VERSION

HOSTS = {"cad_version": "1.7.2", "sketch_version": "1.3.2"}
PROTOCOL = 1
BUILTIN = "0.2.3"
VERSION = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\Z")
ENGINE = "DAStudioEngine.exe"
FILES = frozenset({
    ENGINE,
    "geos-bf067cd6ff74ee0ad5f3ff52c7ef08c9.dll",
    "geos_c-6dd9fd915eef8a7928285416bef1e666.dll",
    "msvcp140-0fa7eb792d3fbcf2233e4ea47e9144b9.dll",
    "LICENSE.txt", "NOTICE.txt",
})
RSA_N = int.from_bytes(base64.b64decode(
    "roqb5vVlK5XovcEvkyK277APX9VqAVOyK20HOGKlzxA0PCM9AQoFAmSsD4mrKat5RZluMCVMSJaxtJMOpHSsVxLljhX/r99dovx/HwEFmTYgGLYe2FP4C6RvNxFL4zeuCt22Le2P1628buosUMFwH3MQcS8usbqMR0dPiKMmGJ1skuTht/nrrHc0tXBTv+VZYJAPgG++Pts/MtC5yThSreuuyDLhXvpSAe+PZX1SMZrSXqElaL2aj/LcoCxoUlUzNHqmQnHuhKz4uBaaLMBds6Z6fq8ZOqtiN+gD2IXJEb4tJAnTupZnV65tTmuZffkLxEgQkUlrKEJHshC6Y0GnxeRTbEhuM8LSICJdyOHb94fz9MBIVcqo8PknPZip4xcbZtSWCJ/TO7M6xx16tIQU+F5itjRPb7RcnF5C2skKrqtQBfUN0GsaE4kFPF6jBBhEnEbxRMPlJYeRAr02qBOZSywlhx/Y749+59+GdAf7xYb367Gv7G60MouZLeiMuexB",
    validate=True), "big")
RSA_E = 65537
SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


def _object(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("duplicate JSON field")
        obj[k] = v
    return obj


def _load_bytes(raw):
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object)


def _read(path):
    return _load_bytes(path.read_bytes())


def _safe_path(p, directory=False):
    """Reject symbolic links or Windows junctions/reparse points."""
    info = p.lstat()
    if p.is_symlink() or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        raise ValueError("unsafe path")
    if directory and not stat.S_ISDIR(info.st_mode):
        raise ValueError("not a directory")
    if not directory and not stat.S_ISREG(info.st_mode):
        raise ValueError("not a regular file")
    return info


def _bounded_read(path, max_bytes):
    if _safe_path(path).st_size > max_bytes:
        raise ValueError("oversize add-on file")
    data = path.read_bytes()
    if len(data) > max_bytes:
        raise ValueError("oversize add-on file")
    return data


def verify_signature(raw, signature_text):
    """Verify RSA-3072 PKCS#1 v1.5 SHA256 over exact signed manifest bytes."""
    sig = base64.b64decode(signature_text.strip(), validate=True)
    k = (RSA_N.bit_length() + 7) // 8
    if len(sig) != k or int.from_bytes(sig, "big") >= RSA_N:
        return False
    recovered = pow(int.from_bytes(sig, "big"), RSA_E, RSA_N).to_bytes(k, "big")
    digest_info = SHA256_DIGEST_INFO + hashlib.sha256(raw).digest()
    expected = b"\x00\x01" + b"\xff" * (k - 3 - len(digest_info)) + b"\x00" + digest_info
    return hmac.compare_digest(recovered, expected)


def _version(value):
    if not isinstance(value, str) or not VERSION.fullmatch(value) or len(value) > 24:
        raise ValueError("invalid version")
    return tuple(map(int, value.split(".")))


def compatible_cad(value):
    try:
        return (1, 7, 2) <= _version(value) <= (1, 8, 0)
    except ValueError:
        return False


def compatible_sketch(value):
    try:
        return (1, 3, 2) <= _version(value) < (1, 4, 0)
    except ValueError:
        return False


def compatible_pair(pair):
    cad, sketch = pair.get("cad_version"), pair.get("sketch_version")
    return (compatible_cad(cad) and compatible_sketch(sketch) and
            (pair.get("protocol") == PROTOCOL or
             (cad, sketch) == ("1.7.2", "1.3.2") and "protocol" not in pair))


def _isolated_root(exe):
    try:
        top = exe.parents[3]
        marker = top / "DAStudio-pair.json"
        if exe.parent.name != HOST_VERSION or exe.parents[1].name != "versions" or exe.parents[2].name != "DASketch":
            return None
        if not marker.is_file():
            return None
        pair = _read(marker)
        if pair.get("mode") == "isolated-test" and compatible_pair(pair) and pair.get("sketch_version") == HOST_VERSION and (top / "DAcad" / "portable.txt").is_file():
            return top / "DAStudioAddon"
    except (OSError, ValueError, IndexError, AttributeError):
        pass
    return None


def _installed_exe(exe):
    """Only the matching registered versioned executable may use the shared add-on."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False) or exe.name.lower() != "dasketch.exe":
        return False
    if exe.parent.name != HOST_VERSION or exe.parent.parent.name.lower() != "versions":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\DASketch\Installation") as key:
            recorded = Path(winreg.QueryValueEx(key, "Executable")[0]).resolve(strict=True)
            version = winreg.QueryValueEx(key, "Version")[0]
        return recorded == exe and version == HOST_VERSION and compatible_sketch(version)
    except (OSError, ValueError, TypeError):
        return False


def addon_root():
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    isolated = _isolated_root(exe)
    if isolated is not None:
        return isolated
    local = os.environ.get("LOCALAPPDATA")
    if local and Path(local).is_absolute() and _installed_exe(exe):
        return Path(local) / "DAStudio" / "Addon"
    return None


def verified_engine(folder, version):
    """Return only a compatible, signed, exact standalone engine folder."""
    folder = Path(folder)
    _safe_path(folder, directory=True)
    raw = _bounded_read(folder / "manifest.json", 1024 * 1024)
    sig = _bounded_read(folder / "manifest.sig", 4096)
    if not verify_signature(raw, sig):
        raise ValueError("bad engine manifest signature")
    manifest = _load_bytes(raw)
    if manifest["version"] != version or manifest["protocol"] != PROTOCOL or any(manifest.get(k) != v for k, v in HOSTS.items()):
        raise ValueError("incompatible engine host")
    files = manifest["files"]
    if not isinstance(files, dict) or set(files) != FILES:
        raise ValueError("unexpected engine file list")
    if {p.name for p in folder.iterdir()} != FILES | {"manifest.json", "manifest.sig"}:
        raise ValueError("extra or missing engine files")
    for name, digest in files.items():
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("invalid engine digest")
        p = folder / name
        if p.resolve().parent != folder.resolve() or _safe_path(p).st_size > 256 * 1024 * 1024:
            raise ValueError("unsafe engine file")
        hasher = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda:f.read(1024 * 1024), b""):
                hasher.update(chunk)
        if not hmac.compare_digest(hasher.hexdigest(), digest):
            raise ValueError("altered engine file")
    return {"version":version,"engine_path":str((folder / ENGINE).resolve()),
            "engine_sha256":files[ENGINE],"protocol":PROTOCOL}


def select_engine(root=None, bundled=None):
    """Pin a verified version once per session; invalid update falls back to signed bundle."""
    root = addon_root() if root is None else Path(root)
    if bundled is None:
        if getattr(sys, "frozen", False):
            bundled = Path(sys.executable).resolve().parent / "DAStudioEngine"
        else:
            dev = os.environ.get("DASTUDIO_DEV_ENGINE_DIR")
            bundled = Path(dev) if dev and Path(dev).is_absolute() else None
    if root is not None:
        try:
            _safe_path(root,directory=True)
            pointer = _load_bytes(_bounded_read(root / "active.json",4096))
            if set(pointer) != {"version"}:
                raise ValueError("invalid active pointer")
            version = pointer["version"]
            if _version(version) <= _version(BUILTIN):
                raise ValueError("not newer than engine bundle")
            versions = root / "versions"
            folder = versions / version
            for p in (versions,folder):
                _safe_path(p,directory=True)
                if p.resolve().parent != p.parent.resolve():
                    raise ValueError("unsafe engine folder")
            return verified_engine(folder,version)
        except (OSError,ValueError,KeyError,TypeError,AttributeError,OverflowError):
            pass
    if bundled is not None:
        try:
            return verified_engine(bundled,BUILTIN)
        except (OSError,ValueError,KeyError,TypeError,AttributeError,OverflowError):
            pass
    return None


_ENGINE_CHOSEN = select_engine()


def selected_engine():
    return dict(_ENGINE_CHOSEN) if _ENGINE_CHOSEN is not None else None


def selected_version():
    return _ENGINE_CHOSEN["version"] if _ENGINE_CHOSEN is not None else "unavailable"


def open_update(window=None):
    from PySide6.QtWidgets import QMessageBox
    root = addon_root()
    exe = Path(sys.executable).resolve()
    installed = _installed_exe(exe)
    isolated = _isolated_root(exe) if not installed else None
    if installed and root is not None:
        updater = exe.parent / "DAStudioAddonUpdater.exe"
        args = [str(updater), "--installed"]
    elif isolated is not None:
        updater = isolated / "DAStudioAddonUpdater.exe"
        args = [str(updater)]
    else:
        updater = None
        args = []
    if updater is None or not updater.is_file():
        QMessageBox.information(window, "DA Studio", "DA Studio 독립 업데이트에는 정식 설치된 호환 버전이 필요합니다.")
        return
    try:
        _safe_path(updater)
        subprocess.Popen(args, creationflags=0x08000000)
    except (OSError, ValueError) as exc:
        QMessageBox.warning(window, "DA Studio", str(exc))
