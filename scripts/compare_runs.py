#!/usr/bin/env python3
"""Compare two tokbench result files cell by cell.

Usage: scripts/compare_runs.py OLD.json NEW.json

Written for a before/after of the reference engine (hf-tokenizers): per-cell
speedup, whether the id streams are identical, load time and live heap, the
field ranking against hf-tokenizers in each run, and the run-to-run drift of
the engines that did NOT change, which bounds how much of the delta is noise.
"""
import json, statistics as st, sys
from collections import defaultdict

old, new = (json.load(open(p)) for p in sys.argv[1:3])

def cells(d):
    out = {}
    for run in d["runs"]:
        m = run["dataset_metadata"]
        for r in run["results"]:
            out[(m["model"], m["corpus"], r["tokenizer_name"])] = r
    return out

A, B = cells(old), cells(new)
HF = "hf-tokenizers"
gm = lambda xs: st.geometric_mean(xs) if xs else float("nan")

# 1. hf-tokenizers: 0.23.1 vs 1.0.0, same cell
rows, mism, unsup = [], [], []
for k, a in A.items():
    if k[2] != HF:
        continue
    b = B.get(k)
    if not b or not a.get("mbps") or not b.get("mbps"):
        unsup.append((k, a.get("mbps"), b and b.get("mbps")))
        continue
    same = a["ids_hash"] == b["ids_hash"]
    if not same:
        mism.append(k)
    rows.append((k[0], k[1], a["mbps"], b["mbps"], b["mbps"] / a["mbps"], same,
                 a.get("load_ms"), b.get("load_ms"), 
                 a.get("heap_encode_mb"), b.get("heap_encode_mb")))

print(f"cells compared: {len(rows)}   id-identical: {len(rows)-len(mism)}   differ: {len(mism)}   one side missing: {len(unsup)}")
for k in mism:
    print("  ids differ:", k[0], k[1])
for u in unsup:
    print("  missing:", u)
sp = [r[4] for r in rows]
print(f"\nspeedup 1.0.0 / 0.23.1: geomean {gm(sp):.2f}x  median {st.median(sp):.2f}x  min {min(sp):.2f}x  max {max(sp):.2f}x")

print("\nper model (geomean MB/s old -> new, speedup):")
bym = defaultdict(list)
for r in rows: bym[r[0]].append(r)
for m, rs in sorted(bym.items()):
    print(f"  {m:14} {gm([r[2] for r in rs]):8.1f} -> {gm([r[3] for r in rs]):8.1f}  {gm([r[4] for r in rs]):5.2f}x   "
          f"load {st.median([r[6] for r in rs]):6.1f} -> {st.median([r[7] for r in rs]):6.1f} ms   "
          f"heap {st.median([r[8] or 0 for r in rs]):5.1f} -> {st.median([r[9] or 0 for r in rs]):5.1f} MB")

print("\nper corpus (geomean speedup across models):")
byc = defaultdict(list)
for r in rows: byc[r[1]].append(r[4])
for c, v in sorted(byc.items(), key=lambda x: gm(x[1])):
    print(f"  {c:26} {gm(v):5.2f}x")

print("\nslowest 8 cells (new/old):")
for r in sorted(rows, key=lambda r: r[4])[:8]:
    print(f"  {r[0]:14} {r[1]:26} {r[2]:8.1f} -> {r[3]:8.1f}  {r[4]:.2f}x")

# 2. Field ranking in the NEW run: geomean MB/s per engine on cells every listed
#    engine verifies, plus each engine's ratio to hf-tokenizers on shared verified cells.
def ranking(C, label):
    print(f"\n[{label}] each engine vs hf-tokenizers, verified shared cells only:")
    eng = sorted({k[2] for k in C})
    for e in eng:
        if e == HF: continue
        r = [C[k]["mbps"] / C[(k[0], k[1], HF)]["mbps"] for k in C
             if k[2] == e and C[k].get("verified") and C[k].get("mbps")
             and C.get((k[0], k[1], HF), {}).get("mbps")]
        if r:
            print(f"  {e:14} {len(r):3} cells   {gm(r):5.2f}x hf-tokenizers")
ranking(A, "0.23.1 run")
ranking(B, "1.0.0 run")

# 3. noise check: non-hf engines measured in both runs
nz = [B[k]["mbps"] / A[k]["mbps"] for k in A if k[2] != HF and k in B
      and A[k].get("mbps") and B[k].get("mbps")]
if nz:
    q = sorted(nz)
    print(f"\nrun-to-run noise on unchanged engines ({len(nz)} cells): geomean {gm(nz):.3f}x, "
          f"p10 {q[len(q)//10]:.2f}x, p90 {q[9*len(q)//10]:.2f}x")
