"""Build a compact browser automation script from the existing screen plan."""


def table_source(job, folder, page, jobs, selector, save, comments, dimensions, fields):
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
    return "\n".join(comments) + f'''
from rpa_common import rpa_common

URL = {page!r}
TABLE = {selector!r}
SAVE = {save!r}
OPTIONS = {dimensions!r}


def process():
    # 화면에 입력할 주기·항목·기간별 조건
    JOBS = {_hang(_pretty(plans), 4)}
    groups = {{}}
    header = None
    with rpa_common(URL, {folder!r}, headless=True) as common:
        for index, job in enumerate(JOBS):
            if index:
                common.open()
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


if __name__ == "__main__":
    process()
'''
