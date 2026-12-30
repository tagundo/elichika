"""Fixed authenticated panel origins; bind the pair atomically before serving."""
from http.server import ThreadingHTTPServer
import socket
from socketserver import TCPServer
from urllib.parse import urlencode

from elichika_ios.security import authenticated_handler

PANEL_PORTS = (("admin", 8772), ("tools", 8770))
IN_USE = {
    "en": ("Another app on this device is already running the local server. The Global and Japanese Elichika apps use the same "
           "addresses, so only one of them can run at a time. Close the other app completely, then tap Retry setup."),
    "ko": ("이 기기의 다른 앱이 이미 로컬 서버를 실행하고 있습니다. 글로벌판과 일본판 Elichika 앱은 같은 주소를 쓰므로 한 번에 하나만 "
           "실행할 수 있습니다. 다른 앱을 완전히 종료한 뒤 '준비 다시 시도'를 누르세요."),
    "ja": ("このデバイスの別のアプリがすでにローカルサーバーを起動しています。グローバル版と日本版のElichikaアプリは同じアドレスを使うため、"
           "同時に起動できるのは一つだけです。もう一方のアプリを完全に終了してから「セットアップを再試行」を押してください。"),
}


class PortInUse(RuntimeError):
    """Another app owns the server or a panel port. The text is for the player."""

    def __init__(self, language="en"):
        super().__init__(IN_USE.get(language, IN_USE["en"]))


def require_free_ports(listen_address, language="en", *, ports=None):
    """Stop before the long preparation when another app already answers on one of this app's ports.

    Connecting also finds a listener on 0.0.0.0, which a bind would not, and one of an app that iOS has suspended.
    """
    game = int(listen_address.rpartition(":")[2])
    for port in (game, *(port for _, port in PANEL_PORTS)) if ports is None else ports:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
        except OSError:
            continue
        raise PortInUse(language)


class _LoopbackHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # HTTPServer performs a reverse lookup even for a numeric loopback.
        # These authenticated panels use their numeric endpoint throughout.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def bind_panels(modules, token, language="en", experimental_device=False, *, ports=None, management=None, region=None):
    """Bind the contract ports, or explicit isolated fixture ports in host tests.

    The runtime never supplies an override. Port zero and fallback allocation
    are forbidden: a changed origin would lose access to Web Storage settings.
    A partial bind failure closes all sockets already owned by this call.
    """
    selected = tuple(port for _, port in PANEL_PORTS) if ports is None else tuple(ports)
    if len(modules) != len(PANEL_PORTS) or len(selected) != len(PANEL_PORTS):
        raise ValueError("Both admin and tools listeners are required")
    if any(type(port) is not int or not 1 <= port <= 65535 for port in selected) or len(set(selected)) != len(selected):
        raise ValueError("Panel ports must be distinct fixed TCP ports; automatic allocation is forbidden")
    servers = []
    try:
        for (name, _), port, module in zip(PANEL_PORTS, selected, modules):
            handler = authenticated_handler(module.Handler, token, language, experimental_device,
                                            management=management if name == "admin" else None,
                                            region=region if name == "tools" else None)
            try:
                server = _LoopbackHTTPServer(("127.0.0.1", port), handler)
            except OSError as error:
                detail = error.strerror or str(error)
                raise RuntimeError(f"The {name} panel could not bind 127.0.0.1:{port}: {detail}") from error
            server.daemon_threads = True
            servers.append(server)
        return servers
    except BaseException:
        for server in servers:
            server.server_close()
        raise


def panel_urls(servers, token):
    return ["http://127.0.0.1:%d/?%s" % (server.server_port, urlencode({"session": token})) for server in servers]
