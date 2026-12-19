"""Opt-in public screen reader. The editor process retains its offline guard."""
import ipaddress
import json
import os
import socket
import sys


def public_connect(event, args):
    if event == "socket.connect":
        sock, address = args
        if sock.family not in (socket.AF_INET, socket.AF_INET6):
            raise PermissionError("공개 IP 연결만 허용합니다.")
        ip = ipaddress.ip_address(address[0])
        if not ip.is_global or ip.is_multicast:
            raise PermissionError("내부망 주소에는 연결할 수 없습니다.")


def main():
    from engine.fetcher_screen import screen

    # Resolve/connect to origins directly. An inherited HTTP proxy could
    # resolve a hostname independently of the checked socket destination.
    for key in tuple(os.environ):
        if key.lower() in {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}:
            os.environ.pop(key, None)
    os.environ["no_proxy"] = "*"
    sys.addaudithook(public_connect)
    try:
        body = json.load(sys.stdin)
        if body.get("phase") not in {"open", "query", "discover", "inspect_query"}:
            raise ValueError("공개 화면 조회 단계만 지원합니다.")
        result = screen(body)
    except (ValueError, OSError) as exc:
        result = {"error": str(exc)}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
