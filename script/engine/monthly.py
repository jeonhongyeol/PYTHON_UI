"""Build a monthly loop from explicit parameters. Exported functions are self contained."""

import re
from datetime import date


def period_plan(body, question, cfg):
    key = body.get("month_key", "").strip()
    start = body.get("month_from", "").strip()
    end = body.get("month_to", "").strip()
    if not (
        key or start or end or re.search(r"월별|매월|매달|월마다|한\s*달씩", question)
    ):
        return None
    if re.search(r"덮어|한\s*파일|통합\s*저장|합쳐", question):
        raise ValueError(
            "월별 생성은 기존 파일을 건너뛰고 월마다 새 파일에 저장합니다. 통합 저장과 덮어쓰기는 지원하지 않습니다."
        )
    if cfg["method"] == "POST" and not isinstance(cfg["payload"], dict):
        raise ValueError("월별 POST는 JSON 객체만 지원합니다.")
    dates = re.findall(
        r"(?<!\d)((?:19|20)\d{2})\s*(?:년|[./-])?\s*(\d{1,2})\s*월?(?!\d)", question
    )
    if not start and dates:
        start = f"{dates[0][0]}-{int(dates[0][1]):02}"
    if not end and len(dates) == 2:
        end = f"{dates[1][0]}-{int(dates[1][1]):02}"
    if not end and re.search(r"현재|이번\s*달|금월|오늘", question):
        end = "today"
    if not start or not end:
        raise ValueError(
            "월별 시작월과 종료월을 지정하세요. 예: 2020년 1월부터 현재까지"
        )
    pairs = [("query", k, v) for k, v in cfg["params"]]
    if isinstance(cfg["payload"], dict):
        pairs.extend(("json", k, v) for k, v in cfg["payload"].items())
    choices = [
        (location, k, v)
        for location, k, v in pairs
        if re.fullmatch(r"(?:19|20)\d{2}-?(?:0[1-9]|1[0-2])", str(v))
        and (not key or k == key)
    ]
    if len(choices) != 1 or sum(k == choices[0][1] for _, k, _ in pairs) != 1:
        raise ValueError(
            "YYYYMM 또는 YYYY-MM 값의 월 파라미터를 하나 지정하세요. 중복 키는 허용하지 않습니다."
        )
    location, key, value = choices[0]
    plan = {
        "key": key,
        "location": location,
        "start": start,
        "end": end,
        "dash": "-" in str(value),
        "numeric": isinstance(value, int),
    }
    try:
        next(months(plan))
    except ValueError as exc:
        raise ValueError(
            "유효한 시작·종료월을 시간순으로 입력하세요 (최대 1200개월)."
        ) from exc
    if len(dates) > 2 or any(
        int(y) != int(v[:4]) or int(m) != int(v[5:])
        for (y, m), v in zip(
            dates, [start, end if end != "today" else date.today().strftime("%Y-%m")]
        )
    ):
        raise ValueError("설명과 입력한 월 범위가 다릅니다.")
    return plan


def months(plan):
    from datetime import date

    first = date.fromisoformat(plan["start"] + "-01")
    last = (
        date.today().replace(day=1)
        if plan["end"] == "today"
        else date.fromisoformat(plan["end"] + "-01")
    )
    count = (last.year - first.year) * 12 + last.month - first.month + 1
    if not 1 <= count <= 1200:
        raise ValueError("시작월과 종료월 순서를 확인하세요. 최대 1200개월입니다.")
    for offset in range(count):
        year, index = divmod(first.year * 12 + first.month - 1 + offset, 12)
        yield f"{year:04}{index + 1:02}"


def month_request(config, month):
    plan = config["monthly"]
    value = month[:4] + "-" + month[4:] if plan["dash"] else month
    if plan["numeric"]:
        value = int(value)
    key = plan["key"]
    result = config.copy()
    if plan["location"] == "json":
        result["payload"] = {**config["payload"], key: value}
    else:
        result["params"] = [(k, value if k == key else v) for k, v in config["params"]]
    return result


def run_months(config, collect, export):
    import time
    from pathlib import Path

    for month in months(config["monthly"]):
        path = Path("result_" + month + "." + config["fmt"])
        if path.exists():
            if not path.is_file() or path.stat().st_size == 0:
                raise ValueError(f"기존 파일 확인 필요: {path}")
            print(month, "기존 파일 건너뜀")
            continue
        frame, stats = collect(month_request(config, month))
        export(frame, config["fmt"], path)
        print(month, stats)
        del frame
        time.sleep(1)
