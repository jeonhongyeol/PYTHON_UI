"""Calendar facts fixed at the start of one request, including split prompts."""

import re
from datetime import datetime, timedelta

CALENDAR = re.compile(
    r"오늘|어제|내일|금일|당일|전일|익일|날짜|일자|며칠|몇\s*일|언제|영업일|이번\s*[주달]|지난\s*[주달]|전월|today|yesterday|tomorrow",
    re.I,
)
TARGET = re.compile(
    r"수집|입수|조회|대상일|가져오|가져올|가져와|받는\s*(?:날짜|일자|기간)"
)
CHANGE = re.compile(
    r"수정|고쳐|변경|추가|작성|만들|구현|오류|틀렸|잘못|검토|검증|스킵|skip", re.I
)


def collection_question(question):
    return bool(
        CALENDAR.search(question)
        and TARGET.search(question)
        and not CHANGE.search(question)
    )


def calendar_hint(question, now=None):
    now = now or datetime.now().astimezone()
    today = now.date()
    hint = f"\n실행 PC 기준 오늘 {today}({'월화수목금토일'[today.weekday()]}요일, UTC{now:%z})."
    if collection_question(question):
        hint += (
            f" 어제 {today - timedelta(days=1)}, 내일 {today + timedelta(days=1)}. "
            "오늘 실행할 때 실제 조회 대상 날짜 또는 기간을 YYYY-MM-DD로 먼저 답한다. "
            "코드의 시간대·날짜 계산·반복 범위·최종 요청 파라미터를 근거로 제시한다. "
            "실행일·파일 저장일과 구별한다. 외부 설정이나 영업일 등 근거가 부족하면 확인할 값을 밝힌다. "
            "오류로 단정하거나 수정안을 제시하지 않는다."
        )
    return hint
