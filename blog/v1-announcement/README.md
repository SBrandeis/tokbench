# Tokenizers v1 announcement: how the numbers were measured

Every throughput number in the tokenizers v1 announcement comes from `tokbench measure encode`, run unchanged on
Hugging Face Jobs (`cpu-performance`, AMD EPYC 7R13), one thread, against `tokenizers` 0.23.1 as the reference
(`--compare-to hf-tokenizers`, which also checks that every engine returns the same token ids). The scripts here only
build tokbench, run it and parse its JSON. None of them times anything.

Results are written to a Hugging Face bucket mounted at `/outputs`; use your own.

## Figure 1: throughput of each library's releases (`race/`)

One tokbench binary per library version, built from tokbench
[`76d9f254`](https://github.com/huggingface/tokbench/tree/76d9f254678d52fb7bd8765b7a3af9eb4b91699e).
`race/rust_orchestrate.py` changes only the engine's version pin in its `Cargo.toml` (and the version string the
adapter reports), then runs every binary 5 times in shuffled order, pinned to one core with `taskset`. Older releases
whose API differs from the current adapter use the adapters in `race/*.rs`:

- `pipeline_old_adapter.rs`: tokenizers 1.0.0-rc.2 to rc.4;
- `tokie_v2_adapter.rs`: tokie 0.2.x;
- `gigatoken_0.3.0_adapter.rs`: gigatoken 0.3.0.

fastokens up to 0.3.2 cannot read a `tokenizer.json` without `model.type`, so the gpt2 file gets `"type": "BPE"`
added to its model block; every engine reads that same file.

```sh
mkdir -p src && git archive 76d9f254 | gzip > src/tokbench-76d9f254.tar.gz   # from a huggingface/tokbench clone
hf buckets cp src/tokbench-76d9f254.tar.gz hf://buckets/<you>/<bucket>/rust/src/
hf buckets cp -r blog/v1-announcement/race/ hf://buckets/<you>/<bucket>/rust/scripts/
hf jobs run --flavor cpu-performance -v hf://buckets/<you>/<bucket>:/outputs -e MODE=full \
  rust:1.93.0-bookworm python3 /outputs/rust/scripts/rust_orchestrate.py
python3 blog/v1-announcement/race/rust_history.py <runs dir> <out dir> <job id>
```

`MODE=dry` runs gpt2 on English once, to check the setup first.

## Figure 3: speedup by language (`languages/`)

tokbench at this branch's parent commit (tokenizers 1.0.0-rc.6 from crates.io), 14 languages from
[`huggingface/tokbench-corpora`](https://huggingface.co/datasets/huggingface/tokbench-corpora) at `bafa2fb4`, 5
multilingual tokenizers, 7 process-level runs of `--reps 5` each; the figure shows the median over runs. `languages/measure.sh`
is the job script. `embeddinggemma-2` is not in tokbench's model list, so the script downloads its `tokenizer.json`
from `google/embeddinggemma-2` and checks its sha256.

```sh
git archive 5bad6cc | gzip > src.tar.gz   # the rc.6 tree
hf buckets cp src.tar.gz hf://buckets/<you>/<src-bucket>/inputs/src.tar.gz
hf jobs run --flavor cpu-performance \
  -v hf://buckets/<you>/<out-bucket>:/outputs -v hf://buckets/<you>/<src-bucket>:/src:ro \
  -e SRC_SHA256=$(sha256sum src.tar.gz | cut -d' ' -f1) -e INPUT_REV=d6602dc1b50ec5ebf37c4ba0787d5e166c538222 \
  -e CORPORA_REV=bafa2fb4795b3bff1ae0c883c9abcb016fdc5964 -e RUNS=7 -e REPS=5 -e OUT_PREFIX=multi \
  -e MODELS=llama-3,qwen2,deepseek-v4,embeddinggemma-2,gpt-oss \
  -e CORPORA=amharic,arabic,bengali,chinese,english,georgian,greek,hebrew,hindi,japanese,korean,russian,tamil,thai \
  -e SEED_REPO=google/embeddinggemma-2 -e SEED_REV=f9972ac22e696a105c482202646979e33e4b5a1e \
  -e SEED_SHA256=4d777ef5bdc1aa36227abdfb77c3e49e7b9c892d16e1b6bda41c393504828be4 \
  rust:1.93.0-bookworm bash -c "$(cat blog/v1-announcement/languages/measure.sh)"
```

The llama-3 column comes from the full tokbench run of the same tree (`hf-jobs/run.sh`): in the run above, llama-3's
0.23.1 baseline came out 22-28% slower than in that run while every other number matched, so the figure keeps the
smaller speedups.
