"""Install verified CPU runtime and GGUF files without loading weights into memory."""

import argparse
import hashlib
import json
import os
import shutil
import ssl
import subprocess
import sys
import time
import zipfile
from http.client import IncompleteRead
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "script"))
from engine.model_profiles import defaults, optional, QWEN35_ID, QWEN35_REVISION

RUNTIME = "https://github.com/ggml-org/llama.cpp/releases/download/b13358/llama-b13358-bin-win-cpu-x64.zip"
RUNTIME_SHA = "ac4bc027dd63c53e43baf0f9eedaeeedafc0e4abe71e482c0443bbc22fc500c6"
RUNTIME_BYTES = 27351433
REVISIONS = {
    "phi4-mini": "7ff82c2aaa4dde30121698a973765f39be5288c0",
    "lfm3-1.7b": "cd0c74c575b5c416f3011b5b4c298077f26ca8c2",
    "granite-4.2-3b": "c40945d71cd90f249a56985e8155551a9188dc30",
}
CACHE = Path(".pynote")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def windows_fetch(url, part, size):
    curl = Path(os.environ["SystemRoot"]) / "System32" / "curl.exe"
    if not curl.is_file():
        raise ValueError(
            "Windows curl.exe를 찾을 수 없습니다. 인증서 관리자에게 문의하세요."
        )
    print(
        "인증서 호환성 문제 · Windows curl로 HTTPS 검증 후 다시 받습니다.", flush=True
    )
    if part.exists() and part.stat().st_size > size:
        part.unlink()
    command = [
        str(curl),
        "-q",
        "--fail",
        "--location",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "--connect-timeout",
        "30",
        "--speed-limit",
        "1",
        "--speed-time",
        "90",
        "--max-filesize",
        str(size),
        "--progress-bar",
        "--continue-at",
        "-",
        "--output",
        str(part),
        "--url",
        url,
    ]
    result = subprocess.run(command, check=False)
    if result.returncode == 60:
        raise ValueError(
            "Windows에서도 인증서 확인 실패 · 회사 IT 담당자에게 인증서 체인 확인을 요청하세요."
        )
    if result.returncode:
        if result.returncode == 33:
            part.unlink(missing_ok=True)
        raise OSError(f"Windows curl 다운로드 실패 (코드 {result.returncode})")


def fetch(url, part, size):
    offset = part.stat().st_size if part.exists() else 0
    if offset == size:
        return
    if offset > size:
        offset = 0
    if shutil.disk_usage(part.parent).free < size - offset + 64 * 1024**2:
        raise OSError("다운로드할 디스크 공간이 부족합니다.")
    request = Request(url, headers={"Range": f"bytes={offset}-"} if offset else {})
    try:
        response = urlopen(request, timeout=45)
    except (URLError, ssl.SSLCertVerificationError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(exc, ssl.SSLCertVerificationError):
            reason = exc
        if (
            sys.platform == "win32"
            and isinstance(reason, ssl.SSLCertVerificationError)
            and "missing authority key identifier" in str(reason).lower()
        ):
            return windows_fetch(url, part, size)
        raise
    with response as src:
        if src.status == 206:
            if not src.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                raise OSError("이어받기 위치가 맞지 않습니다.")
        elif src.status == 200:
            offset = 0
        else:
            raise OSError("다운로드 응답 오류")
        with part.open("ab" if offset else "wb") as out:
            while chunk := src.read(1024**2):
                if out.tell() + len(chunk) > size:
                    raise OSError("예상보다 큰 다운로드를 중지했습니다.")
                out.write(chunk)
                if out.tell() // 1048576 % 64 == 0:
                    print(
                        f"{part.name} {out.tell() // 1048576}/{size // 1048576} MiB",
                        flush=True,
                    )


def download(url, path, sha, size):
    part = path.with_name(path.name + ".part")
    if part.is_symlink():
        raise ValueError("링크 파일에 다운로드할 수 없습니다.")
    for attempt in range(3):
        try:
            fetch(url, part, size)
            if part.stat().st_size != size:
                raise OSError("다운로드가 중단됐습니다.")
            if digest(part) != sha:
                part.unlink()
                raise OSError("SHA-256 불일치")
            part.replace(path)
            return
        except (OSError, IncompleteRead) as exc:
            if isinstance(exc, HTTPError) and exc.code == 416:
                part.unlink(missing_ok=True)
            if (
                attempt == 2
                or isinstance(exc, PermissionError)
                or isinstance(exc, HTTPError)
                and exc.code in (401, 403, 404)
            ):
                raise
            print(f"다운로드 재시도 {attempt + 1}/2", flush=True)
            time.sleep(2**attempt)


def stamp(path, sha):
    info = path.stat()
    return [info.st_size, info.st_mtime_ns, sha]


def backup(path):
    saved = CACHE / (path.name + "." + str(time.time_ns()) + ".bak")
    path.rename(saved)
    print("기존 파일 보존:", saved, flush=True)
    return saved


def ensure_file(path, url, sha, size, verified, force=False, offline=False):
    if path.is_symlink():
        raise ValueError("모델과 캐시는 일반 파일이어야 합니다.")
    key = str(path)
    if path.exists():
        if not path.is_file():
            raise ValueError("파일 경로를 확인하세요.")
        if path.stat().st_size == size and (
            (not force and verified.get(key) == stamp(path, sha)) or digest(path) == sha
        ):
            verified[key] = stamp(path, sha)
            return
        backup(path)
    if offline:
        raise OSError(f"오프라인 모드에서 {path.name} 복구 대기")
    download(url, path, sha, size)
    verified[key] = stamp(path, sha)


def probe(binary):
    try:
        return (
            subprocess.run(
                [str(binary.resolve()), "--version"],
                capture_output=True,
                timeout=12,
                check=False,
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


def runtime(verified, force=False, offline=False):
    folder = Path("runtime")
    binary = next(folder.rglob("llama-server.exe"), None)
    recorded = verified.get("runtime_files")
    # Existing installations may predate the bundle manifest.
    intact = not recorded or (
        isinstance(recorded, dict)
        and all(
            (folder / name).is_file() and stamp(folder / name, "") == meta
            for name, meta in recorded.items()
        )
    )
    if binary and not force and intact and probe(binary):
        return
    path = CACHE / "llama-b13358.zip"
    ensure_file(
        path, RUNTIME, RUNTIME_SHA, RUNTIME_BYTES, verified, force=True, offline=offline
    )
    with TemporaryDirectory(dir=CACHE) as staging:
        new = Path(staging) / "runtime"
        with zipfile.ZipFile(path) as archive:
            archive.extractall(new)
        if not probe(new / "llama-server.exe"):
            raise OSError(
                "llama-server 자체 검사 실패. Windows x64 CPU 호환성을 확인하세요."
            )
        files = {
            str(item.relative_to(new)): stamp(item, "")
            for item in new.rglob("*")
            if item.is_file()
        }
        if (
            folder.exists()
            and all(
                (folder / name).is_file()
                and digest(folder / name) == digest(new / name)
                for name in files
            )
            and binary
            and probe(binary)
        ):
            verified["runtime_files"] = {
                name: stamp(folder / name, "") for name in files
            }
            return
        previous = backup(folder) if folder.exists() else None
        try:
            new.rename(folder)
            verified["runtime_files"] = files
        except OSError:
            if previous:
                previous.rename(folder)
            raise


def prepare(single=False, force=False, offline=False, *, qwen35=False):
    CACHE.mkdir(exist_ok=True)
    Path("Model").mkdir(exist_ok=True)
    manifest = CACHE / "verified.json"
    try:
        verified = json.loads(manifest.read_text(encoding="utf8"))
        if not isinstance(verified, dict):
            verified = {}
    except (OSError, ValueError):
        verified = {}
    errors = []
    if os.name == "nt":
        try:
            runtime(verified, force, offline)
        except (OSError, ValueError, zipfile.BadZipFile, IncompleteRead) as exc:
            errors.append(f"llama.cpp: {exc}")
    rows = {r["id"]: r for r in defaults()}
    revisions = REVISIONS
    if qwen35:
        rows = {r["id"]: r for r in optional()}
        revisions = {QWEN35_ID: QWEN35_REVISION}
    for key, revision in revisions.items():
        if single and not qwen35 and key != "phi4-mini":
            continue
        row = rows[key]
        print(row["name"], row["license"], row["license_note"], flush=True)
        try:
            ensure_file(
                Path("Model") / row["filename"],
                row["url"].replace("/resolve/main/", f"/resolve/{revision}/"),
                row["sha256"],
                row["bytes"],
                verified,
                force,
                offline,
            )
        except (OSError, ValueError, IncompleteRead) as exc:
            errors.append(f"{key}: {exc}")
    tmp = manifest.with_suffix(".tmp")
    tmp.write_text(json.dumps(verified), encoding="utf8")
    tmp.replace(manifest)
    return errors


if __name__ == "__main__":
    os.chdir(ROOT)
    parser = argparse.ArgumentParser()
    parser.add_argument("--single", action="store_true")
    parser.add_argument("--repair", action="store_true")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    failures = prepare(args.single, args.repair, args.offline)
    if failures:
        raise SystemExit("\n".join(failures))
    print("Done")
