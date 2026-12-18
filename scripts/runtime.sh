#!/usr/bin/env bash
set -euo pipefail

# Build and select the Knowledge runtime without touching the host's system
# Python.  pyenv owns the interpreter, while each release owns its virtualenv.

command_name="${1:-path}"
root_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
pyenv_root="${KNOWLEDGE_PYENV_ROOT:-${PYENV_ROOT:-/opt/deploy/.pyenv}}"
python_version="${KNOWLEDGE_PYTHON_VERSION:-3.12.13}"
venv_dir="${KNOWLEDGE_VENV_DIR:-${root_dir}/.venv}"

runtime_error() {
  printf 'Knowledge runtime: %s\n' "$*" >&2
  exit 1
}

load_pyenv() {
  export PYENV_ROOT="$pyenv_root"
  if [[ -x "${PYENV_ROOT}/bin/pyenv" ]]; then
    export PATH="${PYENV_ROOT}/bin:${PATH}"
  fi

  command -v pyenv >/dev/null 2>&1 || runtime_error \
    "pyenv is required. Install it under ${PYENV_ROOT}, then install Python ${python_version}. The system Python is not modified."
  eval "$(pyenv init -)"
}

ensure_python_version() {
  pyenv versions --bare 2>/dev/null | grep -Fxq "$python_version" || runtime_error \
    "pyenv Python ${python_version} is missing. Install it with: PYENV_ROOT=${PYENV_ROOT} pyenv install ${python_version}"
}

venv_python_version() {
  "${venv_dir}/bin/python" -c 'import platform, sys; print(platform.python_version())' 2>/dev/null || true
}

venv_python_home() {
  awk -F ' = ' '$1 == "home" { print $2; exit }' "${venv_dir}/pyvenv.cfg" 2>/dev/null || true
}

ensure_venv() {
  load_pyenv
  ensure_python_version

  local base_python
  base_python="$(pyenv prefix "$python_version")/bin/python"
  [[ -x "$base_python" ]] || runtime_error "pyenv interpreter is not executable: ${base_python}"

  if [[ -x "${venv_dir}/bin/python" ]]; then
    local expected_home actual_home actual_version
    expected_home="$(dirname "$base_python")"
    actual_home="$(venv_python_home)"
    actual_version="$(venv_python_version)"
    if [[ "$actual_version" != "$python_version" || "$actual_home" != "$expected_home" ]]; then
      printf 'Knowledge runtime: replacing virtualenv with pyenv Python %s (was version=%s home=%s)\n' \
        "$python_version" "$actual_version" "$actual_home" >&2
      rm -rf "$venv_dir"
    fi
  fi

  if [[ ! -x "${venv_dir}/bin/python" ]]; then
    mkdir -p "$(dirname "$venv_dir")"
    "$base_python" -m venv "$venv_dir"
  fi

  [[ -x "${venv_dir}/bin/python" ]] || runtime_error "failed to create virtualenv: ${venv_dir}"

  if command -v uv >/dev/null 2>&1; then
    (
      cd "$root_dir"
      UV_PROJECT_ENVIRONMENT="$venv_dir" uv sync --locked --no-dev --no-install-project \
        --python "${venv_dir}/bin/python"
    )
  else
    "${venv_dir}/bin/python" -m pip install --disable-pip-version-check \
      --requirement "${root_dir}/requirements.txt"
  fi

  (cd "$root_dir" && "${venv_dir}/bin/python" -c 'import knowledge, uvicorn') || runtime_error \
    "runtime dependency verification failed in ${venv_dir}"
}

case "$command_name" in
  ensure)
    ensure_venv
    printf '%s\n' "$venv_dir"
    ;;
  path)
    ensure_venv >/dev/null
    printf '%s\n' "${venv_dir}/bin/python"
    ;;
  version)
    load_pyenv
    ensure_python_version
    pyenv version-name
    ;;
  *)
    printf 'Usage: %s {ensure|path|version}\n' "$(basename "$0")" >&2
    exit 2
    ;;
esac
