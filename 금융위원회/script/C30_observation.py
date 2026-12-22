"""금융위원회 기업기본정보 API 3종을 받아 CSV로 저장합니다.

실행 전 ../url/config.json 의 serviceKey 를 공공데이터포털에서 발급받은 키로 바꾸세요.
조회 조건(crno, corpNm, basDt 등)이 비어 있으면 해당 항목은 보내지 않습니다.
계열회사·종속기업은 basDt 를 넣지 않으면 기준일별 이력이 모두 내려옵니다.
"""
import csv
import json
import logging
import os
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import unquote, urlsplit

import requests

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "url" / "config.json"
TIMEOUT = 60
ATTEMPTS = 3
ENCODING = "utf-8-sig"
MAX_ROWS = 10000
MAX_PAGES = 5000
ALLOWED_HOST = "apis.data.go.kr"


def load_config():
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))


def service_key(raw):
    key = str(raw or "").strip()
    if not key:
        raise ValueError("config.json 의 serviceKey 를 넣으세요.")
    if "%" in key:
        key = unquote(key)
    return key


def clean_params(params):
    cleaned = {}
    for name, value in (params or {}).items():
        if value is None:
            continue
        text = str(value).strip()
        if text:
            cleaned[name] = text
    return cleaned


def check_url(url):
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".").lower()
    if parts.scheme != "https" or host != ALLOWED_HOST or parts.username is not None:
        raise ValueError("공공데이터포털 HTTPS 주소만 호출합니다.")
    return url


def cell(value):
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def items_of(payload):
    if not isinstance(payload, dict):
        raise ValueError("JSON 객체가 아닙니다.")
    if "OpenAPI_ServiceResponse" in payload:
        header = payload["OpenAPI_ServiceResponse"].get("cmmMsgHeader") or {}
        raise ValueError(header.get("errMsg") or header.get("returnAuthMsg") or "공공데이터포털 오류")
    response = payload.get("response")
    if not isinstance(response, dict):
        raise ValueError("response 가 없습니다.")
    header = response.get("header") or {}
    code = str(header.get("resultCode", "")).strip()
    if code not in {"00", "0"}:
        raise ValueError(header.get("resultMsg") or f"resultCode={code}")
    body = response.get("body") or {}
    items = body.get("items")
    if items in (None, "", {}):
        rows = []
    elif isinstance(items, dict):
        item = items.get("item", [])
        if item in (None, "", {}):
            rows = []
        elif isinstance(item, dict):
            rows = [item]
        elif isinstance(item, list):
            rows = item
        else:
            raise ValueError("item 형식을 확인하세요.")
    elif isinstance(items, list):
        rows = items
    else:
        raise ValueError("items 형식을 확인하세요.")
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError("행이 객체가 아닙니다.")
    total = body.get("totalCount", len(rows))
    try:
        total = int(total)
    except (TypeError, ValueError) as exc:
        raise ValueError("totalCount 를 확인하세요.") from exc
    return rows, total


def request_json(url, params, timeout, attempts):
    last_error = None
    for attempt in range(attempts):
        try:
            response = requests.get(
                url, params=params, timeout=timeout, allow_redirects=False
            )
            if response.status_code in (301, 302, 303, 307, 308):
                raise ValueError("리다이렉트는 따라가지 않습니다.")
            response.raise_for_status()
            try:
                return response.json()
            except ValueError as exc:
                raise ValueError("JSON 응답이 아닙니다. resultType 과 인증키를 확인하세요.") from exc
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_error = exc
            if attempt + 1 >= attempts:
                raise
            time.sleep(1)
    raise last_error


def collect_target(target, common, key, timeout, attempts):
    url = check_url(target["url"])
    num_of_rows = int(common.get("numOfRows") or 1000)
    if not 1 <= num_of_rows <= MAX_ROWS:
        raise ValueError("numOfRows 는 1~10000 이어야 합니다.")
    params = {
        "serviceKey": key,
        **clean_params(common),
        **clean_params(target.get("params")),
        "numOfRows": str(num_of_rows),
        "resultType": "json",
    }
    rows = []
    total = None
    for page in range(1, MAX_PAGES + 1):
        params["pageNo"] = str(page)
        page_rows, page_total = items_of(request_json(url, params, timeout, attempts))
        if total is None:
            total = page_total
        elif page_total != total:
            raise ValueError("조회 중 totalCount 가 바뀌었습니다.")
        rows.extend(page_rows)
        if not page_rows or len(rows) >= total:
            break
    else:
        raise ValueError("페이지 상한을 넘었습니다.")
    if total is not None and len(rows) < total:
        raise ValueError(f"받은 행 {len(rows)} / 전체 {total}")
    return rows


def write_csv(path, rows, encoding):
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = list(dict.fromkeys(key for row in rows for key in row))
    temp = None
    try:
        with NamedTemporaryFile(
            "w", newline="", encoding=encoding, dir=path.parent, delete=False
        ) as stream:
            temp = Path(stream.name)
            writer = csv.writer(stream)
            writer.writerow(columns)
            for row in rows:
                writer.writerow(cell(row.get(name)) for name in columns)
        os.replace(temp, path)
        temp = None
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def output_path(config, name):
    folder = Path(config.get("output_dir") or "../crawled")
    if not folder.is_absolute():
        folder = (ROOT / "script" / folder).resolve()
    if not name.isidentifier():
        raise ValueError("잘못된 파일명")
    return folder / f"{name}.csv"


def main():
    config = load_config()
    key = service_key(config.get("serviceKey"))
    timeout = int(config.get("timeout") or TIMEOUT)
    attempts = int(config.get("retry") or ATTEMPTS)
    encoding = config.get("encoding") or ENCODING
    common = config.get("common_params") or {}
    failures = 0
    for index, target in enumerate(config["targets"], 1):
        title = target.get("title") or target.get("name") or str(index)
        try:
            rows = collect_target(target, common, key, timeout, attempts)
            path = output_path(config, target["name"])
            write_csv(path, rows, encoding)
            print(f"{title} 저장 완료: {path} ({len(rows)}행)")
        except (KeyError, TypeError, ValueError, OSError, requests.RequestException) as exc:
            failures += 1
            logging.error("%s 입수 실패: %s", title, exc)
    return int(bool(failures))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(f"config.json 확인 필요: {exc}") from None
