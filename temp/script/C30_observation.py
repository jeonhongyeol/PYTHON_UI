"""
BIS 실효환율(EER)에서 일본 시계열을 받아 CSV로 저장합니다.

받는 자료
- M.R.B.JP  일본 실질실효환율, 월별, Broad(64개국)
- D.N.B.JP  일본 명목실효환율, 일별, Broad(64개국)

일별 실질실효환율은 BIS가 공표하지 않습니다. D.jp 요청은 일별 명목 시계열로 받습니다.

실행 방법
1. 이 파일이 있는 script 폴더에서 아래처럼 실행합니다.
   python C30_observation.py
2. 결과는 ../crawled 와 ../parsed 에 저장됩니다.

입수 순서
1. stats.bis.org SDMX API에서 시계열 CSV를 받습니다.
2. API가 막히면 data.bis.org 일괄 ZIP(WS_EER_csv_flat.zip)을 받아 일본 행만 고릅니다.
"""

import csv
import io
import json
import zipfile
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests

# 이 파일은 script 폴더에 있으므로, 한 단계 위가 프로젝트 폴더입니다.
ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "url" / "config.json"
CRAWLED_DIR = ROOT / "crawled"
PARSED_DIR = ROOT / "parsed"
MAX_API_BYTES = 5_000_000
MAX_BULK_BYTES = 20_000_000
PARSED_COLUMNS = [
    "TIME_PERIOD",
    "OBS_VALUE",
    "FREQ",
    "EER_TYPE",
    "EER_BASKET",
    "REF_AREA",
    "TITLE_TS",
    "UNIT",
]


def load_config():
    """설정 파일(config.json)을 읽습니다."""
    with open(CONFIG_PATH, encoding="utf-8-sig") as file:
        return json.load(file)


def parse_series_key(series_key):
    """M.R.B.JP 같은 키를 주기·유형·바스켓·국가로 나눕니다."""
    parts = str(series_key).strip().split(".")
    if len(parts) != 4 or any(not part for part in parts):
        raise ValueError(f"시계열 키를 확인하세요: {series_key}")
    freq, eer_type, basket, area = parts
    return {
        "FREQ": freq,
        "EER_TYPE": eer_type,
        "EER_BASKET": basket,
        "REF_AREA": area,
    }


def code_of(value):
    """'M: Monthly'처럼 코드와 이름이 붙어 있으면 앞의 코드만 남깁니다."""
    text = "" if value is None else str(value).strip()
    return text.split(":", 1)[0].strip()


def normalize_row(row):
    """API CSV와 일괄 CSV의 칸 이름을 같은 짧은 이름으로 맞춥니다."""
    normalized = {}
    for key, value in row.items():
        if key is None:
            continue
        short = str(key).split(":", 1)[0].strip()
        normalized[short] = "" if value is None else str(value).strip()
    return normalized


def row_matches(row, dims):
    """한 행이 요청한 시계열 키와 같은지 봅니다."""
    return all(code_of(row.get(name)) == expected for name, expected in dims.items())


def looks_like_html(content):
    """오류 안내 HTML을 CSV로 저장하지 않기 위해 앞부분을 봅니다."""
    head = content.lstrip()[:400].lower()
    return head.startswith(b"<") or b"<html" in head


def read_csv_rows(text):
    """CSV 글을 행 목록으로 읽습니다. 칸 이름은 짧은 코드로 바꿉니다."""
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV 머리글이 없습니다.")
    rows = [normalize_row(row) for row in reader]
    if not rows:
        raise ValueError("CSV에 관측값이 없습니다.")
    if "TIME_PERIOD" not in rows[0] or "OBS_VALUE" not in rows[0]:
        raise ValueError("TIME_PERIOD 또는 OBS_VALUE 칸이 없습니다.")
    return rows


def request_bytes(url, timeout, max_bytes):
    """공개 HTTPS 주소를 받고, 너무 큰 응답은 거절합니다."""
    response = requests.get(
        url,
        timeout=timeout,
        headers={"User-Agent": "Mozilla/5.0", "Accept": "text/csv,application/zip,*/*"},
    )
    response.raise_for_status()
    content = response.content
    if len(content) > max_bytes:
        raise ValueError(f"응답이 {max_bytes}바이트를 넘습니다: {url}")
    if looks_like_html(content):
        raise ValueError(f"HTML 오류 페이지입니다: {url}")
    return content


def fetch_api_rows(api_base, series_key, timeout):
    """SDMX API에서 시계열 하나의 CSV를 받습니다."""
    url = f"{api_base.rstrip('/')}/{series_key}?format=csv"
    content = request_bytes(url, timeout, MAX_API_BYTES)
    rows = read_csv_rows(content.decode("utf-8-sig"))
    dims = parse_series_key(series_key)
    matched = [row for row in rows if row_matches(row, dims)]
    if not matched:
        raise ValueError(f"API 응답에 {series_key} 행이 없습니다.")
    return matched


def download_bulk_zip(bulk_url, timeout):
    """BIS 일괄 ZIP을 crawled 폴더에 저장합니다."""
    CRAWLED_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = CRAWLED_DIR / "WS_EER_csv_flat.zip"
    content = request_bytes(bulk_url, timeout, MAX_BULK_BYTES)
    zip_path.write_bytes(content)
    return zip_path


def iter_bulk_rows(zip_path):
    """ZIP 안 CSV를 한 행씩 읽습니다. 파일 전체를 메모리에 올리지 않습니다."""
    with zipfile.ZipFile(zip_path) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if not names:
            raise ValueError("일괄 ZIP 안에 CSV가 없습니다.")
        with archive.open(names[0]) as raw:
            text = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
            reader = csv.DictReader(text)
            if not reader.fieldnames:
                raise ValueError("일괄 CSV 머리글이 없습니다.")
            for row in reader:
                yield normalize_row(row)


def collect_from_bulk(zip_path, targets):
    """일괄 CSV에서 설정에 적은 일본 시계열만 고릅니다."""
    wanted = {target["name"]: parse_series_key(target["series_key"]) for target in targets}
    collected = {target["name"]: [] for target in targets}
    for row in iter_bulk_rows(zip_path):
        for name, dims in wanted.items():
            if row_matches(row, dims):
                collected[name].append(row)
                break
    missing = [name for name, rows in collected.items() if not rows]
    if missing:
        raise ValueError("일괄 CSV에서 찾지 못한 시계열: " + ", ".join(missing))
    return collected


def parsed_rows(rows, unit):
    """파싱 CSV에 넣을 칸만 남기고 기간 순으로 정렬합니다."""
    parsed = []
    for row in rows:
        parsed.append(
            {
                "TIME_PERIOD": row.get("TIME_PERIOD", ""),
                "OBS_VALUE": row.get("OBS_VALUE", ""),
                "FREQ": code_of(row.get("FREQ")),
                "EER_TYPE": code_of(row.get("EER_TYPE")),
                "EER_BASKET": code_of(row.get("EER_BASKET")),
                "REF_AREA": code_of(row.get("REF_AREA")),
                "TITLE_TS": row.get("TITLE_TS", ""),
                "UNIT": unit,
            }
        )
    parsed.sort(key=lambda item: item["TIME_PERIOD"])
    return parsed


def save_csv(file_path, rows, columns=None):
    """엑셀에서 한글이 깨지지 않게 utf-8-sig로 저장합니다."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    if columns is None:
        columns = []
        for row in rows:
            for name in row:
                if name not in columns:
                    columns.append(name)
    temp = None
    try:
        with NamedTemporaryFile(
            "w", encoding="utf-8-sig", newline="", dir=file_path.parent, delete=False
        ) as stream:
            temp = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        temp.replace(file_path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def collect_targets(config):
    """API를 먼저 쓰고, 실패하면 일괄 ZIP으로 바꿉니다."""
    timeout = int(config.get("timeout", 60))
    api_base = config["api_base"]
    targets = config["targets"]
    collected = {}
    api_errors = []

    for target in targets:
        try:
            collected[target["name"]] = fetch_api_rows(api_base, target["series_key"], timeout)
            print(f"  API {target['series_key']} {len(collected[target['name']])}행")
        except (requests.RequestException, ValueError, UnicodeError) as error:
            api_errors.append(f"{target['series_key']}: {error}")
            print(f"  API {target['series_key']} 실패, 일괄 ZIP을 사용합니다. ({error})")

    if len(collected) == len(targets):
        return collected

    zip_path = download_bulk_zip(config["bulk_url"], timeout)
    print(f"  일괄 ZIP 저장: {zip_path}")
    bulk = collect_from_bulk(zip_path, targets)
    for target in targets:
        name = target["name"]
        if name not in collected:
            collected[name] = bulk[name]
            print(f"  일괄 {target['series_key']} {len(collected[name])}행")
    if api_errors:
        print("  API 실패 기록: " + " | ".join(api_errors))
    return collected


def main():
    config = load_config()
    unit = config.get("unit", "Index, 2020 = 100")
    print("BIS 일본 실효환율 입수를 시작합니다.")
    collected = collect_targets(config)

    fail_count = 0
    for target in config["targets"]:
        name = target["name"]
        title = target["title"]
        try:
            rows = collected[name]
            save_csv(CRAWLED_DIR / f"{name}.csv", rows)
            parsed = parsed_rows(rows, unit)
            save_csv(PARSED_DIR / f"{name}.csv", parsed, PARSED_COLUMNS)
            first = parsed[0]
            last = parsed[-1]
            print(
                f"{title} 저장 완료: {len(parsed)}행, "
                f"{first['TIME_PERIOD']}={first['OBS_VALUE']}, "
                f"{last['TIME_PERIOD']}={last['OBS_VALUE']}"
            )
        except (KeyError, ValueError, OSError) as error:
            fail_count += 1
            print(f"{title} 실패: {error}")

    if fail_count:
        print(f"{fail_count}개 시계열 저장에 실패했습니다.")
        return 1
    print("BIS 일본 실효환율 입수가 끝났습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
