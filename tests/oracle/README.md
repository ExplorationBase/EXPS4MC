Independent check of `tools/leveldb_writer.py`: needs Node.js.

    python tests/oracle/make.py /tmp/t1               # writes /tmp/t1/db and expected.json
    cp -r /tmp/t1/db /tmp/t1/dbcopy                   # the reader rewrites the manifest
    node tests/oracle/check.mjs /tmp/t1/dbcopy /tmp/t1/expected.json

Expected output: `"bad":0,"missing":0`. `node_modules/` is the MPL-2.0 `@jsprismarine/leveldb` (unmodified).
