"""Chrome 입수 방식과 안내를 화면·생성기·로컬 모델에서 공유한다."""
import re

COMMON = r"(?:das_?common(?:\.py)?|공통(?:코드|함수|모듈|라이브러리|클래스|파일)?)"
OFF = re.compile(COMMON + r"(?:은|는|을|를|도)?(?:사용|적용|활용|쓰|사용하|써|이용)?(?:없이|빼|제외|미사용|사용안|말고|하지마|하지말|하지않|하지말아|안함|안쓰|안사용|사용금지|쓰지않|사용하지않|빼고|지마|지말|금지|끄|해제)|(?:순수|일반|기본)(?:셀[레리](?:늄|니움)|selenium)만|withoutdas_?common")
ON = re.compile(COMMON + r"(?:을|를|으로|로)?(?:사용|적용|활용|써줘|복원|다시|포함)")


def preference(question, default=True):
    text = re.sub(r"\s+", "", question.casefold())
    if OFF.search(text):
        return False
    return True if ON.search(text) else default


def chrome_request(question):
    return bool(re.search(r"셀[레리](?:늄|니[움엄])|세리늄|selenium|크롬|chrome|das_?common|(?<![a-z])valid(?![a-z])", question, re.I))


def valid_path(path):
    return bool(re.search(r"(?:^|[\\/])valid[\\/][^\\/]+", path, re.I))


def instruction(question):
    if not preference(question):
        return " 이번 Selenium 요청은 공통 모듈 없이 webdriver.Chrome과 try/finally, driver.quit()을 사용한다."
    return (" Chrome Selenium 및 VALID 하위 검증 입수는 반드시 from das_common import das_common 후 "
            "with das_common(url, down_path='downloads', headless=True, removefile=False) as bot: 을 쓴다. "
            "webdriver.Chrome을 직접 생성하지 않는다. bot.wait_for_page_load(), bot.find_element(by, identifier), "
            "bot.find_elements(by, identifier), bot.click_element(by, identifier), "
            "bot.set_input_value(by, identifier, value), bot.select_dropdown_by_text(by, identifier, text), "
            "bot.wait_for_element_to_disappear(by, identifier), bot.file_save(file_nm)을 우선 사용한다.")


def example(common=True):
    header = "from selenium.webdriver.common.by import By\nurl = 'https://example.org/'\n"
    if common:
        return "from das_common import das_common\n" + header + """with das_common(url, down_path='downloads', headless=True, removefile=False) as bot:
    bot.wait_for_page_load()
    print(bot.find_element(By.CSS_SELECTOR, 'body').text)
"""
    return "from selenium import webdriver\n" + header + """driver = webdriver.Chrome()
try:
    driver.get(url)
    print(driver.find_element(By.CSS_SELECTOR, 'body').text)
finally:
    driver.quit()
"""


def html_click_answer(question, sample="", source=""):
    """Build a click snippet for a single pasted HTML element."""
    if not isinstance(question, str) or not isinstance(sample, str):
        return None
    if not preference(question) or len(question) + len(sample) > 65536:
        return None
    from bs4 import BeautifulSoup
    from engine.journal import safe

    start = re.search(r"<[a-z][\w:-]*(?=[\s/>])", question, re.I)
    task = question
    if start:
        end = question.rfind(">") + 1
        task = question[:start.start()] + " " + question[end:]
        sample = sample or question[start.start():end]
    if not re.search(r"클릭|click", task, re.I) or re.search(r"수정|파싱|추출|여러|클릭\s*후", task):
        return None
    if "<" not in sample:
        return None
    tags = BeautifulSoup(sample, "html.parser").find_all(True)
    controls = [tag for tag in tags if tag.name in {"a", "button", "input"} or tag.get("role") == "button"]
    targets = controls or tags
    if len(targets) != 1:
        return None
    target = targets[0]
    for attribute, locator in (("id", "ID"), ("name", "NAME")):
        value = target.get(attribute)
        if isinstance(value, str) and value.strip() and len(value) <= 200 and safe(value):
            if sum(tag.get(attribute) == value for tag in tags) == 1:
                break
    else:
        return None

    receiver = "common"
    if isinstance(source, str):
        receivers = set(re.findall(r"\b([A-Za-z_]\w*)\.click_element\(", source))
        if len(receivers) == 1:
            receiver = receivers.pop()
    return {
        "text": f"붙여 넣은 요소의 {attribute}를 사용합니다. 아래 호출을 기존 das_common 세션의 {receiver} 블록 안에 넣으세요.",
        "example": "from selenium.webdriver.common.by import By\n\n"
                   + f"{receiver}.click_element(By.{locator}, {value!r})",
        "language": "python", "local": True,
    }
