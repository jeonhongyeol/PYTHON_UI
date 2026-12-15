"""한국어 요청 → 수정 가능한 작업 순서 → 공통 함수 호출."""
import re
from app.chrome_policy import preference, OFF, ON
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import quote

LABELS = {
    "validate_element": "문구·유효성 검증", "click_element": "클릭",
    "set_input_value": "값 입력", "find_element": "요소 대기", "find_elements": "개수 출력",
    "select_dropdown_by_text": "메뉴 선택 · 문구", "select_dropdown_by_value": "메뉴 선택 · 값",
    "select_dropdown_by_index": "메뉴 선택 · 순번", "get_dropdown_options": "메뉴 목록",
    "get_selected_option": "선택값 확인", "wait_for_element_to_disappear": "사라질 때까지 대기",
    "take_screenshot": "요소 캡처",
}
VALUES = {"validate_element", "set_input_value", "select_dropdown_by_text",
          "select_dropdown_by_value", "select_dropdown_by_index"}


@dataclass(frozen=True)
class Step:
    action: str = "validate_element"
    selector: str = "table"
    value: str = ""

    def title(self):
        return f"{LABELS[self.action]}  ·  {self.selector}" + (f"  →  {self.value}" if self.value else "")


@dataclass(frozen=True)
class Plan:
    steps: tuple = (Step(),)
    timeout: int = 10
    retry: int = 1
    headless: bool = True
    common: bool = True


def operation(text):
    for pattern, action in [
        ("스크린샷|캡처|캡쳐", "take_screenshot"),
        ("사라|로딩종료", "wait_for_element_to_disappear"),
        ("클릭|눌러", "click_element"),
        ("입력|채워", "set_input_value"),
        ("선택된|선택값", "get_selected_option"),
        ("옵션목록|메뉴목록|옵션조회", "get_dropdown_options"),
        ("인덱스|순번", "select_dropdown_by_index"),
        ("값으로선택|value로선택", "select_dropdown_by_value"),
        ("선택", "select_dropdown_by_text"),
        ("개수|갯수", "find_elements"),
        ("검증|검사|확인|valid", "validate_element"),
        ("대기|기다", "find_element"),
    ]:
        if re.search(pattern, text):
            return action


def clauses_for(question):
    """Split commands only outside quoted selector/value literals."""
    tokens = re.compile(r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|“[^”]*”|‘[^’]*’|['"“”‘’]|→|->|그리고|그\s*다음|하고\s+|한\s*(?:뒤|후)\s+|\n""")
    plain, values = [], []
    start = 0
    for token in tokens.finditer(question):
        plain.append(question[start:token.start()])
        start = token.end()
        text = token[0]
        if text[0] in "'\"“”‘’":
            if len(text) == 1:
                raise ValueError("따옴표를 닫아 주세요.")
            values.append(text[1:-1].replace("\\" + text[-1], text[-1]))
            plain.append(" ")
        else:
            if not "".join(plain).strip() and not values:
                raise ValueError("구분자 사이에 작업을 입력하세요.")
            yield "".join(plain), values
            plain, values = [], []
    plain.append(question[start:])
    yield "".join(plain), values


def revise(plan, question, selected=0):
    """Apply one edit or a sequence atomically; reject incomplete instructions."""
    if len(question) > 1000:
        raise ValueError("한 번에 1,000자 이내로 입력하세요.")
    steps = list(plan.steps)
    changed_step = False
    for plain, values in clauses_for(question.strip()):
        selectors = re.findall(r"(?:^|\s)([.#][a-zA-Z_][a-zA-Z0-9_.-]*)", plain)
        if len(selectors) > 1:
            raise ValueError("한 단계에 한 선택자를 지정하세요. 단계는 →로 구분합니다.")
        command = plain.replace(selectors[0], " ") if selectors else plain
        q = re.sub(r"\s+", "", command.lower())
        plan = replace(plan, common=preference(q, plan.common))
        if (OFF.search(q) or ON.search(q)) and not selectors and not values and not operation(q):
            continue
        match = re.search(r"(\d+)단계", q)
        if match:
            selected = int(match[1]) - 1
        if not 0 <= selected < len(steps):
            raise ValueError("해당 단계가 없습니다.")
        if "삭제" in q or "지워" in q:
            if len(steps) == 1:
                raise ValueError("한 단계는 남겨 주세요.")
            steps.pop(selected)
            selected = min(selected, len(steps)-1)
            continue
        settings = {}
        if seconds := re.search(r"(\d+)초", q):
            settings["timeout"] = int(seconds[1])
        if retry := re.search(r"(\d+)(?:회|번(?!째))", q):
            settings["retry"] = int(retry[1])
        if re.search("창보이|창띄|헤드리스끄|헤드리스해제", q):
            settings["headless"] = False
        elif re.search("창숨|헤드리스켜|헤드리스로", q):
            settings["headless"] = True
        plan = replace(plan, **settings)
        if not 1 <= plan.timeout <= 120 or not 1 <= plan.retry <= 5:
            raise ValueError("대기 1~120초, 시도 1~5회 범위로 입력하세요.")
        css = selectors[0] if selectors else ""
        action = operation(q.replace("선택자", ""))
        if settings and not css and not values and action in (None, "find_element"):
            continue
        current = steps[selected]
        if "선택자" in q and values and not css:
            selector = values.pop(0)
        elif css:
            selector = css
        else:
            selector = current.selector
        if not (action or css or values or "선택자" in q):
            raise ValueError("예: #title '상품 목록' 검증 → #email 'a@example.com' 입력")
        if not selector.strip() or len(selector) > 256:
            raise ValueError("CSS 선택자는 1~256자로 지정하세요.")
        if len(values) > 1:
            raise ValueError("한 단계에 한 값만 지정하세요.")
        if not action and re.search("문구|입력값|값을", q) and not values:
            raise ValueError("바꿀 값을 따옴표로 감싸 주세요.")
        action = action or current.action
        if action == "select_dropdown_by_index" and not values:
            if index := re.search(r"(?:인덱스|순번)(-?\d+)", q):
                values.append(index[1])
        value = values[-1] if values else current.value if action == current.action else ""
        if action in VALUES - {"validate_element"} and not value:
            raise ValueError("입력 또는 선택할 값을 따옴표로 감싸 주세요.")
        if action == "select_dropdown_by_index" and not re.fullmatch(r"-1|\d{1,5}", value):
            raise ValueError("순번은 0부터 시작합니다. 마지막 옵션은 -1입니다.")
        if action not in VALUES:
            if values:
                raise ValueError("이 작업에는 입력값이 필요 없습니다. 선택자는 선택자 '#id'로 지정하세요.")
            value = ""
        step = Step(action, selector, value)
        if (changed_step and not match) or "추가" in q:
            steps.append(step)
            selected = len(steps)-1
        else:
            steps[selected] = step
        changed_step = True
    if len(steps) > 50:
        raise ValueError("최대 50단계까지 지원합니다.")
    return replace(plan, steps=tuple(steps)), selected


def review(step, soup):
    from soupsieve import SelectorSyntaxError
    if not step.selector.strip():
        raise ValueError("CSS 선택자를 입력하세요.")
    try:
        elements = soup.select(step.selector)
    except (SelectorSyntaxError, NotImplementedError) as error:
        raise ValueError("CSS 선택자 문법을 확인하세요.") from error
    if step.action in VALUES - {"validate_element"} and not step.value:
        raise ValueError("작업에 필요한 값을 입력하세요.")
    if step.action == "select_dropdown_by_index" and not re.fullmatch(r"-1|\d{1,5}", step.value):
        raise ValueError("순번은 0부터 시작합니다. 마지막 옵션은 -1입니다.")
    if not elements:
        return "정적 HTML에서 찾지 못함", ""
    tag = elements[0]
    if step.action == "set_input_value" and (tag.name not in {"input", "textarea"}
                                            or tag.get("type", "").lower() in {"password", "file", "hidden"}):
        raise ValueError("일반 입력란을 선택하세요.")
    if "dropdown" in step.action or step.action == "get_selected_option":
        if tag.name != "select":
            raise ValueError("select 요소가 필요합니다.")
    text = tag.get_text()
    if step.action == "validate_element":
        result = "PASS" if step.value in text else "문구 불일치"
        if result == "PASS" and tag.name in ("input", "textarea", "select", "form"):
            result = "폼 검증은 Chrome에서 확인"
    else:
        result = "실행 전 · 대상 확인"
    if len(elements) > 1:
        result += f" ({len(elements)}개 일치)"
    return result, text.strip()[:300]


def render(plan, path, example):
    url = Path(path).resolve().as_uri() if path else "data:text/html;charset=utf-8," + quote(example or "")
    target = (f"    url = {url!r}" if example is not None or path else
              "    from pathlib import Path\n    url = Path('page.html').resolve(strict=True).as_uri()")
    if not plan.common:
        return direct(plan, target)
    lines = ["from das_common import das_common", "from selenium.webdriver.common.by import By",
             "", "", "def main():", target,
             f"    wait = dict(timeout={plan.timeout}, retry={plan.retry})",
             f"    with das_common(url, 'screenshots', headless={plan.headless}, removefile=False) as bot:",
             "        bot.screenshot_path = bot.down_path", "        bot.wait_for_page_load()"]
    for number, step in enumerate(plan.steps, 1):
        action = step.action
        args = f"By.CSS_SELECTOR, {step.selector!r}"
        if action in VALUES:
            value = int(step.value) if action == "select_dropdown_by_index" else step.value
            args += f", {value!r}"
        if action == "wait_for_element_to_disappear":
            call = f"bot.wait_for_element_to_disappear({args}, timeout={plan.timeout})"
        elif action == "take_screenshot":
            call = f"bot.take_screenshot(bot.find_element({args}, **wait))"
        else:
            call = f"bot.{action}({args}, **wait)"
            if action == "find_elements":
                call = f"print(len({call}))"
            elif action.startswith("get_"):
                call = f"print({call})"
        lines.extend([f"        # {number}. {LABELS[action]}", "        " + call])
    lines.extend(["", "", 'if __name__ == "__main__":', "    main()", ""])
    source = "\n".join(lines)
    compile(source, "check_page.py", "exec")
    return source


def direct(plan, target):
    lines = ["# standalone selenium", "from selenium import webdriver",
             "from selenium.webdriver.common.by import By",
             "from selenium.webdriver.support.ui import WebDriverWait, Select",
             "from selenium.webdriver.support import expected_conditions as EC",
             "", "def main():", target, "    options = webdriver.ChromeOptions()"]
    if plan.headless:
        lines.append("    options.add_argument('--headless=new')")
    lines += ["    driver = webdriver.Chrome(options=options)", "    try:", "        driver.get(url)",
              f"        wait = WebDriverWait(driver, {plan.timeout * plan.retry})"]
    for step in plan.steps:
        action = step.action
        loc = f"(By.CSS_SELECTOR, {step.selector!r})"
        cond = {"click_element":"element_to_be_clickable", "find_elements":"presence_of_all_elements_located",
                "wait_for_element_to_disappear":"invisibility_of_element_located"}.get(action,"presence_of_element_located")
        lines.append(f"        element = wait.until(EC.{cond}({loc}))")
        value = repr(step.value)
        ops = {
            "click_element":["element.click()"],
            "find_elements":["print(len(element))"],
            "set_input_value":["element.clear()", f"element.send_keys({value})"],
            "validate_element":[f"if {value} not in (element.get_attribute('textContent') or ''):",
                                "    raise AssertionError('기대 문구 없음')",
                                "if element.tag_name in ('input','textarea','select','form') and not driver.execute_script('return arguments[0].checkValidity()', element):",
                                "    raise AssertionError('HTML 폼 유효성 검사 실패')"],
            "select_dropdown_by_text":[f"Select(element).select_by_visible_text({value})"],
            "select_dropdown_by_value":[f"Select(element).select_by_value({value})"],
            "select_dropdown_by_index":[f"Select(element).options[int({value})].click()"],
            "get_dropdown_options":["print([x.text for x in Select(element).options])"],
            "get_selected_option":["print(Select(element).first_selected_option.get_attribute('value'))"],
            "take_screenshot":[f"element.screenshot('element_{len(lines)}.png')"]}
        lines.extend("        "+op for op in ops.get(action, []))
    lines += ["    finally:", "        driver.quit()", "", "if __name__ == '__main__':", "    main()", ""]
    source = "\n".join(lines)
    compile(source, "check_page.py", "exec")
    return source
