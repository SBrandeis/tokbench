#!/bin/sh
# HF Jobs A/B runner. Env: REVS="name=sha name=sha ..." (huggingface/tokenizers commits),
# MODELS, CORPORA (fixture names), ROUNDS (interleaved rounds), RUSTFLAGS_EXTRA.
set -e
apt-get update -qq >/dev/null && apt-get install -y -qq git curl build-essential >/dev/null 2>&1
curl -sSf https://sh.rustup.rs | sh -s -- -y -q --profile minimal >/dev/null 2>&1
. $HOME/.cargo/env
pip install -q huggingface_hub >/dev/null 2>&1
echo "== cpu"; grep -m1 "model name" /proc/cpuinfo; nproc; grep -m1 flags /proc/cpuinfo | grep -o 'avx512f\|aes\|bmi2' | sort -u | tr '\n' ' '; echo
W=/work; mkdir -p $W/data && cd $W
git clone -q --filter=blob:none https://github.com/sbrandeis/tokbench -b ${TB_BRANCH:-claude/amazing-newton-2687mj} tb
git clone -q --filter=blob:none https://github.com/huggingface/tokenizers tkrepo
cd tkrepo; git fetch -q origin ${TK_FETCH:-claude/amazing-newton-2687mj} || true; cd ..
R=hf-internal-testing/tokenizers-test-data
for m in $MODELS; do hf download $R models/$m/tokenizer.json --repo-type dataset --local-dir $W/data >/dev/null; done
for c in $CORPORA; do hf download $R fixtures/$c.txt --repo-type dataset --local-dir $W/data >/dev/null; done
for kv in $REVS; do
  n=${kv%%=*}; s=${kv#*=}
  rm -rf $W/b_$n; mkdir -p $W/b_$n; cp -r tb/bpe-perf/harness $W/b_$n/harness
  git -C tkrepo worktree add -q --detach $W/b_$n/tk $s
  (cd $W/b_$n/harness && RUSTFLAGS="$RUSTFLAGS_EXTRA" cargo build -q --release 2>&1 | tail -3)
done
echo "== results (MB/s median min max)"
for r in $(seq 1 ${ROUNDS:-3}); do
  for kv in $REVS; do
    n=${kv%%=*}
    for m in $MODELS; do
      files=""; for c in $CORPORA; do files="$files $W/data/fixtures/$c.txt"; done
      $W/b_$n/harness/target/release/bpe-perf $W/data/models/$m/tokenizer.json $files --reps ${REPS:-11} | sed "s/^/R$r $n /"
    done
  done
done
echo "== done"
