"""
금융위원회 기업기본정보 API 3개를 받아서 CSV로 저장합니다.

실행 방법
1. ../url/config.json 의 serviceKey 를 공공데이터포털에서 받은 실제 키로 바꿉니다.
2. 이 파일이 있는 script 폴더에서 아래처럼 실행합니다.
   python C30_observation.py

저장 위치
- ../crawled/corp_outline.csv      기업개요조회
- ../crawled/affiliate.csv         계열회사조회
- ../crawled/cons_subs_comp.csv    연결대상종속기업조회

페이지 안내
- pageNo 는 우리가 요청할 때 넣는 페이지 번호입니다. 첫 페이지는 1입니다.
- 전체 건수는 첫 응답의 totalCount 로 알 수 있습니다.
- 페이지 수 = totalCount 를 numOfRows 로 나눈 값(올림)입니다.
"""

import csv
import json
import math
from pathlib import Path
from urllib.parse import unquote

import requests

# 이 파일은 script 폴더에 있으므로, 한 단계 위가 프로젝트 폴더입니다.
ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "url" / "config.json"  # ../url/config.json
OUTPUT_DIR = ROOT / "crawled"               # ../crawled


def load_config():
    """설정 파일(config.json)을 읽습니다."""
    with open(CONFIG_PATH, encoding="utf-8-sig") as file:
        return json.load(file)


def get_service_key(config):
    """인증키를 꺼냅니다. 포털에서 받은 인코딩 키(% 포함)도 사용할 수 있습니다."""
    key = str(config.get("serviceKey", "")).strip()
    if not key:
        raise ValueError("config.json 에 serviceKey 를 넣어 주세요.")
    # 인코딩 키를 그대로 넣으면 requests 가 한 번 더 인코딩하므로, 먼저 풀어 줍니다.
    if "%" in key:
        key = unquote(key)
    return key


def skip_empty(params):
    """값이 비어 있는 조회 조건은 API에 보내지 않습니다."""
    result = {}
    for name, value in params.items():
        text = str(value).strip()
        if text:
            result[name] = text
    return result


def get_rows(data):
    """API 응답에서 실제 데이터 목록과 전체 건수를 꺼냅니다."""
    # 공공데이터포털 오류는 response 없이 다른 형태로 옵니다.
    if "OpenAPI_ServiceResponse" in data:
        header = data["OpenAPI_ServiceResponse"].get("cmmMsgHeader", {})
        message = header.get("errMsg") or header.get("returnAuthMsg") or "인증키와 활용신청을 확인하세요."
        raise ValueError(message)

    header = data["response"]["header"]
    if str(header.get("resultCode")) != "00":
        raise ValueError(header.get("resultMsg", "API 호출에 실패했습니다."))

    body = data["response"]["body"]
    total_count = int(body.get("totalCount", 0))  # 전체 건수
    items = body.get("items")

    # 결과가 없으면 빈 목록을 돌려줍니다.
    if not items:
        return [], total_count

    rows = items.get("item", [])
    # 결과가 1건이면 목록이 아니라 객체 1개로 옵니다.
    if isinstance(rows, dict):
        rows = [rows]
    if rows in ("", None):
        rows = []
    return rows, total_count


def call_api(url, params, timeout):
    """API를 한 번 호출하고 JSON으로 받습니다."""
    response = requests.get(url, params=params, timeout=timeout)
    response.raise_for_status()
    return response.json()


def collect_one_api(target, common, service_key, timeout):
    """API 1개를 1페이지부터 마지막 페이지까지 받습니다."""
    url = target["url"]
    num_of_rows = int(common.get("numOfRows", 1000))  # 한 페이지에 받을 건수

    # 공통 조건 + 이 API만의 조회 조건을 합칩니다.
    params = {
        "serviceKey": service_key,
        "resultType": "json",
        "numOfRows": num_of_rows,
    }
    params.update(skip_empty(common))
    params.update(skip_empty(target.get("params", {})))

    all_rows = []
    page_no = 1
    total_count = None
    total_pages = None

    while True:
        params["pageNo"] = page_no  # 지금 받을 페이지 번호
        print(f"  {target['title']} {page_no}페이지 요청 중...")

        data = call_api(url, params, timeout)
        rows, total_count = get_rows(data)
        all_rows.extend(rows)

        # 첫 페이지에서 전체 건수를 보고, 몇 페이지인지 계산합니다.
        if total_pages is None:
            total_pages = math.ceil(total_count / num_of_rows) if total_count else 1
            print(f"  전체 {total_count}건, {total_pages}페이지")

        # 마지막 페이지이거나 더 이상 데이터가 없으면 멈춥니다.
        if page_no >= total_pages or not rows:
            break
        page_no += 1

    return all_rows


def save_csv(file_path, rows):
    """받은 데이터를 CSV 파일로 저장합니다. 엑셀에서 한글이 깨지지 않게 utf-8-sig 를 씁니다."""
    file_path.parent.mkdir(parents=True, exist_ok=True)

    # 모든 행에 나온 칸 이름을 모아서 첫 줄(헤더)로 씁니다.
    columns = []
    for row in rows:
        for name in row:
            if name not in columns:
                columns.append(name)

    with open(file_path, "w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main():
    # 1) 설정 읽기
    config = load_config()
    service_key = get_service_key(config)
    timeout = int(config.get("timeout", 60))
    common = config.get("common_params", {})

    print("금융위원회 기업기본정보 입수를 시작합니다.")

    # 2) config.json 에 적어 둔 API 3개를 하나씩 받습니다.
    fail_count = 0
    for target in config["targets"]:
        title = target["title"]
        csv_path = OUTPUT_DIR / f"{target['name']}.csv"
        try:
            rows = collect_one_api(target, common, service_key, timeout)
            save_csv(csv_path, rows)
            print(f"{title} 저장 완료: {csv_path} ({len(rows)}행)")
        except Exception as error:
            fail_count += 1
            print(f"{title} 실패: {error}")

    if fail_count:
        print(f"{fail_count}개 API 입수에 실패했습니다. 인증키와 조회 조건을 확인하세요.")
        return 1

    print("모든 API 입수가 끝났습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
