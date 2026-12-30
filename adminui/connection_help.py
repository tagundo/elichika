"""Small read-only diagnostic for the Mac launcher and integrated game."""
import json
import time

# Never return an address, path, pack name or arbitrary text from the record.
_TIPS = {
    "stopped": ("Start the server and return to the title screen.", "서버를 시작한 뒤 타이틀 화면에서 다시 접속하세요.", "サーバーを開始してタイトルから接続してください。"),
    "starting": ("Wait for the server to finish starting.", "서버가 시작될 때까지 기다리세요.", "サーバーが起動するまでお待ちください。"),
    "port": ("The port is in use. Close the other server and retry.", "포트를 사용 중인 다른 서버를 종료한 뒤 다시 시도하세요.", "同じポートの別のサーバーを終了して再試行してください。"),
    "idle": ("No recent game request. Try connecting from the title screen.", "최근 접속 기록이 없습니다. 타이틀 화면에서 접속해 보세요.", "最近の接続記録がありません。タイトルから接続してください。"),
    "address": ("No recent game request. Check the address in PlayCover and try again.", "최근 접속 기록이 없습니다. PlayCover 게임의 서버 주소를 확인한 뒤 다시 접속하세요.", "最近の接続記録がありません。PlayCoverの接続先を確認してください。"),
    "ok": ("The server answered the game recently.", "최근 게임 요청에 서버가 응답했습니다.", "最近ゲームに応答しました。"),
    "region": ("Check the game region and loaded languages.", "게임의 GL·JP 지역과 서버가 불러온 게임 데이터 언어를 확인하세요.", "ゲームの地域とサーバーの読み込み言語を確認してください。"),
    "client": ("Check the game version and region.", "게임 앱의 버전과 지역을 확인하세요.", "ゲームのバージョンと地域を確認してください。"),
    "account": ("Check the saved login in Accounts before reconnecting.", "계정 화면에서 기존 로그인 정보를 확인한 뒤 다시 접속하세요.", "アカウント画面でログイン情報を確認してください。"),
    "session": ("Return to the title screen and sign in again.", "타이틀 화면에서 다시 로그인하세요.", "タイトルから再ログインしてください。"),
    "files": ("Check the packs folder and fetch missing game files.", "팩 폴더를 확인하고 누락된 게임 파일을 받으세요.", "パックの場所を確認し不足ファイルを取得してください。"),
    "network": ("Check the network and retry the game file transfer.", "네트워크를 확인한 뒤 게임 파일 전송을 다시 시도하세요.", "ネットワークを確認してファイル転送を再試行してください。"),
    "space": ("Check free storage and folder access.", "남은 저장 공간과 폴더 권한을 확인하세요.", "空き容量とフォルダの権限を確認してください。"),
    "busy": ("Wait for other work to finish, then reconnect.", "다른 작업이 끝난 뒤 다시 접속하세요.", "他の処理が終わってから再接続してください。"),
    "error": ("Check the server log before retrying.", "서버 기록에서 오류를 확인한 뒤 다시 시도하세요.", "サーバーログを確認して再試行してください。"),
}
_GROUP = {reason: group for group, reasons in {
    "region": "wrong_region unknown_language", "client": "wrong_game unsupported_request",
    "account": "account_missing account_refused", "session": "session_replaced out_of_order",
    "busy": "too_slow busy stopping", "space": "disk_full storage_denied",
    "error": "data_broken server_error", "files": "file_missing file_broken",
    "network": "file_source file_cut",
}.items() for reason in reasons.split()}


def connection_help(root, ready, starting=False, error=None, *, mac=False):
    if starting:
        key = "starting"
    elif not ready:
        message = str(error).lower()
        conflict = any(word in message for word in ("already in use", "port_in_use", "address_in_use", "eaddrinuse"))
        key = "port" if conflict else "error" if error else "stopped"
    else:
        key = _recent(root) or ("address" if mac else "idle")
    return dict(kind=key, **dict(zip(("en", "ko", "ja"), _TIPS[key])))


def _recent(root):
    path = root / "game-contact.json"
    try:
        if path.is_symlink() or not path.is_file():
            return
        with path.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            return
        record = json.loads(raw)
        now = int(time.time() * 1000)
        start = max(record["started_at"], now - 300000)
        if record["version"] != 1 or not start <= record["last_contact_at"] <= now:
            return
        for failure in reversed(record["failures"]):
            if not failure.get("resolved") and start <= failure["at"] <= now:
                return _GROUP.get(failure["reason"], "error")
        if start <= record["last_success_at"] <= now:
            return "ok"
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return


def lan_urls(address):
    """Read Wi-Fi/Ethernet IPv4 addresses on Darwin without any network requests."""
    import socket
    import sys

    if sys.platform not in ("darwin", "ios") or not isinstance(address, str) or not address.startswith("0.0.0.0:"):
        return []
    port = address.split(":")[-1]
    if not port.isdecimal() or not 0 < int(port) <= 65535:
        return []
    urls = []
    try:
        import fcntl
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            for _, name in socket.if_nameindex():
                if not (name.startswith("en") and name[2:].isdigit() and len(name) < 16):
                    continue
                # Darwin SIOCGIFADDR, struct ifreq (16-byte name, sockaddr_in).
                try:
                    data = fcntl.ioctl(sock, 0xc0206921, name.encode("ascii").ljust(32, b"\0"))
                    if len(data) == 32 and data[17] == socket.AF_INET:
                        host = socket.inet_ntoa(data[20:24])
                        if not host.startswith(("127.", "169.254.", "0.")):
                            urls.append(f"http://{host}:{port}")
                except OSError:
                    continue
    except (ImportError, AttributeError, OSError, OverflowError):
        return []
    return sorted(set(urls))
