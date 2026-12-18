#!/usr/bin/env bash
set -euo pipefail

phase="${1:-}"
current_dir="${2:-}"
target_dir="${3:-}"

usage() {
    printf 'Usage: %s {prepare|copy-config|post-copy|finalize} <current-dir> <target-dir>\n' "$(basename "$0")" >&2
    exit 2
}

[[ -n "$phase" && -n "$current_dir" && -n "$target_dir" ]] || usage
[[ -d "$current_dir" ]] || { printf 'Current release directory not found: %s\n' "$current_dir" >&2; exit 1; }
[[ -d "$target_dir" ]] || { printf 'Target release directory not found: %s\n' "$target_dir" >&2; exit 1; }

has_active_setting() {
    local file="$1" pattern="$2"
    [[ -f "$file" ]] && grep -Eq "$pattern" "$file"
}

has_configuration_source() {
    local release_dir="$1"
    local toml_pattern='^[[:space:]]*[A-Za-z_][A-Za-z0-9_-]*[[:space:]]*='

    has_active_setting "$release_dir/knowledge.toml" "$toml_pattern"
}

require_configuration_source() {
    local release_dir="$1"
    if ! has_configuration_source "$release_dir"; then
        printf 'No active Knowledge configuration found in %s. Create knowledge.toml from knowledge.toml.template before upgrading.\n' "$release_dir" >&2
        return 1
    fi
}

configuration_file_for_release() {
    local release_dir="$1"
    printf '%s/knowledge.toml\n' "$release_dir"
}

resolve_config_python() {
    local candidate pyenv_root python_version
    if command -v python3 >/dev/null 2>&1 && python3 -c 'import tomllib' >/dev/null 2>&1; then
        command -v python3
        return 0
    fi

    pyenv_root="${KNOWLEDGE_PYENV_ROOT:-${PYENV_ROOT:-/opt/deploy/.pyenv}}"
    python_version="${KNOWLEDGE_PYTHON_VERSION:-3.12.13}"
    candidate="${pyenv_root}/versions/${python_version}/bin/python"
    if [[ -x "$candidate" ]] && "$candidate" -c 'import tomllib' >/dev/null 2>&1; then
        printf '%s\n' "$candidate"
        return 0
    fi

    printf 'Python 3.11 or newer is required to validate knowledge.toml before stopping the current service.\n' >&2
    return 1
}

validate_configuration() {
    local release_dir="$1" config_file config_python validator settings_source
    config_file="$(configuration_file_for_release "$release_dir")"
    [[ -f "$config_file" ]] || {
        printf 'Knowledge TOML configuration not found: %s\n' "$config_file" >&2
        return 1
    }
    validator="$target_dir/scripts/validate_config.py"
    settings_source="$target_dir/knowledge/core/settings.py"
    [[ -f "$validator" && -f "$settings_source" ]] || {
        printf 'Target release is missing the configuration validator or Settings source.\n' >&2
        return 1
    }
    config_python="$(resolve_config_python)" || return 1
    "$config_python" "$validator" "$config_file" "$settings_source"
}

copy_preserving_mode() {
    local source="$1" destination="$2" temporary_file
    mkdir -p "$(dirname "$destination")"
    temporary_file="${destination}.upgrade-tmp.$$"
    cp -p -- "$source" "$temporary_file"
    mv -f -- "$temporary_file" "$destination"
}

copy_configuration() {
    local copied=0 source_file destination_file
    local toml_pattern='^[[:space:]]*[A-Za-z_][A-Za-z0-9_-]*[[:space:]]*='

    require_configuration_source "$current_dir"

    if has_active_setting "$current_dir/knowledge.toml" "$toml_pattern"; then
        source_file="$current_dir/knowledge.toml"
    else
        source_file=""
    fi

    if [[ -n "$source_file" ]]; then
        destination_file="$target_dir/knowledge.toml"
        copy_preserving_mode "$source_file" "$destination_file"
        printf 'Copied TOML host configuration from %s\n' "$source_file"
        copied=1
    fi

    [[ "$copied" -eq 1 ]]
}

case "$phase" in
    prepare)
        # Fail before the deployer stops the working service if its configuration
        # is missing, malformed, or contains settings removed from the target.
        require_configuration_source "$current_dir"
        validate_configuration "$current_dir"
        ;;
    post-copy|finalize)
        # Knowledge has no project-specific actions in these lifecycle phases.
        exit 0
        ;;
    copy-config)
        copy_configuration
        ;;
    *)
        usage
        ;;
esac
