#!/usr/bin/env python3
"""
EXPS read-only prototype
========================
Proven capabilities:
  - Parse EXP1 outer header
  - Extract GameHeader (108 bytes)
  - Walk StorageFile page chains
  - LZ4-decompress chunk objects
  - Expose raw 16x16x128 block-ID volume

Limitations (explicit):
  - Object index / key->page map is NOT fully reconstructed
    (multi-level structure; EXP1+0x10 points at a node,
     but full FindElement logic is not reimplemented yet)
  - Enumeration of objects is by scanning page chains, not by index
  - Extra 4624 bytes after block IDs are not yet decoded
  - Player / seed field semantics partially unknown

Usage:
  python3 exps_reader.py save02.dat
  python3 exps_reader.py save02.dat --list-chunks
  python3 exps_reader.py save02.dat --dump-chunk 16 0
"""

from __future__ import annotations

import argparse
import datetime
import struct
import sys
from collections import Counter
from pathlib import Path


def lz4_block_decompress(src: bytes, max_size: int = 200000) -> bytes:
    """Minimal LZ4 block (not frame) decompressor — no external deps."""
    ip = 0
    op = bytearray()
    n = len(src)
    while ip < n:
        token = src[ip]
        ip += 1
        lit_len = token >> 4
        if lit_len == 15:
            while True:
                b = src[ip]
                ip += 1
                lit_len += b
                if b != 255:
                    break
        if lit_len:
            op.extend(src[ip : ip + lit_len])
            ip += lit_len
        if ip >= n:
            break
        offset = src[ip] | (src[ip + 1] << 8)
        ip += 2
        if offset == 0:
            raise ValueError("LZ4 offset 0")
        match_len = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while True:
                b = src[ip]
                ip += 1
                match_len += b
                if b != 255:
                    break
        mpos = len(op) - offset
        for _ in range(match_len):
            op.append(op[mpos])
            mpos += 1
        if len(op) > max_size:
            raise ValueError("LZ4 output too large")
    return bytes(op)


PAGE = 1024
TERRAIN = {0: "Test/Flying", 1: "Flat", 2: "Earth", 3: "Shore"}


class ChunkData:
    """
    Decoded GridData::Chunk payload (after LZ4).

    Layout from NewChunk / ChunkDataSize (proven):
      block_ids[N*4096]     uint8   — 16 x 16 x H, H = N*16 = size_param
      states[N*8192]        uint16  — same volume, 2 bytes each
      trail[528]            bytes   — three sub-arrays 256+256+16 (semantics TBD)

    Indexing (from SetCell / CopyRegionsToChunk patterns):
      volume index for (lx, y, lz) with lx,lz in [0,16), y in [0,H):
      still partially verified — Y is the fast axis within a column of height H.
    """

    __slots__ = ("height", "n", "block_ids", "states", "trail",
                 "trail_a", "trail_b", "trail_c", "raw")

    def __init__(self, height: int, block_ids: bytes, states: bytes, trail: bytes, raw: bytes):
        self.height = height
        self.n = height // 16
        self.block_ids = block_ids
        self.states = states
        self.trail = trail
        self.trail_a = trail[:256]
        self.trail_b = trail[256:512]
        self.trail_c = trail[512:528]
        self.raw = raw

    @classmethod
    def from_bytes(cls, data: bytes, height: int | None = None) -> "ChunkData":
        if (len(data) - 528) % 12288 != 0 or len(data) < 528:
            raise ValueError(f"bad chunk size {len(data)}")
        n = (len(data) - 528) // 12288
        h = n * 16
        if height is not None and height != h:
            # prefer size derived from data; caller can compare
            pass
        id_size = n * 4096
        st_size = n * 8192
        return cls(
            height=h,
            block_ids=data[:id_size],
            states=data[id_size : id_size + st_size],
            trail=data[id_size + st_size :],
            raw=data,
        )

    def state_at(self, index: int) -> int:
        return struct.unpack_from("<H", self.states, index * 2)[0]

    def column_ids(self, lx: int, lz: int) -> bytes:
        """Return H block IDs for local column (lx,lz). Index: lx + 16*(y + H*lz)."""
        H = self.height
        out = bytearray(H)
        for y in range(H):
            out[y] = self.block_ids[lx + 16 * (y + H * lz)]
        return bytes(out)



JOURNAL_MAGIC = 0x314A424B  # "KBJ1"


def load_save(path: Path) -> bytes:
    """
    Read a save and apply a leftover <save>-journal in memory, as the game does
    before loading (rolls back an interrupted commit). Files are not modified.
    """
    path = Path(path)
    data = path.read_bytes()
    journal = path.with_name(path.name + "-journal")
    if not journal.is_file():
        return data
    j = journal.read_bytes()
    if len(j) < 12 or struct.unpack_from("<I", j, 0)[0] != JOURNAL_MAGIC:
        print(f"warning: {journal.name} has an unknown format, ignored", file=sys.stderr)
        return data
    _, page_size, count = struct.unpack_from("<III", j, 0)
    if page_size < 32:
        return data
    out = bytearray(data)
    pos = 12
    for _i in range(count):
        if pos + 4 + page_size > len(j):
            break
        index = struct.unpack_from("<i", j, pos)[0]
        if index >= 0:
            start = index * page_size
            if start > len(out):
                out.extend(bytes(start - len(out)))
            out[start : start + page_size] = j[pos + 4 : pos + 4 + page_size]
        pos += 4 + page_size
    print(f"Applied journal {journal.name} (in memory)")
    return bytes(out)


def encode_world_pos(x: int, z: int) -> int:
    def to_chunk(v: int) -> int:
        if v < 0:
            v = v + 15
        return (v >> 4) + 0x8000
    return (to_chunk(z) << 16) | (to_chunk(x) & 0xFFFF)


def decode_chunk_key(key: int) -> tuple[int, int]:
    """Return block-aligned origin (x, z) for a chunk key."""
    cx = (key & 0xFFFF) - 0x8000
    cz = ((key >> 16) & 0xFFFF) - 0x8000
    return cx * 16, cz * 16


class ExpsReader:
    def __init__(self, data: bytes):
        self.data = data
        self.num_pages = len(data) // PAGE
        if len(data) != self.num_pages * PAGE:
            raise ValueError(f"File size {len(data)} is not a multiple of {PAGE}")
        self._parse_outer()
        self._parse_game_header()

    def page(self, n: int) -> bytes:
        if not (0 <= n < self.num_pages):
            raise IndexError(n)
        return self.data[n * PAGE : (n + 1) * PAGE]

    def _parse_outer(self) -> None:
        d = self.data
        if d[0:4] != b"EXP1":
            raise ValueError(f"Bad magic {d[0:4]!r}")
        self.page_size = struct.unpack_from("<I", d, 0x04)[0]
        self.page_count = struct.unpack_from("<I", d, 0x08)[0]
        self.field_0c = struct.unpack_from("<i", d, 0x0C)[0]
        self.index_hint = struct.unpack_from("<I", d, 0x10)[0]
        self.field_14 = struct.unpack_from("<I", d, 0x14)[0]
        self.gh_size = struct.unpack_from("<I", d, 0x18)[0]
        if self.page_size != 1024:
            raise ValueError(f"Unexpected page size {self.page_size}")
        if self.page_count > self.num_pages:
            raise ValueError("page_count mismatch")
        if self.gh_size != 108:
            raise ValueError(f"Unexpected GameHeader size {self.gh_size}")

    def _parse_game_header(self) -> None:
        gh = self.data[0x1C : 0x1C + 108]
        if gh[0:4] != b"EXPS":
            raise ValueError("Missing EXPS magic")
        self.version = struct.unpack_from("<I", gh, 0x08)[0]
        self.ctime = struct.unpack_from("<I", gh, 0x0C)[0]
        self.mtime = struct.unpack_from("<I", gh, 0x10)[0]
        self.size_param = struct.unpack_from("<I", gh, 0x14)[0]
        self.min_x = struct.unpack_from("<i", gh, 0x18)[0]
        self.min_z = struct.unpack_from("<i", gh, 0x1C)[0]
        self.max_x = struct.unpack_from("<i", gh, 0x20)[0]
        self.max_z = struct.unpack_from("<i", gh, 0x24)[0]
        self.terrain_type = struct.unpack_from("<I", gh, 0x28)[0]
        self.gen_param1 = struct.unpack_from("<f", gh, 0x2C)[0]
        self.gen_param2 = struct.unpack_from("<f", gh, 0x30)[0]
        self.field_34 = gh[0x34:0x3C]
        self.field_3c = struct.unpack_from("<Q", gh, 0x3C)[0]
        self.field_44 = struct.unpack_from("<Q", gh, 0x44)[0]
        self.floats_4c = [
            struct.unpack_from("<f", gh, 0x4C + i)[0] for i in range(0, 28, 4)
        ]
        self.raw_header = gh
        self.ground_level = self.gen_param1
        self.flying_blocks = self.gen_param2
        self.seed = struct.unpack_from("<Q", gh, 0x34)[0]
        self.time_of_day = struct.unpack_from("<q", gh, 0x3C)[0]
        self.flags = struct.unpack_from("<I", gh, 0x60)[0]

    def iter_page_objects(self):
        """
        Yield (start_page, page_list, size, payload) by following next-page
        chains. Recovery heuristic — does not use the official index tree.

        Page layout (proven from SetObject / SaveChunk):
          [0:4]  next_page (i32, -1 = end of chain)
          [4:8]  object payload size (only meaningful on the FIRST page)
          [8:]   payload bytes (page_size - 8 usable per page)
        """
        visited: set[int] = set()
        for start in range(1, self.num_pages):
            if start in visited:
                continue
            pg = self.page(start)
            next_p = struct.unpack_from("<i", pg, 0)[0]
            size = struct.unpack_from("<I", pg, 4)[0]
            if size == 0 or size > 200_000:
                continue
            if not (next_p == -1 or (1 <= next_p < self.num_pages)):
                continue
            # Skip obvious index nodes: very small size with key-like payload
            if size <= 256 and next_p != -1:
                # could be index; still try but mark pages only if we accept
                pass

            chain: list[int] = []
            data = bytearray()
            p = start
            remaining = size
            while p not in visited and 1 <= p < self.num_pages and remaining > 0:
                visited.add(p)
                pg = self.page(p)
                n = struct.unpack_from("<i", pg, 0)[0]
                chain.append(p)
                chunk = pg[8 : 8 + min(PAGE - 8, remaining)]
                data.extend(chunk)
                remaining -= len(chunk)
                if n == -1 or remaining <= 0:
                    break
                if not (1 <= n < self.num_pages):
                    break
                p = n

            if len(data) < size:
                # incomplete chain — release visited for these pages so
                # single-page objects later can still be found
                for cp in chain:
                    visited.discard(cp)
                continue
            yield start, chain, size, bytes(data[:size])

    def index_entries(self) -> list[tuple[int, int]]:
        """
        All (key, first_page) pairs from the B+tree, root page at file offset 0x10.
        Node: [0] type (1 leaf, 0 inner), [1] count, [2..] keys, [2+order..]
        values or child pages. Raises ValueError if the tree is damaged.
        """
        root = struct.unpack_from("<i", self.data, 0x10)[0]
        if root == -1:
            return []
        order = (PAGE - 12) >> 3
        out: list[tuple[int, int]] = []
        seen: set[int] = set()
        stack = [root]
        while stack:
            n = stack.pop()
            if n in seen or not 0 < n < self.num_pages:
                raise ValueError(f"bad index page {n}")
            seen.add(n)
            words = struct.unpack_from("<256i", self.data, n * PAGE)
            kind, count = words[0], words[1]
            if kind not in (0, 1) or not 0 <= count <= order:
                raise ValueError(f"bad index node {n}")
            if kind == 1:
                for i in range(count):
                    value = words[2 + order + i]
                    if value != -1:  # -1 = deleted
                        out.append((words[2 + i] & 0xFFFFFFFF, value))
            else:
                stack.extend(words[2 + order : 2 + order + count + 1])
        return sorted(out)

    def read_object(self, first_page: int) -> bytes | None:
        """Every page is [next, bytes remaining, data]."""
        if not 0 < first_page < self.num_pages:
            return None
        remaining = struct.unpack_from("<i", self.data, first_page * PAGE + 4)[0]
        if not 0 <= remaining <= len(self.data):
            return None
        out = bytearray()
        page, seen = first_page, set()
        while remaining > 0:
            if page in seen or not 0 < page < self.num_pages:
                return None
            seen.add(page)
            nxt, left = struct.unpack_from("<ii", self.data, page * PAGE)
            if left != remaining:
                return None
            n = min(PAGE - 8, remaining)
            out += self.data[page * PAGE + 8 : page * PAGE + 8 + n]
            remaining -= n
            page = nxt
        return bytes(out)

    def _iter_objects(self):
        try:
            entries = self.index_entries()
        except ValueError as e:
            print(f"warning: index unreadable ({e}); falling back to page scan", file=sys.stderr)
            yield from self.iter_page_objects()
            return
        for key, first in entries:
            payload = self.read_object(first)
            if payload is None:
                print(f"warning: chunk {decode_chunk_key(key)} is damaged, skipped", file=sys.stderr)
                continue
            if len(payload) >= 16 and struct.unpack_from("<ii", payload, 0) != decode_chunk_key(key):
                continue  # the game rejects these too
            yield first, [], len(payload), payload

    def iter_chunks(self):
        """
        Yield (block_x, block_z, header, decompressed, start_page) for objects
        that LZ4-decompress successfully as chunks.

        Decompressed size must match ChunkDataSize = N*12288+528 where
        N = size_param/16 (proven on all examined saves).
        """
        expected = (self.size_param // 16) * 12288 + 528
        for start, chain, size, payload in self._iter_objects():
            if size < 16:
                continue
            x_s, z_s, f2, csize = struct.unpack_from("<iiII", payload, 0)
            if csize == 0 or csize > size - 16:
                continue
            comp = payload[16 : 16 + csize]
            try:
                dec = lz4_block_decompress(comp)
            except Exception:
                continue
            if len(dec) != expected:
                # tolerate alternate N if formula matches some N
                if (len(dec) - 528) % 12288 != 0 or len(dec) < 528:
                    continue
            yield x_s, z_s, (x_s, z_s, f2, csize), dec, start

    def decode_chunk(self, dec: bytes) -> "ChunkData":
        """Decode a decompressed chunk blob into structured fields."""
        return ChunkData.from_bytes(dec, height=self.size_param)

    def summary(self) -> str:
        def ts(t: int) -> str:
            try:
                return datetime.datetime.utcfromtimestamp(t).isoformat() + "Z"
            except Exception:
                return str(t)

        return "\n".join(
            [
                f"Pages: {self.page_count} (file {len(self.data)} bytes)",
                f"Version: {self.version}",
                f"Created: {ts(self.ctime)}  Modified: {ts(self.mtime)}",
                f"Bounds: ({self.min_x},{self.min_z}) .. ({self.max_x},{self.max_z})  "
                f"size_param={self.size_param}",
                f"TerrainType: {self.terrain_type} ({TERRAIN.get(self.terrain_type, '?')})",
                f"Gen params: {self.gen_param1:.4f}, {self.gen_param2:.4f}",
                f"Floats@0x4C: {[round(f, 3) for f in self.floats_4c]}",
                f"Index hint (EXP1+0x10): {self.index_hint}",
            ]
        )


def main() -> None:
    ap = argparse.ArgumentParser(description="EXPS read-only prototype")
    ap.add_argument("path", type=Path)
    ap.add_argument("--list-chunks", action="store_true")
    ap.add_argument(
        "--dump-chunk",
        nargs=2,
        type=int,
        metavar=("X", "Z"),
        help="Block-ID stats for chunk containing block (X,Z)",
    )
    ap.add_argument(
        "--raw-chunk",
        nargs=2,
        type=int,
        metavar=("X", "Z"),
        help="Write decompressed bytes to chunk_X_Z.bin",
    )
    ap.add_argument(
        "--diagnose",
        nargs=2,
        type=int,
        metavar=("X", "Z"),
        help="Full diagnostic dump of one chunk (IDs, states, trail, slices)",
    )
    args = ap.parse_args()

    r = ExpsReader(load_save(args.path))
    print(r.summary())
    print()

    chunks = list(r.iter_chunks())
    print(f"Recovered chunks (page-chain scan): {len(chunks)}")

    if args.list_chunks or args.dump_chunk or args.raw_chunk:
        for x, z, hdr, dec, start in sorted(chunks, key=lambda t: (t[1], t[0])):
            print(
                f"  chunk block=({x:5d},{z:5d})  decomp={len(dec):6d}  "
                f"csize={hdr[3]:5d}  start_page={start}"
            )

    if args.dump_chunk:
        tx, tz = args.dump_chunk
        for x, z, hdr, dec, start in chunks:
            if x <= tx < x + 16 and z <= tz < z + 16:
                ids = dec[:32768]
                print(f"\nChunk ({x},{z}) block IDs: unique={len(set(ids))}")
                print(f"  top IDs: {Counter(ids).most_common(12)}")
                rest = dec[32768:]
                print(f"  trailing {len(rest)} bytes, nonzero={sum(1 for b in rest if b)}")
                break
        else:
            print("Chunk not found for that position")

    
    if args.diagnose:
        tx, tz = args.diagnose
        for x, z, hdr, dec, start in chunks:
            if x == tx and z == tz:
                cd = r.decode_chunk(dec)
                from collections import Counter
                print(f"\n=== DIAGNOSE chunk ({x},{z}) start_page={start} ===")
                print(f"H={cd.height} N={cd.n} raw={len(cd.raw)}")
                print(f"Block IDs: {Counter(cd.block_ids).most_common(16)}")
                st = [cd.state_at(i) for i in range(len(cd.block_ids))]
                print(f"States: {Counter(st).most_common(12)}")
                print("State bit counts:")
                for bit in range(16):
                    m = 1 << bit
                    c = sum(1 for s in st if s & m)
                    if c:
                        print(f"  bit {bit} (0x{m:04x}): {c}")
                print(f"trail_a: min={min(cd.trail_a)} max={max(cd.trail_a)} "
                      f"mean={sum(cd.trail_a)/256:.2f} unique={len(set(cd.trail_a))}")
                print(f"trail_b: min={min(cd.trail_b)} max={max(cd.trail_b)} "
                      f"mean={sum(cd.trail_b)/256:.2f} unique={len(set(cd.trail_b))}")
                print(f"trail_c: {cd.trail_c.hex()}")
                # Horizontal slice at a few heights (column-major assumption)
                H = cd.height
                for y in [0, H//4, H//2, min(H-1, 64), H-1]:
                    row = []
                    for lz in range(16):
                        for lx in range(16):
                            row.append(cd.block_ids[lx + 16 * (y + H * lz)])
                    print(f"slice y={y} (col-major): {Counter(row).most_common(6)}")
                # Save raw
                out = Path(f"chunk_{x}_{z}_diag.bin")
                out.write_bytes(dec)
                print(f"Wrote {out}")
                break
        else:
            print(f"Chunk ({tx},{tz}) not found")

    if args.raw_chunk:
        tx, tz = args.raw_chunk
        for x, z, hdr, dec, start in chunks:
            if x == tx and z == tz:
                out = Path(f"chunk_{x}_{z}.bin")
                out.write_bytes(dec)
                print(f"Wrote {out} ({len(dec)} bytes)")
                break


if __name__ == "__main__":
    main()
