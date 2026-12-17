#!/usr/bin/env python3
"""Lightweight stdlib web panel and rclone OAuth bridge for backup-projects."""

import base64
import fcntl
import hmac
import http.cookies
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WEB_HOST = os.environ.get("WEB_HOST", "0.0.0.0")
WEB_PORT = int(os.environ.get("WEB_PORT", "8085"))
WEB_PASSWORD = os.environ.get("WEB_PASSWORD", "") or "admin1234"
USING_DEFAULT_PASSWORD = (WEB_PASSWORD == "admin1234")
DEV_MODE_PIN = os.environ.get("DEV_MODE_PIN", "").strip() or "123456"
USING_DEFAULT_DEV_PIN = (DEV_MODE_PIN == "123456")
ENV_GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
ENV_GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()

RCLONE_CONFIG = os.environ.get("RCLONE_CONFIG", "/config/rclone.conf")
SETTINGS_FILE = os.environ.get("SETTINGS_FILE", "/config/settings.env")
STATUS_FILE = os.environ.get("STATUS_FILE", "/config/last-status.json")
LOG_FILE = os.environ.get("LOG_FILE", "/config/last-backup.log")
PROJECTS_DIR = os.environ.get("PROJECTS_DIR", "/projects")
CRONTAB_FILE = os.environ.get("CRONTAB_FILE", "/tmp/crontab")
LOCK_FILE = "/tmp/backup-projects.lock"
STATIC_DIR = Path(__file__).resolve().parent / "static"

ALLOWED_SETTINGS_KEYS = (
    "RCLONE_REMOTE",
    "ARCHIVE_NAME",
    "CRON_SCHEDULE",
    "BWLIMIT",
    "GZIP_LEVEL",
    "EXCLUDE_PATTERNS",
    "RCLONE_DRIVE_USE_TRASH",
)

SESSIONS = {}
SESSION_LOCK = threading.Lock()
LOGIN_FAILURES = {}

OAUTH_LOCK = threading.Lock()
OAUTH_STATE = {
    "phase": "idle",
    "auth_url": "",
    "remote_name": "gdrive",
    "scope": "drive.file",
    "message": "",
    "proc": None,
}

BACKUP_PROC_LOCK = threading.Lock()
BACKUP_PROC = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _read_settings_dict():
    defaults = {
        "RCLONE_REMOTE": os.environ.get("RCLONE_REMOTE", "gdrive:backup-server"),
        "ARCHIVE_NAME": os.environ.get("ARCHIVE_NAME", "projects-backup.tar.gz"),
        "CRON_SCHEDULE": os.environ.get("CRON_SCHEDULE", "0 1 * * *"),
        "BWLIMIT": os.environ.get("BWLIMIT", "10M"),
        "GZIP_LEVEL": os.environ.get("GZIP_LEVEL", "1"),
        "EXCLUDE_PATTERNS": os.environ.get("EXCLUDE_PATTERNS", ""),
        "RCLONE_DRIVE_USE_TRASH": os.environ.get("RCLONE_DRIVE_USE_TRASH", "false"),
        "TZ": os.environ.get("TZ", "Asia/Makassar"),
    }
    if not os.path.isfile(SETTINGS_FILE):
        return defaults
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as fh:
            for line in fh:
                raw = line.strip()
                if not raw or raw.startswith("#") or "=" not in raw:
                    continue
                k, v = raw.split("=", 1)
                if k in ALLOWED_SETTINGS_KEYS:
                    defaults[k] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return defaults


def _write_settings_dict(values):
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    tmp_fd, tmp_path = tempfile.mkstemp(prefix=".settings.", dir=os.path.dirname(SETTINGS_FILE))
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as fh:
            for k in ALLOWED_SETTINGS_KEYS:
                v = str(values.get(k, "")).replace("\n", " ").replace("\r", " ")
                fh.write(f"{k}={v}\n")
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, SETTINGS_FILE)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def _update_crontab(schedule):
    tmp_fd, tmp_path = tempfile.mkstemp(prefix=".crontab.", dir="/tmp")
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as fh:
            fh.write(f"{schedule} /app/backup-projects.sh\n")
        check = subprocess.run(
            ["/usr/bin/supercronic", "-no-reap", "-test", tmp_path],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if check.returncode != 0:
            err = (check.stderr or check.stdout or "Jadwal cron tidak valid.").strip()
            return False, err
        os.replace(tmp_path, CRONTAB_FILE)
        return True, ""
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def _list_remotes():
    if not os.path.isfile(RCLONE_CONFIG):
        return []
    res = subprocess.run(
        ["rclone", "listremotes", "--long"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if res.returncode != 0:
        return []
    remotes = []
    for line in res.stdout.splitlines():
        parts = line.strip().split(None, 1)
        if not parts:
            continue
        name = parts[0].rstrip(":")
        rtype = parts[1].strip() if len(parts) > 1 else "unknown"
        remotes.append({"name": name, "type": rtype})
    return remotes


def _list_projects():
    items = []
    if not os.path.isdir(PROJECTS_DIR):
        return items
    try:
        entries = sorted(os.scandir(PROJECTS_DIR), key=lambda e: e.name)
    except OSError:
        return items
    for entry in entries:
        readable = os.access(entry.path, os.R_OK)
        child_count = 0
        if entry.is_dir() and readable:
            try:
                with os.scandir(entry.path) as sub:
                    for _ in sub:
                        child_count += 1
            except OSError:
                readable = False
        items.append(
            {
                "name": entry.name,
                "is_dir": entry.is_dir(),
                "readable": readable,
                "item_count": child_count,
            }
        )
    return items


def _is_backup_running():
    with BACKUP_PROC_LOCK:
        if BACKUP_PROC is not None and BACKUP_PROC.poll() is None:
            return True
    try:
        with open(LOCK_FILE, "a+", encoding="utf-8") as fh:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                return False
            except BlockingIOError:
                return True
    except OSError:
        return False


def _read_job_status():
    running = _is_backup_running()
    status = None
    if os.path.isfile(STATUS_FILE):
        try:
            with open(STATUS_FILE, "r", encoding="utf-8") as fh:
                status = json.load(fh)
        except (OSError, json.JSONDecodeError):
            status = None
    log_lines = []
    if os.path.isfile(LOG_FILE):
        try:
            with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as fh:
                log_lines = fh.read().splitlines()[-120:]
        except OSError:
            pass
    return {
        "running": running,
        "last": status,
        "log": "\n".join(log_lines),
    }


def _kill_oauth_proc_locked():
    proc = OAUTH_STATE.get("proc")
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    OAUTH_STATE["proc"] = None


def _extract_google_auth_url(local_auth_url):
    opener = urllib.request.build_opener(_NoRedirect())
    req = urllib.request.Request(local_auth_url, method="GET")
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.headers.get("Location", "")
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            return exc.headers.get("Location", "")
    except urllib.error.URLError:
        pass
    return ""


def _decode_rclone_token(raw_token):
    raw_token = (raw_token or "").strip()
    if not raw_token:
        raise ValueError("Empty token")
    obj = None
    try:
        obj = json.loads(raw_token)
    except json.JSONDecodeError:
        padded = raw_token + "=" * (-len(raw_token) % 4)
        for decoder in (base64.urlsafe_b64decode, base64.b64decode):
            try:
                decoded = decoder(padded.encode("ascii")).decode("utf-8")
                obj = json.loads(decoded)
                break
            except Exception:
                obj = None
    if not isinstance(obj, dict):
        raise ValueError("Token payload is not a JSON object")
    if "token" in obj:
        inner = obj["token"]
        if isinstance(inner, str):
            parsed = json.loads(inner)
            if isinstance(parsed, dict) and "access_token" in parsed:
                return json.dumps(parsed, separators=(",", ":"))
        elif isinstance(inner, dict) and "access_token" in inner:
            return json.dumps(inner, separators=(",", ":"))
    if "access_token" in obj:
        return json.dumps(obj, separators=(",", ":"))
    raise ValueError("Missing access_token in token payload")


def _wait_for_oauth_token(proc, remote_name, scope, client_id="", client_secret=""):
    token_lines = []
    capturing = False
    captured_token = ""
    try:
        for raw_line in proc.stdout:
            line = raw_line.rstrip("\r\n")
            if line.strip().endswith("--->"):
                capturing = True
                token_lines = []
                continue
            if line.strip().startswith("<---End paste"):
                capturing = False
                captured_token = "".join(token_lines).strip()
                break
            if capturing:
                token_lines.append(line)
        proc.wait(timeout=10)
    except Exception as exc:
        with OAUTH_LOCK:
            if OAUTH_STATE.get("proc") is proc:
                OAUTH_STATE["phase"] = "error"
                OAUTH_STATE["message"] = f"Proses otorisasi terhenti: {exc}"
                OAUTH_STATE["proc"] = None
        return

    if not captured_token or proc.returncode != 0:
        with OAUTH_LOCK:
            if OAUTH_STATE.get("proc") is proc and OAUTH_STATE["phase"] == "waiting":
                OAUTH_STATE["phase"] = "error"
                OAUTH_STATE["message"] = "Otorisasi dibatalkan atau gagal memperoleh token Google."
                OAUTH_STATE["proc"] = None
        return

    try:
        captured_token = _decode_rclone_token(captured_token)
    except Exception:
        with OAUTH_LOCK:
            if OAUTH_STATE.get("proc") is proc:
                OAUTH_STATE["phase"] = "error"
                OAUTH_STATE["message"] = "Format token dari rclone tidak valid."
                OAUTH_STATE["proc"] = None
        return

    subprocess.run(
        ["rclone", "config", "delete", remote_name],
        capture_output=True,
        text=True,
        timeout=10,
    )
    cmd = [
        "rclone",
        "config",
        "create",
        remote_name,
        "drive",
        f"scope={scope}",
        f"token={captured_token}",
        "config_is_local=false",
    ]
    if client_id and client_secret:
        cmd.extend([f"client_id={client_id}", f"client_secret={client_secret}"])
    cmd.append("--non-interactive")
    save_res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if save_res.returncode != 0:
        with OAUTH_LOCK:
            if OAUTH_STATE.get("proc") is proc:
                OAUTH_STATE["phase"] = "error"
                OAUTH_STATE["message"] = f"Gagal menyimpan remote: {save_res.stderr.strip()}"
                OAUTH_STATE["proc"] = None
        return

    if os.path.isfile(RCLONE_CONFIG):
        os.chmod(RCLONE_CONFIG, 0o600)

    settings = _read_settings_dict()
    if settings["RCLONE_REMOTE"].startswith("local-gdrive:"):
        settings["RCLONE_REMOTE"] = f"{remote_name}:backup-server"
        _write_settings_dict(settings)

    with OAUTH_LOCK:
        if OAUTH_STATE.get("proc") is proc:
            OAUTH_STATE["phase"] = "connected"
            OAUTH_STATE["message"] = f"Akun Google Drive tersambung ke remote '{remote_name}'."
            OAUTH_STATE["proc"] = None


def _start_oauth_flow(remote_name, scope, client_id="", client_secret=""):
    cfg = {"scope": scope}
    if client_id and client_secret:
        cfg["client_id"] = client_id
        cfg["client_secret"] = client_secret
    blob = base64.urlsafe_b64encode(json.dumps(cfg).encode("utf-8")).decode("ascii").rstrip("=")
    with OAUTH_LOCK:
        _kill_oauth_proc_locked()
        proc = subprocess.Popen(
            ["rclone", "authorize", "drive", blob, "--auth-no-open-browser"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        OAUTH_STATE.update(
            {
                "phase": "waiting",
                "auth_url": "",
                "remote_name": remote_name,
                "scope": scope,
                "message": "Menunggu tautan login Google dari rclone...",
                "proc": proc,
            }
        )

    local_url = ""
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if not line:
            if proc.poll() is not None:
                break
            time.sleep(0.05)
            continue
        match = re.search(r"http://127\.0\.0\.1:53682/auth\S+", line)
        if match:
            local_url = match.group(0)
            break

    if not local_url:
        with OAUTH_LOCK:
            _kill_oauth_proc_locked()
            OAUTH_STATE["phase"] = "error"
            OAUTH_STATE["message"] = "Gagal mendapatkan tautan otorisasi dari rclone."
        return False, OAUTH_STATE["message"]

    google_url = _extract_google_auth_url(local_url)
    if not google_url:
        with OAUTH_LOCK:
            _kill_oauth_proc_locked()
            OAUTH_STATE["phase"] = "error"
            OAUTH_STATE["message"] = "Gagal membaca URL login accounts.google.com dari rclone."
        return False, OAUTH_STATE["message"]

    with OAUTH_LOCK:
        OAUTH_STATE["auth_url"] = google_url
        OAUTH_STATE["message"] = "Buka tautan login Google, selesaikan izin, lalu kembali ke panel ini."

    threading.Thread(
        target=_wait_for_oauth_token,
        args=(proc, remote_name, scope, client_id, client_secret),
        daemon=True,
    ).start()
    return True, google_url


class OAuthCallbackProxyHandler(BaseHTTPRequestHandler):
    """Forwards port-mapped 53682 browser callbacks to rclone's 127.0.0.1:53682 listener."""

    def do_GET(self):
        target = f"http://127.0.0.1:53682{self.path}"
        try:
            with urllib.request.urlopen(target, timeout=10) as resp:
                resp.read()
            body = (
                "<!doctype html><html lang='id'><meta charset='utf-8'>"
                "<title>Otorisasi Selesai</title>"
                "<body style='font-family:system-ui,sans-serif;max-width:520px;margin:48px auto;padding:0 20px;color:#181A18'>"
                "<h1>Koneksi Google Drive Diterima</h1>"
                "<p>Silakan tutup tab ini dan kembali ke tab Panel Backup untuk melihat status koneksi.</p>"
                "</body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception:
            body = (
                "<!doctype html><html lang='id'><meta charset='utf-8'>"
                "<title>Sesi Tidak Aktif</title>"
                "<body style='font-family:system-ui,sans-serif;max-width:520px;margin:48px auto;padding:0 20px;color:#181A18'>"
                "<h1>Sesi Otorisasi Tidak Aktif</h1>"
                "<p>Mulai ulang proses sambungkan Google Drive dari Panel Backup.</p>"
                "</body></html>"
            ).encode("utf-8")
            self.send_response(503)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


def _start_oauth_proxy_if_needed():
    container_ip = ""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("1.1.1.1", 80))
        container_ip = sock.getsockname()[0]
        sock.close()
    except OSError:
        container_ip = ""
    if not container_ip or container_ip.startswith("127."):
        return None
    try:
        srv = ThreadingHTTPServer((container_ip, 53682), OAuthCallbackProxyHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv
    except OSError:
        return None


class PanelHandler(BaseHTTPRequestHandler):
    def _send_json(self, code, payload, extra_headers=None):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0 or length > 65536:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _get_session_token(self):
        cookie_hdr = self.headers.get("Cookie", "")
        if not cookie_hdr:
            return ""
        c = http.cookies.SimpleCookie()
        c.load(cookie_hdr)
        morsel = c.get("backup_sid")
        return morsel.value if morsel else ""

    def _is_authenticated(self):
        sid = self._get_session_token()
        if not sid:
            return False
        now = time.monotonic()
        with SESSION_LOCK:
            entry = SESSIONS.get(sid)
            if not isinstance(entry, dict) or entry.get("exp", 0) < now:
                SESSIONS.pop(sid, None)
                return False
            entry["exp"] = now + 43200
            return True

    def _is_dev_mode(self):
        sid = self._get_session_token()
        if not sid:
            return False
        with SESSION_LOCK:
            entry = SESSIONS.get(sid)
            return bool(isinstance(entry, dict) and entry.get("dev"))

    def _check_rate_limit(self, key):
        now = time.monotonic()
        with SESSION_LOCK:
            fails = [t for t in LOGIN_FAILURES.get(key, []) if now - t < 60]
            LOGIN_FAILURES[key] = fails
            return len(fails) >= 5

    def _record_failure(self, key):
        now = time.monotonic()
        with SESSION_LOCK:
            fails = [t for t in LOGIN_FAILURES.get(key, []) if now - t < 60]
            fails.append(now)
            LOGIN_FAILURES[key] = fails

    def _clear_failures(self, key):
        with SESSION_LOCK:
            LOGIN_FAILURES.pop(key, None)

    def _require_auth_and_csrf(self):
        if not self._is_authenticated():
            self._send_json(401, {"error": "Sesi berakhir atau belum login."})
            return False
        if self.command == "POST" and self.headers.get("X-Requested-With") != "fetch":
            self._send_json(403, {"error": "Header keamanan permintaan tidak valid."})
            return False
        return True

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/auth-status":
            self._send_json(
                200,
                {
                    "authenticated": self._is_authenticated(),
                    "using_default_password": USING_DEFAULT_PASSWORD,
                },
            )
            return

        if path == "/api/state":
            if not self._require_auth_and_csrf():
                return
            is_dev = self._is_dev_mode()
            self._send_json(
                200,
                {
                    "remotes": _list_remotes(),
                    "settings": _read_settings_dict(),
                    "projects": _list_projects(),
                    "job": _read_job_status(),
                    "using_default_password": USING_DEFAULT_PASSWORD,
                    "using_default_dev_pin": USING_DEFAULT_DEV_PIN,
                    "dev_mode": is_dev,
                    "oauth_env_configured": bool(ENV_GOOGLE_CLIENT_ID and ENV_GOOGLE_CLIENT_SECRET),
                    "oauth_env_client_id": ENV_GOOGLE_CLIENT_ID if is_dev else "",
                },
            )
            return

        if path == "/api/oauth/status":
            if not self._require_auth_and_csrf():
                return
            with OAUTH_LOCK:
                data = {k: v for k, v in OAUTH_STATE.items() if k != "proc"}
            self._send_json(200, data)
            return

        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        file_map = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "application/javascript; charset=utf-8"),
        }
        if path in file_map:
            fname, ctype = file_map[path]
            fpath = STATIC_DIR / fname
            if not fpath.is_file():
                self.send_error(404)
                return
            data = fpath.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_error(404)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            body = self._read_json()
        except (ValueError, UnicodeDecodeError):
            self._send_json(400, {"error": "Format JSON tidak valid."})
            return

        if path == "/api/login":
            if self.headers.get("X-Requested-With") != "fetch":
                self._send_json(403, {"error": "Header keamanan permintaan tidak valid."})
                return
            client_ip = self.client_address[0]
            if self._check_rate_limit(client_ip):
                self._send_json(429, {"error": "Terlalu banyak percobaan gagal. Tunggu 1 menit."})
                return
            pw = str(body.get("password", ""))
            if not hmac.compare_digest(pw.encode("utf-8"), WEB_PASSWORD.encode("utf-8")):
                self._record_failure(client_ip)
                self._send_json(401, {"error": "Kata sandi salah."})
                return
            self._clear_failures(client_ip)
            sid = secrets.token_urlsafe(32)
            with SESSION_LOCK:
                SESSIONS[sid] = {"exp": time.monotonic() + 43200, "dev": False}
            cookie = f"backup_sid={sid}; HttpOnly; SameSite=Strict; Path=/"
            self._send_json(200, {"ok": True}, extra_headers=[("Set-Cookie", cookie)])
            return

        if path == "/api/logout":
            if not self._require_auth_and_csrf():
                return
            sid = self._get_session_token()
            with SESSION_LOCK:
                SESSIONS.pop(sid, None)
            cookie = "backup_sid=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"
            self._send_json(200, {"ok": True}, extra_headers=[("Set-Cookie", cookie)])
            return

        if not self._require_auth_and_csrf():
            return

        if path == "/api/dev-mode/unlock":
            rate_key = f"dev:{self.client_address[0]}"
            if self._check_rate_limit(rate_key):
                self._send_json(429, {"error": "Terlalu banyak percobaan PIN salah. Tunggu 1 menit."})
                return
            pin = str(body.get("pin", "")).strip()
            if not hmac.compare_digest(pin.encode("utf-8"), DEV_MODE_PIN.encode("utf-8")):
                self._record_failure(rate_key)
                self._send_json(401, {"error": "PIN Mode Developer salah."})
                return
            self._clear_failures(rate_key)
            sid = self._get_session_token()
            with SESSION_LOCK:
                if sid in SESSIONS:
                    SESSIONS[sid]["dev"] = True
            self._send_json(200, {"ok": True, "dev_mode": True})
            return

        if path == "/api/dev-mode/lock":
            sid = self._get_session_token()
            with SESSION_LOCK:
                if sid in SESSIONS:
                    SESSIONS[sid]["dev"] = False
            self._send_json(200, {"ok": True, "dev_mode": False})
            return

        if path == "/api/oauth/start":
            remote_name = str(body.get("remote_name", "gdrive")).strip()
            scope = str(body.get("scope", "drive.file")).strip()
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", remote_name):
                self._send_json(400, {"error": "Nama remote hanya boleh huruf, angka, '-' atau '_'."})
                return
            if scope not in ("drive.file", "drive"):
                self._send_json(400, {"error": "Pilihan scope tidak valid."})
                return
            if not ENV_GOOGLE_CLIENT_ID or not ENV_GOOGLE_CLIENT_SECRET:
                self._send_json(400, {"error": "GOOGLE_CLIENT_ID dan GOOGLE_CLIENT_SECRET wajib diisi di berkas .env, lalu restart container."})
                return
            if any(c in ENV_GOOGLE_CLIENT_ID or c in ENV_GOOGLE_CLIENT_SECRET for c in ("\r", "\n", "\x00")):
                self._send_json(400, {"error": "GOOGLE_CLIENT_ID atau GOOGLE_CLIENT_SECRET di .env mengandung karakter tidak valid."})
                return
            ok, result = _start_oauth_flow(remote_name, scope, ENV_GOOGLE_CLIENT_ID, ENV_GOOGLE_CLIENT_SECRET)
            if not ok:
                self._send_json(500, {"error": result})
                return
            self._send_json(200, {"auth_url": result, "remote_name": remote_name, "scope": scope})
            return

        if path == "/api/oauth/callback-url":
            cb_url = str(body.get("callback_url", "")).strip()
            parsed = urllib.parse.urlparse(cb_url)
            if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost") or parsed.port != 53682:
                self._send_json(400, {"error": "URL harus diawali http://127.0.0.1:53682/ atau http://localhost:53682/."})
                return
            target = f"http://127.0.0.1:53682{parsed.path or '/'}?{parsed.query}"
            try:
                with urllib.request.urlopen(target, timeout=10) as resp:
                    resp.read()
                self._send_json(200, {"ok": True, "message": "URL callback berhasil diteruskan ke rclone."})
            except Exception as exc:
                self._send_json(502, {"error": f"Gagal meneruskan callback (pastikan sesi login masih aktif): {exc}"})
            return

        if path == "/api/oauth/cancel":
            with OAUTH_LOCK:
                _kill_oauth_proc_locked()
                OAUTH_STATE.update({"phase": "idle", "auth_url": "", "message": ""})
            self._send_json(200, {"ok": True})
            return

        if path == "/api/remotes/test":
            remote_name = str(body.get("remote_name", "")).strip()
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", remote_name):
                self._send_json(400, {"error": "Nama remote tidak valid."})
                return
            about = subprocess.run(
                ["rclone", "about", f"{remote_name}:", "--json"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if about.returncode == 0:
                try:
                    info = json.loads(about.stdout or "{}")
                except json.JSONDecodeError:
                    info = {}
                self._send_json(200, {"ok": True, "remote_name": remote_name, "quota": info})
                return
            lsd = subprocess.run(
                ["rclone", "lsd", f"{remote_name}:/"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if lsd.returncode == 0:
                self._send_json(200, {"ok": True, "remote_name": remote_name, "quota": {}})
                return
            err = (about.stderr or lsd.stderr or "Koneksi remote gagal.").strip()
            self._send_json(502, {"error": err})
            return

        if path == "/api/remotes/disconnect":
            remote_name = str(body.get("remote_name", "")).strip()
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", remote_name):
                self._send_json(400, {"error": "Nama remote tidak valid."})
                return
            res = subprocess.run(
                ["rclone", "config", "delete", remote_name],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if res.returncode != 0:
                self._send_json(500, {"error": res.stderr.strip() or "Gagal memutus remote."})
                return
            self._send_json(200, {"ok": True})
            return

        if path == "/api/settings":
            cur = _read_settings_dict()
            remote_dest = str(body.get("RCLONE_REMOTE", cur["RCLONE_REMOTE"])).strip().rstrip("/")
            archive_name = str(body.get("ARCHIVE_NAME", cur["ARCHIVE_NAME"])).strip()
            cron_sched = str(body.get("CRON_SCHEDULE", cur["CRON_SCHEDULE"])).strip()
            bwlimit = str(body.get("BWLIMIT", cur["BWLIMIT"])).strip()
            gzip_level = str(body.get("GZIP_LEVEL", cur["GZIP_LEVEL"])).strip()
            excludes = str(body.get("EXCLUDE_PATTERNS", cur["EXCLUDE_PATTERNS"])).strip()
            use_trash = "true" if str(body.get("RCLONE_DRIVE_USE_TRASH", cur["RCLONE_DRIVE_USE_TRASH"])).lower() == "true" else "false"

            if ":" not in remote_dest or any(c in remote_dest for c in ("\r", "\n", "\x00")):
                self._send_json(400, {"error": "Tujuan remote harus berformat nama_remote:folder (misal gdrive:backup-server)."})
                return
            rname = remote_dest.split(":", 1)[0].strip()
            known_remotes = {r["name"] for r in _list_remotes()}
            if known_remotes and rname not in known_remotes:
                self._send_json(400, {"error": f"Remote '{rname}' belum terdaftar di konfigurasi."})
                return
            if not archive_name or "/" in archive_name or not archive_name.endswith(".tar.gz"):
                self._send_json(400, {"error": "Nama file arsip harus diakhiri .tar.gz dan tanpa '/'."})
                return
            if not re.fullmatch(r"[1-9]", gzip_level):
                self._send_json(400, {"error": "Level kompresi gzip harus angka 1 sampai 9."})
                return
            if bwlimit and bwlimit not in ("0", "off") and not re.fullmatch(r"[0-9]+([kKmMgG])?", bwlimit):
                self._send_json(400, {"error": "Format batas bandwidth tidak valid (contoh: 10M, 5M, atau off)."})
                return

            ok_cron, cron_err = _update_crontab(cron_sched)
            if not ok_cron:
                self._send_json(400, {"error": f"Jadwal cron tidak valid: {cron_err}"})
                return

            updated = {
                "RCLONE_REMOTE": remote_dest,
                "ARCHIVE_NAME": archive_name,
                "CRON_SCHEDULE": cron_sched,
                "BWLIMIT": bwlimit or "10M",
                "GZIP_LEVEL": gzip_level,
                "EXCLUDE_PATTERNS": excludes,
                "RCLONE_DRIVE_USE_TRASH": use_trash,
            }
            _write_settings_dict(updated)
            self._send_json(200, {"ok": True, "settings": _read_settings_dict()})
            return

        if path == "/api/backup/run":
            global BACKUP_PROC
            dry_run = bool(body.get("dry_run", False))
            if _is_backup_running():
                self._send_json(409, {"error": "Proses backup sedang berjalan."})
                return
            cmd = ["/app/backup-projects.sh"]
            if dry_run:
                cmd.append("--dry-run")
            with BACKUP_PROC_LOCK:
                BACKUP_PROC = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._send_json(202, {"ok": True, "dry_run": dry_run})
            return

        self.send_error(404)

    def log_message(self, fmt, *args):
        return


def main():
    proxy = _start_oauth_proxy_if_needed()
    server = ThreadingHTTPServer((WEB_HOST, WEB_PORT), PanelHandler)

    def _stop(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()
        if proxy is not None:
            threading.Thread(target=proxy.shutdown, daemon=True).start()
        with OAUTH_LOCK:
            _kill_oauth_proc_locked()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    server.serve_forever()


if __name__ == "__main__":
    main()
