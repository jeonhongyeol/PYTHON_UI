"""핀란드 중앙은행 간행물 목록을 공식 수집 경로(OAI-PMH)에서 받아 CSV로 저장합니다.

    python examples/bof_publications.py --since 2026-12-01
    python examples/bof_publications.py --set col_11111_4 --since 2024-01-01

PDF 파일은 받지 않습니다. 파일 주소는 Cloudflare 확인이 필요하므로 CSV의 pdf_url을
일반 Chrome에서 여세요. 이 코드는 확인 화면이나 접속 제한을 만나면 바로 멈춥니다.
"""

import argparse
import csv
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path

import requests

ENDPOINT = "https://publications.bof.fi/server/oai/request"
OAI = "{http://www.openarchives.org/OAI/2.0/}"
XOAI = "{http://www.lyncode.com/xoai}"
FIELDS = (
    "id", "title", "authors", "issued", "type", "series", "issue", "language",
    "abstract", "page_url", "pdf_name", "pdf_url", "pdf_size", "pdf_md5", "pdf_public",
)


def fetch(session, params):
    response = session.get(ENDPOINT, params=params, timeout=60)
    if response.headers.get("cf-mitigated") or response.status_code in (401, 403, 429):
        raise RuntimeError(f"접속 제한으로 중단했습니다. HTTP {response.status_code}")
    response.raise_for_status()
    return ET.fromstring(response.content)


def values(node, path=""):
    """xoai 요소를 {"dc.title": [값, ...]}로 펼칩니다. 언어 구분 단계는 경로에서 뺍니다."""
    found = {}
    for child in node:
        if child.tag == XOAI + "field" and child.get("name") == "value":
            if child.text:
                found.setdefault(path, []).append(" ".join(child.text.split()))
        elif child.tag == XOAI + "element":
            name = child.get("name")
            plain = name in ("none", "-") or re.fullmatch(r"[a-z]{2}([_-][A-Z]{2})?", name)
            inner = path if plain and "." in path else f"{path}.{name}".strip(".")
            for key, texts in values(child, inner).items():
                found.setdefault(key, []).extend(texts)
    return found


def pdf_files(metadata):
    for bundle in metadata.iterfind(f"{XOAI}element[@name='bundles']/{XOAI}element[@name='bundle']"):
        if bundle.findtext(f"{XOAI}field[@name='name']") != "ORIGINAL":
            continue
        for item in bundle.iterfind(f".//{XOAI}element[@name='bitstream']"):
            info = {field.get("name"): field.text or "" for field in item.iterfind(XOAI + "field")}
            if info.get("format") != "application/pdf":
                continue
            groups = [field.text for field in item.iterfind(f".//{XOAI}field[@name='group']")]
            yield info, "Anonymous" in groups


def parse_record(record):
    header = record.find(OAI + "header")
    metadata = record.find(f"{OAI}metadata/{XOAI}metadata")
    if header.get("status") == "deleted" or metadata is None:
        return None
    data = values(metadata)

    def first(*names):
        return next((data[name][0] for name in names if data.get(name)), "")

    files = list(pdf_files(metadata))
    identifier = header.findtext(OAI + "identifier").rsplit(":", 1)[-1]
    return {
        "id": identifier,
        "title": first("dc.title"),
        "authors": "; ".join(data.get("dc.contributor.author") or data.get("dc.contributor") or []),
        "issued": first("dc.date.issued"),
        "type": first("dc.type"),
        "series": first("dc.relation.ispartofseries", "dc.relation.ispartofjournal"),
        "issue": first("dc.relation.issue", "dc.relation.numberinseries"),
        "language": first("dc.language.iso"),
        "abstract": first("dc.description.abstract"),
        "page_url": f"https://publications.bof.fi/handle/{identifier}",
        "pdf_name": " | ".join(info.get("name", "") for info, _ in files),
        "pdf_url": " | ".join(info.get("url", "") for info, _ in files),
        "pdf_size": " | ".join(info.get("size", "") for info, _ in files),
        "pdf_md5": " | ".join(info.get("checksum", "") for info, _ in files),
        "pdf_public": " | ".join("Y" if public else "N" for _, public in files),
    }


def collect(session, collection, since=None, pause=1.0):
    params = {"verb": "ListRecords", "metadataPrefix": "xoai", "set": collection}
    if since:
        # OAI의 from은 발행일이 아니라 등록·수정 시각이라, 미리 등록된 간행물까지 넉넉히 받는다.
        params["from"] = f"{since - timedelta(days=31)}T00:00:00Z"
    rows, received, seen = {}, 0, set()
    while True:
        root = fetch(session, params)
        error = root.find(OAI + "error")
        if error is not None:
            if error.get("code") == "noRecordsMatch":
                return []
            raise RuntimeError(f"OAI 오류 {error.get('code')}: {error.text}")
        records = root.findall(f"{OAI}ListRecords/{OAI}record")
        received += len(records)
        for record in records:
            row = parse_record(record)
            # 발행일이 연도나 연월만 있으면 그 길이만큼만 비교한다.
            if row and (not since or row["issued"] >= since.isoformat()[: len(row["issued"])]):
                rows[row["id"]] = row
        token = root.find(f"{OAI}ListRecords/{OAI}resumptionToken")
        if token is None or not (token.text or "").strip():
            break
        print(f"{received}/{token.get('completeListSize', '?')}건 확인")
        if token.text in seen:
            raise RuntimeError("같은 다음 쪽 표시가 반복되어 중단했습니다.")
        seen.add(token.text)
        params = {"verb": "ListRecords", "resumptionToken": token.text}
        time.sleep(pause)
    return sorted(rows.values(), key=lambda row: (row["issued"], row["id"]), reverse=True)


def save(rows, target):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    with temporary.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(temporary, target)


def main():
    parser = argparse.ArgumentParser(description="핀란드 중앙은행 간행물 목록 CSV")
    parser.add_argument("--set", default="com_11111_3", help="컬렉션 코드 (기본: 핀란드 중앙은행 전체)")
    parser.add_argument("--since", type=date.fromisoformat, help="이 발행일부터 (YYYY-MM-DD)")
    parser.add_argument("--out", default="crawled_bof/publications.csv")
    args = parser.parse_args()
    with requests.Session() as session:
        session.headers["User-Agent"] = "PyNote/1.0"
        rows = collect(session, args.set, args.since)
    if not rows:
        raise SystemExit("조건에 맞는 간행물이 없어 CSV를 만들지 않았습니다.")
    save(rows, args.out)
    print(f"{len(rows)}건 저장: {args.out}")


if __name__ == "__main__":
    main()
