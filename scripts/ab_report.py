"""Compare the runs `scripts/ab.sh` wrote: per variant, the median over rounds of each cell's
ns/byte, then the geomean ratio against the first variant (per model and overall), plus the
round-to-round spread so a difference can be told from noise. Prints any unverified cell.

    python3 scripts/ab_report.py results BASELINE_NAME
"""
import glob, json, os, statistics as st, sys
from collections import defaultdict

d, base = sys.argv[1], sys.argv[2]
cells = defaultdict(lambda: defaultdict(list))  # variant -> (model, corpus) -> [ns/B per round]
hashes = defaultdict(dict)  # variant -> (model, corpus) -> set of id hashes
unverified = []
for path in sorted(glob.glob(os.path.join(d, "*.r*.json"))):
    variant = os.path.basename(path).rsplit(".r", 1)[0]
    for run in json.load(open(path))["runs"]:
        m = run["dataset_metadata"]
        for r in run["results"]:
            if r["tokenizer_name"] != "tokenizers-main" or not r.get("ns_per_byte"):
                continue
            if r.get("verified") is False:
                unverified.append((variant, m["model"], m["corpus"]))
            cells[variant][(m["model"], m["corpus"])].append(r["ns_per_byte"])
            hashes[variant].setdefault((m["model"], m["corpus"]), set()).add(r["ids_hash"])
print("unverified:", sorted(set(unverified)) or "none")
diverged = [(v, k) for v in hashes for k, h in hashes[v].items() if h != hashes[base].get(k)]
print("id hash differs from", base + ":", sorted(diverged) or "none")
models = sorted({k[0] for k in cells[base]})
variants = [base] + sorted(v for v in cells if v != base)
med = {v: {k: st.median(x) for k, x in cells[v].items()} for v in variants}
# Noise: per cell, (max-min)/median across rounds, median over cells.
for v in variants:
    spread = [(max(x) - min(x)) / st.median(x) for x in cells[v].values() if len(x) > 1]
    rounds = max(len(x) for x in cells[v].values())
    print(f"{v:22s} rounds={rounds} median round-to-round spread={st.median(spread)*100 if spread else 0:.1f}%")
print()
hdr = f"{'model':20s}" + "".join(f"{v:>16s}" for v in variants)
print("geomean ns/byte, then ratio vs", base, "(<1 is faster)")
print(hdr)
for mdl in models + ["ALL"]:
    keys = [k for k in med[base] if mdl == "ALL" or k[0] == mdl]
    row = f"{mdl:20s}"
    for v in variants:
        ks = [k for k in keys if k in med[v]]
        g = st.geometric_mean([med[v][k] for k in ks])
        ratio = st.geometric_mean([med[v][k] / med[base][k] for k in ks])
        row += f"{g:9.2f} {ratio:5.3f} " if v != base else f"{g:15.2f} "
    print(row)
print()
print("per-cell ratio vs", base, "(model/corpus)")
for v in variants[1:]:
    rs = sorted((med[v][k] / med[base][k], k) for k in med[base] if k in med[v])
    print(f"  {v}: best {rs[0][0]:.3f} {rs[0][1]}  worst {rs[-1][0]:.3f} {rs[-1][1]}")
