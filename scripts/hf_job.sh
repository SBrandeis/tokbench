#!/usr/bin/env bash
# Before/after benchmark of the reference engine, for HF Jobs.
#
# Builds the Rust-engine matrix twice on the SAME machine -- once at BASE_REF
# (hf-tokenizers 0.23.1) and once at HEAD_REF (hf-tokenizers 1.0.0) -- runs
# both, and prints the comparison plus a compact per-cell CSV to the job log.
# Both builds happen before either run so the runs are back to back, and the
# engines that did not change between refs give the run-to-run noise floor.
#
# Usage (inside a rust image):  bash scripts/hf_job.sh
set -euo pipefail

# A login shell resets PATH; the rust image keeps cargo here.
export PATH="/usr/local/cargo/bin:$PATH"
command -v cargo >/dev/null || { echo "cargo not found" >&2; exit 1; }

REPO=${REPO:-https://github.com/SBrandeis/tokbench}
BASE_REF=${BASE_REF:-fa209cc}
HEAD_REF=${HEAD_REF:-claude/kind-brown-wgdg56}
REPS=${REPS:-5}
ENGINES=(hf-tokenizers pipeline kitoken fastokens tokie tiktoken rust-gems-bpe wordchipper)
W=/work
mkdir -p "$W" && cd "$W"

echo "== machine"
nproc; lscpu | grep -E 'Model name|^CPU\(s\)|Thread|L2|L3' || true; free -g || true

command -v python3 >/dev/null || { apt-get update -qq && apt-get install -y -qq python3 >/dev/null; }

git clone -q "$REPO" head && git -C head checkout -q "$HEAD_REF"
git clone -q "$REPO" base && git -C base checkout -q "$BASE_REF"

echo "== data"
cd "$W/head"
B=https://huggingface.co/datasets/hf-internal-testing/tokenizers-test-data/resolve/main
mkdir -p data/fixtures data/models
for f in $(curl -sf "https://huggingface.co/api/datasets/hf-internal-testing/tokenizers-test-data/tree/main/fixtures?recursive=1" \
           | python3 -c "import json,sys;[print(x['path']) for x in json.load(sys.stdin) if x['path'].endswith('.txt')]"); do
  curl -sfL "$B/$f" -o "data/fixtures/$(basename "$f")"
done
get() { mkdir -p "data/models/$1"; curl -sfL "$2" -o "data/models/$1/tokenizer.json"; }
for m in gpt2 llama-3 deepseek-v4; do get "$m" "$B/models/$m/tokenizer.json"; done
get llama-2 "$B/fixtures/models/llama-2-7b-chat-hf.json"
get albert https://huggingface.co/albert/albert-base-v2/resolve/main/tokenizer.json
get bert-wiki https://huggingface.co/google-bert/bert-base-uncased/resolve/main/tokenizer.json
get mistral-nemo https://huggingface.co/mistralai/Mistral-Nemo-Instruct-2407/resolve/main/tokenizer.json
python3 scripts/make_artifacts.py data/models
ln -s "$W/head/data" "$W/base/data"
echo "$(ls data/fixtures | wc -l) corpora, $(ls data/models | wc -l) models"

echo "== build"
for d in base head; do
  cd "$W/$d"
  time cargo build -q --release -p tokbench --features rust-engines
done
cd "$W"

EARGS=(); for e in "${ENGINES[@]}"; do EARGS+=(--engine "$e"); done
run() {  # $1 = checkout, $2 = output
  ( cd "$W/$1" && ./target/release/tokbench --reps "$REPS" "${EARGS[@]}" --out "$2" 2>&1 \
      | grep -E 'differ|PANIC|eta|wrote' || true )
}
echo "== run 0.23.1"; run base "$W/results_0.23.1.json"
echo "== run 1.0.0";  run head "$W/results_1.0.0.json"

echo "== compare"
python3 "$W/head/scripts/compare_runs.py" "$W/results_0.23.1.json" "$W/results_1.0.0.json"

echo "== csv"
python3 - "$W/results_0.23.1.json" "$W/results_1.0.0.json" <<'PY'
import json, sys
print("ver,model,corpus,engine,mbps,verified,ids_hash,load_ms,heap_encode_mb")
for p, v in zip(sys.argv[1:], ("0.23.1", "1.0.0")):
    for run in json.load(open(p))["runs"]:
        m = run["dataset_metadata"]
        for r in run["results"]:
            if r.get("mbps"):
                print(f'{v},{m["model"]},{m["corpus"]},{r["tokenizer_name"]},{r["mbps"]:.2f},'
                      f'{int(bool(r.get("verified")))},{r.get("ids_hash","")},{r.get("load_ms",0):.1f},'
                      f'{r.get("heap_encode_mb") or 0:.1f}')
PY
echo "== done"
