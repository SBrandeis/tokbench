#!/usr/bin/env bash
# A/B several tokenizers commits through the `tokenizers-main` engine on ONE machine.
#
#   scripts/ab.sh ROUNDS NAME=SHA[+feature,...] NAME=SHA[+feature,...] ...
#
# Meant for a quiet box (an HF Job), from a tokbench checkout with a `../tokenizers` clone
# next to it. Builds one driver binary per variant (the sha is checked out in ../tokenizers,
# `+features` are extra driver features, e.g. `+alloc-mimalloc`), then runs the variants
# interleaved -- round 1: A B C, round 2: B C A, ... -- each pinned to one core, so drift in
# the machine lands on every variant instead of on whichever ran last. Every run writes
# results/<variant>.r<round>.json; `scripts/ab_report.py` turns them into a comparison.
set -euo pipefail
ROUNDS=$1; shift
TK=../tokenizers
CORE=${AB_CORE:-2}
mkdir -p bin results
names=()
for spec in "$@"; do
  name=${spec%%=*}; rest=${spec#*=}; sha=${rest%%+*}; feats=""
  [[ $rest == *+* ]] && feats=${rest#*+}
  git -C $TK checkout -q --detach "$sha"
  echo "== build $name ($sha) features: tokenizers-main ${feats//,/ }"
  cargo build -q --release -p tokbench --features "tokenizers-main ${feats//,/ }"
  cp target/release/tokbench "bin/$name"
  names+=("$name")
done
n=${#names[@]}
for ((r = 0; r < ROUNDS; r++)); do
  for ((i = 0; i < n; i++)); do
    name=${names[$(((i + r) % n))]}
    echo "== round $r: $name"
    # Round 0 also runs the reference engine, so every variant is verified once; later rounds
    # time only the variant. The report also checks every round's id hash against the baseline.
    engines="--engine tokenizers-main"
    ((r == 0)) && engines="--engine hf-tokenizers $engines"
    taskset -c "$CORE" "bin/$name" $engines --reps "${AB_REPS:-5}" --no-memory \
      --out "results/$name.r$r.json" ${AB_ARGS:-} > "results/$name.r$r.log" 2>&1
  done
done
