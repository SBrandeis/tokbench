#!/usr/bin/env bash
# Runs inside a Job, from a tokbench checkout: binary size of the two A/B arms.
#
# 1. tokbench's binsize probe (profile `binsize`: opt-level z, panic=abort, stripped) linking the
#    pipeline engine with all its features, pinned to base then tip, over a no-engine baseline.
# 2. The tokenizers repo's own minsize probe (`make slim-size`), at base and tip, without and with
#    the `normalizers` feature: the first must not move, the second is where this change lands.
set -Eeuo pipefail
: "${TOKBENCH_AB_BASE:?}" "${TOKBENCH_AB_TIP:?}" "${TOKBENCH_AB_REPO:?}"

gz() { gzip -9 -c "$1" | wc -c; }
sizes() { local f="$1.stripped"; cp "$1" "$f"; strip "$f"; echo "$(stat -c %s "$f") $(gz "$f")"; }

cargo build -q --profile binsize -p tokbench-binsize --no-default-features
read -r base_raw base_gz < <(sizes target/binsize/tokbench-binsize)
echo "BINSIZE tokbench-binsize no engine: ${base_raw} B stripped, ${base_gz} B gzipped"
for arm in base tip; do
  rev=$([[ $arm == base ]] && echo "${TOKBENCH_AB_BASE}" || echo "${TOKBENCH_AB_TIP}")
  python3 hf-jobs/pin_pipeline.py pipeline "${rev}" --repo "${TOKBENCH_AB_REPO}"
  cargo build -q --profile binsize -p tokbench-binsize --no-default-features --features pipeline
  target/binsize/tokbench-binsize /nonexistent >/dev/null 2>&1 || true
  read -r raw z < <(sizes target/binsize/tokbench-binsize)
  echo "BINSIZE tokbench-binsize pipeline ${arm} ${rev:0:8}: ${raw} B stripped (+$((raw - base_raw))), ${z} B gzipped (+$((z - base_gz)))"
done

git clone -q "https://github.com/${TOKBENCH_AB_REPO}.git" /tmp/tokenizers
for arm in base tip; do
  rev=$([[ $arm == base ]] && echo "${TOKBENCH_AB_BASE}" || echo "${TOKBENCH_AB_TIP}")
  git -C /tmp/tokenizers fetch -q origin "${rev}" && git -C /tmp/tokenizers checkout -q --detach FETCH_HEAD
  for features in bpe,deserialize bpe,deserialize,normalizers \
                  bpe,unigram,wordpiece,wordlevel,deserialize,normalizers,unicode-scripts; do
    (cd /tmp/tokenizers/tokenizers && cargo build -q --profile minsize -p tk-serialize \
       --example binsize_pipeline --no-default-features --features "${features}")
    b=/tmp/tokenizers/tokenizers/target/minsize/examples/binsize_pipeline
    echo "BINSIZE tokenizers minsize ${arm} ${rev:0:8} [${features}]: $(stat -c %s "$b") B, $(gz "$b") B gzipped"
  done
done
