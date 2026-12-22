"""Isolated public screen reader. The editor process retains its offline guard."""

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


def preview_chrome(url):
    """Open an explicit public page in a separate Windows Chrome guest window."""
    from engine.fetcher_screen import _page_url
    from pathlib import Path
    import subprocess
    from urllib.parse import urlsplit

    url = _page_url(url)
    target = urlsplit(url)
    addresses = socket.getaddrinfo(
        target.hostname, target.port or 443, type=socket.SOCK_STREAM
    )
    if not addresses:
        raise ValueError("주소의 공개 IP를 확인하지 못했습니다.")
    for _, _, _, _, address in addresses:
        ip = ipaddress.ip_address(address[0])
        if not ip.is_global or ip.is_multicast:
            raise ValueError("내부망 주소에는 연결할 수 없습니다.")
    for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if not os.environ.get(key):
            continue
        chrome = Path(os.environ[key]) / "Google/Chrome/Application/chrome.exe"
        if chrome.is_file():
            subprocess.Popen(
                [str(chrome), "--guest", "--new-window", url],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return "Chrome 창 열기 요청 완료"
    return "Chrome 설치 경로를 찾지 못해 화면 분석만 진행했습니다."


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
        preview = ""
        if (
            sys.platform == "win32"
            and body["phase"] == "open"
            and body.get("show_chrome") is True
            and not body.get("html")
        ):
            try:
                preview = preview_chrome(body.get("url"))
            except OSError:
                preview = "Chrome 창을 열지 못해 화면 분석만 진행했습니다."
        result = screen(body)
        if preview:
            result["preview_status"] = preview
    except (ValueError, OSError) as exc:
        result = {"error": str(exc)}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
