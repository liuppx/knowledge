#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

INSTANCE_ID="${1:-${WORKER_INSTANCE_ID:-1}}"
RUNTIME_SCRIPT="${PROJECT_DIR}/scripts/runtime.sh"
PYTHON_BIN="${WORKER_PYTHON_BIN:-}"
WORKER_NAME_PREFIX="${WORKER_NAME_PREFIX:-knowledge-worker}"
WORKER_NAME_OVERRIDE="${WORKER_NAME_OVERRIDE:-}"

if [[ -z "${PYTHON_BIN}" ]]; then
  [[ -x "${RUNTIME_SCRIPT}" ]] || { echo "runtime bootstrap script not found: ${RUNTIME_SCRIPT}" >&2; exit 1; }
  PYTHON_BIN="$(bash "${RUNTIME_SCRIPT}" path)"
elif [[ ! -x "${PYTHON_BIN}" ]]; then
  echo "worker python interpreter not found: ${PYTHON_BIN}" >&2
  exit 1
fi

export PYTHONUNBUFFERED="${PYTHONUNBUFFERED:-1}"
if [[ -n "${WORKER_NAME_OVERRIDE}" ]]; then
  export WORKER_NAME="${WORKER_NAME_OVERRIDE}"
else
  export WORKER_NAME="${WORKER_NAME_PREFIX}-${INSTANCE_ID}"
fi

cd "${PROJECT_DIR}"
exec "${PYTHON_BIN}" -m knowledge.workers.runner
