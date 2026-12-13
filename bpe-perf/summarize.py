"""Compact A/B summary: per (model, corpus), each rev's median-over-rounds of the `agg` rate,
and its ratio to the first rev. Also flags hash mismatches against the first rev."""
import sys, re, statistics as st
from collections import defaultdict, OrderedDict
rates = defaultdict(list); hashes = {}; revs = OrderedDict(); cells = OrderedDict()
for line in open(sys.argv[1]):
    f = line.split()
    if len(f) < 6 or not f[0].startswith("R"): continue
    rnd, rev, model, corpus = f[:4]
    agg = float(re.search(r"agg=([\d.]+)", line).group(1))
    h = re.search(r"hash=(\w+)", line).group(1)
    revs[rev] = 1; cells[(model, corpus)] = 1
    rates[(rev, model, corpus)].append(agg); hashes[(rev, model, corpus)] = h
revs = list(revs); base = revs[0]
print("model corpus " + " ".join(f"{r}" for r in revs) + "  " + " ".join(f"{r}/{base}" for r in revs[1:]))
geo = defaultdict(list)
for (m, c) in cells:
    meds = [st.median(rates[(r, m, c)]) for r in revs]
    ratios = []
    for r, v in zip(revs[1:], meds[1:]):
        ok = hashes[(r, m, c)] == hashes[(base, m, c)]
        ratios.append(f"{v/meds[0]:.3f}" + ("" if ok else "!MISMATCH"))
        geo[r].append(v / meds[0])
    spread = max(max(rates[(r, m, c)]) / min(rates[(r, m, c)]) for r in revs)
    print(f"{m} {c} " + " ".join(f"{v:.1f}" for v in meds) + "  " + " ".join(ratios) + f"  (max intra-rev spread {spread:.3f})")
import math, random
def gm(xs): return math.exp(sum(map(math.log, xs)) / len(xs))
# Paired per-round ratios: rev and base run back to back in the same round, so slow drift of
# the host cancels. The bootstrap resamples rounds per cell to give a 90% interval on the geomean.
rng = random.Random(0)
for r in revs[1:]:
    paired = {cell: [a / b for a, b in zip(rates[(r,) + cell], rates[(base,) + cell])] for cell in cells}
    boots = sorted(gm([st.median(rng.choices(v, k=len(v))) for v in paired.values()]) for _ in range(2000))
    print(f"GEOMEAN {r}/{base} = {gm(geo[r]):.4f} over {len(geo[r])} cells"
          f"  paired {gm([st.median(v) for v in paired.values()]):.4f} [90% {boots[100]:.4f}, {boots[1899]:.4f}]")
