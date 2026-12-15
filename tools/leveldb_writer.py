"""
Pure-Python writer for a fresh Bedrock LevelDB (no Node.js, no native modules).

Keys are collected, sorted in bounded memory and written as non-overlapping
tables (raw zlib blocks, as Bedrock uses) at level 2, plus MANIFEST, CURRENT and an
empty log. Only meant for creating a new database.
"""

from __future__ import annotations

import heapq
import os
import struct
import tempfile
import zlib
from pathlib import Path

BLOCK_SIZE = 4096
RESTART_INTERVAL = 16
TABLE_TARGET = 4 << 20
SPILL_BYTES = 48 << 20
LEVEL = 2
ZLIB_RAW = 4
NO_COMPRESSION = 0
TABLE_MAGIC = 0xDB4775248B80FB57
SEQUENCE = 1

# --- CRC-32C -----------------------------------------------------------------

try:  # optional accelerators
    from google_crc32c import value as _fast_crc  # type: ignore

    def crc32c(data: bytes, crc: int = 0) -> int:
        if crc:
            from google_crc32c import extend  # type: ignore

            return extend(crc, data)
        return _fast_crc(data)

except ImportError:
    _T = []
    for _i in range(256):
        _c = _i
        for _ in range(8):
            _c = (_c >> 1) ^ (0x82F63B78 if _c & 1 else 0)
        _T.append(_c)
    # slicing-by-8 tables
    _TT = [_T]
    for _k in range(7):
        _prev = _TT[-1]
        _TT.append([(_prev[i] >> 8) ^ _T[_prev[i] & 0xFF] for i in range(256)])
    _T0, _T1, _T2, _T3, _T4, _T5, _T6, _T7 = _TT

    def crc32c(data: bytes, crc: int = 0) -> int:
        crc ^= 0xFFFFFFFF
        n = len(data) & ~7
        if n:
            for lo, hi in struct.iter_unpack("<II", memoryview(data)[:n]):
                lo ^= crc
                crc = (_T7[lo & 0xFF] ^ _T6[(lo >> 8) & 0xFF] ^ _T5[(lo >> 16) & 0xFF] ^ _T4[lo >> 24]
                       ^ _T3[hi & 0xFF] ^ _T2[(hi >> 8) & 0xFF] ^ _T1[(hi >> 16) & 0xFF] ^ _T0[hi >> 24])
        for byte in data[n:]:
            crc = _T0[(crc ^ byte) & 0xFF] ^ (crc >> 8)
        return crc ^ 0xFFFFFFFF


def mask(crc: int) -> int:
    return ((((crc >> 15) | (crc << 17)) & 0xFFFFFFFF) + 0xA282EAD8) & 0xFFFFFFFF


def varint(n: int) -> bytes:
    out = bytearray()
    while n >= 0x80:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    out.append(n)
    return bytes(out)


# --- blocks and tables ---------------------------------------------------------


class _Block:
    def __init__(self):
        self.buf = bytearray()
        self.restarts = [0]
        self.last = b""
        self.count = 0

    def add(self, key: bytes, value: bytes) -> None:
        shared = 0
        if self.count < RESTART_INTERVAL:
            limit = min(len(self.last), len(key))
            while shared < limit and self.last[shared] == key[shared]:
                shared += 1
        else:
            self.restarts.append(len(self.buf))
            self.count = 0
        self.buf += varint(shared) + varint(len(key) - shared) + varint(len(value))
        self.buf += key[shared:]
        self.buf += value
        self.last = key
        self.count += 1

    @property
    def size(self) -> int:
        return len(self.buf) + 4 * len(self.restarts) + 4

    @property
    def empty(self) -> bool:
        return not self.buf

    def finish(self) -> bytes:
        tail = struct.pack(f"<{len(self.restarts)}I", *self.restarts) + struct.pack("<I", len(self.restarts))
        return bytes(self.buf) + tail


class _Table:
    def __init__(self, compress: bool = True):
        self.out = bytearray()
        self.data = _Block()
        self.index = _Block()
        self.compress = compress
        self.first: bytes | None = None
        self.last = b""
        self.pending: tuple[int, int] | None = None

    def _write_block(self, raw: bytes) -> tuple[int, int]:
        kind, data = NO_COMPRESSION, raw
        if self.compress and raw:
            c = zlib.compressobj(6, zlib.DEFLATED, -15)
            packed = c.compress(raw) + c.flush()
            if len(packed) < len(raw) - len(raw) // 8:
                kind, data = ZLIB_RAW, packed
        offset = len(self.out)
        self.out += data
        self.out.append(kind)
        self.out += struct.pack("<I", mask(crc32c(bytes([kind]), crc32c(data))))
        return offset, len(data)

    def _flush_index_entry(self, separator: bytes) -> None:
        assert self.pending
        self.index.add(separator, varint(self.pending[0]) + varint(self.pending[1]))
        self.pending = None

    def add(self, key: bytes, value: bytes) -> None:
        if self.first is None:
            self.first = key
        self.data.add(key, value)
        self.last = key
        if self.data.size >= BLOCK_SIZE:
            self._finish_data_block()

    def _finish_data_block(self) -> None:
        # the previous block's last key is a valid separator before this block
        self.pending = self._write_block(self.data.finish())
        self._flush_index_entry(self.last)
        self.data = _Block()

    @property
    def size(self) -> int:
        return len(self.out) + self.data.size

    def finish(self) -> bytes:
        if not self.data.empty:
            self._finish_data_block()
        meta = self._write_block(_Block().finish())
        index = self._write_block(self.index.finish())
        footer = varint(meta[0]) + varint(meta[1]) + varint(index[0]) + varint(index[1])
        self.out += footer.ljust(40, b"\0") + struct.pack("<Q", TABLE_MAGIC)
        return bytes(self.out)


def _internal(key: bytes) -> bytes:
    return key + struct.pack("<Q", (SEQUENCE << 8) | 1)


# --- log (MANIFEST) ------------------------------------------------------------


def _log_records(records: list[bytes]) -> bytes:
    out = bytearray()
    offset = 0
    for rec in records:
        at, first = 0, True
        while True:
            left = 32768 - offset
            if left < 7:
                out += bytes(left)
                offset = 0
                left = 32768
            n = min(len(rec) - at, left - 7)
            last = at + n == len(rec)
            kind = (1 if last else 2) if first else (4 if last else 3)
            payload = rec[at : at + n]
            out += struct.pack("<IHB", mask(crc32c(payload, crc32c(bytes([kind])))), n, kind) + payload
            offset += 7 + n
            at += n
            first = False
            if last:
                break
    return bytes(out)


# --- public writer -------------------------------------------------------------


class LevelDBWriter:
    def __init__(self, path: Path, compress: bool = True):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        self.compress = compress
        self._items: list[tuple[bytes, bytes]] = []
        self._bytes = 0
        self._runs: list[str] = []
        self._tmp = tempfile.mkdtemp(prefix="ldb_runs_", dir=self.path.parent)
        self.count = 0

    def put(self, key: bytes, value: bytes) -> None:
        self._items.append((key, value))
        self._bytes += len(key) + len(value)
        if self._bytes >= SPILL_BYTES:
            self._spill()

    def put_many(self, pairs) -> None:
        for key, value in pairs:
            self.put(key, value)

    def _spill(self) -> None:
        if not self._items:
            return
        self._items = sorted(dict(self._items).items())  # last put wins
        name = os.path.join(self._tmp, f"run{len(self._runs):05d}")
        with open(name, "wb") as f:
            for k, v in self._items:
                f.write(struct.pack("<II", len(k), len(v)) + k + v)
        self._runs.append(name)
        self._items, self._bytes = [], 0

    @staticmethod
    def _read_run(name: str, index: int):
        with open(name, "rb", buffering=1 << 20) as f:
            while True:
                head = f.read(8)
                if not head:
                    return
                kl, vl = struct.unpack("<II", head)
                key = f.read(kl)
                yield key, -index, f.read(vl)

    def close(self) -> None:
        """Write tables, MANIFEST, CURRENT and an empty log."""
        import shutil

        self._spill()
        merged = heapq.merge(*(self._read_run(n, i) for i, n in enumerate(self._runs)))
        files: list[tuple[int, int, bytes, bytes]] = []  # number, size, smallest, largest
        number = 3
        table = _Table(self.compress)
        prev_key = None
        smallest = largest = b""

        def finish_table():
            nonlocal table, number, smallest, largest
            if table.first is None:
                return
            blob = table.finish()
            (self.path / f"{number:06d}.ldb").write_bytes(blob)
            files.append((number, len(blob), smallest, largest))
            number += 1
            table = _Table(self.compress)

        for key, _neg, value in merged:
            if key == prev_key:  # a later put replaces an earlier one
                continue
            prev_key = key
            ikey = _internal(key)
            if table.first is None:
                smallest = ikey
            table.add(ikey, value)
            largest = ikey
            self.count += 1
            if table.size >= TABLE_TARGET:
                finish_table()
        finish_table()
        shutil.rmtree(self._tmp, ignore_errors=True)

        edit = bytearray()
        comparator = b"leveldb.BytewiseComparator"
        edit += varint(1) + varint(len(comparator)) + comparator
        edit += varint(2) + varint(2)  # log number
        edit += varint(3) + varint(number)  # next file number
        edit += varint(4) + varint(SEQUENCE if self.count else 0)
        for num, size, lo, hi in files:
            edit += varint(7) + varint(LEVEL) + varint(num) + varint(size)
            edit += varint(len(lo)) + lo + varint(len(hi)) + hi
        (self.path / "MANIFEST-000001").write_bytes(_log_records([bytes(edit)]))
        (self.path / "000002.log").write_bytes(b"")
        (self.path / "CURRENT").write_bytes(b"MANIFEST-000001\n")
