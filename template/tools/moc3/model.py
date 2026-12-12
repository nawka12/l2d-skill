"""In-memory .moc3 model and the byte-level reader/writer.

The Model mirrors the file: one table dataclass per object class (Parts,
ArtMeshes, ArtMeshKeyforms, KeyformBindings, ...), each holding one numpy
column per field (ids are list[str]). Field names/order are in schema.SECTIONS.
Pools such as keyform_positions / uvs / keys are tables with a single `value`
column of scalars (xy pairs interleaved).

write() derives every count, section offset, alignment and padding; it only
needs the columns. Runtime-only slots (8 zero bytes per object) are not stored.
"""
import struct
from dataclasses import dataclass, field, make_dataclass

import numpy as np

from .schema import COUNTS, RT, ID, SECTIONS, VERSIONS

HEADER_SIZE = 0x40
TABLE_SIZE = 0x780            # section offset table, 480 u32 slots (versions 1..5)
CANVAS_SIZE = 0x40
ALIGN = 64                    # every section start, except ids (4)


@dataclass
class Canvas:
    pixels_per_unit: float = 1.0
    origin_x: float = 0.0     # canvas pixels
    origin_y: float = 0.0
    width: float = 0.0        # canvas pixels
    height: float = 0.0
    flags: int = 0            # bit0: reverse Y coordinate


def _camel(name):
    return "".join(p.capitalize() for p in name.split("_"))


def _empty(dtype):
    return (lambda: []) if dtype == ID else (lambda: np.zeros(0, dtype))


TABLE_FIELDS = {}             # table -> [(field, dtype, min_version)] (runtime slots excluded)
for _t, _f, _dt, _v in SECTIONS:
    if _dt != RT:
        TABLE_FIELDS.setdefault(_t, []).append((_f, _dt, _v))
TABLES = {t: make_dataclass(_camel(t), [(f, object, field(default_factory=_empty(dt)))
                                        for f, dt, _ in TABLE_FIELDS[t]])
          for t, _ in COUNTS}
globals().update({cls.__name__: cls for cls in TABLES.values()})

Model = make_dataclass("Model", [("version", int, field(default=5)),
                                 ("canvas", Canvas, field(default_factory=Canvas))]
                       + [(t, TABLES[t], field(default_factory=TABLES[t])) for t, _ in COUNTS])
Model.__doc__ = "A whole .moc3: version byte (1..5), canvas, and one column table per class."


def _sections(version):
    return [s for s in SECTIONS if s[3] <= version]


def _counts(version):
    return [t for t, v in COUNTS if v <= version]


def _elem_size(dt):
    return {RT: 8, ID: 64}.get(dt) or np.dtype(dt).itemsize


def read(data: bytes) -> Model:
    if data[:4] != b"MOC3":
        raise ValueError("not a moc3 file")
    version, big_endian = data[4], data[5]
    if version not in VERSIONS:
        raise ValueError(f"unsupported moc3 version {version}")
    if big_endian:
        raise ValueError("big-endian moc3 is not supported")
    secs = _sections(version)
    offsets = struct.unpack_from(f"<{2 + len(secs)}I", data, HEADER_SIZE)
    names = _counts(version)
    counts = dict(zip(names, struct.unpack_from(f"<{len(names)}I", data, offsets[0])))
    ppu, ox, oy, w, h, flags = struct.unpack_from("<5fB", data, offsets[1])
    m = Model(version=version, canvas=Canvas(ppu, ox, oy, w, h, flags))
    for (t, f, dt, _), off in zip(secs, offsets[2:]):
        n = counts[t]
        if dt == RT:
            continue
        if dt == ID:
            col = [data[off + 64 * i: off + 64 * (i + 1)].split(b"\0", 1)[0].decode("ascii")
                   for i in range(n)]
        else:
            col = np.frombuffer(data, dt, n, off).copy()
        setattr(getattr(m, t), f, col)
    return m


def _column(model, t, f, dt):
    col = getattr(getattr(model, t), f)
    if dt == ID:
        return list(col)
    return np.asarray(col).astype(dt, casting="unsafe", copy=False).reshape(-1)


def table_count(model, t):
    """Object count of a table = length of its columns (they must all agree)."""
    lens = {f: len(_column(model, t, f, dt)) for f, dt, v in TABLE_FIELDS[t] if v <= model.version}
    if len(set(lens.values())) > 1:
        raise ValueError(f"{t}: column lengths differ: {lens}")
    return next(iter(lens.values()))


def write(model: Model) -> bytes:
    v = model.version
    if v not in VERSIONS:
        raise ValueError(f"unsupported moc3 version {v}")
    secs = _sections(v)
    counts = {t: table_count(model, t) for t in _counts(v)}

    out = bytearray(HEADER_SIZE + TABLE_SIZE)
    out[0:6] = b"MOC3" + bytes([v, 0])
    offsets = [len(out)]
    count_bytes = struct.pack(f"<{len(counts)}I", *counts.values())
    out += count_bytes.ljust(0x100 if v >= 5 else 0x80, b"\0")
    offsets.append(len(out))
    c = model.canvas
    out += struct.pack("<5fB", c.pixels_per_unit, c.origin_x, c.origin_y, c.width, c.height,
                       c.flags).ljust(CANVAS_SIZE, b"\0")
    for t, f, dt, _ in secs:
        pad = (-len(out)) % (4 if dt == ID else ALIGN)
        out += bytes(pad)
        offsets.append(len(out))
        n = counts[t]
        if dt == RT:
            out += bytes(8 * n)
        elif dt == ID:
            for s in _column(model, t, f, dt):
                b = s.encode("ascii")
                if len(b) > 63:
                    raise ValueError(f"id too long: {s!r}")
                out += b.ljust(64, b"\0")
        else:
            out += _column(model, t, f, dt).tobytes()
    out += bytes((-len(out)) % ALIGN)
    struct.pack_into(f"<{len(offsets)}I", out, HEADER_SIZE, *offsets)
    return bytes(out)
