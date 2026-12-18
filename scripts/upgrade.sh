#!/usr/bin/env bash
set -euo pipefail

phase="${1:-}"
case "$phase" in
    prepare|copy-config|post-copy|finalize)
        # Knowledge keeps host configuration in .env and config/local.toml.
        # The deployer owns the release switch and the first-install path.
        exit 0
        ;;
    *)
        printf 'Usage: %s {prepare|copy-config|post-copy|finalize}\n' "$(basename "$0")" >&2
        exit 2
        ;;
esac
