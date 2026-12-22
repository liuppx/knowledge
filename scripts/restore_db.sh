#!/usr/bin/env bash
# Restore a dump produced by scripts/backup_db.sh into the target database.
#
#   scripts/restore_db.sh backups/knowledge-20261001T120000Z.dump
#   RESTORE_VIA_COMPOSE=1 scripts/restore_db.sh backups/...dump
# The database URL is read from the root knowledge.toml.
#
# The restore REPLACES existing objects (--clean --if-exists). Stop the API and
# workers first. Afterwards run `alembic upgrade head` (or just start the API,
# which migrates on boot) and rebuild the Weaviate accelerator per KB with
# POST /api/v2/public/knowledge/{kbid}/units:reindex. See docs/operations/备份与恢复手册.md.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
DUMP_FILE="${1:?usage: restore_db.sh <dump-file>}"
[[ -f "${DUMP_FILE}" ]] || { echo "dump not found: ${DUMP_FILE}" >&2; exit 1; }
config_file="${ROOT_DIR}/knowledge.toml"

if [[ "${RESTORE_VIA_COMPOSE:-0}" != "1" ]]; then
  config_python="${KNOWLEDGE_PYTHON_BIN:-${ROOT_DIR}/.venv/bin/python}"
  [[ -x "$config_python" ]] || {
    echo "Knowledge runtime not found at $config_python. Start the service or set KNOWLEDGE_PYTHON_BIN before reading knowledge.toml." >&2
    exit 1
  }
  [[ -f "$config_file" ]] || { echo "Knowledge configuration not found: $config_file" >&2; exit 1; }
  DATABASE_URL="$("$config_python" -c 'import sys, tomllib
with open(sys.argv[1], "rb") as handle:
    print(tomllib.load(handle).get("application", {}).get("database_url", ""))' "$config_file")"
fi

if [[ "${RESTORE_CONFIRM:-}" != "yes" ]]; then
  echo "This will overwrite the target database. Re-run with RESTORE_CONFIRM=yes." >&2
  exit 2
fi

if [[ "${RESTORE_VIA_COMPOSE:-0}" == "1" ]]; then
  docker compose -f "${ROOT_DIR}/compose.yaml" exec -T postgres \
    pg_restore --clean --if-exists --no-owner --no-privileges -U knowledge -d knowledge < "${DUMP_FILE}"
else
  : "${DATABASE_URL:?database_url is missing from knowledge.toml}"
  pg_restore --clean --if-exists --no-owner --no-privileges --dbname="${DATABASE_URL}" "${DUMP_FILE}"
fi

echo "restore complete. Next: start the API (migrations run on boot) and reindex units per KB."
