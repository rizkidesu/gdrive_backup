#!/usr/bin/env bash
set -euo pipefail

CMD="${1:-daemon}"

load_schedule_from_settings() {
    local settings_file="${SETTINGS_FILE:-/config/settings.env}"
    local val=""
    if [ -f "$settings_file" ]; then
        val="$(grep -E '^CRON_SCHEDULE=' "$settings_file" | tail -n1 | cut -d= -f2- || true)"
        val="${val#\"}"
        val="${val%\"}"
        val="${val#\'}"
        val="${val%\'}"
    fi
    if [ -n "$val" ]; then
        printf '%s' "$val"
    else
        printf '%s' "${CRON_SCHEDULE:-0 1 * * *}"
    fi
}

case "$CMD" in
    --now|now|backup)
        shift || true
        exec /app/backup-projects.sh "$@"
        ;;
    --dry-run)
        shift || true
        exec /app/backup-projects.sh --dry-run "$@"
        ;;
    --help|help)
        exec /app/backup-projects.sh --help
        ;;
    daemon|cron)
        SCHEDULE="$(load_schedule_from_settings)"
        CRONTAB_FILE="/tmp/crontab"
        printf '%s /app/backup-projects.sh\n' "$SCHEDULE" > "$CRONTAB_FILE"
        /usr/bin/supercronic -no-reap -test "$CRONTAB_FILE"
        if [ "${RUN_ON_STARTUP:-false}" = "true" ]; then
            /app/backup-projects.sh
        fi
        if [ "${WEB_ENABLED:-true}" = "true" ]; then
            /usr/bin/supercronic -no-reap -inotify "$CRONTAB_FILE" &
            CRON_PID=$!
            python3 /app/web/server.py &
            WEB_PID=$!
            trap 'kill "$CRON_PID" "$WEB_PID" 2>/dev/null || true; wait "$CRON_PID" "$WEB_PID" 2>/dev/null || true' TERM INT
            while kill -0 "$CRON_PID" 2>/dev/null && kill -0 "$WEB_PID" 2>/dev/null; do
                sleep 1
            done
            kill "$CRON_PID" "$WEB_PID" 2>/dev/null || true
            wait "$CRON_PID" "$WEB_PID" 2>/dev/null || true
            exit 1
        fi
        exec /usr/bin/supercronic -inotify "$CRONTAB_FILE"
        ;;
    *)
        exec "$@"
        ;;
esac
