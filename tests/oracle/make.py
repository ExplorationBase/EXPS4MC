import sys, os, json, random, shutil
sys.path.insert(0, __import__('os').path.join(__import__('os').path.dirname(__file__), '..', '..', 'tools'))
import leveldb_writer as L
random.seed(5)
L.SPILL_BYTES = 3 << 20; L.TABLE_TARGET = 1 << 20      # force several runs and tables
out = sys.argv[1]; shutil.rmtree(out, ignore_errors=True)
w = L.LevelDBWriter(out + '/db')
exp = {}
def put(k, v): w.put(k, v); exp[k.hex()] = v.hex()
for cx in range(-40, 40):
    for cz in range(-40, 40):
        base = cx.to_bytes(4, 'little', signed=True) + cz.to_bytes(4, 'little', signed=True)
        for sy in range(0, 8):
            put(base + bytes([0x2F, sy]), os.urandom(random.choice([40, 300, 3000, 9000])) if sy < 3 else bytes(random.choice([0, 12, 5000])))
        put(base + b'\x2d', bytes(768)); put(base + b'\x36', b'\x02\0\0\0')
put(b'~local_player', os.urandom(500)); put(b'BiomeData', b'x' * 70000)
w.put(b'dup', b'old'); w.put(b'dup', b'new'); exp[b'dup'.hex()] = b'new'.hex()
w.close(); json.dump(exp, open(out + '/expected.json', 'w'))
print(len(exp), 'keys', sorted(os.listdir(out + '/db'))[:4], '... tables:', len([f for f in os.listdir(out + '/db') if f.endswith('.ldb')]))
