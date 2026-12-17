#!/usr/bin/env bash
set -euo pipefail

DRY_RUN=false
LOCK_FILE="/tmp/backup-projects.lock"
SETTINGS_FILE="${SETTINGS_FILE:-/config/settings.env}"
STATUS_FILE="${STATUS_FILE:-/config/last-status.json}"
LOG_FILE="${LOG_FILE:-/config/last-backup.log}"
LOG_READY=false
STARTED_AT="$(date '+%Y-%m-%d %H:%M:%S')"

usage() {
    cat <<'EOF'
Usage: backup-projects.sh [--dry-run] [--help]

Compresses all folders in PROJECTS_DIR into a single .tar.gz archive,
streams it to a temporary file on RCLONE_REMOTE first, verifies exact byte
size, and only then replaces the previous archive (without piling up).

Environment variables:
  PROJECTS_DIR            Directory containing mounted project folders (default: /projects)
  RCLONE_REMOTE           rclone destination remote:path (required)
  ARCHIVE_NAME            Target archive filename (default: projects-backup.tar.gz)
  RCLONE_CONFIG           Path to rclone.conf (default: /config/rclone.conf)
  RCLONE_DRIVE_USE_TRASH  Move replaced Google Drive files to Trash (default: false)
  EXCLUDE_PATTERNS        Comma-separated tar --exclude patterns (optional)
  CLEAN_STALE_UPLOADS     Remove leftover .uploading-*.tar.gz >24h (default: true)
  GZIP_LEVEL              gzip compression level 1..9 (default: 1, lowest CPU)
  BWLIMIT                 Upload speed cap, e.g. 10M, 5M, or off (default: 10M)
  RCLONE_BUFFER_SIZE      rclone stream buffer (default: 8M)
  RCLONE_DRIVE_CHUNK_SIZE Google Drive upload chunk size (default: 16M)
EOF
}

log() {
    local line
    line="$(printf '[%s] %s' "$(date '+%Y-%m-%d %H:%M:%S')" "$*")"
    printf '%s\n' "$line"
    if [ "$LOG_READY" = "true" ]; then
        printf '%s\n' "$line" >> "$LOG_FILE" 2>/dev/null || true
    fi
}

fail() {
    log "ERROR: $*" >&2
    LAST_ERROR="$*"
    exit 1
}

json_escape() {
    local s="$1"
    s="${s//\\/\\\\}"
    s="${s//\"/\\\"}"
    s="${s//$'\n'/ }"
    s="${s//$'\r'/ }"
    printf '%s' "$s"
}

write_status() {
    local state="$1"
    local message="$2"
    local bytes="${3:-0}"
    local finished_at=""
    if [ "$state" != "running" ]; then
        finished_at="$(date '+%Y-%m-%d %H:%M:%S')"
    fi
    if [ ! -w "$(dirname "$STATUS_FILE")" ]; then
        return 0
    fi
    local tmp_status="${STATUS_FILE}.tmp.$$"
    local mode_val="live"
    [ "$DRY_RUN" = "true" ] && mode_val="dry-run"
    cat > "$tmp_status" <<EOF
{
  "state": "$(json_escape "$state")",
  "mode": "${mode_val}",
  "started_at": "$(json_escape "$STARTED_AT")",
  "finished_at": "$(json_escape "$finished_at")",
  "remote": "$(json_escape "${REMOTE_FINAL:-${RCLONE_REMOTE:-}}")",
  "archive_name": "$(json_escape "${ARCHIVE_NAME:-}")",
  "bytes": ${bytes:-0},
  "folders": "$(json_escape "${FOLDER_LIST_STR:-}")",
  "message": "$(json_escape "$message")"
}
EOF
    mv -f "$tmp_status" "$STATUS_FILE" 2>/dev/null || rm -f "$tmp_status"
}

load_settings_file() {
    if [ "${IGNORE_SETTINGS_FILE:-false}" = "true" ] || [ ! -f "$SETTINGS_FILE" ]; then
        return 0
    fi
    while IFS= read -r raw_line || [ -n "$raw_line" ]; do
        [[ -z "$raw_line" || "$raw_line" == \#* ]] && continue
        local key="${raw_line%%=*}"
        local val="${raw_line#*=}"
        val="${val#\"}"
        val="${val%\"}"
        val="${val#\'}"
        val="${val%\'}"
        case "$key" in
            RCLONE_REMOTE|ARCHIVE_NAME|CRON_SCHEDULE|BWLIMIT|GZIP_LEVEL|EXCLUDE_PATTERNS|RCLONE_DRIVE_USE_TRASH)
                export "$key=$val"
                ;;
        esac
    done < "$SETTINGS_FILE"
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --dry-run)
            DRY_RUN=true
            shift
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        *)
            fail "Unknown argument: $1"
            ;;
    esac
done

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
    fail "Another backup process is already running (lock: $LOCK_FILE)."
fi

if [ -w "$(dirname "$LOG_FILE")" ]; then
    : > "$LOG_FILE" 2>/dev/null || true
    LOG_READY=true
fi

LAST_ERROR=""
FOLDER_LIST_STR=""
REMOTE_FINAL=""
load_settings_file

PROJECTS_DIR="${PROJECTS_DIR:-/projects}"
RCLONE_REMOTE="${RCLONE_REMOTE:-}"
RCLONE_REMOTE="${RCLONE_REMOTE%/}"
ARCHIVE_NAME="${ARCHIVE_NAME:-projects-backup.tar.gz}"
RCLONE_CONFIG="${RCLONE_CONFIG:-/config/rclone.conf}"
EXCLUDE_PATTERNS="${EXCLUDE_PATTERNS:-}"
CLEAN_STALE_UPLOADS="${CLEAN_STALE_UPLOADS:-true}"
GZIP_LEVEL="${GZIP_LEVEL:-1}"
BWLIMIT="${BWLIMIT:-10M}"
export RCLONE_DRIVE_USE_TRASH="${RCLONE_DRIVE_USE_TRASH:-false}"
export RCLONE_BUFFER_SIZE="${RCLONE_BUFFER_SIZE:-8M}"
export RCLONE_DRIVE_CHUNK_SIZE="${RCLONE_DRIVE_CHUNK_SIZE:-16M}"

if ! [[ "$GZIP_LEVEL" =~ ^[1-9]$ ]]; then
    fail "GZIP_LEVEL must be an integer between 1 and 9: $GZIP_LEVEL"
fi

if [ -z "$RCLONE_REMOTE" ]; then
    fail "Required environment variable RCLONE_REMOTE is not set."
fi

if [ -z "$ARCHIVE_NAME" ] || [[ "$ARCHIVE_NAME" == *"/"* ]]; then
    fail "ARCHIVE_NAME must be a non-empty filename without '/': $ARCHIVE_NAME"
fi

if [ "$DRY_RUN" = "false" ] && [ ! -f "$RCLONE_CONFIG" ]; then
    fail "rclone config not found at $RCLONE_CONFIG (mount /config directory, not a single file)."
fi

if [ ! -d "$PROJECTS_DIR" ]; then
    fail "PROJECTS_DIR does not exist: $PROJECTS_DIR"
fi

shopt -s nullglob
ENTRIES=("$PROJECTS_DIR"/*)
shopt -u nullglob

if [ "${#ENTRIES[@]}" -eq 0 ]; then
    fail "No project folders found in $PROJECTS_DIR."
fi

if [ -z "$(find "$PROJECTS_DIR" -mindepth 2 -print -quit 2>/dev/null || true)" ]; then
    fail "All mounted folders in $PROJECTS_DIR are empty; aborting to protect existing backup."
fi

FOLDER_NAMES=()
for entry in "${ENTRIES[@]}"; do
    FOLDER_NAMES+=("$(basename "$entry")")
done
FOLDER_LIST_STR="${FOLDER_NAMES[*]}"
write_status "running" "Backup sedang berjalan..." 0

WC_PID=""
FIFO_PATH=""
BYTE_COUNT_FILE=""
UPLOAD_STARTED=false
UPLOAD_COMMITTED=false

cleanup() {
    local rc=$?
    if [ -n "$WC_PID" ] && kill -0 "$WC_PID" 2>/dev/null; then
        kill "$WC_PID" 2>/dev/null || true
        wait "$WC_PID" 2>/dev/null || true
    fi
    [ -n "$FIFO_PATH" ] && rm -f "$FIFO_PATH"
    [ -n "$BYTE_COUNT_FILE" ] && rm -f "$BYTE_COUNT_FILE"
    if [ "$UPLOAD_STARTED" = "true" ] && [ "$UPLOAD_COMMITTED" != "true" ]; then
        log "Upload did not complete cleanly; removing temporary remote file ${REMOTE_TMP} (existing backup untouched)..."
        rclone deletefile "$REMOTE_TMP" >/dev/null 2>&1 || true
    fi
    if [ "$rc" -ne 0 ] && [ "$UPLOAD_COMMITTED" != "true" ]; then
        write_status "failed" "${LAST_ERROR:-Proses backup gagal (kode ${rc}).}" 0
    fi
}
trap cleanup EXIT INT TERM

TAR_EXCLUDES=()
if [ -n "$EXCLUDE_PATTERNS" ]; then
    IFS=',' read -r -a RAW_EXCLUDES <<< "$EXCLUDE_PATTERNS"
    for pat in "${RAW_EXCLUDES[@]}"; do
        pat="${pat#"${pat%%[![:space:]]*}"}"
        pat="${pat%"${pat##*[![:space:]]}"}"
        [ -n "$pat" ] && TAR_EXCLUDES+=("--exclude=$pat")
    done
fi

LOW_PRIO_CMD=()
if command -v ionice >/dev/null 2>&1 && ionice -c 2 -n 7 true >/dev/null 2>&1; then
    LOW_PRIO_CMD+=(ionice -c 2 -n 7)
fi
if command -v nice >/dev/null 2>&1 && nice -n 19 true >/dev/null 2>&1; then
    LOW_PRIO_CMD+=(nice -n 19)
fi

RCLONE_STREAM_ARGS=(--transfers 1 --checkers 1)
if [ -n "$BWLIMIT" ] && [ "$BWLIMIT" != "0" ] && [ "$BWLIMIT" != "off" ]; then
    RCLONE_STREAM_ARGS+=(--bwlimit "$BWLIMIT")
fi

stream_tar() {
    local ps=() tar_rc=0 gzip_rc=0
    set +e
    ${LOW_PRIO_CMD[@]+"${LOW_PRIO_CMD[@]}"} tar --warning=no-file-changed \
        ${TAR_EXCLUDES[@]+"${TAR_EXCLUDES[@]}"} \
        -cf - -C "$PROJECTS_DIR" "${FOLDER_NAMES[@]}" \
        | ${LOW_PRIO_CMD[@]+"${LOW_PRIO_CMD[@]}"} gzip -"${GZIP_LEVEL}" -c
    ps=("${PIPESTATUS[@]}")
    set -e
    tar_rc=${ps[0]:-0}
    gzip_rc=${ps[1]:-0}
    if [ "$gzip_rc" -ne 0 ]; then
        return "$gzip_rc"
    fi
    # GNU tar exits 1 when live files change while reading; >=2 is a fatal error.
    if [ "$tar_rc" -ge 2 ]; then
        return "$tar_rc"
    fi
    return 0
}

log "Target folders (${#FOLDER_NAMES[@]}): ${FOLDER_NAMES[*]}"
log "Low-load mode: prio='${LOW_PRIO_CMD[*]:-default}' gzip=-${GZIP_LEVEL} bwlimit=${BWLIMIT} buffer=${RCLONE_BUFFER_SIZE}"

if [ "$DRY_RUN" = "true" ]; then
    DRY_BYTES="$(stream_tar | wc -c | tr -d '[:space:]')"
    log "DRY-RUN: compressed stream size is ${DRY_BYTES} bytes. Skipping upload to ${RCLONE_REMOTE}/${ARCHIVE_NAME}."
    UPLOAD_COMMITTED=true
    write_status "success" "Simulasi backup selesai (${DRY_BYTES} byte)." "$DRY_BYTES"
    exit 0
fi

STAMP="$(date +%Y%m%d_%H%M%S)"
BASE_NAME="${ARCHIVE_NAME%.tar.gz}"
TEMP_NAME="${BASE_NAME}.uploading-${STAMP}.tar.gz"
REMOTE_TMP="${RCLONE_REMOTE}/${TEMP_NAME}"
REMOTE_FINAL="${RCLONE_REMOTE}/${ARCHIVE_NAME}"

BYTE_COUNT_FILE="$(mktemp /tmp/backup-bytes.XXXXXX)"
FIFO_PATH="$(mktemp -u /tmp/backup-fifo.XXXXXX)"
mkfifo -m 600 "$FIFO_PATH"

log "Phase 1/3: Streaming compressed archive directly to temporary remote ${REMOTE_TMP}..."
UPLOAD_STARTED=true
wc -c < "$FIFO_PATH" > "$BYTE_COUNT_FILE" &
WC_PID=$!

stream_tar | tee "$FIFO_PATH" | ${LOW_PRIO_CMD[@]+"${LOW_PRIO_CMD[@]}"} rclone rcat "${RCLONE_STREAM_ARGS[@]}" "$REMOTE_TMP"
wait "$WC_PID"
WC_PID=""

LOCAL_BYTES="$(tr -d '[:space:]' < "$BYTE_COUNT_FILE")"
if [ -z "$LOCAL_BYTES" ] || [ "$LOCAL_BYTES" -le 45 ]; then
    fail "Streamed archive size is invalid (${LOCAL_BYTES:-0} bytes)."
fi

log "Phase 2/3: Verifying uploaded temporary file size (expected ${LOCAL_BYTES} bytes)..."
REMOTE_BYTES="$(rclone lsf --format "s" "$REMOTE_TMP" | head -n1 | tr -d '[:space:]')"
if [ -z "$REMOTE_BYTES" ] || [ "$REMOTE_BYTES" -ne "$LOCAL_BYTES" ]; then
    fail "Remote size mismatch on ${REMOTE_TMP}: remote=${REMOTE_BYTES:-missing}, local=${LOCAL_BYTES}."
fi

log "Phase 3/3: Verification passed (${REMOTE_BYTES} bytes). Replacing ${REMOTE_FINAL}..."
rclone moveto "$REMOTE_TMP" "$REMOTE_FINAL"

FINAL_BYTES="$(rclone lsf --format "s" "$REMOTE_FINAL" | head -n1 | tr -d '[:space:]')"
if [ -z "$FINAL_BYTES" ] || [ "$FINAL_BYTES" -ne "$LOCAL_BYTES" ]; then
    fail "Post-move verification failed on ${REMOTE_FINAL}: remote=${FINAL_BYTES:-missing}, expected=${LOCAL_BYTES}."
fi
UPLOAD_COMMITTED=true

if [ "$CLEAN_STALE_UPLOADS" = "true" ]; then
    rclone delete "$RCLONE_REMOTE" --include "${BASE_NAME}.uploading-*.tar.gz" --min-age 24h >/dev/null 2>&1 || true
fi

log "Backup completed successfully: ${REMOTE_FINAL} (${FINAL_BYTES} bytes)"
write_status "success" "Backup selesai dan terverifikasi (${FINAL_BYTES} byte)." "$FINAL_BYTES"
