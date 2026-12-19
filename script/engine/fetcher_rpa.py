"""Build a compact browser automation script from the existing screen plan."""


def table_source(job, folder, page, jobs, selector, save, comments, dimensions, fields, download=None, record_first=False, desktop_mode=False):
    from .fetcher_screen import _hang, _pretty, _show_job

    visible = [f["name"] for f in fields if f.get("kind") in {"select", "check", "radio", "text"}]
    plans = []
    for row in jobs:
        if save == "year" and not str(row.get("year", "")).isdigit():
            raise ValueError("연도 구분이 없어 한 파일 저장을 선택하세요.")
        values = {key: row["params"][key] for key in visible if key in row["params"]}
        if any(name not in values for name in dimensions):
            raise ValueError("화면에서 추가 옵션을 확인하세요.")
        plans.append(_show_job({**row, "params": values}))
    intro = "\n".join(comments) + f'''
# 실행 전 메뉴 동작을 녹화하려면 python fetcher.py --record
import json
import sys
from pathlib import Path
from rpa_common import rpa_common

URL = {page!r}
TABLE = {selector!r}
SAVE = {save!r}
OPTIONS = {dimensions!r}
RECORD = Path(__file__).with_suffix(".steps.json")


def process():
    # 화면에 입력할 주기·항목·기간별 조건
    JOBS = {_hang(_pretty(plans), 4)}
    desktop = {desktop_mode!r} or "--desktop" in sys.argv
    with rpa_common(URL, {folder!r}, headless=not desktop) as common:
        if "--record" in sys.argv or ({record_first!r} and not RECORD.exists()):
            common.record(RECORD)
            return
        steps = []
        if RECORD.is_file():
            recording = json.loads(RECORD.read_text(encoding="utf-8"))
            if recording["url"] != URL:
                raise ValueError("다른 화면의 녹화입니다.")
            steps = recording["steps"]
        groups = {{}}
        header = None
        for index, job in enumerate(JOBS):
            if index:
                common.open()
            common.replay(steps, desktop)
'''
    if download is not None:
        body = f'''
            # 응답을 변환하지 않고 조합별 원본 파일을 저장합니다.
            stem = "{job}" + (f"_{{index+1:04}}" if len(JOBS) > 1 else "")
            print(common.download(job["params"], {download!r}, stem))
'''
    else:
        body = f'''
            suffix = "_" + job[SAVE] if SAVE != "one" else ""
            filename = "{job}" + suffix + ".csv"
            common.reserve(filename)

            # 화면 입력, 조회 클릭, 다음 페이지 수집
            columns, rows = common.collect(job["params"], TABLE, submit={bool(visible)!r})
            tags = {{"JOB_FREQ": job["freq"], "JOB_ITEM": job["item"]}}
            tags.update({{"OPTION_" + name: job["params"][name] for name in OPTIONS}})
            if header and header != columns + list(tags):
                raise ValueError("조회 중 표의 열이 달라졌습니다.")
            header = columns + list(tags)
            groups.setdefault(filename, []).extend(list(row) + list(tags.values()) for row in rows)

        # 전체 조회가 끝난 후 파일별로 저장
        for filename, rows in groups.items():
            common.save_csv(filename, header, rows)
            print(filename)
'''
    return intro + body + '''

if __name__ == "__main__":
    process()
'''
