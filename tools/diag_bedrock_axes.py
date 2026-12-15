#!/usr/bin/env python3
"""Diagnostic Bedrock world with known geometry (no EXPS)."""
import struct, shutil, zipfile
from pathlib import Path
from io import BytesIO
import plyvel
from nbtlib import File, Compound, String, Int, Long, Float, Double, List, Byte

BLOCK_VERSION = 17959425

def write_block_nbt(name: str) -> bytes:
    tag = Compound({
        "name": String(f"minecraft:{name}"),
        "states": Compound({}),
        "version": Int(BLOCK_VERSION),
    })
    buf = BytesIO()
    buf.write(bytes([10]))
    buf.write(struct.pack("<H", 0))
    tag.write(buf, byteorder="little")
    return buf.getvalue()

def encode_subchunk(blocks):
    palette, index_of, indices = [], {}, [0]*4096
    for i, name in enumerate(blocks):
        if name not in index_of:
            index_of[name] = len(palette)
            palette.append(name)
        indices[i] = index_of[name]
    raw = bytes(indices[i] & 0xFF for i in range(4096))
    out = bytearray([8, 1, 8<<1])
    out += raw
    out += struct.pack("<I", len(palette))
    for name in palette:
        out += write_block_nbt(name)
    return bytes(out)

def chunk_key(cx, cz, tag, sub=None):
    k = struct.pack("<ii", cx, cz) + bytes([tag])
    if sub is not None:
        k += struct.pack("<b", sub)
    return k

def bi(x, y, z):
    return x*256 + z*16 + y

def main():
    root = Path("export/DIAG_axes")
    if root.exists():
        shutil.rmtree(root)
    (root/"db").mkdir(parents=True)

    root_nbt = Compound({
        "LevelName": String("DIAG_axes"),
        "Generator": Int(1),
        "GameType": Int(1),
        "RandomSeed": Long(1),
        "StorageVersion": Int(10),
        "NetworkVersion": Int(475),
        "SpawnX": Int(8), "SpawnY": Int(20), "SpawnZ": Int(8),
        "LimitedWorldWidth": Int(16),
        "LimitedWorldDepth": Int(16),
        "LimitedWorldOriginX": Int(0),
        "LimitedWorldOriginY": Int(0),
        "LimitedWorldOriginZ": Int(0),
        "abilities": Compound({}),
        "lastOpenedWithVersion": List[Int]([1, 18, 0, 0]),
        "commandsEnabled": Byte(1),
        "Player": Compound({
            "Pos": List[Double]([Double(8.0), Double(20.0), Double(8.0)]),
            "Rotation": List[Float]([Float(0.0), Float(0.0)]),
        }),
    })
    nbt_file = File(root_nbt)
    buf = BytesIO()
    nbt_file.write(buf, byteorder="little")
    payload = buf.getvalue()
    with open(root/"level.dat", "wb") as f:
        f.write(struct.pack("<ii", 8, len(payload)))
        f.write(payload)
    (root/"levelname.txt").write_text("DIAG_axes")

    db = plyvel.DB(str(root/"db"), create_if_missing=True, compression=None)
    # Pattern in chunk (0,0):
    # stone floor y=0
    # GOLD column at (5,*,5) y=1..30  -- vertical
    # DIAMOND line along +X at y=10 z=0
    # EMERALD line along +Z at y=10 x=0
    # RED wool marker (8,15,8)
    for sy in range(2):
        blocks = ["air"] * 4096
        for x in range(16):
            for z in range(16):
                for ly in range(16):
                    y = sy*16 + ly
                    i = bi(x, ly, z)
                    if y == 0:
                        blocks[i] = "stone"
                    if x == 5 and z == 5 and 1 <= y <= 30:
                        blocks[i] = "gold_block"
                    if y == 10 and z == 0:
                        blocks[i] = "diamond_block"
                    if y == 10 and x == 0:
                        blocks[i] = "emerald_block"
                    if x == 8 and z == 8 and y == 15:
                        blocks[i] = "red_wool"
        db.put(chunk_key(0, 0, 0x2F, sy), encode_subchunk(blocks))
    db.put(chunk_key(0, 0, 0x2C), bytes([22]))
    db.put(chunk_key(0, 0, 0x36), struct.pack("<i", 2))
    d2 = bytearray(512+256)
    for i in range(256):
        struct.pack_into("<H", d2, i*2, 31)
        d2[512+i] = 1
    db.put(chunk_key(0, 0, 0x2D), bytes(d2))
    db.put(b"~local_player", b"")
    db.close()

    zpath = Path("export/DIAG_axes.mcworld")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        for fp in root.rglob("*"):
            if fp.is_file():
                zf.write(fp, fp.relative_to(root).as_posix())
    print("wrote", zpath)

if __name__ == "__main__":
    main()
