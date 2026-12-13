# bpe-perf

A/B harness for the tokenizers 1.0 BPE encode path, using tokbench's protocol (10 KiB
documents, warm slice + disjoint timed slices, single thread, `encode_into`, FNV id hash).

- `harness/` builds against `tk/` (a checkout or symlink of huggingface/tokenizers).
- `run_ab.sh` is the HF Jobs entry point: builds several tokenizers revisions and runs them
  interleaved, so drift on the host hits every revision equally.
