# SPDX-License-Identifier: GPL-3.0-or-later
"""Section metadata from SketchUp's model-space VFF records.

OpenSKP already decodes classic section geometry but its VFF model currently
drops these records. Read only the bounded model-space and page records, not
the payload of faces, textures or nested component definitions.
"""
from __future__ import annotations

import io
import math
import struct
import zipfile

_INCH = 0.0254
_MAX_SMALL = 1024 * 1024


def _spans(stream, start, end):
    """Explicit TLV boundaries: never match tag bytes inside geometry."""
    pos = start
    while pos + 6 <= end:
        stream.seek(pos)
        head = stream.read(6)
        if len(head) != 6:
            return
        tag, size = struct.unpack("<HI", head)
        pos += 6
        limit = pos + size
        if limit > end:
            return
        yield tag, pos, limit
        pos = limit


def _children(stream, span, tag):
    return (p for key, *p in _spans(stream, *span) if key == tag)


def _single(stream, span, tag):
    return next(_children(stream, span, tag), None)


def _raw(stream, span):
    if span is None or span[1] - span[0] > _MAX_SMALL:
        return None
    stream.seek(span[0])
    data = stream.read(span[1] - span[0])
    return data if len(data) == span[1] - span[0] else None


def _varid(b):
    if not b or len(b) > 8:
        return None
    return int.from_bytes(b, "little") or None


def _positions(b):
    if b is None:
        return None
    ids = []
    i = 0
    while i < len(b):
        n = b[i]
        e = i + 1 + n
        if not n or n > 8 or e > len(b):
            return None
        ident = _varid(b[i + 1:e])
        if ident is not None:
            ids.append(ident)
        i = e
    return ids


def plane_entry(eq, *, name="", symbol="", hidden=False, ident=None):
    """Convert a*x+b*y+c*z+d=0 (inches) to a metric point and normal."""
    try:
        a, b, c, d = map(float, eq)
        if not all(map(math.isfinite, (a, b, c, d))):
            return None
        length = math.hypot(a, b, c)
        if length < 1e-12:
            return None
        normal = [a / length, b / length, c / length]
        point = [-d / length * v * _INCH for v in normal]
        if not all(math.isfinite(v) and abs(v) < 1e15 for v in point):
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    return {"id": ident, "point": point, "normal": normal, "name": name,
            "symbol": symbol, "hidden": bool(hidden)}


def _decode(b):
    return b.decode("utf-8", "replace") if b else ""


def _descend(stream, span, *tags):
    for tag in tags:
        if span is None:
            return None
        span = _single(stream, span, tag)
    return span


def _read_record(stream, span, *tags):
    return _raw(stream, _descend(stream, span, *tags))


def read_vff_stream(stream, size):
    outer = _single(stream, (0, size), 0x01F4)
    if outer is None:
        return None
    root_wrapper = _single(stream, outer, 0x01F6)
    root = _descend(stream, root_wrapper, 0x1388)
    if root is None:
        return None
    # Remember root fields during one forward scan, without decoding
    # the compressed geometry twice merely to find the active identifier.
    plane_list = None
    for tag, start, end in _spans(stream, *root):
        if tag == 0x1393:
            plane_list = (start, end)
            break
    # Plane list precedes the active field in tested writers.
    if plane_list is None:
        return None
    planes = []
    for span in _children(stream, plane_list, 0x445C):
        data = _raw(stream, span)
        if not data:
            continue
        rec = io.BytesIO(data)
        rec_span = (0, len(data))
        coeffs = _read_record(rec, rec_span, 0x445D)
        if coeffs is None or len(coeffs) != 32:
            continue
        flags = _read_record(rec, rec_span, 0x07D0, 0x07D3)
        entry = plane_entry(
            struct.unpack("<4d", coeffs),
            name=_decode(_read_record(rec, rec_span, 0x445E)),
            symbol=_decode(_read_record(rec, rec_span, 0x445F)),
            hidden=bool(flags and flags[0] & 1),
            ident=_varid(_read_record(rec, rec_span, 0x07D0, 0x05DC, 0x05DE)))
        if entry is not None:
            planes.append(entry)
    if not planes:
        return None
    active = _varid(_read_record(stream, (plane_list[1], root[1]), 0x1394))
    scenes = {}
    after_root = (root_wrapper[1], outer[1])
    # 01F6's only direct section-bearing subrecord is 1388. Resume
    # at its wrapper's end so the remaining headers are top-level.
    pages = _descend(stream, after_root, 0x0207, 0x6D60, 0x6D61)
    if pages is None:
        pages = _descend(stream, outer, 0x0207, 0x6D60, 0x6D61)
    if pages is not None:
        for span in _children(stream, pages, 0x7148):
            data = _raw(stream, span)
            if not data:
                continue
            rec = io.BytesIO(data)
            rs = (0, len(data))
            flags = _read_record(rec, rs, 0x7149)
            if flags is None or len(flags) != 4 or not int.from_bytes(flags, "little") & 0x40:
                continue
            ids = _positions(_read_record(rec, rs, 0x7151))
            if ids is None:
                continue
            name = _decode(_read_record(rec, rs, 0x6F54, 0x6F55))
            if name:
                scenes[name] = ids
    return {"planes": planes, "active": active, "scenes": scenes}


def read_vff_sections(path):
    """No external SDK dependency; legacy or unrecognized containers fall back."""
    try:
        with zipfile.ZipFile(path) as z:
            item = next((i for i in z.infolist()
                         if i.filename.casefold().rsplit("/", 1)[-1] == "model.dat"), None)
            # 32-bit TLV outer length wraps on unusually large VFF files.
            if item is None or item.file_size >= 1 << 32:
                return None
            with z.open(item) as f:
                return read_vff_stream(f, item.file_size)
    except (OSError, ValueError, OverflowError, zipfile.BadZipFile,
            RuntimeError, NotImplementedError):
        return None


def classic_sections(model):
    """Legacy OpenSKP preserves root planes, but does not give active IDs."""
    planes = []
    for raw in getattr(getattr(model, "root", None), "section_planes", ()) or ():
        entry = plane_entry(getattr(raw, "plane", None),
                            name=getattr(raw, "name", ""),
                            symbol=getattr(raw, "label", ""),
                            hidden=getattr(raw, "hidden", False))
        if entry is not None:
            planes.append(entry)
    return {"planes": planes} if planes else None

