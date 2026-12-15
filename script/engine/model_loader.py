"""Download catalog GGUF files and keep a single resident process."""
import hashlib
import os
import threading
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

class Loader:
    def __init__(self, directory, transport=None, allow_loopback=False):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.transport = transport or UrllibTransport(allow_loopback)
        self.jobs = {}
        self.verified = {}
        self.hash_lock = threading.Lock()
        self.cancel = set()
        self.lock = threading.Lock()

    def preflight(self, row, llama_found=False):
        return {"id": row["id"], "repo": row["repo"], "license": row["license"], "license_note": row["license_note"],
                "sha256": row["sha256"], "bytes": row["bytes"], "official": row["official"], "llama": row["llama"],
                "binary_found": llama_found, "url": row["url"]}

    def verified_file(self,path,row):
        # Avoid re-reading gigabytes on each UI poll. Invalidate on replacement or write.
        with self.hash_lock:
            try:
                info=path.stat()
                if info.st_size!=row["bytes"]:return False
                key=(info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)
                entry=self.verified.get(path)
                if not entry or entry[0]!=key:
                    entry=(key,_hash(path))
                    self.verified[path]=entry
                return entry[1]==row["sha256"]
            except FileNotFoundError:
                return False

    def status(self, row):
        final = self.directory / row["filename"]
        partial = self.directory / (row["filename"] + ".partial")
        job = self.jobs.get(row["id"], {})
        if job.get("state") in {"중단", "받는 중", "실패"}:
            state = job["state"]
        elif self.verified_file(final,row):
            state = "설치됨"
        elif partial.is_file():
            state = "부분"
        else:
            state = "없음"
        return {"id": row["id"], "state": state, "received": job.get("received", partial.stat().st_size if partial.is_file() else 0),
                "total": row["bytes"], "error": job.get("error", "")}

    def download(self, row):
        partial = self.directory / (row["filename"] + ".partial")
        final = self.directory / row["filename"]
        if final.is_file() and _hash(final) == row["sha256"]:
            self.jobs[row["id"]] = {"received": row["bytes"], "state": "설치됨", "error": ""}
            return self.status(row)
        received = partial.stat().st_size if partial.is_file() else 0
        if received > row["bytes"]:
            partial.unlink()
            received = 0
        status, chunks = self.transport.open(row["url"], received)
        if status not in {200, 206}:
            raise ValueError("다운로드 응답이 올바르지 않습니다.")
        if status == 200 and received:
            partial.unlink(missing_ok=True)
            received = 0
            _, chunks = self.transport.open(row["url"], 0)
        hasher = hashlib.sha256()
        if received and partial.is_file():
            with partial.open("rb") as existing:
                for piece in iter(lambda: existing.read(1024 * 1024), b""):
                    hasher.update(piece)
        written = received
        self.jobs[row["id"]] = {"received": written, "state": "받는 중", "error": ""}
        with partial.open("ab" if received else "wb") as handle:
            for chunk in chunks:
                if row["id"] in self.cancel:
                    handle.flush()
                    self.jobs[row["id"]] = {"received": written, "state": "중단", "error": ""}
                    return self.status(row)
                if not chunk:
                    break
                handle.write(chunk)
                hasher.update(chunk)
                written += len(chunk)
                if written > row["bytes"]:
                    partial.unlink(missing_ok=True)
                    raise ValueError("받은 크기가 목록보다 큽니다.")
                self.jobs[row["id"]] = {"received": written, "state": "받는 중", "error": ""}
        if hasher.hexdigest() != row["sha256"] or partial.stat().st_size != row["bytes"]:
            partial.unlink(missing_ok=True)
            self.jobs[row["id"]] = {"received": 0, "state": "실패", "error": "SHA256이 일치하지 않습니다."}
            raise ValueError("SHA256이 일치하지 않습니다.")
        os.replace(partial, final)
        self.jobs[row["id"]] = {"received": row["bytes"], "state": "설치됨", "error": ""}
        return self.status(row)

    def stop(self, model_id):
        self.cancel.add(model_id)

    def remove(self, row):
        for path in (self.directory / row["filename"], self.directory / (row["filename"] + ".partial")):
            path.unlink(missing_ok=True)
        self.jobs.pop(row["id"], None)
        return self.status(row)


def _hash(path):
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


class UrllibTransport:
    def __init__(self, allow_loopback=False):
        self.allow_loopback = allow_loopback
        self.opener = build_opener(GuardRedirect(allow_loopback), ProxyHandler({}))

    def open(self, url, received):
        _guard(url, self.allow_loopback)
        headers = {"Range": f"bytes={received}-"} if received else {}
        request = Request(url, headers=headers)
        try:
            response = self.opener.open(request, timeout=60)
        except (OSError, URLError) as exc:
            raise ValueError("모델 파일을 받지 못했습니다.") from exc
        status = getattr(response, "status", 200)
        length = int(response.headers.get("Content-Length", "0") or 0)

        def chunks():
            remaining = length
            while True:
                block = response.read(64 * 1024)
                if not block:
                    break
                remaining -= len(block)
                if length and remaining < 0:
                    break
                yield block
            response.close()

        return status, chunks()


class GuardRedirect(HTTPRedirectHandler):
    def __init__(self, allow_loopback):
        self.allow_loopback = allow_loopback

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _guard(newurl, self.allow_loopback)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _guard(url, allow_loopback):
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" and not (allow_loopback and parts.scheme == "http" and host in {"127.0.0.1", "localhost"}):
        raise ValueError("모델 주소는 HTTPS만 허용합니다.")
    allowed = host == "huggingface.co" or host.endswith(".hf.co") or host.endswith(".huggingface.co")
    if not allowed and not (allow_loopback and host in {"127.0.0.1", "localhost"}):
        raise ValueError("허용되지 않은 모델 주소입니다.")
