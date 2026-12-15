"""Linux standard-library benchmark on disposable synthetic Python projects."""
import argparse
import json
import resource
import tempfile
from datetime import datetime, timezone
from math import ceil
from pathlib import Path
from time import perf_counter

from server import Workspace, options


def measure(count, repeats):
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        root = base / "das"
        for n in range(count):
            folder = root / f"group_{n // 100}"
            folder.mkdir(exist_ok=True, parents=True)
            (folder / f"job_{n}.py").write_text(
                f"import requests\ndef collect_{n:06d}(url):\n"
                "    response = requests.get(url, timeout=10)\n"
                "    response.raise_for_status()\n    return response.json()\n",
                encoding="utf-8")
        workspace = Workspace(root, base / "state")
        report = {"utc": datetime.now(timezone.utc).isoformat(), "files": count, "repeats": repeats}
        for key in ("initial_ms", "rescan_ms"):
            start = perf_counter()
            status = workspace.start(options({}), background=False)
            report[key] = round((perf_counter() - start) * 1000, 2)
            if status["error"] or status["stats"]["python"] != count:
                raise RuntimeError(status)
        for action in ("ask", "complete", "search"):
            samples = []
            for i in range(repeats):
                n = i * count // repeats
                name = f"collect_{n:06d}"
                body = {"question": name + " 정의", "prefix": name[:-1]}
                start = perf_counter()
                result = workspace.handle(action, body)
                samples.append(1000 * (perf_counter() - start))
                if action == "complete":
                    valid = any(c["text"].startswith(name[:-1]) for c in result["choices"])
                else:
                    valid = result["hits"][0]["name"] == name
                    if action == "ask":
                        valid &= f"job_{n}.py:2" in result["text"]
                if not valid:
                    raise RuntimeError(f"{action}: {name}")
            report[action + "_p95_ms"] = round(sorted(samples)[ceil(.95 * repeats)-1], 3)
        report["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", type=int, default=1000)
    parser.add_argument("--repeats", type=int, default=30)
    args = parser.parse_args()
    if not 1 <= args.files <= 20000 or not 1 <= args.repeats <= 500:
        parser.error("files: 1..20000, repeats: 1..500")
    print(json.dumps(measure(args.files, args.repeats)))
