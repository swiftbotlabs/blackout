"""python3 tests/pool_search.py POOL LINES CUT: where the pool is a file (LINES is what live_flush.py printed): which of the
blocks that were told, and of those that are gone, does the pool hold?

For each machine of that cut: the last 20 told, those that are gone, and one that was never told (a control that must not be there)."""
import json, multiprocessing as mp, os, re, sys
rows = [r for r in (json.loads(l) for l in open(sys.argv[2]) if l.startswith("{")) if r["cut"] == int(sys.argv[3]) and "error" not in r]
key = lambda r, n: bytes.fromhex(r["tag"]) + n.to_bytes(8, "big") + bytes(8)
tags, step = re.compile(b"|".join(re.escape(bytes.fromhex(r["tag"])) for r in rows)), 32 << 20
def pieces():
    f = os.open(sys.argv[1], os.O_RDONLY); at, size = 0, os.fstat(f).st_size
    while at < size:
        try: at = os.lseek(f, at, os.SEEK_DATA)
        except OSError: return
        end = os.lseek(f, at, os.SEEK_HOLE)
        while at < end: yield at, min(step, end - at); at += step
        at = end
def look(p):
    with open(sys.argv[1], "rb", buffering=0) as f: b = os.pread(f.fileno(), p[1], p[0])
    return {b[m.start():m.start() + 32] for m in tags.finditer(b)} if tags.search(b) else set()
if __name__ == "__main__":
    with mp.Pool(6) as pool: found = set().union(*pool.imap_unordered(look, pieces()))
    for r in rows:
        there = [n for n in range(max(1, r["told"] - 19), r["told"] + 1) if key(r, n) in found]
        print(json.dumps({"cut": r["cut"], "machine": r["machine"], "told": r["told"], "gone": r["gone"], "gone_in_the_pool": [n for n in r["gone"] if key(r, n) in found],
                          "last_20_told_in_the_pool": len(there), "all_told_in_the_pool": sum(key(r, n) in found for n in range(1, r["told"] + 1)),
                          "past_the_last_told_in_the_pool": sum(key(r, n) in found for n in range(r["told"] + 1, r["told"] + 50)), "never_told_in_the_pool": key(r, r["told"] + 100000) in found}), flush=True)
