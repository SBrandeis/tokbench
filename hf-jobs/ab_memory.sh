#!/usr/bin/env bash
# Runs inside a Job, from a tokbench checkout: peak RSS and live heap of the two A/B arms.
set -Eeuo pipefail
: "${TOKBENCH_AB_BASE:?}" "${TOKBENCH_AB_TIP:?}" "${TOKBENCH_AB_REPO:?}" "${TOKBENCH_UV_VERSION:?}"
: "${TOKBENCH_CORPORA_REVISION:?}" "${TOKBENCH_MODELS:?}"
command -v uvx >/dev/null || curl -LsSf "https://astral.sh/uv/${TOKBENCH_UV_VERSION}/install.sh" \
  | env UV_INSTALL_DIR=/usr/local/bin sh
input_revision="${TOKBENCH_INPUT_REVISION:-$(python3 hf-jobs/resolve_input_revision.py)}"
echo "input revision: ${input_revision}"

python3 hf-jobs/pin_pipeline.py pipeline "${TOKBENCH_AB_TIP}" --repo "${TOKBENCH_AB_REPO}"
python3 hf-jobs/pin_pipeline.py pipeline-base "${TOKBENCH_AB_BASE}" --repo "${TOKBENCH_AB_REPO}"
make HF_TEST_REVISION="${input_revision}" CORPORA_REVISION="${TOKBENCH_CORPORA_REVISION}" \
  BENCH_MODELS="${TOKBENCH_MODELS//,/ }" fixtures models
cargo build --release -p tokbench --features pipeline,pipeline-base

IFS=',' read -r -a models <<< "${TOKBENCH_MODELS}"
IFS=',' read -r -a corpora <<< "${TOKBENCH_MEMORY_CORPORA:-english,chinese,japanese,korean,arabic,russian,agentic-swe}"
python3 hf-jobs/ab_memory.py --reps "${TOKBENCH_MEMORY_REPS:-3}" \
  --models "${models[@]}" --corpora "${corpora[@]}"
