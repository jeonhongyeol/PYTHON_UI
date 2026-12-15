"""Pure HTTP planning and offline failure analysis."""

import codecs
import datetime as dt
import difflib
import json
import re
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit

from app.safety import contains_secret

from engine.p1 import get
from engine.storage import atomic


def headers(pairs):
    return {
        k: v
        for k, v in pairs
        if k.lower() in {"accept", "accept-language", "content-type"}
        and not contains_secret(v)
        and not re.search(r"[\r\n]", v)
    }


def env_ref(name):
    if not re.fullmatch("[A-Z_][A-Z_0-9]*", name):
        raise ValueError("환경 변수 이름 오류")
    return f"os.environ[{name!r}]"


def session(headers=None):
    import requests

    client = requests.Session()
    client.headers.update(headers or {})
    return client


def post_json(url, payload):
    json.dumps(payload, allow_nan=False)
    return dict(get(url), method="POST", json=payload)


def retry_after(value, now=None):
    if str(value).isdigit():
        return int(value)
    when = parsedate_to_datetime(value)
    return max(0, (when - (now or dt.datetime.now(dt.UTC))).total_seconds())


def charset(content_type):
    match = re.search(r"""charset\s*=\s*["']?([\w.-]+)""", content_type, re.IGNORECASE)
    return codecs.lookup(match[1] if match else "utf8").name


def stream(parts, limit):
    total = 0
    for part in parts:
        total += len(part)
        if total > limit:
            raise ValueError("크기 초과")
        yield part


def cached(entry, now):
    return (
        entry["body"]
        if entry.get("public") is True and now < entry["expires"]
        else None
    )


def trace(text):
    return [
        (name, int(num))
        for name, num in re.findall(r'File "([^"]+)", line (\d+)', text)
    ]


def log(text):
    return "\n".join(
        "[민감 행 삭제]"
        if contains_secret(line)
        or re.search(
            r"(?i)session|https?://|@|signature|credential|private.key|passwd", line
        )
        else line
        for line in text.splitlines()
    )


def failed(rows, required):
    good, bad = [], []
    for row in rows:
        missing = sorted(set(required) - row.keys())
        if missing:
            bad.append({"row": row, "missing": missing})
        else:
            good.append(row)
    return good, bad


def classify(status):
    if status == 429:
        return "요청 제한"
    if 500 <= status <= 599:
        return "서버 오류"
    if 400 <= status <= 499:
        return "요청 오류"
    return "HTTP 오류 없음"


REQ = {
    2: lambda url: urlsplit(url)._asdict(),
    3: lambda query: parse_qsl(query, keep_blank_values=True),
    4: headers,
    6: json.loads,
    7: lambda fields: urlencode(fields, doseq=True),
    8: env_ref,
    9: session,
    12: post_json,
    13: lambda url, fields: dict(
        get(url), method="POST", data=urlencode(fields, doseq=True)
    ),
    16: lambda attempt, cap=60: min(cap, 2 ** min(30, max(0, attempt))),
    17: retry_after,
    18: lambda elapsed, interval: max(0, interval - elapsed),
    19: lambda count, limit=5: count < limit,
    20: charset,
    21: lambda actual, expected: (
        actual.partition(";")[0].strip().lower() == expected.lower()
    ),
    22: stream,
    23: lambda etag: {"If-None-Match": etag},
    24: cached,
    25: lambda response: {
        "status": response.status_code,
        "ms": round(response.elapsed.total_seconds() * 1000),
    },
}

ERR = {
    1: trace,
    2: lambda key, columns: difflib.get_close_matches(key, columns, n=3),
    3: lambda value, expected: (
        f"필요한 타입 {expected.__name__}, 입력 타입 {type(value).__name__}"
    ),
    4: lambda text: (
        "HTML 응답"
        if text.lstrip().startswith("<")
        else "빈 응답"
        if not text.strip()
        else "JSON 구문 및 문자셋 확인"
    ),
    5: lambda error: (
        "연결 시간 초과"
        if "connect" in type(error).__name__.lower()
        else "응답 시간 초과"
    ),
    6: classify,
    7: lambda error: (
        f"{error.encoding} 디코딩 {error.start} 위치 확인. 원본 문자셋을 먼저 확인하세요."
    ),
    8: lambda error: f"현재 가상환경에서 {error.name} 모듈 설치 여부를 확인하세요.",
    9: lambda path: f"{path} 문서를 Excel에서 닫고 쓰기 권한을 확인하세요.",
    10: lambda size: f"메모리 부족. 청크 크기를 {max(1, size // 2)}행으로 줄이세요.",
    11: lambda row, expected: {
        "missing": sorted(set(expected) - row.keys()),
        "extra": sorted(row.keys() - set(expected)),
    },
    12: log,
    13: failed,
    14: lambda path, completed: atomic(
        path, json.dumps({"completed": completed}).encode()
    ),
    15: lambda results: {
        "success": sum(v is True for v in results),
        "failed": sum(v is False for v in results),
    },
}
