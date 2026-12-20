"""Session-only, bounded inference throughput measurements."""

from collections import deque
from statistics import median


class ThreadBudget:
    def __init__(self):
        self.samples = deque(maxlen=24)

    def observe(self, model, context, threads, timing):
        count = timing.get("predicted_n") or 0
        ms = timing.get("predicted_ms") or 0
        if count >= 64 and ms > 0:
            self.samples.append((model, context, threads, count * 1000 / ms))

    def choose(self, model, context, settings, cap, mem, reserve, sampled_cpu=None, *, cpu_priority=False):
        if cap <= 1 or not settings["start"]:
            return cap
        available = mem.get("available")
        cpu = max(mem.get("cpu") or 0, sampled_cpu or 0)
        if (
            available is None
            or available - reserve < 1024**3
            or cpu is not None
            and cpu >= settings["start"] * (1 if cpu_priority else 0.8)
        ):
            return 1
        if cpu is not None and cpu >= settings["start"] * (0.8 if cpu_priority else 0.55):
            return min(2, cap)
        rates = {}
        for name, size, n, speed in self.samples:
            if (model, context) == (name, size) and n <= cap:
                rates.setdefault(n, []).append(speed)
        if len(rates.get(cap, [])) >= 3:
            baseline = median(rates[cap])
            return min(
                n
                for n, values in rates.items()
                if len(values) >= 3 and median(values) >= baseline * 0.95
            )
        return cap
