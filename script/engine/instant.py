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
    if not sample and len(question) < 80 and (result := template(question)):
        return result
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


MONTHLY = '''import requests


def fetch_months(url, start, end, month_key="ym", params=None):
    """시작월과 종료월을 포함합니다. 월 형식은 YYYYMM입니다."""
    from datetime import datetime

    def month_number(value):
        if len(value) != 6 or not value.isdigit():
            raise ValueError("YYYYMM 형식을 확인하세요.")
        date = datetime.strptime(value, "%Y%m")
        return date.year * 12 + date.month - 1

    first, last = month_number(start), month_number(end)
    if first > last:
        raise ValueError("시작월이 종료월보다 늦습니다.")
    with requests.Session() as session:
        for number in range(first, last + 1):
            year, month = divmod(number, 12)
            ym = f"{year:04d}{month + 1:02d}"
            query = dict(params or {})
            query[month_key] = ym
            response = session.get(url, params=query, timeout=30)
            response.raise_for_status()
            yield ym, response.json()
'''


def template(question):
    match = re.fullmatch(
        r"월별\s*(GET|POST)\s*(?:API\s*)?입수\s*(?:템플릿|예시|샘플)(?:\s*(data|json))?",
        question.strip(),
        re.IGNORECASE,
    )
    if not match:
        return None
    method = match[1].upper()
    body = (match[2] or "data").lower()
    if method == "GET" and match[2]:
        return None
    code = (
        MONTHLY
        if method == "GET"
        else MONTHLY.replace(
            "session.get(url, params=query", f"session.post(url, {body}=query"
        )
    )
    return {
        "text": f"월별 {method} ({'params' if method == 'GET' else body}) · JSON 응답 기준입니다. 월 키와 timeout을 확인하세요. 실행하지 않았습니다.",
        "example": code,
        "language": "python",
        "local": True,
    }
