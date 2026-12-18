#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmp_dir="$(mktemp -d "${TMPDIR:-/tmp}/knowledge-runtime-test.XXXXXX")"
trap 'rm -rf "$tmp_dir"' EXIT HUP INT TERM

if PATH=/usr/bin:/bin KNOWLEDGE_PYENV_ROOT="$tmp_dir/missing-pyenv" \
  KNOWLEDGE_VENV_DIR="$tmp_dir/venv" bash "$script_dir/runtime.sh" path \
  >"$tmp_dir/stdout" 2>"$tmp_dir/stderr"; then
  echo 'runtime unexpectedly succeeded without pyenv' >&2
  exit 1
fi

grep -q 'pyenv is required' "$tmp_dir/stderr"
[[ ! -e "$tmp_dir/venv" ]]
[[ ! -s "$tmp_dir/stdout" ]]

printf '%s\n' 'runtime isolation tests passed'
