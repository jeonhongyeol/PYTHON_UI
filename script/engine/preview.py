"""Run the same transformations on a local sample and in an exported script."""

import inspect
import json
import re
from urllib.parse import parse_qsl, urljoin, urlsplit

from app.safety import public_https

from engine.knowledge import check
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
            digest = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).digest()
            if digest in seen:
                print("응답 반복으로 중단합니다. 일부만 수집됐을 수 있습니다.")
                break
            seen.add(digest)
            records.extend(rows)
            if config["start"] is None:
                break
            time.sleep(1)
        else:
            print("100페이지 상한에 도달했습니다. 일부 수집입니다.")
    if not records:
        raise ValueError("결과가 없습니다. 선택자와 응답을 확인하세요.")
    return transform(records, config)


def export(df, fmt):
    from pathlib import Path

    def safe(value):
        return (
            "'" + value
            if isinstance(value, str)
            and value.lstrip().startswith(("=", "+", "-", "@"))
            else value
        )

    df = df.map(safe)
    df.columns = [safe(x) for x in df.columns]
    path = Path("result." + fmt)
    with path.open("xb") as stream:
        if fmt == "xlsx":
            df.to_excel(stream, engine="openpyxl", index=False)
        else:
            df.to_csv(stream, index=False, encoding="utf-8-sig")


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
    source += '\n\nif __name__ == "__main__":\n    frame, stats = collect(CONFIG)\n    print(stats)\n    export(frame, CONFIG["fmt"])\n'
    compile(source, "collect.py", "exec")
    return {
        "code": source,
        "rows": json.loads(frame.head(10).to_json(orient="records")),
        "stats": stats,
        "plan": {
            k: cfg[k]
            for k in (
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
