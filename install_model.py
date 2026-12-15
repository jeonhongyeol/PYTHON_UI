import hashlib
import json
import os
import shutil
import zipfile
from pathlib import Path
from urllib.request import urlopen


def get(url):
    with urlopen(url, timeout=60) as f:
        return json.load(f)


def download(url, name, digest):
    if not digest:
        raise RuntimeError("Missing SHA256")
    temp = Path(name + ".part")
    h = hashlib.sha256()
    with urlopen(url, timeout=120) as src, temp.open("wb") as out:
        while chunk := src.read(1024**2):
            h.update(chunk)
            out.write(chunk)
            print(f"\r{name}: {out.tell() // 1024**2} MiB", end="", flush=True)
    print()
    if h.hexdigest() != digest.split(":")[-1]:
        raise RuntimeError("SHA256 mismatch")
    temp.replace(name)


def main():
    os.chdir(Path(__file__).resolve().parent)
    Path("Model").mkdir(exist_ok=True)
    if os.name == "nt" and not any(Path("runtime").rglob("llama-server.exe")):
        release = get("https://api.github.com/repos/ggml-org/llama.cpp/releases/latest")
        asset = next(
            a for a in release["assets"] if a["name"].endswith("-bin-win-cpu-x64.zip")
        )
        download(asset["browser_download_url"], "runtime.zip", asset["digest"])
        with zipfile.ZipFile("runtime.zip") as z:
            z.extractall("runtime")
        Path("runtime.zip").unlink()
    elif (
        os.name != "nt"
        and not shutil.which("llama-server")
        and not any(Path("runtime").rglob("llama-server"))
    ):
        print("Install recent llama-server on PATH before starting the app.")
    if not Path("Model/Qwen3.5-4B-Q4_K_M.gguf").exists():
        repo = "unsloth/Qwen3.5-4B-GGUF"
        meta = get("https://huggingface.co/api/models/" + repo + "?blobs=true")
        item = next(
            f
            for f in meta["siblings"]
            if f["rfilename"].lower() == "qwen3.5-4b-q4_k_m.gguf"
            and "mmproj" not in f["rfilename"].lower()
        )
        download(
            "https://huggingface.co/"
            + repo
            + "/resolve/"
            + meta["sha"]
            + "/"
            + item["rfilename"],
            "Model/Qwen3.5-4B-Q4_K_M.gguf",
            item["lfs"]["sha256"],
        )
    print("Done")


if __name__ == "__main__":
    main()
