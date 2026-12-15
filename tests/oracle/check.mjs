// reads a LevelDB written by leveldb_writer.py and compares it with expected.json ({hexkey: hexvalue})
import fs from 'fs';
import { pathToFileURL } from 'url';
const { Database } = await import(pathToFileURL(new URL('./node_modules/@jsprismarine/leveldb/dist/index.es.js', import.meta.url).pathname).href);
const exp = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const db = await Database.open(process.argv[2], { createIfMissing: false });
let n = 0, bad = 0, prev = null;
for (const [k, v] of db.entries()) {
  n++;
  if (prev && Buffer.compare(prev, k) >= 0) bad++;
  prev = k;
  if (exp[k.toString('hex')] !== v.toString('hex')) bad++;
}
let missing = 0;
for (const k of Object.keys(exp)) { const v = db.get(Buffer.from(k, 'hex')); if (!v || v.toString('hex') !== exp[k]) missing++; }
console.log(JSON.stringify({ iterated: n, expected: Object.keys(exp).length, bad, missing }));
await db.close();
