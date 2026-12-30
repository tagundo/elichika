#!/usr/bin/env python3
"""Private desktop host for the existing Elichika server and web tools.

Only the macOS shell is new: the Go game server, Python tools, model editor and
transactional payload updater are the same implementations shipped on Android.
"""
from __future__ import annotations

import argparse
from collections import deque
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import json
import mimetypes
import os
from pathlib import Path
import platform
import re
import secrets
import signal
import socket
from socketserver import TCPServer
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

# -I deliberately omits script directories. Add only the trusted bundled code,
# never a user's PYTHONPATH or the mutable runtime's working directory.
sys.dont_write_bytecode = True
CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from archive_profile_download import Cancelled, DownloadError
from archive_profile_download_bridge import run_from_config, load_source_config, resolve_download_settings, console_progress_record, byte_label
from elichika_macos_lifecycle import GAME_DATA_LOCALES, ServerController
from elichika_macos_memory import fresh_macos_memory_env
from elichika_macos_payload import atomic_json, ensure_config, install_payload, install_tool_data

MAX_BODY = 64 * 1024
COOKIE_NAME = "elichika_desktop_session"
PLAYCOVER_COOKIE = "elichika_playcover_mv_session"
PLAYCOVER_PAIR_HEADER = "X-Elichika-PlayCover-Pair"
PLAYCOVER_PAIR_SECONDS = 120
PLAYCOVER_SESSION_SECONDS = 8 * 60 * 60
CONSOLE_COMMANDS = {
    "cdn_cache_toggle": ("cdn_cache", "toggle"),
    "rebuild_assets": ("rebuild_assets",),
    "fix_training_trees": ("fix_training_trees",),
    "reset_progress": ("reset_accounts",),
    "reset_server": ("reset_accounts",),
}


MAX_AUTO_STOP_MINUTES = 7 * 24 * 60
MIB = 1024 * 1024
ADDON_UPLOADS = ("recover_live_record", "recover_live_zip", "recover_card_zip",
                 "install_costume", "install_live", "install_card", "install_tower", "install_db",
                 "install_camera", "install_mv_timeline_pack", "install_mv_song_pack", "install_sifac", "install_sifac_charts")
# The shared endpoints validate their contents and impose these same limits
# themselves. Every other route keeps the 1 MiB default. Allowances are
# exact-route only; host, origin, session and transfer-encoding gates still apply.
REQUEST_LIMITS = {
    # Raw File bodies, streamed in 64 KiB chunks before JSON dispatch.
    **{"/api/addon-files/" + name: 512 * MIB for name in ADDON_UPLOADS},
    **{"/api/addon-files/" + name + "/batch": 64 * 1024 for name in ADDON_UPLOADS},
    "/api/fs/import-file": 512 * MIB,
    "/api/costume-thumbnail/plan": 4 * MIB,
    "/api/texture/editor/decode": 12 * MIB,
    "/api/viewer/texture/decode": 12 * MIB,
    "/api/texture/editor/save": 12 * MIB,
    "/api/texture/editor/resize": 4096 * 4096 * 4,  # raw RGBA pixels
    "/api/texture/editor/project/save": 32 * MIB + 64 * 1024,
    "/api/viewer/edit/export": 32 * MIB,
    "/api/viewer/edit/package": 32 * MIB,
    "/api/viewer/edit/restore": 64 * MIB,
    "/api/viewer/mesh/export": 32 * MIB,
    "/api/viewer/mesh/uv-move": 32 * MIB,
    "/api/viewer/mesh/uv-plan": 2 * MIB,
    **{"/api/viewer/fbx/" + name: 32 * MIB for name in ("inspect", "export", "import")},
    # An edit of the 3D view is kept while it is made.
    "/api/viewer/session/store": 64 * MIB,
    "/api/viewer/session/write": 32 * MIB,
    "/api/viewer/transplant/run": 32 * MIB,
    "/api/viewer/thumbnail/plan": 16 * MIB,
    "/api/viewer/thumbnail/model": 4 * MIB,
    "/api/viewer/thumbnail/render": 4 * MIB,
    # A 3D MV project is up to 16 MiB; the soundtrack is raw PCM.
    "/api/mv-studio/pcm": 96 * MIB,
    "/api/mv-studio/camera-track": 16 * MIB,
    "/api/mv-studio/save": 16 * MIB + 4096,
    "/api/mv-studio/export-timeline": 16 * MIB + 4096,
    **{"/api/mv-studio/" + name: 16 * MIB + 65536 for name in (
        "registration-plan", "register-job", "apply-plan", "apply-job", "pack-export")},
}


class RuntimeErrorResponse(Exception):
    def __init__(self, message, status=400):
        self.status = status
        super().__init__(message)


class LogFile:
    """Append the console to a file without ever delaying whoever writes to it."""
    ROTATE_BYTES = 2_000_000
    PENDING_BYTES = 4 * MIB

    def __init__(self, path, failed):
        self.path = Path(path)
        self._failed = failed
        self._pending, self._size, self._closing, self._broken = deque(), 0, False, False
        self._wake = threading.Condition()
        self._thread = threading.Thread(target=self._run, name="macos-log-file", daemon=True)
        self._thread.start()

    def write(self, line):
        with self._wake:
            if self._broken or self._closing:
                return
            raw = (line + "\n").encode("utf-8", "replace")
            self._pending.append(raw)
            self._size += len(raw)
            if self._size > self.PENDING_BYTES:  # a disk that stopped answering
                self._broken = True
                self._pending.clear()
            self._wake.notify()
            broken = self._broken
        if broken:
            self._failed()

    def _run(self):
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            flags = os.O_CREAT | os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
            with os.fdopen(os.open(self.path, flags, 0o600), "ab", buffering=0) as output:
                if os.fstat(output.fileno()).st_size > self.ROTATE_BYTES:
                    output.truncate(0)
                output.write(f"\n==== session {int(time.time() * 1000)} ====\n".encode())
                while True:
                    with self._wake:
                        while not self._pending and not self._closing and not self._broken:
                            self._wake.wait()
                        if self._broken or (self._closing and not self._pending):
                            return
                        batch = b"".join(self._pending)
                        self._pending.clear()
                        self._size = 0
                    while batch:
                        batch = batch[output.write(batch):]
        except OSError:
            with self._wake:
                if self._broken:
                    return
                self._broken = True
                self._pending.clear()
            self._failed()

    def close(self):
        with self._wake:
            self._closing = True
            self._wake.notify()
        self._thread.join(timeout=2)


# Words for the person using the app. The sentences stay in English where they arise (the tests
# and the app's own table of exact sentences rely on that); they are put into Korean and Japanese
# only here, on the way out: in replies, in the state and in the console lines, which the log file
# repeats as shown. Anything not listed is passed on as it came.
_LOCAL_ERRORS = (
    (re.compile(r"^Port (\d+) is already in use\. The other process was left running\.$"), {
        "ko": "포트 {0}번을 다른 프로그램이 이미 쓰고 있어 서버를 시작할 수 없습니다. 그 프로그램을 끄거나 "
              "앱 설정 > 네트워크의 ‘서버 수신 주소’ 끝에 있는 숫자를 바꾸세요.",
        "ja": "ポート{0}は別のアプリが使用中のため、サーバーを開始できません。そのアプリを終了するか、"
              "アプリ設定 > ネットワークの「待ち受けアドレス」の末尾の数字を変更してください。"}),
    (re.compile(r"^Server exited with code (-?\d+)\. Check the console\.$"), {
        "ko": "서버가 갑자기 멈췄습니다 (코드 {0}). ‘서버’ 화면의 콘솔 기록을 확인하세요.",
        "ja": "サーバーが突然停止しました（コード{0}）。「サーバー」画面のコンソールを確認してください。"}),
    (re.compile(r"^Console action exited with code (-?\d+)\. Check the console\.$"), {
        "ko": "작업이 실패했습니다 (코드 {0}). ‘서버’ 화면의 콘솔 기록을 확인하세요.",
        "ja": "処理に失敗しました（コード{0}）。「サーバー」画面のコンソールを確認してください。"}),
    (re.compile(r"^Offline management (?:exited with code -?\d+|preparation timed out)\. Retry opening the panel\.$"), {
        "ko": "서버 설정·계정 화면을 준비하지 못했습니다. ‘다시 시도’를 누르세요.",
        "ja": "サーバー設定・アカウント画面を準備できませんでした。「再試行」を押してください。"}),
    (re.compile(r"^Database maintenance is busy\. Retry after the current operation finishes\.$"), {
        "ko": "다른 작업이 게임 데이터를 고치는 중입니다. 끝난 뒤 다시 시도하세요.",
        "ja": "別の処理がゲームデータを変更中です。終了後にもう一度お試しください。"}),
)
# The app has Korean and Japanese for these codes; in English it showed the bare code.
_ENGLISH_FOR_CODES = {
    "SERVER_ADDRESS_INVALID": "Enter a valid server address, for example 127.0.0.1:8080.",
    "CDN_URL_INVALID": "Enter a valid original CDN address.",
    "CONFIG_INVALID": "The settings file cannot be used. Check config.json.",
    "CONFIG_SYMLINK": "The settings file cannot be used. Check config.json.",
}
# Whole lines the runtime itself writes to the console. Lines passed on from the game server or a
# command-line tool are never matched: these are compared as complete lines.
_LOCAL_LOG_LINES = {
    "[setup] Ready. The game server is stopped.": {
        "ko": "[setup] 준비 완료. 게임 서버는 꺼져 있습니다.",
        "ja": "[setup] 準備完了。ゲームサーバーは停止中です。"},
    "[server] Starting…": {"ko": "[server] 시작 중…", "ja": "[server] 開始しています…"},
    "[server] Stopped.": {"ko": "[server] 중지됨.", "ja": "[server] 停止しました。"},
    "[server] automatic stop timer expired.": {
        "ko": "[server] 자동 종료 시간이 되어 서버를 중지합니다.",
        "ja": "[server] 自動停止の時間になったためサーバーを停止します。"},
    "[management] Offline server settings and user management are ready.": {
        "ko": "[management] 서버 설정과 계정 화면이 준비되었습니다.",
        "ja": "[management] サーバー設定とアカウント画面の準備ができました。"},
    "[console] Restoring bundled vanilla game data; installed mods will be removed.": {
        "ko": "[console] 원본 게임 데이터를 복원합니다. 설치한 모드는 삭제됩니다.",
        "ja": "[console] 元のゲームデータを復元します。インストールしたMODは削除されます。"},
    "[console] Resetting all account progress while retaining logins.": {
        "ko": "[console] 모든 계정의 진행 상황을 초기화합니다. 로그인 정보는 유지됩니다.",
        "ja": "[console] すべてのアカウントの進行状況を初期化します。ログイン情報は保持されます。"},
}
_LOCAL_LOG_PATTERNS = (
    (re.compile(r"^\[console\] Archive complete: (\d+) verified files; (\d+) downloaded, (\d+) reused\.$"), {
        "ko": "[console] archive.org 받기 완료: 확인한 파일 {0}개 (새로 받은 파일 {1}개, 이미 있던 파일 {2}개).",
        "ja": "[console] archive.orgからの取得が完了：確認済み{0}件（新規取得{1}件、既存{2}件）。"}),
    (re.compile(r"^\[console\] Retained (\d+) local files outside Archive\.$"), {
        "ko": "[console] archive.org에 없는 내 파일 {0}개는 그대로 두었습니다.",
        "ja": "[console] archive.orgにないローカルファイル{0}件はそのまま残しました。"}),
    (re.compile(r"^\[setup\] Repairing the installed SIFAC stages: (\d+)/(\d+)$"), {
        "ko": "[setup] 설치된 SIFAC 무대를 고치는 중: {0}/{1}",
        "ja": "[setup] インストール済みのSIFACステージを修復中：{0}/{1}"}),
)
# A failure the runtime writes to the console itself: "[console] <failure>", "[action] <failure>",
# and the closing line of a failed task, which repeats it with " (exit N)".
_LOCAL_LOG_FAILURE = re.compile(r"^(\[(?:console|action)\] )(.+?)(?: \(exit (-?\d+)\))?$")
_LOCAL_LOG_FINISHED = re.compile(r"^\[console\] (Complete|Cancelled)\. The game server remains stopped\.(?: \(exit (-?\d+)\))?$")
_LOCAL_LOG_FINISHED_TEXT = {
    ("Complete", "ko"): "[console] 완료{0}. 서버는 꺼져 있습니다. ‘서버 시작’을 눌러 다시 켜세요.",
    ("Complete", "ja"): "[console] 完了{0}。サーバーは停止中です。「サーバー開始」で再開してください。",
    ("Cancelled", "ko"): "[console] 취소했습니다{0}. 서버는 꺼져 있습니다. ‘서버 시작’을 눌러 다시 켜세요.",
    ("Cancelled", "ja"): "[console] キャンセルしました{0}。サーバーは停止中です。「サーバー開始」で再開してください。",
}


def localize_error(message, language):
    """A failure text as the app should show it in this language."""
    if not isinstance(message, str):
        return message
    if language not in ("ko", "ja"):
        return _ENGLISH_FOR_CODES.get(message, message)
    for pattern, texts in _LOCAL_ERRORS:
        match = pattern.match(message)
        if match:
            return texts[language].format(*match.groups())
    return message


def localize_log_line(line, language):
    """One of the runtime's own console lines in this language; every other line unchanged."""
    if language not in ("ko", "ja") or not isinstance(line, str):
        return line
    known = _LOCAL_LOG_LINES.get(line)
    if known:
        return known[language]
    match = _LOCAL_LOG_FINISHED.match(line)
    if match:
        code = match.group(2)
        shown = "" if code is None else (f" (코드 {code})" if language == "ko" else f"（コード{code}）")
        return _LOCAL_LOG_FINISHED_TEXT[match.group(1), language].format(shown)
    for pattern, texts in _LOCAL_LOG_PATTERNS:
        match = pattern.match(line)
        if match:
            return texts[language].format(*match.groups())
    match = _LOCAL_LOG_FAILURE.match(line)
    if match:
        failure = localize_error(match.group(2), language)
        if failure != match.group(2):  # one of the known failures; the sentence already holds its code
            return match.group(1) + failure
    return line


class LogBuffer:
    PAGE_BYTES = 512 * 1024

    def __init__(self, secrets_to_hide=(), limit=2000, translate=None):
        self._translate = translate
        self._entries = deque(maxlen=limit)
        self._entry_bytes = deque(maxlen=limit)
        self._counter = 0
        self._bytes = 0
        self._lock = threading.Lock()
        self._secrets = tuple(secrets_to_hide)
        self.file = None

    def attach(self, path):
        """Keep the same redacted lines in a file that outlives the app."""
        self.file = LogFile(path, lambda: self._append(
            "[log] Log file paused: check storage and restart the app. Recent logs are still available."))

    def redact(self, value):
        value = str(value)
        for secret in self._secrets:
            value = value.replace(secret, "[redacted]")
        if "AdminPassword :" in value:
            value = value.split("AdminPassword :", 1)[0] + "AdminPassword : [redacted]"
        return value[:16384]

    def write(self, line):
        line = self.redact(line)
        if self._translate:
            line = self._translate(line)
        self._append(line)
        if self.file:
            self.file.write(line)

    def _append(self, line):
        raw_bytes = len(line.encode("utf-8"))
        # Cache escaped wire size once at ingestion. Counting only raw UTF-8
        # misses JSON punctuation and escaping and can exceed the native cap.
        encoded_line_bytes = len(json.dumps(line, ensure_ascii=False).encode("utf-8"))
        with self._lock:
            self._counter += 1
            if len(self._entries) == self._entries.maxlen:
                self._bytes -= self._entry_bytes[0][0]
            self._entries.append({"id": self._counter, "line": line})
            wire_bytes = len(str(self._counter)) + len('{"id": , "line": }') + encoded_line_bytes
            self._entry_bytes.append((raw_bytes, wire_bytes))
            self._bytes += raw_bytes
            while self._bytes > 2 * 1024 * 1024 and self._entries:
                self._entries.popleft()
                self._bytes -= self._entry_bytes.popleft()[0]

    def after(self, number):
        with self._lock:
            if number >= self._counter:
                return {"entries": [], "next": self._counter}
            entries = []
            # Reserve the response wrapper, next cursor and separators. A
            # maximum-size escaped line is <100 KiB and always fits one page.
            size = 128
            for row, (_, wire_bytes) in zip(self._entries, self._entry_bytes):
                if row["id"] <= number:
                    continue
                if entries and size + wire_bytes + 2 > self.PAGE_BYTES:
                    break
                entries.append(dict(row))
                size += wire_bytes + 2
            # Advancing to _counter here would silently skip later pages.
            return {"entries": entries,
                    "next": entries[-1]["id"] if entries else self._counter}


class AuthorizedPaths:
    def __init__(self, data, sukusta):
        self.data, self.sukusta = Path(data), Path(sukusta)
        self._lock = threading.Lock()
        self._chosen = {}

    def authorize(self, paths):
        if not isinstance(paths, list) or not 1 <= len(paths) <= 128:
            raise RuntimeErrorResponse("Choose between 1 and 128 files or folders.")
        selected = []
        for value in paths:
            if not isinstance(value, str) or not value or len(value) > 4096 or "\0" in value:
                raise RuntimeErrorResponse("Invalid selected path.")
            candidate = Path(value)
            if not candidate.is_absolute():
                raise RuntimeErrorResponse("Selected paths must be absolute.")
            try:
                candidate = candidate.resolve(strict=True)
                if not (candidate.is_file() or candidate.is_dir()):
                    raise RuntimeErrorResponse("Choose a regular file or folder.")
            except OSError:
                raise RuntimeErrorResponse("The selected file is unavailable.") from None
            selected.append(str(candidate))
        with self._lock:
            for value in selected:
                self._chosen[value] = Path(value).is_dir()
        return selected

    def roots(self):
        base = {
            "sukusta": str(self.sukusta), "runtime": str(self.data),
            "extracted": str(self.sukusta / "extracted"),
            "models": str(self.sukusta / "extracted/3d_model"),
            "modded": str(self.sukusta / "modded"),
            "mods": str(self.sukusta / "mods"),
            "suit": str(self.sukusta / "suit"),
        }
        with self._lock:
            base.update({f"selected_{index + 1}": value for index, value in enumerate(self._chosen)})
        return base

    def allows(self, value):
        try:
            path = Path(value).expanduser().resolve()
        except (OSError, ValueError):
            return False
        if any(path == base or path.is_relative_to(base) for base in (self.data, self.sukusta)):
            return True
        with self._lock:
            return any(path == Path(chosen) or (directory and path.is_relative_to(Path(chosen)))
                       for chosen, directory in self._chosen.items())


def library_listing(list_dir, library):
    """The folder list of the tools, which starts in the library here; its options are those of the original."""
    return lambda path, **options: list_dir(path or str(library), **options)


def _json(handler, value, status=200):
    raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    if handler.command != "HEAD":
        handler.wfile.write(raw)


def _host_matches(handler):
    expected = f"127.0.0.1:{handler.server.server_port}"
    return handler.headers.get_all("Host", []) == [expected]


def _matches(value, expected):
    return secrets.compare_digest(value.encode("utf-8"), expected.encode("utf-8"))


def _body(handler):
    if handler.headers.get("Transfer-Encoding"):
        raise RuntimeErrorResponse("Chunked requests are unsupported.")
    if handler.headers.get_content_type() != "application/json":
        raise RuntimeErrorResponse("Use application/json.", 415)
    lengths = handler.headers.get_all("Content-Length", [])
    try:
        if len(lengths) != 1:
            raise ValueError()
        length = int(lengths[0])
    except (TypeError, ValueError):
        raise RuntimeErrorResponse("Invalid request length.") from None
    if not 0 < length <= MAX_BODY:
        raise RuntimeErrorResponse("Request is too large.", 413)
    try:
        value = json.loads(handler.rfile.read(length).decode("utf-8"))
    except (UnicodeError, ValueError):
        raise RuntimeErrorResponse("Invalid JSON.") from None
    if not isinstance(value, dict):
        raise RuntimeErrorResponse("Expected a JSON object.")
    return value


class OriginalMVRelay:
    """Single paired renderer. Commands are delivered at most once, in order."""

    def __init__(self):
        self.condition = threading.Condition()
        self.queue = deque()
        self.pending = {}
        self.token = None
        self.expires = self.seen = 0

    def pair(self, token):
        with self.condition:
            self.pending.clear()
            self.queue.clear()
            self.token = token
            self.seen = time.monotonic()
            self.expires = self.seen + PLAYCOVER_SESSION_SECONDS
            self.condition.notify_all()

    def exchange(self, token, body):
        with self.condition:
            if not self.token or not _matches(token, self.token) or time.monotonic() >= self.expires:
                return None
            self.seen = time.monotonic()
            reply = body.get("reply")
            if isinstance(reply, dict) and isinstance(reply.get("key"), str):
                slot = self.pending.get(reply["key"])
                if slot is not None and not slot:
                    slot.append(reply)
                    self.condition.notify_all()
            if not self.queue:
                self.condition.wait_for(lambda: self.queue or token != self.token, .75)
            if token != self.token:
                return None
            while self.queue:
                item = self.queue.popleft()
                if item["key"] in self.pending:
                    return item
            return {}

    def request(self, data):
        command = data.get("command")
        if data.get("version") != 1 or command not in ("status", "open", "close", "pause", "play", "seek", "previewEdits"):
            return {"error": "Unsupported original MV action."}
        with self.condition:
            now = time.monotonic()
            if not self.token or now >= self.expires or now - self.seen > 3:
                if command == "status":
                    return {"result": {"available": False, "phase": "idle", "actions": []}}
                return {"error": "PlayCover is not connected."}
            if len(self.pending) >= 4 or len(self.queue) >= 4:
                return {"error": "PlayCover is busy."}
            key = secrets.token_hex(16)
            slot = self.pending[key] = []
            self.queue.append({"key": key, "request": data})
            self.condition.notify_all()
            try:
                self.condition.wait_for(lambda: slot or key not in self.pending, 2)
                return slot[0] if slot else {"error": "PlayCover did not respond."}
            finally:
                self.pending.pop(key, None)


def playcover_mv_route(path, method):
    if path.startswith("/api/mv-studio/"):
        return True
    if path.startswith("/api/jobs/"):
        return method in ("GET", "HEAD") and path.endswith("/events")
    return method in ("GET", "HEAD") and (path.startswith("/static/") or path in {
        "/mv-studio", "/api/tools", "/api/i18n", "/api/fs/roots", "/api/fs/list",
        "/api/fs/image-preview", "/api/download",
    })


def secure_ui_handler(base, runtime, *, playcover=False):
    """Authenticate all local UI reads and reject foreign-origin writes."""
    def recovery_only():
        return getattr(runtime, "_error", None) == "COSTUME_RECOVERY_REQUIRED"

    class SecureUI(base):
        def log_message(self, *_args):
            pass

        def end_headers(self):
            if getattr(self, "_issue_cookie", False):
                self.send_header("Set-Cookie", COOKIE_NAME + "=" + runtime.ui_token + "; Path=/; HttpOnly; SameSite=Strict")
            if getattr(self, "_playcover_session", None):
                self.send_header("Set-Cookie", PLAYCOVER_COOKIE + "=" + self._playcover_session +
                                 "; Path=/; HttpOnly; SameSite=Strict")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            super().end_headers()

        def _authorize(self, write=False):
            self._issue_cookie = False
            self._playcover_session = None
            if not _host_matches(self):
                _json(self, {"error": "Invalid local host."}, 403)
                return False
            if write:
                expected = f"http://127.0.0.1:{self.server.server_port}"
                if self.headers.get_all("Origin", []) != [expected]:
                    _json(self, {"error": "Invalid local origin."}, 403)
                    return False
                lengths = self.headers.get_all("Content-Length", [])
                try:
                    length = int(lengths[0]) if len(lengths) == 1 else -1
                except ValueError:
                    length = -1
                limit = REQUEST_LIMITS.get(urlsplit(self.path).path, MIB)
                if self.headers.get("Transfer-Encoding") or not 0 <= length <= limit:
                    _json(self, {"error": "Invalid request length."}, 413)
                    return False
            self._renderer = False
            if playcover and write and self.path == "/playcover-editor/exchange":
                self._renderer = True
                return True  # The one-time code or renderer token is checked in do_POST.
            headers = self.headers.get_all("X-Elichika-Session", [])
            trusted_header = len(headers) == 1 and _matches(headers[0], runtime.ui_token)
            cookie = SimpleCookie()
            try:
                cookie.load(self.headers.get("Cookie", ""))
            except Exception:
                pass
            entry = cookie.get(COOKIE_NAME)
            trusted_cookie = entry is not None and _matches(entry.value, runtime.ui_token)
            if trusted_header or trusted_cookie:
                self._issue_cookie = trusted_header
                return True
            if playcover:
                path = urlsplit(self.path).path
                pair = self.headers.get_all(PLAYCOVER_PAIR_HEADER, [])
                if self.command == "GET" and path == "/mv-studio" and len(pair) == 1:
                    self._playcover_session = runtime.redeem_playcover_pair(pair[0])
                    if self._playcover_session:
                        return True
                entry = cookie.get(PLAYCOVER_COOKIE)
                if entry and runtime.is_playcover_session(entry.value):
                    if playcover_mv_route(path, self.command):
                        return True
                    _json(self, {"error": "PlayCover can access only the 3D MV editor."}, 403)
                    return False
            _json(self, {"error": "Open this panel from Elichika."}, 401)
            return False

        def do_GET(self):
            if self._authorize():
                if recovery_only():
                    path = urlsplit(self.path).path
                    if playcover:
                        return _json(self, {"error": "COSTUME_RECOVERY_REQUIRED"}, 409)
                    if path == "/api/tools":
                        from adminui.tools.registry import public_tools
                        return _json(self, {"tools": [t for t in public_tools(self._lang())
                                                      if t["id"] in ("backup", "restore")]})
                    if path.startswith("/api/") and not (path == "/api/options/restore" or
                                                         path.startswith("/api/jobs/") or
                                                         path.startswith("/api/i18n")):
                        return _json(self, {"error": "COSTUME_RECOVERY_REQUIRED"}, 409)
                if playcover and urlsplit(self.path).path == "/mv-studio":
                    query = urlsplit(self.path).query
                    self.path = "/?" + query
                return super().do_GET()

        def do_HEAD(self):
            if self._authorize():
                method = getattr(super(), "do_HEAD", None)
                if method:
                    return method()
                return _json(self, {"error": "Unsupported method."}, 405)

        def do_POST(self):
            if self._authorize(write=True):
                if recovery_only() and (playcover or urlsplit(self.path).path not in
                                        ("/api/run/backup", "/api/run/restore")):
                    self.close_connection = True
                    return _json(self, {"error": "COSTUME_RECOVERY_REQUIRED"}, 409)
                with runtime._lock:
                    console_busy = bool(runtime._console_job and runtime._console_job["running"])
                if console_busy:
                    return _json(self, {"error": "A Console operation is running. Retry after it finishes.",
                                        "reason": "DATABASE_MAINTENANCE_BUSY", "retryable": True}, 409)
                if playcover and self.path in ("/playcover-editor/exchange", "/playcover-editor/request"):
                    size = int(self.headers["Content-Length"])
                    if size > 16384:
                        self.close_connection = True
                        return _json(self, {}, 413)
                    try:
                        body = json.loads(self.rfile.read(size))
                        if not isinstance(body, dict):
                            raise ValueError()
                    except (ValueError, RecursionError):
                        return _json(self, {}, 400)
                    if self._renderer:
                        if isinstance(body.get("pair"), str):
                            with runtime._lock:
                                pair = runtime._playcover_pair
                                if not pair or time.monotonic() >= pair[1] or not _matches(body["pair"], pair[0]):
                                    return _json(self, {}, 403)
                                runtime._playcover_pair = None
                                token = secrets.token_urlsafe(32)
                                runtime.mv_relay.pair(token)
                            return _json(self, {"token": token})
                        token = self.headers.get("X-Elichika-MV", "")
                        response = runtime.mv_relay.exchange(token, body)
                        return _json(self, response or {}, 403 if response is None else 200)
                    return _json(self, runtime.mv_relay.request(body))
                return super().do_POST()

        def do_OPTIONS(self):
            return _json(self, {"error": "Cross-origin access is unavailable."}, 405)

    return SecureUI


class PreparingHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        return _json(self, {"error": "Server files are being prepared."}, 503)

    do_POST = do_GET


class _LoopbackHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # These private listeners already bind numeric 127.0.0.1. The stdlib
        # HTTPServer implementation performs an unnecessary reverse-DNS lookup
        # here, which can stall app startup on hosts without a PTR response.
        if self.server_address[0] != "127.0.0.1":
            raise ValueError("Private runtime listeners require numeric IPv4 loopback.")
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class ControlHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def _authorize(self):
        runtime = self.server.runtime
        auth = self.headers.get_all("Authorization", [])
        if not _host_matches(self):
            _json(self, {"error": "Invalid local host."}, 403)
            return False
        if self.headers.get_all("Origin", []):
            _json(self, {"error": "Use the native application controls."}, 403)
            return False
        if len(auth) != 1 or not _matches(auth[0], "Bearer " + runtime.token):
            _json(self, {"error": "Unauthorized."}, 401)
            return False
        return True

    def do_GET(self):
        if not self._authorize():
            return
        runtime = self.server.runtime
        url = urlsplit(self.path)
        if url.path == "/v1/state" and not url.query:
            return _json(self, runtime.state())
        if url.path == "/v1/console" and not url.query:
            return _json(self, runtime.console_state())
        if url.path == "/v1/server/config" and not url.query:
            if not runtime.state()["prepared"]:
                return _json(self, {"error": "Server files are not ready."}, 409)
            try:
                return _json(self, runtime.controller.network_config())
            except (OSError, ValueError):
                return _json(self, {"error": "Configuration could not be read. Retry after the current operation."}, 409)
        if url.path == "/v1/settings" and not url.query:
            return _json(self, runtime.settings())
        if url.path == "/v1/logs":
            values = parse_qs(url.query)
            try:
                if set(values) - {"after"} or len(values.get("after", ["0"])) != 1:
                    raise ValueError()
                after = int(values.get("after", ["0"])[0])
                if after < 0:
                    raise ValueError()
            except ValueError:
                return _json(self, {"error": "Invalid log cursor."}, 400)
            return _json(self, runtime.logs.after(after))
        return _json(self, {"error": "Not found."}, 404)

    def do_POST(self):
        if not self._authorize():
            return
        runtime = self.server.runtime
        try:
            value = _body(self)
            path = urlsplit(self.path)
            if path.query:
                raise RuntimeErrorResponse("Unexpected request query.")
            if path.path == "/v1/costume/recovery":
                if not (runtime._prepared and runtime._error == "COSTUME_RECOVERY_REQUIRED"
                        and not runtime.stop_event.is_set() and not runtime.controller.is_running()):
                    raise RuntimeErrorResponse("Recovery unavailable.", 409)
                if value and (set(value) != {"confirmation", "token"} or
                              value["confirmation"] != "UNDO_INTERRUPTED_INSTALL" or not value["token"]):
                    raise RuntimeErrorResponse("Review this installation again.", 409)
                if not runtime.controller.begin_job():
                    raise RuntimeErrorResponse("Server busy.", 409)
                try:
                    from adminui.costume_recovery import recover
                    result = recover(runtime.data, value.get("token"))
                finally:
                    runtime.controller.finish_job(False)
                return _json(self, result)
            if path.path == "/v1/files/authorize":
                if set(value) != {"paths"}:
                    raise RuntimeErrorResponse("Expected selected paths.")
                return _json(self, {"paths": runtime.paths.authorize(value["paths"])})
            if path.path == "/v1/server/config":
                return _json(self, runtime.controller.update_network_config(value))
            if path.path == "/v1/settings":
                return _json(self, runtime.update_settings(value))
            if path.path == "/v1/console/run":
                return _json(self, runtime.run_console(value), 202)
            if value:
                raise RuntimeErrorResponse("Unexpected request fields.")
            if path.path in ("/v1/home-preview/gl", "/v1/home-preview/jp", "/v1/home-preview/stop"):
                # ControlHandler only. Never forward tickets through either WebKit service.
                return _json(self, runtime.home_preview(path.path.rsplit("/", 1)[1]))
            if path.path == "/v1/playcover/pair":
                return _json(self, runtime.new_playcover_pair())
            if path.path == "/v1/management/stop":
                runtime.controller.disable_management()
                return _json(self, runtime.state(), 202)
            if path.path == "/v1/management/start":
                if runtime.stop_event.is_set() or not runtime.state()["prepared"] or runtime.state()["phase"] != "ready":
                    raise RuntimeErrorResponse("Server files are not ready.", 409)
                runtime.controller.enable_management(retry=True)
                return _json(self, runtime.state(), 202)
            if path.path == "/v1/console/cancel":
                return _json(self, runtime.cancel_console(), 202)
            if path.path == "/v1/server/start":
                runtime.controller.manual_start()
                return _json(self, runtime.state())
            if path.path == "/v1/server/restart":
                runtime.controller.manual_start(restart=True)
                return _json(self, runtime.state())
            if path.path == "/v1/server/stop":
                runtime.controller.manual_stop()
                return _json(self, runtime.state())
            if path.path == "/v1/shutdown":
                runtime.request_shutdown()
                return _json(self, {"ok": True})
            return _json(self, {"error": "Not found."}, 404)
        except RuntimeErrorResponse as error:
            return _json(self, {"error": localize_error(str(error), runtime.language)}, error.status)
        except Exception as error:
            from database_maintenance import BusyError
            if isinstance(error, BusyError):
                return _json(self, {"error": localize_error(str(error), runtime.language),
                                    "reason": error.reason, "retryable": True}, 409)
            runtime.logs.write("[action] " + str(error))
            return _json(self, {"error": localize_error(runtime.logs.redact(error), runtime.language)}, 400)

    def do_OPTIONS(self):
        return _json(self, {"error": "Cross-origin access is unavailable."}, 405)


class Runtime:
    def __init__(self, resources, data_dir, sukusta_dir, language="en", state_file=None):
        self.resources = Path(resources).resolve(strict=True)
        if language not in ("en", "ko", "ja", "zh"):
            raise ValueError("Unsupported language.")
        self.language = language
        self.data = Path(data_dir).expanduser().resolve()
        self.sukusta = Path(sukusta_dir).expanduser().resolve()
        bundle = next((parent for parent in self.resources.parents if parent.suffix == ".app"), self.resources)
        self.state_file = Path(state_file).resolve() if state_file else None
        if any(path == bundle or path.is_relative_to(bundle) for path in (self.data, self.sukusta)):
            raise ValueError("Live data must be outside the read-only application bundle.")
        if self.state_file and (self.state_file == bundle or self.state_file.is_relative_to(bundle)):
            raise ValueError("State files must be outside the application bundle.")
        self.data.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.sukusta.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.token, self.ui_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.logs = LogBuffer((self.token, self.ui_token),
                              translate=lambda line: localize_log_line(line, self.language))
        self.paths = AuthorizedPaths(self.data, self.sukusta)
        machine = platform.machine().lower()
        self.arch = "arm64" if machine in ("arm64", "aarch64") else "x86_64" if machine in ("x86_64", "amd64") else ""
        if not self.arch:
            raise ValueError("Unsupported CPU architecture.")
        self.binary = self.resources / "runtime" / self.arch / "bin/elichika"
        self.astcenc = self.resources / "runtime" / self.arch / "bin/astcenc"
        self.hca = self.resources / "runtime" / self.arch / "bin/libelichika_hca.dylib"
        self.texture65 = self.resources / "runtime" / self.arch / "bin/texture65"
        self._lock = threading.RLock()
        self._prepared = False
        self._phase = "preparing"
        self._error = None
        self._progress = {"stage": "preparing", "completed": 0, "total": 1}
        self._detail = "Preparing server files…"
        self._last_progress_write = 0
        self._servers, self._threads = {}, []
        self._prepare_thread = None
        self._instance_lock = None
        self._manager = None
        self.mv_relay = OriginalMVRelay()
        self._playcover_pair = None
        self._playcover_session = None
        self._console_job = None
        self._console_thread = None
        self._console_cancel = threading.Event()
        self.stop_event = threading.Event()
        self.controller = ServerController(self.binary, self.data, log=self.logs.write,
                                           ready=lambda: self._prepared and not self.stop_event.is_set(),
                                           started=self._publish_sifac)
        self._language_pending = False  # chosen before config.json existed
        self.settings_file = self.data / "app-settings.json"
        self.controller.set_auto_stop(self._read_auto_stop())

    def _read_auto_stop(self):
        try:
            minutes = json.loads(self.settings_file.read_text(encoding="utf-8"))["auto_stop_minutes"]
        except (OSError, ValueError, KeyError, TypeError):
            return 0
        return minutes if type(minutes) is int and 0 <= minutes <= MAX_AUTO_STOP_MINUTES else 0

    def settings(self):
        with self._lock:
            return {"language": self.language, "auto_stop_minutes": self.controller.state()["auto_stop_minutes"],
                    "locales": self.controller.locales()}

    def update_settings(self, value):
        if not value or set(value) - {"language", "auto_stop_minutes", "locales"}:
            raise RuntimeErrorResponse("Unexpected settings fields.")
        minutes, language = value.get("auto_stop_minutes", 0), value.get("language", self.language)
        if type(minutes) is not int or not 0 <= minutes <= MAX_AUTO_STOP_MINUTES:
            raise RuntimeErrorResponse("AUTO_STOP_INVALID")
        if language not in ("en", "ko", "ja", "zh"):
            raise RuntimeErrorResponse("Unsupported language.")
        if "locales" in value:
            if value["locales"] not in GAME_DATA_LOCALES:
                raise RuntimeErrorResponse("Unsupported game-data language.")
            self.controller.write_locales(value["locales"])
        with self._lock:
            if "auto_stop_minutes" in value:
                atomic_json(self.settings_file, {"auto_stop_minutes": minutes})
                self.controller.set_auto_stop(minutes)
            if "language" in value:
                self.language = language
                # The installers in this process read it for their next job.
                os.environ["SIFAS_LANG"] = language
                if self._prepared:
                    self.controller.write_webui_language(language)
                else:
                    self._language_pending = True
        return self.settings()

    def _progress_update(self, stage, completed, total, current=""):
        details = {
            "recovering": "Checking interrupted updates…", "copying_data": "Preparing game data…",
            "same_data": "Game data is already current.", "validating": "Checking game data…",
            "snapshot": "Backing up game data…", "merging": "Updating game data while preserving installed mods…",
            "verifying": "Verifying updated game data…", "publishing": "Applying verified game data…",
            "complete": "Game-data update complete.",
        }
        with self._lock:
            if self.stop_event.is_set() or self._phase != "preparing":
                return
        from payload_upgrade_progress import make_record
        if stage not in details or (stage == "complete" and (completed, total) != (1, 1)):
            return
        # Copying precedes the shared DB stages; use the same admission budget
        # as recovery rather than inventing an independent 0..100 scale.
        record = make_record("recovering" if stage == "copying_data" else stage,
                             completed, total, current)
        if stage == "same_data":
            record = {"stage": stage, "completed": 1, "total": 1, "current": "", "percent": None}
        elif record is not None:
            record["stage"] = stage
        if record is None:
            return
        with self._lock:
            if self.stop_event.is_set() or self._phase != "preparing":
                return
            self._detail = details[stage]
            previous = self._progress.get("percent") if self._progress else None
            if previous == 100 and stage != "complete":
                return
            if previous is not None and record.get("percent") is not None:
                record["percent"] = max(previous, record["percent"])
            self._progress = record
            now = time.monotonic()
            write = self.state_file and (completed == total or now - self._last_progress_write > .25)
            if write:
                self._last_progress_write = now
        if write:
            try:
                self._write_state()
            except BaseException:
                pass  # A UI state-file failure must not abort a database update.

    def state(self):
        with self._lock:
            server = self.controller.state()
            management = self.controller.management_state()
            from adminui.connection_help import connection_help, lan_urls
            urls = []
            if server.get("http_ready"):
                try:
                    urls = lan_urls(self.controller.network_config()["server_address"])
                except (ValueError, KeyError, OSError, RuntimeError):
                    pass
            tip = connection_help(self.data, server.get("http_ready"), server.get("status") == "starting",
                                  server.get("error") or self._error, mac=True)
            # The stored texts stay in English; only the copies sent to the app are put into its language.
            server["error"] = localize_error(server.get("error"), self.language)
            management["error"] = localize_error(management.get("error"), self.language)
            return {
                "phase": self._phase, "prepared": self._prepared,
                "lan_urls": urls,
                "connection_tip": tip.get(self.language, tip["en"]),
                "home_preview": self.home_preview_state(),
                "costume_recovery": self._error == "COSTUME_RECOVERY_REQUIRED",
                "busy": self._phase == "preparing" or self.controller.busy(),
                "server_running": server["running"], "error": localize_error(self._error, self.language),
                "detail": self._detail, "progress": dict(self._progress) if self._progress else None,
                "server": server, "data_dir": str(self.data), "sukusta_dir": str(self.sukusta),
                "runtime": {"pid": os.getpid(), "architecture": self.arch, "language": self.language},
                "console": self.console_state(),
                "log_file": str(self.logs.file.path) if self.logs.file else None,
                "management": management,
            }

    def console_state(self):
        with self._lock:
            job = dict(self._console_job) if self._console_job else None
            if job and job["progress"]:
                job["progress"] = dict(job["progress"])
            if job:
                job["error"] = localize_error(job.get("error"), self.language)
        enabled = None
        try:
            path = self.data / "config.json"
            if not path.is_symlink() and path.stat().st_size <= MAX_BODY:
                value = json.loads(path.read_text(encoding="utf-8")).get("cdn_cache")
                if type(value) is bool:
                    enabled = value
        except (OSError, ValueError, AttributeError):
            pass
        return {"cache_enabled": enabled, "job": job}

    def run_console(self, value):
        if set(value) - {"action", "region", "platform", "language", "confirmation", "reset_confirmation", "missing_only"}:
            raise RuntimeErrorResponse("Unexpected Console request fields.")
        action = value.get("action")
        archive_actions = ("download_archive", "download_archive_profile")
        download_actions = (*archive_actions, "download_packs")
        if not isinstance(action, str) or action not in (*CONSOLE_COMMANDS, *download_actions):
            raise RuntimeErrorResponse("Unknown Console action.")
        if value.get("confirmation") != "STOP_SERVER":
            raise RuntimeErrorResponse("Confirm that this action stops the game server.")
        missing_only = "missing_only" in value
        if missing_only and (action != "download_archive_profile" or value["missing_only"] is not True):
            raise RuntimeErrorResponse("The missing-only flag requires a selected Archive download and must be true.")
        region, platform, language = value.get("region"), value.get("platform"), value.get("language")
        if action in download_actions:
            if not isinstance(region, str) or region not in ("gl", "jp", "both"):
                raise RuntimeErrorResponse("Choose GL, JP, or both regions.")
            if action == "download_archive":
                if "platform" in value or "language" in value:
                    raise RuntimeErrorResponse("The full archive download only accepts a region.")
                # Compatibility for old native clients, using the same verified
                # individual-file downloader as the current Archive picker.
                platform, language = "both", "all"
            if not isinstance(platform, str) or platform not in ("android", "ios", "both"):
                raise RuntimeErrorResponse("Choose Android, iOS, or both game platforms.")
            allowed_languages = {"gl": ("all", "en", "ko", "zh"), "jp": ("all", "ja"), "both": ("all",)}
            if not isinstance(language, str) or language not in allowed_languages[region]:
                raise RuntimeErrorResponse("Choose a game language valid for the selected region; both regions require all languages.")
            if action in archive_actions:
                try:
                    load_source_config(self.resources / "python-app/archive-hosted-catalog.json")
                except DownloadError as error:
                    raise RuntimeErrorResponse(str(error)) from None
                arguments = ("download_archive_profile", region, platform, language)
                if missing_only:
                    arguments += ("missing-only",)
            else:
                arguments = (action, "4", "--region", region, "--platform", platform, "--language", language)
        else:
            if any(field in value for field in ("region", "platform", "language")):
                raise RuntimeErrorResponse("This action does not accept a download scope.")
            arguments = CONSOLE_COMMANDS[action]
        if action == "reset_server":
            if value.get("reset_confirmation") != "RESET_SERVER_AND_ACCOUNTS":
                raise RuntimeErrorResponse("Confirm removal of installed mods and reset of all account progress; logins are retained.")
        elif action == "reset_progress":
            if value.get("reset_confirmation") != "RESET_PROGRESS_ONLY":
                raise RuntimeErrorResponse("Confirm reset of progress for every account.")
        elif "reset_confirmation" in value:
            raise RuntimeErrorResponse("This action does not accept a reset confirmation.")
        with self._lock:
            if self.stop_event.is_set() or not self._prepared or self._phase != "ready":
                raise RuntimeErrorResponse("Server files are not ready.", 409)
            # The same lifecycle lock admits tool jobs, server starts and edits.
            # Reserve here, before returning, rather than racing worker startup.
            reservation = self.controller.reserve_console()
            self._console_cancel = threading.Event()
            self._console_job = {
                "id": secrets.token_hex(8), "action": action, "region": region,
                "platform": platform, "language": language,
                "status": "queued", "running": True, "exit_code": None,
                "cancellable": True,
                "message": "Waiting for the game server to stop…", "error": None,
                "progress": None, "started_at": time.time(), "finished_at": None,
            }
            thread = self._console_thread = threading.Thread(
                target=self._run_console, args=(reservation, action, arguments, self._console_cancel),
                name="macos-console-" + action, daemon=True)
            try:
                thread.start()
            except BaseException:
                self.controller.finish_console(reservation)
                self._console_job = None
                self._console_thread = None
                raise
        return self.console_state()

    def cancel_console(self):
        with self._lock:
            if self._console_job and self._console_job["running"]:
                if self._console_job["cancellable"]:
                    self._console_cancel.set()
                    self._console_job.update(status="cancelling", message="Cancelling the Console action…")
                else:
                    self._console_job["message"] = "Reset must finish restoring game data and account progress safely before quitting."
        return self.console_state()

    def _console_progress(self, stage, completed, total, current=""):
        from payload_upgrade_progress import make_record
        record = make_record("recovering" if stage == "copying_data" else stage,
                             completed, total, current)
        if record:
            record["stage"] = stage
            with self._lock:
                self._console_job["progress"] = record

    def _run_console(self, reservation, action, arguments, cancelled):
        from database_maintenance import guard
        code, error, process, protected_reset = None, None, None, False
        try:
            self.controller.stop_for_console(reservation)
            with guard(self.data):
                if cancelled.is_set():
                    return
                from costume_management import assert_safe_to_start
                assert_safe_to_start(self.data)
                if arguments[0] == "download_archive_profile":
                    region, platform, language = arguments[1:4]
                    missing_only = len(arguments) == 5
                    with self._lock:
                        message = ("Checking the server's game catalog…" if missing_only
                                   else "Preparing selected archive files…")
                        self._console_job.update(status="running", message=message)
                    self.logs.write("[console] Archive scope: " + " / ".join(arguments[1:]))
                    selection = {}
                    if missing_only:
                        from archive_profile_download_bridge import required_from_server

                        selection["required_names"] = required_from_server(
                            self.binary, self.data, region, platform, language,
                            cancelled=cancelled.is_set, env=fresh_macos_memory_env(os.environ))

                    def report_archive(packet):
                        record = console_progress_record(packet)
                        with self._lock:
                            self._console_job["progress"] = record
                            self._console_job["message"] = (
                                "Reading the selected archive file list…" if packet["stage"] in ("catalog", "profile") else
                                f"{packet['completed_files']} / {packet['total_files']} files · "
                                f"{byte_label(packet['completed_bytes'])} / {byte_label(packet['total_bytes'])}")
                    packs, workers = resolve_download_settings(self.data, self.sukusta)
                    result = run_from_config(self.resources / "python-app/archive-hosted-catalog.json", packs,
                                             region, platform, language, static_packs=self.data / "static",
                                             workers=workers, progress=report_archive, cancelled=cancelled.is_set, **selection)
                    self.logs.write(f"[console] Archive complete: {result['total_files']} verified files; "
                                    f"{result['downloaded_files']} downloaded, {result['reused_files']} reused.")
                    if result.get("local_unpublished_files"):
                        self.logs.write(f"[console] Retained {result['local_unpublished_files']} local files outside Archive.")
                    code = 0
                    return
                if not self.binary.is_file() or not os.access(self.binary, os.X_OK):
                    raise RuntimeError("Bundled server executable is unavailable.")
                cache_before = self.console_state()["cache_enabled"]
                if action == "cdn_cache_toggle" and cache_before is None:
                    raise RuntimeError("The CDN cache setting could not be read. Check config.json.")
                with self._lock:
                    self._console_job.update(status="running", message="Running " + action + "…")
                if action in ("reset_progress", "reset_server"):
                    with self._lock:
                        if cancelled.is_set():
                            return
                        protected_reset = True
                        self._console_job["cancellable"] = False
                if action == "reset_server":
                    self.logs.write("[console] Restoring bundled vanilla game data; installed mods will be removed.")
                    # Vanilla definitions and account progress are coupled.
                    # Once admitted, cancellation/quit must finish both stages.
                    install_payload(self.resources, self.data, self._console_progress, reset=True)
                    self.logs.write("[console] Resetting all account progress while retaining logins.")
                    with self._lock:
                        self._console_job.update(progress=None, message="Resetting account progress; logins are retained…")
                self.logs.write("[console] Running " + " ".join(arguments))
                # Fixed argv only; inherit the app's isolated process group so
                # native fallback cleanup covers this owned child as well.
                process = subprocess.Popen(
                    [str(self.binary), *arguments], cwd=self.data,
                    env=fresh_macos_memory_env(os.environ), stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", bufsize=1,
                    close_fds=True, start_new_session=False)

                def consume():
                    assert process.stdout is not None
                    try:
                        while True:
                            line = process.stdout.readline(16385)
                            if not line:
                                break
                            self.logs.write("[console] " + line.rstrip("\r\n"))
                    finally:
                        process.stdout.close()

                reader = threading.Thread(target=consume, name="macos-console-output", daemon=True)
                reader.start()
                while process.poll() is None:
                    try:
                        process.wait(timeout=.1)
                    except subprocess.TimeoutExpired:
                        pass
                    if cancelled.is_set() and not protected_reset and process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=4)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=2)
                        break
                code = process.wait()
                reader.join(timeout=1)
                if code != 0 and not cancelled.is_set():
                    raise RuntimeError(f"Console action exited with code {code}. Check the console.")
                if action == "cdn_cache_toggle" and not cancelled.is_set() and self.console_state()["cache_enabled"] != (not cache_before):
                    raise RuntimeError("CDN cache change was not saved to config.json. Check the console.")
        except Cancelled:
            cancelled.set()
            code = 130
        except Exception as failure:
            error = self.logs.redact(failure)
            self.logs.write("[console] " + error)
        finally:
            # Never release the operation barrier while its owned CLI can write.
            if process is not None and process.poll() is None:
                process.kill()
                code = process.wait()
            with self._lock:
                status = "error" if error else "cancelled" if cancelled.is_set() else "done"
                message = error or ("Cancelled. The game server remains stopped." if cancelled.is_set()
                                    else "Complete. The game server remains stopped.")
                self._console_job.update(status=status, running=False, exit_code=code,
                                         error=error, message=message, finished_at=time.time(), progress=None)
                self.controller.finish_console(reservation)
            self.logs.write("[console] " + message + (f" (exit {code})" if code is not None else ""))

    def _write_state(self):
        if self.state_file:
            state = self.state()
            # Native bootstrap capabilities belong only to authenticated control
            # responses, not optional diagnostics snapshots on disk.
            for role in ("server", "management"):
                state[role].pop("local_webui_token", None)
            atomic_json(self.state_file, state)

    def _claim_instance(self):
        import fcntl
        path = self.data / ".macos-runtime.lock"
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags, 0o600)
        try:
            info = os.fstat(descriptor)
            named = path.lstat()
            if not __import__("stat").S_ISREG(info.st_mode) or info.st_nlink != 1 or (info.st_dev, info.st_ino) != (named.st_dev, named.st_ino):
                raise RuntimeError("Invalid runtime lock.")
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.ftruncate(descriptor, 0)
            os.write(descriptor, str(os.getpid()).encode())
        except Exception:
            os.close(descriptor)
            raise RuntimeError("Another Elichika window is using this data folder.") from None
        self._instance_lock = descriptor

    def start(self):
        self._claim_instance()
        try:
            self.logs.attach(self.data / "logs/elichika.log")
            for name, handler in (("control", ControlHandler), ("admin", PreparingHandler), ("tools", PreparingHandler)):
                selected = handler if name == "control" else secure_ui_handler(handler, self)
                server = _LoopbackHTTPServer(("127.0.0.1", 0), selected)
                server.daemon_threads = True
                server.runtime = self
                self._servers[name] = server
            for name, server in self._servers.items():
                thread = threading.Thread(target=server.serve_forever, name="macos-http-" + name, daemon=True)
                thread.start()
                self._threads.append(thread)
            self._prepare_thread = threading.Thread(target=self._prepare, name="macos-prepare", daemon=True)
            self._prepare_thread.start()
            self._write_state()
            return self.readiness()
        except Exception:
            self.close()
            raise

    def readiness(self):
        return {
            "control_url": f"http://127.0.0.1:{self._servers['control'].server_port}",
            "admin_url": f"http://127.0.0.1:{self._servers['admin'].server_port}",
            "tools_url": f"http://127.0.0.1:{self._servers['tools'].server_port}",
            "token": self.token, "ui_token": self.ui_token,
            "data_dir": str(self.data), "sukusta_dir": str(self.sukusta),
        }

    def _prepare(self):
        try:
            self._prepare_data()
            if self.stop_event.is_set():
                return
            self._load_tools()
            with self._lock:
                self._prepared = True
                if self._language_pending:
                    self.controller.write_webui_language(self.language)
                self._phase, self._detail = "ready", "Ready."
                self._progress = None
            self.logs.write("[setup] Ready. The game server is stopped.")
        except Exception as error:
            # Keep the database restore/backup tools available while refusing
            # to merge or launch interrupted costume changes as normal data.
            if str(error) == "COSTUME_RECOVERY_REQUIRED" and not self.stop_event.is_set():
                # Restrict requests before any recovery handler can be reached.
                with self._lock:
                    self._error = "COSTUME_RECOVERY_REQUIRED"
                try:
                    self._load_tools()
                    with self._lock:
                        self._prepared = True
                except Exception as tools_error:
                    self.logs.write("[setup] " + str(tools_error))
            with self._lock:
                self._phase, self._error = "error", self.logs.redact(error)
                self._detail = "Server preparation failed."
                self._progress = None
            self.logs.write("[setup] " + str(error))
        finally:
            self._write_state()

    def _prepare_data(self):
        result = install_payload(self.resources, self.data, self._progress_update)
        from database_maintenance import guard
        with guard(self.data):
            install_tool_data(self.resources, self.data)
            ensure_config(self.data, self.sukusta, self.language)
        self.logs.write("[setup] Game data: " + result["action"])
        try:
            import sifac_install
            sifac_install.mend(self.data, lambda number, count: self.logs.write(
                f"[setup] Repairing the installed SIFAC stages: {number}/{count}"))
        except Exception as error:  # The server can run without them; the SIFAC tool repairs them too.
            self.logs.write(f"[setup] The SIFAC stages were not repaired: {error}")

    def _publish_sifac(self):
        """An iOS client that uses this server downloads its SIFAC cue data from it."""
        import sifac_runtime_data
        sifac_runtime_data.configure(self.resources / "sifac-runtime.zip")
        sifac_runtime_data.refresh(self.data, self.logs.write)

    def _load_tools(self):
        os.chdir(self.data)
        for name in tuple(os.environ):
            if name.startswith("PYTHON"):
                os.environ.pop(name, None)
        # The parent interpreter uses -I and an explicit trusted code path.
        # Legacy codec subprocesses also need that same in-bundle code while
        # excluding mutable cwd and user-site imports.
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
        os.environ["PYTHONNOUSERSITE"] = "1"
        os.environ["PYTHONSAFEPATH"] = "1"
        os.environ["PYTHONPATH"] = str(CODE_DIR)
        os.environ["SUKUSTA_DIR"] = str(self.sukusta)
        os.environ["ELICHIKA_MV_PRIVATE_CACHE"] = str(self.data / "cache" / "mv-studio")
        os.environ["SUKUSTA_BACKUP_ROOT"] = str(self.sukusta / "backup")
        os.environ["SIFAS_LANG"] = self.language
        os.environ["ELICHIKA_TOOL_MODE"] = "cli"
        os.environ["ASTCENC_BIN"] = str(self.astcenc)
        os.environ["ELICHIKA_HCA_LIBRARY"] = str(self.hca)
        os.environ["ELICHIKA_TEXTURE65_BIN"] = str(self.texture65)
        temporary = self.data / "cache/tmp"
        temporary.mkdir(parents=True, exist_ok=True)
        os.environ["TMPDIR"] = str(temporary)
        __import__("tempfile").tempdir = str(temporary)
        for name in ("numpy", "PIL", "UnityPy", "certifi"):
            importlib.import_module(name)
        import certifi
        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
        mimetypes.add_type("application/javascript", ".js")
        from adminui import jobs, serverctl
        serverctl.register_controller(self.controller)
        manager = jobs.JobManager(root=self.data)
        jobs.MANAGER = manager
        admin = importlib.import_module("adminui.server")
        tools = importlib.import_module("webtools.server")
        from webtools import jobs as mod_jobs, filebrowser
        manager.apple_costume_region = "both"
        admin.MANAGER = tools.MANAGER = mod_jobs.MANAGER = manager
        self._manager = manager
        filebrowser.allowed_roots = self.paths.roots
        filebrowser.is_within_allowed = self.paths.allows
        filebrowser.list_dir = library_listing(filebrowser.list_dir, self.sukusta)
        self._servers["admin"].RequestHandlerClass = secure_ui_handler(admin.Handler, self)
        self._servers["tools"].RequestHandlerClass = secure_ui_handler(tools.Handler, self, playcover=True)

    def home_preview_state(self):
        channel = getattr(self._manager, "apple_costume_channel", None)
        if channel is None:
            return "idle"
        if channel.session is None or getattr(self._manager, "apple_costume_session", None) is not channel.session:
            return "waiting"
        return channel.region

    def home_preview(self, action):
        with self._lock:
            manager = self._manager
            if manager is None:
                raise RuntimeErrorResponse("Editor unavailable.", 409)
            from webtools.core import apple_costume_channel as channel
            if action == "stop":
                channel.stop(manager)
                return {"ok": True}

            def allowed(region):
                return (region == action and self._manager is manager and self._prepared
                        and self._phase == "ready" and not self.stop_event.is_set())

            if action not in ("gl", "jp") or not allowed(action) or self.home_preview_state() != "idle":
                raise RuntimeErrorResponse("Home preview unavailable.", 409)
            port, _, key = channel.offer(manager, action, authorized=allowed)
            return {"code": f"{action.upper()}-{port}-{key.hex()}"}

    def new_playcover_pair(self):
        with self._lock:
            if not self._prepared or self._phase != "ready" or self.stop_event.is_set():
                raise RuntimeErrorResponse("The 3D MV editor is unavailable.", 409)
            code = secrets.token_urlsafe(16)
            self._playcover_pair = (code, time.monotonic() + PLAYCOVER_PAIR_SECONDS)
            port = self._servers["tools"].server_port
        return {"url": f"http://127.0.0.1:{port}/mv-studio?embedded=1&lang={self.language}#mv",
                "code": code, "expires_in": PLAYCOVER_PAIR_SECONDS}

    def redeem_playcover_pair(self, code):
        with self._lock:
            expected = self._playcover_pair
            if not expected or time.monotonic() >= expected[1] or not _matches(code, expected[0]):
                return None
            self._playcover_pair = None
            token = secrets.token_urlsafe(32)
            self._playcover_session = (token, time.monotonic() + PLAYCOVER_SESSION_SECONDS)
            return token

    def is_playcover_session(self, token):
        with self._lock:
            session = self._playcover_session
            return bool(session and time.monotonic() < session[1] and _matches(token, session[0]))

    def request_shutdown(self):
        self.stop_event.set()
        self.cancel_console()
        with self._lock:
            self._phase, self._detail = "stopping", "Stopping…"
            self._progress = None
        if self._manager:
            channel = getattr(self._manager, "apple_costume_channel", None)
            if channel is not None:
                channel.close()
            session = getattr(self._manager, "apple_costume_session", None)
            if session is not None:
                self._manager.apple_costume_session = None
                session.close()
            with self._manager._lock:
                for job in self._manager._jobs.values():
                    job.cancel_event.set()

    def close(self):
        self.request_shutdown()
        # An in-process payload transaction finishes its durable publication;
        # an owned CLI is terminated and reaped before lifecycle cleanup.
        if self._console_thread and self._console_thread is not threading.current_thread():
            self._console_thread.join()
        self.controller.close()
        for server in self._servers.values():
            if any(thread.is_alive() for thread in self._threads):
                server.shutdown()
            server.server_close()
        self._servers.clear()
        for thread in self._threads:
            thread.join(timeout=1)
        if self._prepare_thread and self._prepare_thread is not threading.current_thread():
            self._prepare_thread.join(timeout=1)
        if self.logs.file:
            self.logs.file.close()
        if self._instance_lock is not None:
            os.close(self._instance_lock)
            self._instance_lock = None


def _clean_owned_children():
    """Kill only descendants in this app's isolated POSIX process group."""
    pid = os.getpid()
    if os.getpgrp() != pid:
        return
    def remaining():
        try:
            probe = subprocess.Popen(["/bin/ps", "-axo", "pid=,pgid="], stdout=subprocess.PIPE, text=True)
            raw, _ = probe.communicate(timeout=2)
            return [int(row.split()[0]) for row in raw.splitlines()
                    if len(row.split()) == 2 and int(row.split()[1]) == pid and int(row.split()[0]) not in (pid, probe.pid)]
        except (OSError, subprocess.SubprocessError, ValueError):
            return []
    for sig, delay in ((signal.SIGTERM, 1.5), (signal.SIGKILL, .2)):
        for child in remaining():
            try:
                if os.getpgid(child) == pid:
                    os.kill(child, sig)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + delay
        while remaining() and time.monotonic() < deadline:
            time.sleep(.05)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--resources", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--sukusta-dir", required=True)
    parser.add_argument("--lang", choices=("en", "ko", "ja", "zh"), default="en")
    parser.add_argument("--state-file")
    parser.add_argument("--parent-pid", type=int)
    options = parser.parse_args(argv)
    parent = options.parent_pid or os.getppid()
    if os.getpgrp() != os.getpid():
        os.setsid()
    if os.getpgrp() != os.getpid():
        raise RuntimeError("The application could not isolate its child processes.")
    runtime = Runtime(options.resources, options.data_dir, options.sukusta_dir,
                      options.lang, options.state_file)
    def stop(_number, _frame):
        runtime.request_shutdown()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        ready = runtime.start()
        print("ELICHIKA_READY " + json.dumps(ready, separators=(",", ":")), flush=True)
        while not runtime.stop_event.wait(.25):
            if os.getppid() != parent:
                runtime.request_shutdown()
    finally:
        runtime.close()
        _clean_owned_children()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print("ELICHIKA_ERROR " + str(error), file=sys.stderr, flush=True)
        raise SystemExit(1)
