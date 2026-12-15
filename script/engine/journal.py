"""Project-local daily Markdown. No resident transcript or database index."""

import hashlib
import json
import re
import threading
from datetime import datetime

from engine.knowledge import check

FOLLOW = re.compile(
    r"이어서|이전|아까|방금|앞에서|지난|그거|그걸|위 코드|다시|추가해|고쳐줘|수정해|계속"
)
HEADER = b"<!-- pynote "
LOCK = threading.RLock()


def safe(value):
    try:
        check(value)
    except ValueError:
        return False
    return True


def block(label, text, language=""):
    fence = "`" * max(
        3, 1 + max((len(m[0]) for m in re.finditer(r"`+", text)), default=0)
    )
    return f"### {label}\n\n{fence}{language}\n{text}\n{fence}\n\n"


class Journal:
    def __init__(self, state, key):
        self.folder = state / f"project-{key}" / "log"

    def save(self, body, result):
        question = str(body.get("question") or "")
        if body.get("console") or re.search(
            r'Traceback \(most recent call last\)|File ".+", line \d+|^.*(?:Error|Exception):',
            question,
            re.MULTILINE,
        ):
            question = "[PyCharm 로그 생략]" + (
                " " + question if body.get("console") else ""
            )
        answer = result.get("text") or result.get("model") or "수정안"
        code = (
            result.get("proposal") or result.get("example") or result.get("code") or ""
        )
        focus = str(body.get("focus") or result.get("target") or "")
        files = result.get("files") or {}
        if not isinstance(files, dict):
            files = {}
        if not all(
            safe(str(v))
            for v in (question, answer, code, focus, *files, *files.values())
        ):
            return "민감정보 감지로 기록 제외"
        now = datetime.now().astimezone()
        day = now.date().isoformat()
        path = self.folder / (day + ".md")
        title = f"## {now:%H:%M:%S} · {focus.replace(chr(10), ' ')[:180]}\n\n"
        parts = [
            title,
            block("질문", question),
            block("답변", answer),
            block("코드 초안", code, "python") if code else "",
        ]
        parts.extend(
            block("생성 파일", str(name) + "\n" + str(value))
            for name, value in files.items()
        )
        raw = "".join(parts).encode()
        answer_start = len("".join(parts[:2]).encode())
        meta = {
            "answer": answer_start,
            "end": answer_start + len(parts[2].encode()),
            "time": now.strftime("%H:%M:%S"),
            "size": len(raw),
            "sha": hashlib.sha256(raw).hexdigest(),
            "focus": focus[:180],
            "code": len(code.encode()),
            "offset": len("".join(parts[:3]).encode())
            + (
                len(parts[3].split("\n", 3)[0].encode())
                + 3
                + len(parts[3].split("\n", 3)[2].encode())
                if code
                else 0
            ),
        }
        header = (
            json.dumps(meta, ensure_ascii=False)
            .replace("--", "\\u002d\\u002d")
            .encode()
        )
        with LOCK:
            self.folder.mkdir(parents=True, exist_ok=True)
            if path.is_symlink():
                raise ValueError("로그 링크")
            with path.open("ab") as out:
                if not out.tell():
                    out.write(f"# {day} 대화 기록\n\n".encode())
                out.write(HEADER + header + b" -->\n" + raw)
        return "기록 저장 · " + path.name

    def search(self, query="", focus="", selected="", auto=False):
        if not self.folder.is_dir():
            return []
        query = query[:512].strip()
        terms = set(re.findall(r"[\w.]{2,64}", query.lower())) - {
            "코드",
            "수정",
            "작성",
            "해줘",
            "파이썬",
            "다시",
            "추가",
            "수정해줘",
        }
        follow = bool(FOLLOW.search(query))
        if auto and not (selected or follow) and len(terms) < 2:
            return []
        hits = []
        with LOCK:
            for path in sorted(self.folder.glob("????-??-??.md"), reverse=True):
                if (
                    not auto
                    and re.fullmatch(r"\d{4}-\d{2}-\d{2}", query)
                    and query != path.stem
                ):
                    continue
                if (
                    path.is_symlink()
                    or not path.is_file()
                    or (selected and not selected.startswith(path.stem + "/"))
                ):
                    continue
                with path.open("rb") as src:
                    while line := src.readline(8192):
                        if not line.startswith(HEADER) or not line.endswith(b" -->\n"):
                            continue
                        try:
                            meta = json.loads(line[len(HEADER) : -5])
                            size = int(meta["size"])
                            if not 0 < meta["answer"] < meta["end"] <= size:
                                continue
                            stamp = path.stem + " " + meta["time"]
                            if size <= 0 or size > path.stat().st_size - src.tell():
                                continue
                            ident = f"{path.stem}/{src.tell()}/{meta['sha']}"
                            if (selected and ident != selected) or (
                                auto and not selected and meta["focus"] != focus
                            ):
                                src.seek(size, 1)
                                continue
                            start = src.tell()
                            digest = hashlib.sha256()
                            preview = b""
                            found = set()
                            tail = ""
                            remaining = size
                            while remaining:
                                chunk = src.read(min(65536, remaining))
                                if not chunk:
                                    break
                                remaining -= len(chunk)
                                digest.update(chunk)
                                if len(preview) < 4096:
                                    preview += chunk[: 4096 - len(preview)]
                                if selected or not terms or (auto and follow):
                                    continue
                                text = tail + chunk.decode("utf8", "ignore").lower()
                                found.update(w for w in terms if w in text)
                                tail = text[-64:]
                            if digest.hexdigest() != meta["sha"]:
                                continue
                            score = len(found)
                            if (
                                not selected
                                and not score
                                and not (
                                    auto
                                    and follow
                                    or not auto
                                    and (not query or query in stamp)
                                )
                            ):
                                continue
                            excerpt = preview[: meta["answer"]].decode("utf8", "ignore")
                            if 0 < meta["answer"] < size:
                                src.seek(start + meta["answer"])
                                response = src.read(
                                    min(1600, meta["end"] - meta["answer"])
                                ).decode("utf8", "ignore")
                                src.seek(start + size)
                                excerpt = excerpt[:210] + "\n" + response[:620]
                            if not safe(excerpt):
                                continue
                            item = {
                                "id": ident,
                                "date": stamp,
                                "excerpt": excerpt[:850],
                                "score": score,
                                "file": path.name,
                            }
                            if (
                                (selected or (auto and follow and not focus))
                                and 0 < meta["code"] <= 2_000_000
                                and 0 <= meta["offset"] <= size - meta["code"]
                            ):
                                src.seek(start + meta["offset"])
                                code = src.read(meta["code"]).decode()
                                src.seek(start + size)
                                if safe(code):
                                    item["code"] = code
                            hits.append(item)
                            hits.sort(
                                key=lambda x: (
                                    x["score"] if not auto or not follow else 0,
                                    x["date"],
                                    int(x["id"].split("/")[1]),
                                ),
                                reverse=True,
                            )
                            del hits[1 if auto else 12 :]
                        except (ValueError, KeyError, TypeError, OverflowError):
                            continue
                if (
                    selected
                    or (auto and follow and hits)
                    or (not query and len(hits) >= 12)
                ):
                    break
        return hits
