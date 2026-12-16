"""Explicit, bounded data-only queries. Never fetch a pasted URL."""

import json
import re
from urllib.parse import parse_qsl, urlsplit

from engine.journal import safe


def answer(question, sample=""):
    if (
        not isinstance(question, str)
        or not isinstance(sample, str)
        or len(question) + len(sample) > 65536
    ):
        return None
    parts = re.split(r"[:：\n]", question.strip(), maxsplit=1)
    if len(parts[0]) > 80 or (sample and len(parts) > 1):
        return None
    match = re.fullmatch(
        r"(JSON\s*(?:최상위\s*)?(?:키|keys?)|URL\s*(?:쿼리\s*)?(?:파라미터|매개변수)(?:\s*이름)?)\s*(?:목록|추출|리스트|보여줘|알려줘)?",
        parts[0].strip(),
        re.IGNORECASE,
    )
    if not match:
        return None
    data = (sample or (parts[1] if len(parts) > 1 else "")).strip()
    if not data:
        return None
    try:
        if match[1].lower().startswith("json"):
            obj = json.loads(data)
            if not isinstance(obj, dict):
                return None
            keys = list(obj)
            label = "JSON 최상위 키"
        else:
            if any(c.isspace() for c in data):
                return None
            url = urlsplit(data)
            if url.scheme not in ("http", "https") or not url.hostname:
                return None
            keys = [
                k
                for k, _ in parse_qsl(
                    url.query,
                    keep_blank_values=True,
                    max_num_fields=500,
                    errors="strict",
                )
            ]
            label = "URL 파라미터 이름 · 중복 유지"
    except (ValueError, RecursionError):
        return None
    if len(keys) > 500 or not all(safe(k) and len(k) <= 120 for k in keys):
        return None
    return {
        "text": f"{label} {len(keys)}개 · 로컬 즉시 처리",
        "example": json.dumps(keys, ensure_ascii=False),
        "language": "json",
        "local": True,
    }
