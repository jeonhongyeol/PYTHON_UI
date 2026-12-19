"""Opt-in alternative source. The editor never asks for a FinLife key."""
import ast

from .fetcher_screen import _save_path

PRODUCTS = {
    "deposit": ("정기예금", "depositProductsSearch"),
    "credit": ("개인신용대출", "creditLoanProductsSearch"),
}


def generate(body):
    product = body.get("product")
    if not isinstance(product, str) or product not in PRODUCTS:
        raise ValueError("예금 또는 신용대출을 선택하세요.")
    name, endpoint = PRODUCTS[product]
    folder = _save_path(body.get("save_path") or "../crawled").rstrip("/")
    filename = f"finlife_savings_{product}.csv"
    check = 'field.startswith("crdt_grad_")' if product == "credit" else 'field in ("intr_rate", "intr_rate2")'
    source = f'''"""금융감독원 금융상품 한눈에 · 저축은행 {name} 비교공시"""
import csv
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests

URL = "https://finlife.fss.or.kr/finlifeapi/{endpoint}.json"
OUTPUT = Path({(folder + "/" + filename)!r})


def process():
    # 실행 환경에서만 인증키를 읽습니다. 030300은 저축은행 권역입니다.
    key = os.getenv("FINLIFE_API_KEY", "").strip()
    if not key:
        raise ValueError("PyCharm 실행 환경에 FINLIFE_API_KEY를 설정하세요.")
    JOBS = [{{"freq": "", "item": "{product}", "params": {{"topFinGrpNo": "030300"}}}}]
    rows = []
    seen = set()
    last = None
    for page in range(1, 501):
        params = dict(JOBS[0]["params"], pageNo=page, auth=key)
        try:
            response = requests.get(URL, params=params, timeout=30, allow_redirects=False)
            if response.status_code != 200:
                raise ValueError
            result = response.json()["result"]
        except (requests.RequestException, ValueError, TypeError, KeyError):
            raise ValueError(f"{{page}}페이지 응답을 확인하세요. 기존 파일을 유지합니다.") from None
        if not isinstance(result, dict) or result.get("err_cd") != "000":
            raise ValueError("금감원 API 승인 상태와 호출 한도를 확인하세요.")
        pages = int(result["max_page_no"])
        if not 1 <= pages <= 500 or last not in (None, pages) or int(result["now_page_no"]) != page:
            raise ValueError("공시 페이지 수 또는 순서가 변경됐습니다.")
        last = pages

        # 같은 공시월·금융회사·상품의 기본 정보와 금리 옵션을 연결합니다.
        products = {{}}
        for base in result["baseList"]:
            code = (base["dcls_month"], base["fin_co_no"], base["fin_prdt_cd"])
            if code in products or not all(code) or not base.get("kor_co_nm") or not base.get("fin_prdt_nm"):
                raise ValueError("금융회사 및 상품 식별값을 확인하세요.")
            products[code] = base
        if not products or not result["optionList"]:
            raise ValueError("상품 또는 금리 내역이 비어 있습니다.")
        missing = set(products)
        for option in result["optionList"]:
            code = (option["dcls_month"], option["fin_co_no"], option["fin_prdt_cd"])
            if code not in products:
                raise ValueError("금리 옵션과 일치하는 상품이 없습니다.")
            missing.discard(code)
            row = {{**products[code], **option}}
            signature = tuple(sorted(row.items()))
            if signature not in seen:
                rows.append(row)
                seen.add(signature)
        if missing:
            raise ValueError("일부 상품의 금리 옵션이 누락됐습니다.")
        if page == last:
            break

    if not any(value not in (None, "") for row in rows for field, value in row.items()
               if {check}):
        raise ValueError("금리 데이터가 없어 기존 파일을 유지합니다.")
    # 공시 원본의 열 이름과 금리별 옵션을 보존합니다.
    columns = list(dict.fromkeys(field for row in rows for field in row))
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=OUTPUT.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        with temp.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
        temp.replace(OUTPUT)
    finally:
        temp.unlink(missing_ok=True)
    print(OUTPUT, len(rows))
    return OUTPUT


if __name__ == "__main__":
    process()
'''
    ast.parse(source)
    return {"code": source, "kind": "api", "filename": "fetcher.py", "csv_name": filename,
            "url": f"https://finlife.fss.or.kr/finlifeapi/{endpoint}.json", "lint": "통과",
            "notes": [f"금감원 저축은행 {name} 비교공시입니다. FSB와 공시 범위·갱신 시점이 다를 수 있습니다.",
                      "PyCharm 실행 환경의 FINLIFE_API_KEY에 금감원 발급 키를 등록하세요."]}
