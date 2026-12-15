"""
Minimal little-endian NBT writer (Bedrock level.dat, block palettes, player data).
Covers the part of the nbtlib API this converter used, without numpy.
"""

from __future__ import annotations

import struct
from typing import Any, BinaryIO

END, BYTE, SHORT, INT, LONG, FLOAT, DOUBLE, BYTE_ARRAY, STRING, LIST, COMPOUND = range(11)


class Tag:
    tag_id = -1

    def __init__(self, value: Any = 0):
        self.value = value

    def write_payload(self, out: BinaryIO) -> None:
        raise NotImplementedError

    def __eq__(self, other):
        return isinstance(other, Tag) and self.tag_id == other.tag_id and self.value == other.value

    def __hash__(self):
        return hash((self.tag_id, self.value if not isinstance(self.value, list) else id(self.value)))

    def __repr__(self):
        return f"{type(self).__name__}({self.value!r})"


def _scalar(name: str, tag: int, fmt: str, conv):
    def write_payload(self, out):
        out.write(struct.pack(fmt, self.value))

    def init(self, value=0):
        Tag.__init__(self, conv(value))

    return type(name, (Tag,), {"tag_id": tag, "write_payload": write_payload, "__init__": init})


def _wrap_byte(v) -> int:
    v = int(v) & 0xFF
    return v - 256 if v > 127 else v


Byte = _scalar("Byte", BYTE, "<b", _wrap_byte)
Short = _scalar("Short", SHORT, "<h", int)
Int = _scalar("Int", INT, "<i", int)
Long = _scalar("Long", LONG, "<q", int)
Float = _scalar("Float", FLOAT, "<f", float)
Double = _scalar("Double", DOUBLE, "<d", float)


class String(Tag):
    tag_id = STRING

    def __init__(self, value: str = ""):
        super().__init__(str(value))

    def write_payload(self, out):
        raw = self.value.encode("utf-8")
        out.write(struct.pack("<H", len(raw)))
        out.write(raw)


class _ListMeta(type):
    def __getitem__(cls, item):
        return type(f"List[{item.__name__}]", (cls,), {"item_type": item})


class List(Tag, metaclass=_ListMeta):
    """``List[Float]([1, 2])`` wraps plain values; items may already be tags."""

    tag_id = LIST
    item_type: type[Tag] | None = None

    def __init__(self, items=()):
        items = list(items)
        kind = self.item_type or (type(items[0]) if items else None)
        super().__init__([i if isinstance(i, Tag) else kind(i) for i in items])
        self._kind = kind

    def write_payload(self, out):
        kind = self._kind
        out.write(struct.pack("<bi", kind.tag_id if kind else END, len(self.value)))
        for item in self.value:
            item.write_payload(out)


class Compound(dict, Tag):
    tag_id = COMPOUND

    def __init__(self, *args, **kwargs):
        dict.__init__(self, *args, **kwargs)

    value = property(lambda self: self)

    def __eq__(self, other):
        return dict.__eq__(self, other)

    __hash__ = None  # type: ignore[assignment]

    def write_payload(self, out):
        for name, tag in self.items():
            raw = name.encode("utf-8")
            out.write(struct.pack("<bH", tag.tag_id, len(raw)))
            out.write(raw)
            tag.write_payload(out)
        out.write(b"\x00")

    def write(self, out: BinaryIO, byteorder: str = "little") -> None:
        assert byteorder == "little"
        self.write_payload(out)


class File(Compound):
    """Root compound with an empty name, as Bedrock expects."""

    def __init__(self, root=None, byteorder: str = "little", gzipped: bool = False):
        assert byteorder == "little" and not gzipped
        super().__init__(root or {})

    def write(self, out: BinaryIO, byteorder: str = "little") -> None:
        out.write(struct.pack("<bH", COMPOUND, 0))
        self.write_payload(out)
