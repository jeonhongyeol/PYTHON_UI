"""Run the same transformations on a local sample and in an exported script."""

import inspect
import json
import re
from urllib.parse import parse_qsl, urljoin, urlsplit

from app.safety import public_https

from engine.knowledge import check
from engine.monthly import month_request, months, period_plan, run_months
from engine.p1 import arrays, curl


def extract_rows(sample, config):
    if config["html"]:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(sample, "html.parser")
        try:
            matches = soup.select(config["selector"])
        except Exception as exc:
            raise ValueError("CSS 선택자를 확인하세요.") from exc
        records = []
        for el in matches:
            anchor = el if el.has_attr("href") else el.select_one("a[href]")
            records.append(
                {
                    "text": el.get_text(" ", strip=True),
                    "url": urljoin(config["url"], anchor["href"]) if anchor else "",
                }
            )
        return records
    for key in config["path"]:
        if not isinstance(sample, dict) or key not in sample:
            raise ValueError("응답 목록 경로가 다릅니다.")
        sample = sample[key]
    if not isinstance(sample, list) or not all(isinstance(x, dict) for x in sample):
        raise ValueError("객체 배열 경로를 지정하세요.")
    return sample


def transform(records, config):
    import pandas as pd

    df = pd.json_normalize(records)
    keys = config["columns"] or list(df.columns)
    missing = set(keys) - set(df.columns)
    if missing:
        raise ValueError("없는 열: " + ", ".join(sorted(missing)))
    stats = {"입력": len(df)}
    price = config["price"]
    if config["condition"] or config["order"]:
        if price not in df:
            raise ValueError("가격 또는 price 열이 필요합니다.")
        df[price] = pd.to_numeric(
            df[price].astype(str).str.replace(r"[,원\s]", "", regex=True),
            errors="coerce",
        )
        if df[price].isna().any():
            raise ValueError("숫자로 읽을 수 없는 가격이 있습니다.")
    if config["condition"]:
        op, amount = config["condition"]
        df = df[getattr(df[price], op)(amount)]
    stats["필터 제외"] = len(records) - len(df)
    if config["unique"]:
        if config["unique"] not in df or df[config["unique"]].isna().any():
            raise ValueError("중복 기준 열 또는 값이 누락됐습니다.")
        df = df.drop_duplicates(subset=[config["unique"]])
    stats["중복 제외"] = len(records) - stats["필터 제외"] - len(df)
    if config["order"]:
        df = df.sort_values(
            price, ascending=config["order"] == "오름차순", kind="stable"
        )
    stats["최종"] = len(df)
    return df[keys], stats


def collect(config):
    import hashlib
    import time

    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry

    records = []
    seen = set()
    with requests.Session() as client:
        if config["method"] == "GET":
            retries = Retry(
                total=3,
                backoff_factor=0.5,
                status_forcelist=[429, 500, 502, 503, 504],
                allowed_methods={"GET"},
            )
            client.mount("https://", HTTPAdapter(max_retries=retries))
        for offset in range(100):
            params = list(config["params"])
            if config["start"] is not None:
                params.append(("page", config["start"] + offset))
            r = client.request(
                config["method"],
                config["url"],
                params=params,
                json=config["payload"],
                headers=config["headers"],
                timeout=(5, 30),
                allow_redirects=False,
            )
            r.raise_for_status()
            if r.is_redirect:
                raise ValueError("최종 URL을 확인하세요.")
            rows = extract_rows(r.content if config["html"] else r.json(), config)
            if not rows:
                break
            if config["start"] is None:
                records = rows
                break
            hasher = hashlib.sha256()
            for row in rows:
                hasher.update(
                    json.dumps(row, sort_keys=True, ensure_ascii=False).encode()
                )
            digest = hasher.digest()
            if digest in seen:
                raise ValueError("페이지 응답 반복. 불완전한 결과는 저장하지 않습니다.")
            seen.add(digest)
            records.extend(rows)
            del rows, r
            time.sleep(1)
        else:
            raise ValueError(
                "100페이지 상한 도달. 페이지 범위 확인 후 다시 실행하세요."
            )
    if not records:
        raise ValueError("결과가 없습니다. 선택자와 응답을 확인하세요.")
    return transform(records, config)


def export(df, fmt, path=None):
    import os
    import tempfile
    from pathlib import Path

    def safe(value):
        return (
            "'" + value
            if isinstance(value, str)
            and value.lstrip().startswith(("=", "+", "-", "@"))
            else value
        )

    path = Path(path or ("result." + fmt))
    headers = [safe(x) for x in df.columns]
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
    try:
        if fmt == "xlsx":
            import pandas as pd
            from openpyxl import Workbook

            if len(df) > 1048575:
                raise ValueError("Excel 행 수 초과. CSV를 사용하세요.")
            book = Workbook(write_only=True)
            sheet = book.create_sheet("data")
            sheet.append(headers)
            for row in df.itertuples(index=False, name=None):
                sheet.append(
                    [
                        safe(str(x))
                        if isinstance(x, (list, dict))
                        else None
                        if pd.isna(x)
                        else safe(x)
                        for x in row
                    ]
                )
            book.save(tmp)
        else:
            import csv

            import pandas as pd

            with tmp.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(headers)
                for row in df.itertuples(index=False, name=None):
                    writer.writerow(
                        [
                            safe(str(x))
                            if isinstance(x, (list, dict))
                            else ""
                            if pd.isna(x)
                            else safe(x)
                            for x in row
                        ]
                    )
        if os.name == "nt":
            tmp.rename(path)
        else:
            os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def preview(body):
    q = body.get("question", "").strip()
    text = body["sample"].strip()
    raw = body.get("request", "").strip()
    if len(text.encode()) > 200000 or len(raw) > 32000 or len(q) > 1000:
        raise ValueError("표본 200KB, 요청 32,000자, 설명 1,000자 이내로 입력하세요.")
    req = (
        curl(raw.replace("\\\n", " "))
        if raw.startswith("curl ")
        else {"url": raw, "headers": [], "data": None, "method": "GET"}
    )
    parts = urlsplit(req["url"])
    url = public_https(parts._replace(query="", fragment="").geturl())
    params = parse_qsl(parts.query, keep_blank_values=True)
    headers = {}
    for header in req["headers"]:
        key, _, value = header.partition(":")
        if key.lower() in {"accept", "accept-language"}:
            headers[key] = value.strip()
    payload = json.loads(req["data"]) if req["data"] is not None else None
    if req["method"] not in ("GET", "POST"):
        raise ValueError("GET 또는 POST만 지원합니다.")
    method = "POST" if req["data"] is not None else req["method"]
    if method not in ("GET", "POST") or (
        req["data"] is not None and not isinstance(payload, (dict, list))
    ):
        raise ValueError("GET 또는 JSON POST만 지원합니다.")
    check(str((url, params, payload, headers)))
    check(body.get("path", "") + " " + body.get("columns", ""))
    page = None
    if re.search("전체\\s*페이지|마지막\\s*페이지|페이지\\s*반복", q):
        values = [v for k, v in params if k == "page"]
        if method != "GET" or len(values) != 1 or not values[0].isdigit():
            raise ValueError("자동 반복은 GET URL에 숫자 page가 하나 필요합니다.")
        page = int(values[0])
        params = [(k, v) for k, v in params if k != "page"]
    html = text.startswith("<")

    def invalid_number(value):
        raise ValueError(f"JSON에 비표준 숫자가 있습니다 ({value})")

    sample = text if html else json.loads(text, parse_constant=invalid_number)
    path = body.get("path", "").strip()
    if html and not path:
        raise ValueError("반복 요소의 CSS 선택자를 입력하세요.")
    if not html and not path and isinstance(sample, dict):
        choices = list(dict.fromkeys(arrays(sample)))
        if len(choices) != 1:
            raise ValueError("목록 경로를 선택하세요. 후보: " + ", ".join(choices))
        path = choices[0]
    json.dumps(payload, allow_nan=False)
    cfg = {
        "url": url,
        "method": method,
        "payload": payload,
        "headers": headers,
        "params": params,
        "start": page,
        "html": html,
        "selector": path if html else "",
        "path": path.split(".") if path and not html else [],
        "columns": [v.strip() for v in body.get("columns", "").split(",") if v.strip()],
    }
    cfg["monthly"] = period_plan(body, q, cfg)
    if len(set(cfg["columns"])) != len(cfg["columns"]):
        raise ValueError("중복된 열 이름입니다.")
    rows = extract_rows(sample, cfg)
    if not rows:
        raise ValueError("표본과 일치하는 데이터가 없습니다.")
    compact = re.sub(r"\s+", "", q)
    match = re.search(r"(\d[\d,]*)(만?)원?(이상|이하|미만|초과)", compact)
    condition = None
    if match:
        condition = [
            {"이상": "ge", "이하": "le", "미만": "lt", "초과": "gt"}[match[3]],
            int(match[1].replace(",", "")) * (10000 if match[2] else 1),
        ]
    order = re.search("오름차순|내림차순", compact)
    if re.search("이상|이하|미만|초과|정렬", compact) and not (match or order):
        raise ValueError("가격 조건과 정렬 방향을 확인하세요.")
    cfg.update(
        condition=condition,
        price="price" if "price" in rows[0] else "가격",
        unique=("id" if "id" in rows[0] else "상품번호") if "중복" in q else "",
        order=order[0] if order else "",
        fmt="csv" if "csv" in q.lower() else "xlsx",
    )
    frame, stats = transform(rows, cfg)
    source = (
        "import json\nfrom urllib.parse import urljoin\n\nCONFIG = "
        + repr(cfg)
        + "\n\n"
    )
    source += "\n\n".join(
        inspect.getsource(fn) for fn in (extract_rows, transform, collect, export)
    )
    if cfg["monthly"]:
        source += "\n\n" + "\n\n".join(
            inspect.getsource(fn) for fn in (months, month_request, run_months)
        )
        source += (
            '\n\nif __name__ == "__main__":\n    run_months(CONFIG, collect, export)\n'
        )
    else:
        source += '\n\nif __name__ == "__main__":\n    frame, stats = collect(CONFIG)\n    print(stats)\n    export(frame, CONFIG["fmt"])\n'
    compile(source, "collect.py", "exec")
    return {
        "code": source,
        "rows": json.loads(frame.head(10).to_json(orient="records")),
        "stats": stats,
        "plan": {
            k: cfg[k]
            for k in (
                "monthly",
                "method",
                "path",
                "selector",
                "columns",
                "price",
                "condition",
                "unique",
                "order",
                "start",
                "fmt",
            )
        },
    }


def monthly_chat(question):
    lines = question.strip().splitlines()
    if not re.search(r"월별|매월|매달|월마다", question) or not re.search(
        r"https://", question
    ):
        return None
    requests = [
        line.strip() for line in lines if line.strip().startswith(("https://", "curl "))
    ]
    samples = [line.strip() for line in lines if line.strip().startswith(("{", "["))]
    if len(requests) != 1 or len(samples) != 1:
        return {
            "text": "월별 수집은 업무 코드 → 새 코드에서 주소와 응답 표본을 입력하세요. 채팅에서는 URL, 한 줄 JSON 표본, 기간과 저장 요청을 각각 다른 줄에 입력하세요.",
            "local": True,
        }
    description = " ".join(
        line for line in lines if line.strip() not in requests + samples
    )
    result = preview(
        {"request": requests[0], "sample": samples[0], "question": description}
    )
    plan = result["plan"]
    if not plan["monthly"]:
        return None
    summary = json.dumps(plan, ensure_ascii=False)
    return {
        "text": "월별 수집 · 로컬 규칙 사용 · 표본 검증 및 컴파일 완료 · API 호출 전\n"
        + summary,
        "example": result["code"],
        "local": True,
    }
