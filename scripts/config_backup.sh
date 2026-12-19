#!/usr/bin/env bash

set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
MODULE_DIR="$(realpath "${SCRIPT_DIR}/..")"
MODULE_BASENAME="$(basename "$MODULE_DIR")"

if [[ "$MODULE_BASENAME" =~ ^(.+)-v[^-]+-[[:alnum:]]{7}$ ]]; then
    MODULE_NAME="${BASH_REMATCH[1]}"
else
    MODULE_NAME="$MODULE_BASENAME"
fi
MODULE_NAME="${MODULE_NAME%-service}"

CONF_FILE="/data/${MODULE_NAME}/backup.conf"
PASSPHRASE_FILE="/data/${MODULE_NAME}/.passphrase-file"
CONFIG_FILE="${MODULE_DIR}/knowledge.toml"
NGINX_CONFIG_FILE="/etc/nginx/conf.d/knowledge.conf"
BACKUP_DIR="/opt/backup"
LOGFILE="/opt/logs/config-backup-${MODULE_NAME}.log"
BACKUP_CONF_FLAG="True"
BACKUP_CONF_PREFIX=""
BACKUP_CONF_SUFFIX=".conf.tar.gz.gpg"
TEMP_BACKUP_FILE=""

log() {
    printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOGFILE"
}

log_err() {
    printf '[%s] ERROR! %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOGFILE" >&2
}

cleanup() {
    if [[ -n "$TEMP_BACKUP_FILE" && -f "$TEMP_BACKUP_FILE" ]]; then
        rm -f -- "$TEMP_BACKUP_FILE"
    fi
}
trap cleanup EXIT

mkdir -p /opt/logs
touch "$LOGFILE"
log "config backup started for ${MODULE_BASENAME}"

if [[ ! -f "$CONF_FILE" ]]; then
    log_err "backup config not found: ${CONF_FILE}"
    exit 1
fi

# shellcheck source=/dev/null
source "$CONF_FILE"

BACKUP_CONF_FLAG="${BACKUP_CONF_FLAG:-True}"
BACKUP_CONF_PREFIX="${BACKUP_CONF_PREFIX:-}"
BACKUP_CONF_SUFFIX="${BACKUP_CONF_SUFFIX:-.conf.tar.gz.gpg}"

case "$BACKUP_CONF_FLAG" in
    True|False) ;;
    *)
        log_err "invalid BACKUP_CONF_FLAG: ${BACKUP_CONF_FLAG}; expected True or False"
        exit 1
        ;;
esac

if [[ "$BACKUP_CONF_FLAG" == "False" ]]; then
    log "config backup skipped: BACKUP_CONF_FLAG=False"
    exit 0
fi

if [[ -z "$BACKUP_CONF_SUFFIX" || "$BACKUP_CONF_PREFIX" == */* || "$BACKUP_CONF_SUFFIX" == */* ]]; then
    log_err "backup prefix and suffix must be filename components, and suffix must not be empty"
    exit 1
fi

if [[ ! -f "$CONFIG_FILE" ]]; then
    log_err "Knowledge configuration not found: ${CONFIG_FILE}"
    exit 1
fi

if [[ ! -s "$PASSPHRASE_FILE" ]]; then
    log_err "GPG passphrase file is missing or empty: ${PASSPHRASE_FILE}"
    exit 1
fi

if grep -Eq '^(REPLACE_WITH_RANDOM_PASSPHRASE|change-me-passphrase)$' "$PASSPHRASE_FILE"; then
    log_err "replace the template value in ${PASSPHRASE_FILE} with a generated secret"
    exit 1
fi

if ! command -v gpg >/dev/null 2>&1; then
    log_err "gpg command not found"
    exit 1
fi

mkdir -p "$BACKUP_DIR"
BACKUP_FILE="${BACKUP_DIR}/${BACKUP_CONF_PREFIX}${MODULE_BASENAME}${BACKUP_CONF_SUFFIX}"
if [[ -f "$BACKUP_FILE" ]]; then
    log "encrypted backup already exists, reuse: ${BACKUP_FILE}"
    exit 0
fi

TEMP_BACKUP_FILE="$(mktemp "${BACKUP_FILE}.tmp.XXXXXX")"
chmod 600 "$TEMP_BACKUP_FILE"
log "create encrypted configuration backup: ${BACKUP_FILE}"

if [[ -f "$NGINX_CONFIG_FILE" ]]; then
    tar -czf - -C "$MODULE_DIR" knowledge.toml -C "$(dirname "$NGINX_CONFIG_FILE")" "$(basename "$NGINX_CONFIG_FILE")" \
        | gpg --batch --yes --symmetric --cipher-algo AES256 --passphrase-file "$PASSPHRASE_FILE" -o "$TEMP_BACKUP_FILE"
else
    tar -czf - -C "$MODULE_DIR" knowledge.toml \
        | gpg --batch --yes --symmetric --cipher-algo AES256 --passphrase-file "$PASSPHRASE_FILE" -o "$TEMP_BACKUP_FILE"
fi

chmod 600 "$TEMP_BACKUP_FILE"
mv -f -- "$TEMP_BACKUP_FILE" "$BACKUP_FILE"
TEMP_BACKUP_FILE=""
log "config backup completed: ${BACKUP_FILE}"
