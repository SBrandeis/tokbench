#!/usr/bin/env bash
# Orchestration only: build tokbench (rc.6 from crates.io) from the 12 Dec source tarball, run
# `tokbench measure encode` unchanged (once per process-level run), then parse the reports.
# No timing code lives here.
set -Eeuo pipefail
T0=$(date +%s)
log() { echo "[$(( $(date +%s) - T0 ))s] $*"; }

: "${SRC_SHA256:?}" "${INPUT_REV:?}" "${CORPORA_REV:?}" "${MODELS:?}" "${CORPORA:?}" "${RUNS:?}" "${REPS:?}" "${OUT_PREFIX:?}"
export OUT=/outputs/$OUT_PREFIX-$JOB_ID
mkdir -p "$OUT"

log "phase 1/5: apt + uv + rust 1.100.1"
apt-get update -qq && apt-get install -y -qq --no-install-recommends clang cmake git jq libssl-dev pkg-config python3 util-linux >/dev/null
curl -LsSf https://astral.sh/uv/install.sh | UV_INSTALL_DIR=/usr/local/bin sh >/dev/null
rustup toolchain install 1.100.1 --profile minimal >/dev/null 2>&1
export RUSTUP_TOOLCHAIN=1.100.1
rustc --version | tee "$OUT/rustc.txt"
export HF_HUB_VERSION=1.29.0rc1
export HF="uvx --from huggingface_hub==${HF_HUB_VERSION} hf"

log "phase 2/5: extract tokbench source (the tarball of the 12 Dec run, tokenizers 1.0.0-rc.6 from crates.io)"
echo "$SRC_SHA256  /src/inputs/src.tar.gz" | sha256sum -c -
mkdir -p /work && tar xzf /src/inputs/src.tar.gz -C /work && cd /work
grep -A1 -E 'name = "(tk-encode|tk-serialize|tk-convert|tokenizers)"' Cargo.lock | tee "$OUT/cargo-lock-excerpt.txt"
grep -E 'tk-(encode|serialize|convert) *=|tokenizers *=' engines/pipeline/Cargo.toml engines/hf-tokenizers/Cargo.toml | tee "$OUT/pin-lines.txt"
grep -q 'name = "tk-encode"' Cargo.lock && grep -A1 'name = "tk-encode"' Cargo.lock | grep -q '0.1.0-rc.6'

log "phase 3/5: fixtures + models (input ${INPUT_REV:0:7}, corpora ${CORPORA_REV:0:7})"
make HF_TEST_REVISION="$INPUT_REV" CORPORA_REVISION="$CORPORA_REV" BENCH_MODELS="$(echo "$MODELS" | tr ',' '\n' | grep -v '^embeddinggemma-2$' | tr '\n' ' ')" fixtures models >/dev/null
if [[ -n "${SEED_REPO:-}" ]]; then
  # embeddinggemma-2 is not in the test-data repo nor the Makefile model list; the local tokbench copy came from this Hub repo
  mkdir -p data/models/embeddinggemma-2
  $HF download "$SEED_REPO" tokenizer.json --revision "$SEED_REV" --local-dir /tmp/seed >/dev/null
  cp /tmp/seed/tokenizer.json data/models/embeddinggemma-2/tokenizer.json
  echo "$SEED_SHA256  data/models/embeddinggemma-2/tokenizer.json" | sha256sum -c -
fi
find data/models data/fixtures -type f -print0 | sort -z | xargs -0 sha256sum > "$OUT/input-sha256.txt"
python3 hf-jobs/collect_environment.py "$OUT/environment-before.json"
grep -m1 'model name' /proc/cpuinfo | tee "$OUT/cpu.txt"

log "phase 4/5: cargo build --release"
cargo build --locked --release -p tokbench --features rust-engines > "$OUT/build.log" 2>&1 || { tail -40 "$OUT/build.log"; exit 1; }
grep -E "Compiling (tk-encode|tk-serialize|tk-convert|tokenizers) v" "$OUT/build.log" | tee "$OUT/build-compiled-crates.txt"
tail -3 "$OUT/build.log"

args=(measure encode --reps "$REPS" --compare-to hf-tokenizers --engine pipeline --scaling-mode auto)
IFS=, read -r -a ms <<< "$MODELS"; for m in "${ms[@]}"; do args+=(--model "$m"); done
IFS=, read -r -a cs <<< "$CORPORA"; for c in "${cs[@]}"; do args+=(--corpus "$c"); done
cells=$(( ${#ms[@]} * ${#cs[@]} ))

log "phase 5/5: $RUNS runs x $cells cells (x2 engines), reps=$REPS"
for ((r = 1; r <= RUNS; r++)); do
  id=$(printf '%02d' "$r")
  printf '%q ' target/release/tokbench "${args[@]}" --out "$OUT/run-$id.json" > "$OUT/run-$id-command.txt"
  t=$(date +%s)
  target/release/tokbench "${args[@]}" --out "$OUT/run-$id.json" 2>&1 | tee "$OUT/run-$id.log" | tail -40
  d=$(( $(date +%s) - t ))
  log "run $r/$RUNS done: $cells cells in ${d}s, rate $(( d / cells ))s/cell, ETA $(( d * (RUNS - r) ))s"
done
python3 hf-jobs/collect_environment.py "$OUT/environment-after.json"

log "parsing"
python3 - "$OUT" <<'PY'
import json, glob, statistics, sys, os, datetime, re
out = sys.argv[1]
env = os.environ
files = sorted(glob.glob(f"{out}/run-*.json"))
cells = {}
cpu = open(f"{out}/cpu.txt").read().split(":", 1)[1].strip()
for f in files:
    rep = json.load(open(f))
    for cell in rep["runs"]:
        m = cell["dataset_metadata"]
        for r in cell["results"]:
            if r.get("unsupported") is not None or r.get("mbps") is None:
                key = (m["model"], m["corpus"], r["tokenizer_name"])
                cells.setdefault(key, {"mbps": [], "verified": [], "hash": [], "tokens": [], "bytes": m["file_size_bytes"], "version": r.get("engine_version"), "unsupported": r.get("unsupported")})
                continue
            key = (m["model"], m["corpus"], r["tokenizer_name"])
            c = cells.setdefault(key, {"mbps": [], "verified": [], "hash": [], "tokens": [], "bytes": m["file_size_bytes"], "version": r.get("engine_version"), "unsupported": None})
            c["mbps"].append(r["mbps"]); c["verified"].append(r.get("verified")); c["hash"].append(r.get("ids_hash")); c["tokens"].append(r.get("total_tokens_produced"))
records = []
models = sorted({k[0] for k in cells}); corpora = sorted({k[1] for k in cells})
def stat(c):
    v = c["mbps"]
    return None if not v else {"median_mibps": statistics.median(v), "min_mibps": min(v), "max_mibps": max(v), "n_runs": len(v), "samples_mibps": v,
        "ids_match": all(x is True for x in c["verified"]), "ids_hash": sorted(set(c["hash"])), "tokens": sorted(set(c["tokens"])), "engine_version": c["version"], "unsupported": c["unsupported"]}
for m in models:
    for co in corpora:
        v1 = cells.get((m, co, "pipeline")); ref = cells.get((m, co, "hf-tokenizers"))
        s1, s0 = stat(v1) if v1 else None, stat(ref) if ref else None
        ratio = (s1["median_mibps"] / s0["median_mibps"]) if s1 and s0 else None
        rec = {"model": m, "corpus": co, "bytes": (v1 or ref)["bytes"], "v1_pipeline": s1, "tokenizers_0_23_1": s0, "speedup_v1_over_0_23": ratio,
               "ids_match": bool(s1 and s0 and s1["ids_match"] and s1["ids_hash"] == s0["ids_hash"])}
        records.append(rec)
v1ver = {r["v1_pipeline"]["engine_version"] for r in records if r["v1_pipeline"]}
refver = {r["tokenizers_0_23_1"]["engine_version"] for r in records if r["tokenizers_0_23_1"]}
assert all("rc.6" in v for v in v1ver), v1ver
prov = {"tokbench_source": "src.tar.gz from bucket sbrandeis/tokbench-jobs-263e80a/inputs/ (the source built for the 12 Dec full tokbench run); sha256 " + env["SRC_SHA256"],
        "tokbench_base_commit": "huggingface/tokbench 76d9f254678d52fb7bd8765b7a3af9eb4b91699e plus local changes (engines/pipeline pinned to crates.io tk-encode/tk-serialize/tk-convert =0.1.0-rc.6 instead of git main@76f57f25); the tarball is not a github commit",
        "rc6_pin": "engines/pipeline/Cargo.toml: tk-encode/tk-serialize/tk-convert version = \"=0.1.0-rc.6\" (crates.io), Cargo.lock builds with --locked; see cargo-lock-excerpt.txt, pin-lines.txt, build-compiled-crates.txt",
        "v1_engine_versions": sorted(v1ver), "reference_engine_versions": sorted(refver), "rustc": open(f"{out}/rustc.txt").read().strip(),
        "reference": "tokenizers 0.23.1 (engine hf-tokenizers)", "corpora_revision": env["CORPORA_REV"], "input_revision": env["INPUT_REV"],
        "job_id": env.get("JOB_ID"), "flavor": "cpu-performance", "cpu_model": cpu, "date": datetime.date.today().isoformat(),
        "unit": "MiB/s (tokbench mbps = bytes/2^20/s), single thread, add_special_tokens=false per tokbench",
        "runs": len(files), "reps_per_run": int(env["REPS"]),
        "commands": [open(p).read().strip() for p in sorted(glob.glob(f"{out}/run-*-command.txt"))],
        "stat": "median/min/max over per-run means (each run = process, mean of reps)"}
json.dump({"provenance": prov, "records": records}, open(f"{out}/scripts.json", "w"), indent=1)
# parse check
bad = [r for r in records if r["speedup_v1_over_0_23"] is None]
print(f"PARSED {len(records)} records from {len(files)} runs; missing ratio: {len(bad)}; id mismatches: {sum(1 for r in records if not r['ids_match'])}; cpu={cpu}")
for r in records: print(r["model"], r["corpus"], None if r["speedup_v1_over_0_23"] is None else round(r["speedup_v1_over_0_23"], 2), r["ids_match"])
PY
( cd "$OUT" && find . -maxdepth 1 -type f ! -name artifact-sha256.txt -print0 | sort -z | xargs -0 sha256sum > artifact-sha256.txt )
log "done; results in $OUT"
