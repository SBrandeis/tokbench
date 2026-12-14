"""rust_history.py <runs dir> <out dir> <full job id> [<build job id>...]: raw tokbench JSON -> history-rust.json/csv + chart"""
import csv, glob, json, statistics, sys, os
from datetime import datetime

runs, out, job, *build_jobs = sys.argv[1:]
HERE = os.path.dirname(os.path.abspath(__file__))
DATES = json.load(open(f"{HERE}/dates.json"))
PIN = {"pipeline": lambda l, v: f"crates.io tk-encode/tk-serialize/tk-convert ={v.split()[-1]}",
       "fastokens": lambda l, v: f"crates.io fastokens ={v}", "tokie": lambda l, v: f"crates.io tokie ={v}",
       "tiktoken": lambda l, v: f"crates.io tiktoken-rs ={v.split()[-1]}", "hf-tokenizers": lambda l, v: "crates.io tokenizers =0.23.1 (tokbench's oracle pin)",
       "gigatoken": lambda l, v: f"git marcelroed/gigatoken rev {GIGA_REV[v]} (nightly, --cfg gigatoken_wired)"}
GIGA_REV = {"0.3.0": "18a7230", "0.4.2": "bd46d1c", "0.10.0": "34a1599", "0.11.0": "cd5ee64"}
SHIM = {
 "pipeline-rc6": "adapter renames: set_num_threads->set_max_threads, ids().iter().copied(), decode(.., &Default::default()) (batch/decode paths only)",
 "pipeline-rc2": "tokbench's own rc3 adapter variant (PipelineTokenizer API) from its bench/pipeline-rc3 branch", "pipeline-rc3": "tokbench's own rc3 adapter variant (PipelineTokenizer API) from its bench/pipeline-rc3 branch",
 "pipeline-rc4": "tokbench's own rc3 adapter variant (PipelineTokenizer API) from its bench/pipeline-rc3 branch",
 "gigatoken-0.4.2": "adapter: SentencePiece batch arm unimplemented!() (sp_encode_docs_ragged is private; unused path)",
 "tokie-0.2.0": "adapter variant written for tokie 0.2 API (tokie_v2_adapter.rs): encode(text,&mut ids), batch(); no padding API; same trait surface",
 "tokie-0.2.1": "adapter variant written for tokie 0.2 API (tokie_v2_adapter.rs): encode(text,&mut ids), batch(); no padding API; same trait surface",
 "gigatoken-0.3.0": "adapter variant written for gigatoken 0.3.0's own API (gigatoken_0.3.0_adapter.rs): encode_with_added_tokens callback (TokenId.0); no SentencePiece batch arm",
 "tokie-0.0.8": "adapter: encode_ids(text,false) -> encode(text,false).ids", "tokie-0.0.9": "adapter: encode_ids(text,false) -> encode(text,false).ids", "tokie-0.0.10": "adapter: encode_ids(text,false) -> encode(text,false).ids",
 "fastokens-0.1.1": "adapter: encode_ordinary -> encode", "fastokens-0.2.0": "adapter: encode_ordinary -> encode", "fastokens-0.3.0": "adapter: encode_ordinary -> encode",
 "tiktoken-rs-0.9.1": "adapter: rustc-hash 1 map type for CoreBPE::new; decode(ids.to_vec())", "tiktoken-rs-0.11.0": "adapter: rustc-hash 1 map type for CoreBPE::new"}
NOTES = {
 "hf-tokenizers-0.23.1": "Last pre-rewrite release; per-thread BPE cache and faster added-token loading, single-thread encode roughly flat.",
 "pipeline-rc2": "First release with the new encode pipeline (rc.1 is a tag only); notes: a lot faster, 6x smaller crate.",
 "pipeline-rc3": "WASM bindings and pair encode; one fewer Encoding copy at the Rust/Python boundary.",
 "pipeline-rc4": "Tokenizer/CompiledTokenizer split (lock-free encode), added tokens ~1000x less memory.",
 "pipeline-rc5": "Mostly correctness; numpy dropped, RISC-V added-token matching.",
 "pipeline-rc6": "SSSE3 added-token scan, GIL-free Python load, vocab-entry words skip the word cache.",
 "tiktoken-rs-0.9.1": "Release current when HF 0.23.1 shipped; no speed notes.", "tiktoken-rs-0.11.0": "Newer tiktoken-rs line; speed content not read.",
 "tiktoken-rs-0.12.0": "tiktoken-rs release; speed content not read.", "tiktoken-rs-0.12.1": "tiktoken-rs patch release; speed content not read.",
 "fastokens-0.1.1": "Packaging and compat release; no speed work.", "fastokens-0.2.0": "Decoder and patch fixes; nothing speed-relevant.",
 "fastokens-0.3.0": "V2 features: hand-written Unicode scanner for o200k/Kimi families, vocab-aware splitting for Gemma/Phi-4.",
 "fastokens-0.3.2": "Minimum BPE job size enforced.", "fastokens-0.3.3": "Various speedups, 32 KiB regex chunks, PCRE2 scratch reuse (0.3.3 and 0.3.4 together).",
 "fastokens-0.3.4": "Perf gate in CI plus the 0.3.3-0.3.4 speedups.", "fastokens-0.3.5": "Opt-in segment cache for chat/agent traffic.", "fastokens-0.3.7": "SentencePiece and Chinese-text speedups.",
 "gigatoken-0.3.0": "First PyPI release: SIMD pre-tokenizers, heap merging for long pretokens, pretoken cache.",
 "gigatoken-0.4.2": "Cold-encode optimization campaign (prefetched pretoken cache, branchless probe/emit, flat pair-rank table).",
 "gigatoken-0.10.0": "No speed-relevant changes since 0.9.0 (tokbench's pinned gigatoken).", "gigatoken-0.11.0": "Encode caches bounded to 512 MiB per worker: a memory bound, not a speed gain.",
 "tokie-0.0.8": "Pre-tokenizer accuracy fixes.", "tokie-0.0.9": "No speed claim.", "tokie-0.0.10": "Pyodide support; no speed claim.",
 "tokie-0.2.0": "Caller-owned buffer API; .tokie format. Notes make no new speed claim.", "tokie-0.2.1": "pretokenize, count_pretokens, offline load.",
 "tokie-0.1.0": "Much faster core: mask-scanner pre-tokenizer, open-addressing pretoken cache, zero-alloc hot path.",
 "tokie-0.1.3": "Cache-first loop, rank-table merge core, fused pretokenize+encode.", "tokie-0.1.4": "Unigram speedups; BPE unchanged.",
}
CORPUS = {"english": "english", "agentic-swe": "code", "chinese": "chinese"}
CORP_META = {"english": {"source": "huggingface/tokbench-corpora config english", "description": "Latin-script prose, the usual best case", "file_bytes": 5247644},
             "code": {"source": "huggingface/tokbench-corpora config agentic-swe", "description": "agent trajectories: diffs, terminal output, tool calls, indentation runs", "file_bytes": 5243644},
             "chinese": {"source": "huggingface/tokbench-corpora config chinese", "description": "dense CJK, no word separators", "file_bytes": 5245713}}
cells = {}  # (label, model, corpus) -> list of (mbps, verified, unsupported)
ref = {}    # (model, corpus) -> list of mbps of the hf-tokenizers oracle, every binary pooled
for f in sorted(glob.glob(f"{runs}/{job}/raw/*.json")):
    label = os.path.basename(f).rsplit(".r", 1)[0]
    d = json.load(open(f))
    for run in d["runs"]:
        md = run["dataset_metadata"]
        for r in run["results"]:
            key = (md["model"], CORPUS[md["corpus"]])
            if r["tokenizer_name"] == "hf-tokenizers":
                if r.get("unsupported") is None: ref.setdefault(key, []).append(r["mbps"])
            else:
                cells.setdefault((label,) + key, []).append((r["mbps"], r.get("verified"), r.get("unsupported")))
recs, missing = [], []
for (label, model, corpus), v in sorted(cells.items()):
    lib, ver, date, dsrc = DATES[label]
    ok = [x for x in v if x[2] is None]
    eng = "pipeline" if label.startswith("pipeline") else lib
    rec = {"lib": "tokenizers" if eng == "pipeline" else lib, "engine": eng, "version": ver if eng != "pipeline" else label.replace("pipeline-", "1.0.0-"),
           "pinned": PIN[eng](label, ver), "release_date": date, "release_date_source": dsrc, "model": model, "corpus": corpus,
           "mibps_median": None, "mibps_lo": None, "mibps_hi": None, "ids_match": None, "job_id": job, "runs": len(v),
           "note": NOTES.get(label, ""), "shim": SHIM.get(label, "")}
    if ok:
        m = [x[0] for x in ok]
        rec.update(mibps_median=round(statistics.median(m), 2), mibps_lo=round(min(m), 2), mibps_hi=round(max(m), 2), ids_match=all(x[1] for x in ok))
        if not rec["ids_match"]: rec["note"] += " Ids differ from hf-tokenizers 0.23.1 in tokbench's verification."
    else:
        rec["missing_reason"] = v[0][2]
    recs.append(rec)
for (model, corpus), m in sorted(ref.items()):
    recs.append({"lib": "tokenizers", "engine": "hf-tokenizers", "version": "0.23.1", "pinned": PIN["hf-tokenizers"](0, 0), "release_date": DATES["hf-tokenizers-0.23.1"][2],
                 "release_date_source": DATES["hf-tokenizers-0.23.1"][3], "model": model, "corpus": corpus, "mibps_median": round(statistics.median(m), 2),
                 "mibps_lo": round(min(m), 2), "mibps_hi": round(max(m), 2), "ids_match": True, "job_id": job, "runs": len(m), "note": NOTES["hf-tokenizers-0.23.1"] + f" Pooled over {len(m)} runs from every binary (oracle, also the A/A control).", "shim": ""})
status = {}
for b in build_jobs:
    p = f"{runs}/{b}/build-status.json"
    if os.path.exists(p):
        for k, v in json.load(open(p)).items():
            status[k] = {"ok": v["ok"], "job": b, **({"error_tail": v["error_tail"][-600:]} if not v["ok"] else {})}
meta = {"machine": None, "threads": "1 (process pinned with taskset to one logical CPU, tokbench default --threads 1)", "protocol": "tokbench measure encode --reps 5 --compare-to hf-tokenizers, unchanged: 100 chunks of 10 KiB (first ~1 MB of the corpus), one warm-up slice + 5 disjoint timed slices per run, ids hashed against hf-tokenizers; 5 independent process runs per binary, shuffled order; value = median over runs, lo/hi = min/max over runs (tokbench's `mbps` is bytes/2^20/s).",
        "tokbench_commit": "76d9f254678d52fb7bd8765b7a3af9eb4b91699e (local main HEAD, adapters edited only as listed in `shim`/`pinned`)", "corpora_dataset_revision": "bafa2fb4795b3bff1ae0c883c9abcb016fdc5964",
        "corpora": CORP_META, "models": {"gpt2": "openai-community/gpt2@607a30d7 tokenizer.json (git blob 4b988bcc == tokbench's data/models/gpt2) with model.type=BPE added to the model block, sha256 df718095a120194e480dde6aae246d527501afc5057fcafbabbb571f6a77489b; every engine reads this same file in this run", "llama-3": "NousResearch/Meta-Llama-3.1-8B@1f47e50c tokenizer.json (git blob f916e710 == tokbench's data/models/llama-3)"},
        "toolchain": "rust 1.93.0 stable (nightly for gigatoken, per tokbench's gigatoken path)", "jobs": {"measure": job, "builds": build_jobs}, "builds": status}
env = f"{runs}/{job}/environment-before.json"
if os.path.exists(env):
    e = json.load(open(env)); meta["environment"] = e
    meta["machine"] = "HF Jobs flavor cpu-performance (32 vCPU)"
meta["date_measured"] = datetime.utcnow().strftime("%Y-%m-%d")
json.dump({"meta": meta, "records": recs}, open(f"{out}/history-rust.json", "w"), indent=1)
with open(f"{out}/history-rust.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(recs[0]) + ["missing_reason"], extrasaction="ignore"); w.writeheader(); w.writerows(recs)
print(len(recs), "records")
print(f"{'engine':14} {'version':28} {'date':10} {'model':8} {'corpus':8} {'MiB/s':>8} {'lo':>7} {'hi':>7} ids")
for r in recs:
    print(f"{r['engine']:14} {r['version'][:28]:28} {r['release_date']} {r['model']:8} {r['corpus']:8} {r['mibps_median'] or 0:8.1f} {r['mibps_lo'] or 0:7.1f} {r['mibps_hi'] or 0:7.1f} {r['ids_match']} {r.get('missing_reason','') or ''}"[:200])
try:
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
except ImportError:
    sys.exit(0)
models = sorted({r["model"] for r in recs}); corpora = ["english", "code", "chinese"]
fig, axs = plt.subplots(len(models), 3, figsize=(15.6, 3.8 * len(models)), squeeze=False)
libs = sorted({r["lib"] for r in recs}); col = dict(zip(libs, plt.cm.tab10.colors))
for i, m in enumerate(models):
    for j, c in enumerate(corpora):
        ax = axs[i][j]
        for lib in libs:
            pts = sorted([r for r in recs if r["lib"] == lib and r["model"] == m and r["corpus"] == c and r["mibps_median"]], key=lambda r: r["release_date"])
            if not pts: continue
            x = [datetime.fromisoformat(r["release_date"]) for r in pts]; y = [r["mibps_median"] for r in pts]
            ax.plot(x, y, "-", color=col[lib], label=lib, lw=1)
            for xx, yy, r in zip(x, y, pts): ax.scatter([xx], [yy], color=col[lib] if r["ids_match"] else "white", edgecolors=col[lib], zorder=3, s=22)
        ax.set_yscale("log"); ax.set_title(f"{m} / {c}", fontsize=10); ax.tick_params(axis="x", labelrotation=30); ax.grid(alpha=.3)
        if j == 0: ax.set_ylabel("MiB/s, 1 thread")
        if i == 0 and j == 0: ax.legend(fontsize=7)
fig.suptitle("Rust engines via tokbench: single-thread encode throughput by release date (DRAFT)", fontsize=11)
fig.tight_layout(); fig.savefig(f"{out}/history-rust-chart.png", dpi=130)
