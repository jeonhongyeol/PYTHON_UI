"""Open the local PyNote web UI over an interactive SSH connection."""
import re
import shutil
import socket
import subprocess
import time
import webbrowser
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener


def ask_port(label, default):
    while True:
        value = input(f"{label} [{default}] ").strip() or str(default)
        if value.isascii() and value.isdecimal() and 1 <= int(value) <= 65535:
            return int(value)
        print("1~65535 사이의 포트 번호를 입력하세요.")


def available_local_port(port):
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def pynote_ready(opener, url):
    try:
        with opener.open(url, timeout=2) as response:
            return response.status == 200 and b"<title>PyNote" in response.read(16384)
    except (OSError, URLError):
        return False


def main():
    ssh = shutil.which("ssh")
    if not ssh:
        print("Windows OpenSSH Client가 필요합니다. Windows 선택적 기능에서 설치하세요.")
        return 1

    host = input("Linux 서버 IP 또는 호스트 이름 ").strip()
    login = input("SSH 사용자 이름 ").strip()
    if (not re.fullmatch(r"[A-Za-z0-9:][A-Za-z0-9.:%_-]*", host)
            or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", login)):
        print("서버 주소와 SSH 사용자 이름을 확인하세요.")
        return 2
    ssh_port = ask_port("SSH 포트", 22)
    remote_port = ask_port("서버의 PyNote 포트", 8731)
    local_port = ask_port("Windows 브라우저 포트", 18731)
    if not available_local_port(local_port):
        print(f"Windows 포트 {local_port}가 사용 중입니다. 다른 브라우저 포트를 지정하세요.")
        return 1

    url = f"http://127.0.0.1:{local_port}/"
    args = [ssh, "-N", "-T", "-o", "ExitOnForwardFailure=yes",
            "-p", str(ssh_port), "-L", f"127.0.0.1:{local_port}:127.0.0.1:{remote_port}",
            "-l", login, host]
    print("SSH 인증 요청이 나타나면 평소처럼 로그인하세요. 종료하려면 Ctrl+C를 누르세요.", flush=True)
    try:
        process = subprocess.Popen(args)
    except OSError as exc:
        print(f"SSH 실행 실패 · {exc}")
        return 1

    opener = build_opener(ProxyHandler({}))
    started = time.monotonic()
    warned = False
    try:
        while process.poll() is None:
            if pynote_ready(opener, url):
                print(f"PyNote 연결 완료 · {url}", flush=True)
                webbrowser.open(url)
                return process.wait()
            if not warned and time.monotonic() - started >= 20:
                print(f"PyNote 응답 대기 중 · SSH 인증과 서버의 포트 {remote_port}를 확인하세요.", flush=True)
                warned = True
            time.sleep(1)
        print(f"SSH 연결 종료 · 종료 코드 {process.returncode}")
        return process.returncode or 1
    except KeyboardInterrupt:
        return 0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait()


if __name__ == "__main__":
    raise SystemExit(main())
