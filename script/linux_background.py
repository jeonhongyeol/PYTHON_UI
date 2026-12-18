"""Manage the background instance started by start_linux.sh."""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def process_start(proc):
    fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
    if fields[0] == "Z":
        raise ProcessLookupError()
    return fields[19]


def main():
    mode, folder, *command = sys.argv[1:]
    folder = Path(folder)
    pid_file = folder / "server.pid"
    log_file = folder / "server.log"
    if mode == "--background":
        if pid_file.is_symlink() or log_file.is_symlink():
            raise SystemExit("백그라운드 기록 경로의 심볼릭 링크를 확인하세요.")
        with log_file.open("wb") as log:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                start_new_session=True, pass_fds=(9,),
            )
        pid_file.write_text(str(process.pid), encoding="ascii")
        print(f"PyNote 시작 중 · PID {process.pid}\n로그 · {log_file}")
        return

    try:
        if pid_file.is_symlink():
            raise SystemExit("PID 경로가 심볼릭 링크입니다.")
        pid = int(pid_file.read_text(encoding="ascii"))
        if pid <= 1:
            raise ValueError("잘못된 PID")
        pidfd_open = getattr(os, "pidfd_open", None)
        with_pid = None
        if pidfd_open is not None:
            try:
                with_pid = pidfd_open(pid)
            except OSError as exc:
                import errno
                if exc.errno != errno.ENOSYS:
                    raise
        try:
            launcher = Path(__file__).resolve().parents[1] / "start_linux.sh"
            lock = Path(f"/proc/{pid}/fd/9")
            proc = lock.parents[1]
            start = process_start(proc)
            if not lock.exists() or not lock.samefile(launcher):
                raise ProcessLookupError()
            if mode == "--stop":
                if with_pid is not None:
                    signal.pidfd_send_signal(with_pid, signal.SIGINT)
                else:
                    current = process_start(proc)
                    if start != current or not lock.samefile(launcher):
                        raise ProcessLookupError()
                    os.kill(pid, signal.SIGINT)
                for _ in range(50):
                    try:
                        if process_start(proc) != start:
                            break
                    except (FileNotFoundError, ProcessLookupError):
                        break
                    time.sleep(0.1)
                else:
                    print("종료 요청을 보냈습니다. 잠시 후 --status로 확인하세요.")
                    return
                print("PyNote가 종료됐습니다.")
            else:
                print(f"PyNote 프로세스 실행 중 · PID {pid}\n로그 · {log_file}")
        finally:
            if with_pid is not None:
                os.close(with_pid)
    except (FileNotFoundError, ProcessLookupError, ValueError):
        print("실행 중인 PyNote 백그라운드 서버가 없습니다.")
    except PermissionError:
        raise SystemExit("PyNote 실행 계정에서 상태를 확인하거나 종료하세요.") from None


if __name__ == "__main__":
    main()
