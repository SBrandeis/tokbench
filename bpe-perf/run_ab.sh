#!/bin/sh
# HF Jobs A/B runner. Env: REVS="name=sha name=sha ..." (huggingface/tokenizers commits),
# MODELS, CORPORA (fixture names), ROUNDS (interleaved rounds), RUSTFLAGS_EXTRA.
set -e
apt-get update -qq >/dev/null && apt-get install -y -qq git curl build-essential >/dev/null 2>&1
curl -sSf https://sh.rustup.rs | sh -s -- -y -q --profile minimal >/dev/null 2>&1
. $HOME/.cargo/env
pip install -q huggingface_hub >/dev/null 2>&1
echo "== cpu"; grep -m1 "model name" /proc/cpuinfo; grep -m1 microcode /proc/cpuinfo; uname -r; hostname; cat /sys/fs/cgroup/cpu.max 2>/dev/null; nproc; grep -m1 flags /proc/cpuinfo | grep -o 'avx512f\|aes\|bmi2' | sort -u | tr '\n' ' '; echo
if [ -n "$PERF" ]; then apt-get install -y -qq linux-perf >/dev/null 2>&1; P=$(ls /usr/bin/perf* 2>/dev/null | head -1); echo "perf=$P"; $P stat -e cycles,instructions,branch-misses true 2>&1 | tail -8; fi
W=/work; mkdir -p $W/data && cd $W
git clone -q --filter=blob:none https://github.com/huggingface/tokenizers tkrepo
cd tkrepo; git fetch -q origin claude/amazing-newton-2687mj; cd ..
R=hf-internal-testing/tokenizers-test-data
for m in $MODELS; do hf download $R models/$m/tokenizer.json --repo-type dataset --local-dir $W/data >/dev/null; done
for c in $CORPORA; do hf download $R fixtures/$c.txt --repo-type dataset --local-dir $W/data >/dev/null; done
# REVS entries: name=sha or name=sha:K=V,K2=V (env knobs for that variant; same sha shares a build)
# REVS entries: name=sha[%flags][:K=V,...]; flags: '+'-joined tokens v3, native, pgo, heap, stdsort (same sha%flags shares a build)
flagsfor() { r=""; for t in $(echo "$1" | tr '+' ' '); do case $t in v3) r="$r -C target-cpu=x86-64-v3 -C target-feature=+aes";; native) r="$r -C target-cpu=native";; heap) r="$r --cfg tk_heap_hot";; stdsort) r="$r --cfg tk_std_sort";; cfg_*) r="$r --cfg tk_${t#cfg_}";; esac; done; echo "$r"; }
PD=""
for kv in $REVS; do
  n=${kv%%=*}; s=${kv#*=}; s=${s%%:*}; f=""; case $s in *%*) f=${s#*%}; s=${s%%%*};; esac
  b=$W/b_${s}_$f; [ -d $b ] && continue
  mkdir -p $b; cp -r /job/harness $b/harness
  git -C tkrepo worktree add -q --detach $b/tk $s 2>/dev/null || cp -r $(git -C tkrepo worktree list | awk -v s=$s '$0 ~ s {print $1; exit}')/. $b/tk
  RF="$RUSTFLAGS_EXTRA $(flagsfor $f)"
  case $f in *pgo*)
    [ -z "$PD" ] && { rustup component add llvm-tools-preview >/dev/null 2>&1; PD=$(ls $(rustc --print sysroot)/lib/rustlib/*/bin/llvm-profdata); }
    (cd $b/harness && RUSTFLAGS="$RF -Cprofile-generate=$b/pgo" cargo build -q --release 2>&1 | tail -30) || { echo "BUILD FAILED $s"; exit 1; }
    for m in $MODELS; do $b/harness/target/release/bpe-perf $W/data/models/$m/tokenizer.json $(for c in $CORPORA; do echo $W/data/fixtures/$c.txt; done) --reps 3 >/dev/null; done
    $PD merge -o $b/merged.profdata $b/pgo/*.profraw
    touch $b/harness/src/main.rs
    RF="$RF -Cprofile-use=$b/merged.profdata";;
  esac
  (cd $b/harness && RUSTFLAGS="$RF" cargo build -q --release 2>&1 | tail -30; test -x target/release/bpe-perf) || { echo "BUILD FAILED $s"; exit 1; }
done
echo "== results (MB/s median min max)" > /dev/null
: > $W/res.txt
for r in $(seq 1 ${ROUNDS:-3}); do
  for kv in $REVS; do
    n=${kv%%=*}; s=${kv#*=}; e=""; case $s in *:*) e=$(echo ${s#*:} | tr ',' ' ');; esac; s=${s%%:*}; f=""; case $s in *%*) f=${s#*%}; s=${s%%%*};; esac
    for m in $MODELS; do
      files=""; for c in $CORPORA; do files="$files $W/data/fixtures/$c.txt"; done
      env $e taskset -c ${PIN_CPU:-2} $W/b_${s}_$f/harness/target/release/bpe-perf $W/data/models/$m/tokenizer.json $files --reps ${REPS:-11} | sed "s/^/R$r $n /" >> $W/res.txt
    done
  done
done
python3 /job/summarize.py $W/res.txt
if [ -n "$PERF" ] && [ -n "$P" ]; then
  EV=${PERF_EVENTS:-cycles,instructions,branch-misses,L1-icache-load-misses,L1-dcache-load-misses,LLC-load-misses,dTLB-load-misses,iTLB-load-misses}
  for kv in $REVS; do
    n=${kv%%=*}; s=${kv#*=}; e=""; case $s in *:*) e=$(echo ${s#*:} | tr ',' ' ');; esac; s=${s%%:*}; f=""; case $s in *%*) f=${s#*%}; s=${s%%%*};; esac
    for m in $MODELS; do for c in ${PERF_CORPORA:-$CORPORA}; do
      echo "== perf $n $m $c"
      env $e $P stat -x, -e $EV $W/b_${s}_$f/harness/target/release/bpe-perf $W/data/models/$m/tokenizer.json $W/data/fixtures/$c.txt --reps ${REPS:-11} 2>&1 >/dev/null | awk -F, '{print "  " $3, $1}'
      [ -n "$TOPDOWN" ] && env $e $P stat --topdown $W/b_${s}_$f/harness/target/release/bpe-perf $W/data/models/$m/tokenizer.json $W/data/fixtures/$c.txt --reps ${REPS:-11} 2>&1 >/dev/null | grep -v "^$" | tail -6
    done; done
  done
fi
echo "== done"
