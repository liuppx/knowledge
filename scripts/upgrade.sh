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
    local env_pattern='^[[:space:]]*(export[[:space:]]+)?[A-Za-z_][A-Za-z0-9_]*[[:space:]]*='
    local toml_pattern='^[[:space:]]*[A-Za-z_][A-Za-z0-9_-]*[[:space:]]*='

    has_active_setting "$release_dir/.env" "$env_pattern" ||
        has_active_setting "$release_dir/knowledge.toml" "$toml_pattern" ||
        has_active_setting "$release_dir/config/local.toml" "$toml_pattern" ||
        { [[ -n "${KNOWLEDGE_ENV_FILE:-}" ]] && has_active_setting "$KNOWLEDGE_ENV_FILE" "$env_pattern"; } ||
        { [[ -n "${KNOWLEDGE_CONFIG_FILE:-}" ]] && has_active_setting "$KNOWLEDGE_CONFIG_FILE" "$toml_pattern"; } ||
        { [[ -n "${KNOWLEDGE_CONFIG_DIR:-}" ]] && {
            has_active_setting "$KNOWLEDGE_CONFIG_DIR/knowledge.toml" "$toml_pattern" ||
            has_active_setting "$KNOWLEDGE_CONFIG_DIR/local.toml" "$toml_pattern"
        }; }
}

require_configuration_source() {
    local release_dir="$1"
    if ! has_configuration_source "$release_dir"; then
        printf 'No active Knowledge configuration found in %s. Create knowledge.toml from knowledge.toml.template before upgrading.\n' "$release_dir" >&2
        return 1
    fi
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
    local env_pattern='^[[:space:]]*(export[[:space:]]+)?[A-Za-z_][A-Za-z0-9_]*[[:space:]]*='
    local toml_pattern='^[[:space:]]*[A-Za-z_][A-Za-z0-9_-]*[[:space:]]*='

    require_configuration_source "$current_dir"

    if has_active_setting "$current_dir/.env" "$env_pattern"; then
        copy_preserving_mode "$current_dir/.env" "$target_dir/.env"
        printf 'Migrated .env from %s\n' "$current_dir"
        copied=1
    fi

    # Current releases use the root-level knowledge.toml. config/local.toml is
    # accepted as a legacy source so older packages keep host overrides.
    if has_active_setting "$current_dir/knowledge.toml" "$toml_pattern"; then
        source_file="$current_dir/knowledge.toml"
    elif has_active_setting "$current_dir/config/local.toml" "$toml_pattern"; then
        source_file="$current_dir/config/local.toml"
    else
        source_file=""
    fi

    if [[ -n "$source_file" ]]; then
        destination_file="$target_dir/knowledge.toml"
        copy_preserving_mode "$source_file" "$destination_file"
        printf 'Migrated TOML host configuration from %s\n' "$source_file"
        copied=1
    fi

    # An explicitly external configuration remains in place across releases.
    if [[ -n "${KNOWLEDGE_ENV_FILE:-}" && -f "$KNOWLEDGE_ENV_FILE" ]] ||
        [[ -n "${KNOWLEDGE_CONFIG_FILE:-}" && -f "$KNOWLEDGE_CONFIG_FILE" ]] ||
        [[ -n "${KNOWLEDGE_CONFIG_DIR:-}" && -d "$KNOWLEDGE_CONFIG_DIR" ]]; then
        copied=1
    fi

    [[ "$copied" -eq 1 ]]
}

case "$phase" in
    prepare)
        # Fail before the deployer stops the working service if its configuration
        # is missing or still consists only of a checked-in template.
        require_configuration_source "$current_dir"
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
