"""Process and system memory. Missing measurements stay null and never become zero."""
import os

RESERVE = 3 * 1024 ** 3
APP_TARGET = 512 * 1024 ** 2


def snapshot(reader=None, cpu_reader=None):
    available, rss, *physical = (reader or _read)()
    cpu = cpu_reader() if cpu_reader else _cpu()
    return {"total": physical[0] if physical else None, "available": available, "rss": rss, "cpu": cpu,
            "reserve_ok": None if available is None else available >= RESERVE,
            "under_target": None if rss is None else rss < APP_TARGET,
            "target_bytes": APP_TARGET, "measured": available is not None or rss is not None}


def fits(available, model_bytes):
    if available is None or not isinstance(model_bytes, int):
        return False
    return available >= model_bytes + 1024 ** 3 + RESERVE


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
