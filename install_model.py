import hashlib
import json
import os
import shutil
import sys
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
    model = Path("Model/microsoft_Phi-4-mini-instruct-Q4_K_M.gguf")
    sha = "01999f17c39cc3074afae5e9c539bc82d45f2dd7faa3917c66cbef76fce8c0c2"
    if model.exists():
        with model.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                raise RuntimeError(
                    "Existing GGUF checksum mismatch. Move the file and run setup again."
                )
    else:
        print("Microsoft Phi-4-mini (MIT) - bartowski Q4_K_M GGUF")
        download(
            "https://huggingface.co/bartowski/microsoft_Phi-4-mini-instruct-GGUF/resolve/"
            "7ff82c2aaa4dde30121698a973765f39be5288c0/" + model.name,
            str(model),
            sha,
        )
    if "--single" not in sys.argv:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "script"))
        from engine.model_profiles import defaults

        revisions = {
            "lfm3-1.7b": "cd0c74c575b5c416f3011b5b4c298077f26ca8c2",
            "granite-4.2-3b": "c40945d71cd90f249a56985e8155551a9188dc30",
        }
        for row in defaults():
            if row["id"] not in revisions:
                continue
            path = Path("Model") / row["filename"]
            if path.exists():
                with path.open("rb") as stream:
                    if (
                        hashlib.file_digest(stream, "sha256").hexdigest()
                        != row["sha256"]
                    ):
                        raise RuntimeError("Checksum mismatch: " + str(path))
                continue
            print(row["name"], row["license"], row["license_note"])
            url = row["url"].replace(
                "/resolve/main/", "/resolve/" + revisions[row["id"]] + "/"
            )
            download(url, str(path), row["sha256"])
    print("Done")


if __name__ == "__main__":
    main()
