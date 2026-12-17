#!/usr/bin/env python3
"""Peak RSS and live heap of `pipeline` (tip) against `pipeline-base` (base), one process per sample.

Each sample is the driver's own `--memory` child: it loads one engine, encodes one corpus and
prints its live heap after load and after encode. `wait4` adds the child's peak RSS, which the
driver does not report. Arms alternate within each repetition so drift hits both equally.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess

ARMS = ("pipeline-base", "pipeline")


def sample(engine: str, model: str, corpus: str) -> dict:
    proc = subprocess.Popen(
        [
            "target/release/tokbench", "--memory", engine,
            "--memory-model", f"data/models/{model}",
            "--memory-corpus", f"data/fixtures/{corpus}.txt",
            "--memory-threads", "1", "--scaling-mode", "auto",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    out = proc.stdout.read()
    _, status, usage = os.wait4(proc.pid, 0)
    line = next((l for l in reversed(out.splitlines()) if l.lstrip().startswith("{")), "{}")
    result = json.loads(line)
    result["peak_rss_mb"] = usage.ru_maxrss / 1024  # Linux reports kB
    result["exit"] = os.waitstatus_to_exitcode(status)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="+", required=True)
    parser.add_argument("--corpora", nargs="+", required=True)
    parser.add_argument("--reps", type=int, default=3)
    args = parser.parse_args()

    rows = []
    for model in args.models:
        for corpus in args.corpora:
            samples = {arm: [] for arm in ARMS}
            for rep in range(args.reps):
                for arm in ARMS if rep % 2 == 0 else ARMS[::-1]:
                    samples[arm].append(sample(arm, model, corpus))
            row = {"model": model, "corpus": corpus}
            for arm, values in samples.items():
                bad = [v for v in values if v.get("unsupported") or v["exit"] != 0]
                if bad:
                    row[arm] = {"unsupported": bad[0].get("unsupported") or f"exit {bad[0]['exit']}"}
                    continue
                row[arm] = {
                    key: statistics.median(v[key] for v in values)
                    for key in ("peak_rss_mb", "heap_load_mb", "heap_encode_mb")
                }
                row[arm]["peak_rss_mb_range"] = [min(v["peak_rss_mb"] for v in values),
                                                 max(v["peak_rss_mb"] for v in values)]
            rows.append(row)
            print("MEMORY " + json.dumps(row), flush=True)

    print()
    print(f"{'model':<18}{'corpus':<14}{'peak RSS base':>14}{'tip':>9}{'Δ MB':>8}{'Δ %':>7}"
          f"{'heap load b/t':>17}{'heap enc b/t':>17}")
    deltas = []
    for row in rows:
        base, tip = row["pipeline-base"], row["pipeline"]
        if "unsupported" in base or "unsupported" in tip:
            print(f"{row['model']:<18}{row['corpus']:<14}  unsupported: {base.get('unsupported') or tip.get('unsupported')}")
            continue
        d = tip["peak_rss_mb"] - base["peak_rss_mb"]
        deltas.append(tip["peak_rss_mb"] / base["peak_rss_mb"])
        print(f"{row['model']:<18}{row['corpus']:<14}{base['peak_rss_mb']:>14.1f}{tip['peak_rss_mb']:>9.1f}"
              f"{d:>+8.1f}{100 * d / base['peak_rss_mb']:>+7.1f}"
              f"{base['heap_load_mb']:>9.1f}/{tip['heap_load_mb']:<7.1f}"
              f"{base['heap_encode_mb']:>9.1f}/{tip['heap_encode_mb']:<7.1f}")
    if deltas:
        print(f"\npeak RSS tip/base: geomean {statistics.geometric_mean(deltas):.4f}, "
              f"min {min(deltas):.4f}, max {max(deltas):.4f} over {len(deltas)} cells")


if __name__ == "__main__":
    main()
