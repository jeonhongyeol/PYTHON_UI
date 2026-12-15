"""Crawling-only coach. Explains and sketches collect/parse scripts. Does not run them."""
import re
from app.chrome_policy import preference, chrome_request, instruction

from app.crawl_review import Program
from app.facts import STYLE_LABEL, choose_style

OUTSIDE = ("머신러닝", "딥러닝", "플라스크", "django", "알고리즘", "게임", "윈도우앱", "신경망")
CRAWL = ("크롤", "수집", "입수", "파싱", "requests", "selenium", "셀레", "csv", "json",
         "타임아웃", "재시도", "beautifulsoup", "html", "페이지", "표", "das_common")


def _compact(text):
    return re.sub(r"\s+", "", str(text or "").casefold())


def in_scope(question):
    text = _compact(question)
    if any(word in text for word in OUTSIDE) and not any(word in text for word in CRAWL):
        return False
    return True


def _steps(style):
    if style == "selenium":
        return [
            "1. das_common으로 브라우저를 열고 with 또는 finally에서 닫습니다.",
            "2. 요소가 보일 때까지 기다린 뒤 클릭·입력합니다. time.sleep 고정 대기는 피합니다.",
            "3. 표나 목록 텍스트를 읽어 CSV로 저장합니다.",
        ]
    if style == "html":
        return [
            "1. requests.get으로 HTML을 받고 raise_for_status로 상태를 확인합니다.",
            "2. BeautifulSoup으로 표·목록 태그만 꺼냅니다.",
            "3. 열 이름을 정해 to_csv(index=False, encoding='utf-8-sig')로 저장합니다.",
        ]
    return [
        "1. requests.get(url, timeout=15~30)으로 JSON을 받습니다.",
        "2. raise_for_status 후 response.json()에서 목록 경로만 꺼냅니다.",
        "3. 필요한 열만 DataFrame 또는 csv로 저장합니다. 재시도는 0~5회입니다.",
        "4. 인증정보·사설이 아닌 위험 주소는 넣지 않습니다.",
    ]


def coach(question, code="", projects=None):
    """Return a crawl answer, an out-of-scope note, or None when another engine should answer."""
    if not in_scope(question):
        return ("이 프로그램은 크롤링 코드와 조회·삭제 SQL만 다룹니다. "
                "requests 수집, HTML 파싱, das_common 셀레늄, CSV·JSON 저장, SELECT·DELETE 안에서 질문해 주세요.")
    text = _compact(question)
    if not chrome_request(question) and not any(word in text for word in CRAWL) and not code.strip():
        return None
    style, why = choose_style(question, projects or [])
    if style == "selenium":
        return instruction(question).strip()
    lines = [f"크롤링 범위 · {STYLE_LABEL[style]}", why, *_steps(style)]
    if code.strip():
        try:
            program = Program(code)
            lines.append(program.summary())
        except SyntaxError:
            lines.append("열려 있는 코드는 문법 오류가 있어 호출 순서를 읽지 못했습니다. 오류 분석을 먼저 보세요.")
    lines.append("파일을 열어 두면 그 호출을 기준으로 타임아웃·상태검사·인코딩·선택자 수정을 diff로 제안합니다.")
    return "\n".join(lines)