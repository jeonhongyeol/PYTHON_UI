"""Application network boundary. Native subprocesses also need OS isolation for high assurance."""
import ipaddress
import sys
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise PermissionError("오프라인 AI: HTTP 리다이렉트를 허용하지 않습니다.")


def local_opener():
    return build_opener(ProxyHandler({}), NoRedirect())


def loopback(host):
    # Do not resolve arbitrary domain names, even if they might resolve locally.
    if isinstance(host, bytes):
        try:
            host = host.decode("ascii")
        except UnicodeError:
            return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except (ValueError, TypeError):
        return False


def require_local_url(url):
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    if (parts.scheme != "http" or not loopback(parts.hostname)
            or parts.username is not None or parts.password is not None or not parts.port
            or parts.fragment):
        raise PermissionError("오프라인 AI: 이 PC의 루프백 HTTP 주소만 허용합니다.")
    return url


def network_guard(event, args):
    if event in ("socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg"):
        address = args[1]
        if not isinstance(address, tuple) or not address or not loopback(address[0]):
            raise PermissionError("오프라인 작업 중 외부 네트워크 연결을 차단했습니다.")
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo"):
        address = args[0]
        host = address[0] if isinstance(address, tuple) and address else address
        if not loopback(host):
            raise PermissionError("오프라인 작업 중 외부 DNS 조회를 차단했습니다.")


def enforce_offline(local_socket=None):
    """Enable once in the server process, not in the separate installer."""
    if local_socket is None:
        sys.addaudithook(network_guard)
        return

    import socket

    def guard(event, args):
        if (event == "socket.bind" and args[0].family == socket.AF_UNIX
                and args[1] == local_socket):
            return
        network_guard(event, args)

    sys.addaudithook(guard)
