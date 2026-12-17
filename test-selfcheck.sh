#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "1. Preparing clean local test directories..."
rm -rf ./test-data/remote-drive/backup-server ./test-data/extract-check \
    ./config/rclone/settings.env ./config/rclone/last-status.json ./config/rclone/last-backup.log
mkdir -p ./config/rclone \
    ./test-data/projects/projek-x \
    ./test-data/projects/projek-y \
    ./test-data/projects/projek-z \
    ./test-data/remote-drive/backup-server \
    ./test-data/extract-check

echo "2. Checking Bash syntax..."
bash -n backup-projects.sh entrypoint.sh test-selfcheck.sh

echo "3. Validating compose.yaml..."
docker compose config --quiet

echo "4. Building Docker image..."
docker compose build

echo "5. Testing supercronic schedule syntax & ionice availability inside container..."
docker compose run --rm --no-deps backup sh -c 'which ionice >/dev/null && echo "0 1 * * * /app/backup-projects.sh" > /tmp/c && /usr/bin/supercronic -no-reap -test /tmp/c'

echo "6. Ensuring local-gdrive remote exists in ./config/rclone/rclone.conf..."
if [ ! -f ./config/rclone/rclone.conf ] || ! grep -q '^\[local-gdrive\]' ./config/rclone/rclone.conf; then
    docker compose run --rm --no-deps backup rclone config create local-gdrive local >/dev/null
fi

echo "7. Test 1: Initial backup of 3 folders (projek-x, projek-y, projek-z) -> 1 archive..."
printf 'x-v1\n' > ./test-data/projects/projek-x/app.txt
printf 'y-v1\n' > ./test-data/projects/projek-y/service.txt
printf 'z-v1\n' > ./test-data/projects/projek-z/config.txt

docker compose run --rm -e RCLONE_REMOTE=local-gdrive:/remote-drive/backup-server backup --now

COUNT_1="$(find ./test-data/remote-drive/backup-server -type f | wc -l)"
[ "$COUNT_1" -eq 1 ] || { echo "ERROR: Expected 1 file after Test 1, found $COUNT_1" >&2; exit 1; }
[ -f ./test-data/remote-drive/backup-server/projects-backup.tar.gz ] || { echo "ERROR: Missing projects-backup.tar.gz" >&2; exit 1; }

tar -xzf ./test-data/remote-drive/backup-server/projects-backup.tar.gz -C ./test-data/extract-check
grep -qx 'x-v1' ./test-data/extract-check/projek-x/app.txt
grep -qx 'y-v1' ./test-data/extract-check/projek-y/service.txt
grep -qx 'z-v1' ./test-data/extract-check/projek-z/config.txt

echo "8. Test 2: Second backup -> upload temp first, verify, then overwrite (no piling up)..."
printf 'x-v2\n' > ./test-data/projects/projek-x/app.txt
printf 'y-v2\n' > ./test-data/projects/projek-y/service.txt
printf 'z-v2\n' > ./test-data/projects/projek-z/config.txt

docker compose run --rm -e RCLONE_REMOTE=local-gdrive:/remote-drive/backup-server backup --now

COUNT_2="$(find ./test-data/remote-drive/backup-server -type f | wc -l)"
[ "$COUNT_2" -eq 1 ] || { echo "ERROR: Expected 1 file after Test 2 (no piling up), found $COUNT_2" >&2; exit 1; }
ls -1 ./test-data/remote-drive/backup-server

rm -rf ./test-data/extract-check/*
tar -xzf ./test-data/remote-drive/backup-server/projects-backup.tar.gz -C ./test-data/extract-check
grep -qx 'x-v2' ./test-data/extract-check/projek-x/app.txt
grep -qx 'y-v2' ./test-data/extract-check/projek-y/service.txt
grep -qx 'z-v2' ./test-data/extract-check/projek-z/config.txt

echo "9. Test 3: Failed backup protection -> previous v2 archive stays intact..."
if docker compose run --rm -e PROJECTS_DIR=/nonexistent-dir backup --now; then
    echo "ERROR: Expected failure when PROJECTS_DIR is missing!" >&2
    exit 1
fi

COUNT_3="$(find ./test-data/remote-drive/backup-server -type f | wc -l)"
[ "$COUNT_3" -eq 1 ] || { echo "ERROR: Expected 1 file after failed run, found $COUNT_3" >&2; exit 1; }

rm -rf ./test-data/extract-check/*
tar -xzf ./test-data/remote-drive/backup-server/projects-backup.tar.gz -C ./test-data/extract-check
grep -qx 'x-v2' ./test-data/extract-check/projek-x/app.txt
grep -qx 'y-v2' ./test-data/extract-check/projek-y/service.txt
grep -qx 'z-v2' ./test-data/extract-check/projek-z/config.txt

rm -rf ./test-data/extract-check

echo "10. Test 4 & 5: Verifying cgroup resource limits and Web Panel / OAuth bridge API..."
GOOGLE_CLIENT_ID="111222333-envtest.apps.googleusercontent.com" GOOGLE_CLIENT_SECRET="env-secret-test" docker compose up -d backup
CID="$(docker compose ps -q backup)"
LIMITS="$(docker inspect -f '{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}} {{.HostConfig.CpuShares}}' "$CID")"
echo "Container limits (Memory NanoCpus CpuShares): $LIMITS"
[ "$LIMITS" = "268435456 500000000 128" ] || { docker compose down; echo "ERROR: Unexpected resource limits: $LIMITS" >&2; exit 1; }

python3 - <<'PY'
import http.cookiejar, json, time, urllib.error, urllib.request

cj = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
base = "http://127.0.0.1:8085"

for _ in range(30):
    try:
        with opener.open(base + "/api/auth-status", timeout=2) as r:
            if r.status == 200:
                break
    except Exception:
        time.sleep(0.5)
else:
    raise SystemExit("Web panel did not become ready on :8085")

def req(path, data=None):
    headers = {"X-Requested-With": "fetch", "Content-Type": "application/json"}
    body = json.dumps(data).encode() if data is not None else None
    r = urllib.request.Request(base + path, data=body, headers=headers, method="POST" if body is not None else "GET")
    with opener.open(r, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode())

# 1. Unauthenticated /api/state must return 401
try:
    req("/api/state")
    raise SystemExit("Expected 401 for unauthenticated /api/state")
except urllib.error.HTTPError as e:
    assert e.code == 401, f"Expected 401, got {e.code}"

# 2. Login
code, res = req("/api/login", {"password": "admin1234"})
assert code == 200 and res.get("ok") is True

# 3. Authenticated state hides client_id until Mode Developer is unlocked with PIN
code, st = req("/api/state")
names = sorted(p["name"] for p in st["projects"])
assert names == ["projek-x", "projek-y", "projek-z"], f"Unexpected projects: {names}"
assert st["oauth_env_configured"] is True
assert st["dev_mode"] is False
assert st["oauth_env_client_id"] == "", f"Client ID leaked while dev_mode=False: {st['oauth_env_client_id']}"
assert "env-secret-test" not in json.dumps(st), "GOOGLE_CLIENT_SECRET leaked in /api/state!"

# 3b. Wrong PIN rejected (401), valid PIN unlocks dev_mode (200), then locks cleanly
try:
    req("/api/dev-mode/unlock", {"pin": "000000"})
    raise SystemExit("Expected 401 for wrong dev-mode PIN")
except urllib.error.HTTPError as e:
    assert e.code == 401, f"Expected 401, got {e.code}"

code, res = req("/api/dev-mode/unlock", {"pin": "123456"})
assert code == 200 and res.get("dev_mode") is True
code, st = req("/api/state")
assert st["dev_mode"] is True
assert st["oauth_env_client_id"] == "111222333-envtest.apps.googleusercontent.com"

code, res = req("/api/dev-mode/lock", {})
assert code == 200 and res.get("dev_mode") is False

# 4. Invalid cron rejected (400), valid settings persisted (200)
try:
    req("/api/settings", {"RCLONE_REMOTE": "local-gdrive:/remote-drive/backup-server", "ARCHIVE_NAME": "projects-backup.tar.gz", "CRON_SCHEDULE": "not-a-cron"})
    raise SystemExit("Expected 400 for invalid cron")
except urllib.error.HTTPError as e:
    assert e.code == 400, f"Expected 400, got {e.code}"

code, saved = req("/api/settings", {
    "RCLONE_REMOTE": "local-gdrive:/remote-drive/backup-server",
    "ARCHIVE_NAME": "projects-backup.tar.gz",
    "CRON_SCHEDULE": "0 1 * * *",
    "BWLIMIT": "10M",
    "GZIP_LEVEL": "1",
    "RCLONE_DRIVE_USE_TRASH": "false",
    "EXCLUDE_PATTERNS": ""
})
assert code == 200 and saved["settings"]["CRON_SCHEDULE"] == "0 1 * * *"

# 5. OAuth bridge uses env credentials only and cancels cleanly
code, env_oauth = req("/api/oauth/start", {"remote_name": "gdrive", "scope": "drive.file"})
assert code == 200 and "client_id=111222333-envtest.apps.googleusercontent.com" in env_oauth["auth_url"], f"Env client_id missing: {env_oauth}"
code, _ = req("/api/oauth/cancel", {})
assert code == 200

# 6. Trigger dry-run backup via Web API and wait for completion
code, _ = req("/api/backup/run", {"dry_run": True})
assert code == 202
for _ in range(30):
    _, st = req("/api/state")
    if not st["job"]["running"] and st["job"]["last"] and st["job"]["last"]["mode"] == "dry-run":
        break
    time.sleep(0.5)
assert st["job"]["last"]["state"] == "success", f"Unexpected dry-run state: {st['job']}"
print("WEB PANEL API CHECKS PASSED")
PY

docker compose down
echo "ALL SELF-CHECKS PASSED"
