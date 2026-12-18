"""Process and system memory. Missing measurements stay null and never become zero."""
import os
import threading
from pathlib import Path

RESERVE = 3 * 1024 ** 3
APP_TARGET = 512 * 1024 ** 2


def snapshot(reader=None, cpu_reader=None):
    available, rss, *physical = (reader or _read)()
    cpu = cpu_reader() if cpu_reader else _cpu()
    commit, commit_limit = (None, None) if reader is not None else _windows_commit()
    return {"total": physical[0] if physical else None, "available": available, "rss": rss, "cpu": cpu,
            "commit_available": commit, "commit_limit": commit_limit,
            "reserve_ok": None if available is None else available >= RESERVE,
            "under_target": None if rss is None else rss < APP_TARGET,
            "target_bytes": APP_TARGET, "measured": available is not None or rss is not None}


def fits(available, model_bytes):
    if available is None or not isinstance(model_bytes, int):
        return False
    return available >= model_bytes + 1024 ** 3 + RESERVE


def process_rss(pid):
    """Resident set of one process. A missing process stays null."""
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        import psutil
        return int(psutil.Process(pid).memory_info().rss)
    except Exception:
        status = Path(f"/proc/{pid}/status")
        if not status.is_file():
            return None
        try:
            for line in status.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            return None
    return None


class PeakRss:
    """Keep the highest RSS seen while a process runs."""

    def __init__(self, pid, interval=0.05):
        self.pid = pid
        self.interval = interval
        self.peak = process_rss(pid)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.wait(self.interval):
            self._note(process_rss(self.pid))

    def _note(self, value):
        if not isinstance(value, int):
            return
        self.peak = value if self.peak is None else max(self.peak, value)

    def close(self):
        self._stop.set()
        self._thread.join(0.2)
        self._note(process_rss(self.pid))
        return self.peak


def emergency_reason(reading):
    """Only the 512 MiB emergency threshold, not a normal reserve target."""
    free = reading.get("available")
    commit = reading.get("commit_available")
    if commit is not None and commit <= APP_TARGET:
        return "Windows 커밋 메모리 긴급 보호"
    if free is not None and free <= APP_TARGET:
        return "시스템 RAM 긴급 보호"
    return ""


def lower_priority(process=None):
    try:
        import psutil
        proc = process or psutil.Process(os.getpid())
        proc.nice(10)
        return {"applied": True}
    except Exception:
        return {"applied": False, "reason": "프로세스 우선순위를 바꾸지 못했습니다."}


def _read():
    try:
        import psutil
        memory = psutil.virtual_memory()
        proc = psutil.Process()
        total = proc.memory_info().rss
        for child in proc.children(recursive=True):
            try:
                total += child.memory_info().rss
            except psutil.NoSuchProcess:
                continue
        return int(memory.available), int(total), int(memory.total)
    except Exception:
        return None, None


def _cpu():
    try:
        import psutil
        value = psutil.cpu_percent(interval=None)
        return None if value is None else float(value)
    except Exception:
        return None


def _windows_commit():
    """System-wide commit headroom, not pagefile free space or process quota."""
    if os.name != "nt":
        return None, None
    try:
        import ctypes
        from ctypes import wintypes

        class PerformanceInformation(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                *[(name, ctypes.c_size_t) for name in (
                    "CommitTotal", "CommitLimit", "CommitPeak", "PhysicalTotal",
                    "PhysicalAvailable", "SystemCache", "KernelTotal",
                    "KernelPaged", "KernelNonpaged", "PageSize")],
                ("HandleCount", wintypes.DWORD),
                ("ProcessCount", wintypes.DWORD),
                ("ThreadCount", wintypes.DWORD),
            ]

        info = PerformanceInformation()
        info.cb = ctypes.sizeof(info)
        get = ctypes.WinDLL("psapi", use_last_error=True).GetPerformanceInfo
        get.argtypes = [ctypes.POINTER(PerformanceInformation), wintypes.DWORD]
        get.restype = wintypes.BOOL
        if not get(ctypes.byref(info), info.cb) or not info.PageSize or not info.CommitLimit:
            return None, None
        return (max(0, info.CommitLimit - info.CommitTotal) * info.PageSize,
                info.CommitLimit * info.PageSize)
    except (OSError, AttributeError, ValueError):
        return None, None
