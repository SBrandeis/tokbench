"""compare_runs.py <runs dir> <old job> <new job> <out file>: per-binary median MiB/s, old run vs new run (same 5-round protocol)."""
import glob, json, os, statistics, sys
runs, old, new, out = sys.argv[1:]
def load(job):
    c = {}
    for f in glob.glob(f"{runs}/{job}/raw/*.json"):
        label = os.path.basename(f).rsplit(".r", 1)[0]
        for run in json.load(open(f))["runs"]:
            md = run["dataset_metadata"]
            for r in run["results"]:
                if r.get("unsupported") is None:
                    key = ("hf-tokenizers (ref, pooled)" if r["tokenizer_name"] == "hf-tokenizers" else label, md["model"], md["corpus"])
                    c.setdefault(key, []).append(r["mbps"])
    return {k: statistics.median(v) for k, v in c.items()}
a, b = load(old), load(new)
lines = ["engine/label                  model    corpus        old     new   change%"]
for k in sorted(set(a) | set(b)):
    o, n = a.get(k), b.get(k)
    ch = f"{100 * (n / o - 1):+7.1f}" if o and n else "      -"
    lines.append(f"{k[0]:28} {k[1]:8} {k[2]:12} {o or 0:7.1f} {n or 0:7.1f} {ch}")
open(out, "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
