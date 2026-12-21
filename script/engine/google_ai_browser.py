"""Isolated Chrome session. Receives only the masked question on stdin."""

import json
import sys
import time
from urllib.parse import urlsplit


def check_page(driver):
    url = urlsplit(driver.current_url)
    text = driver.execute_script("return document.body?.innerText.slice(0,1800) || ''")
    if (
        "AI 모드를 사용할 수 없습니다" in text
        or "ai mode isn't available" in text.lower()
        or "ai mode is not available" in text.lower()
    ):
        raise ValueError(
            "Google에서 현재 기기 또는 계정에 AI 모드를 제공하지 않습니다. 로컬 AI를 선택하세요."
        )
    if "ERR_CERT_" in text or "ERR_SSL_" in text:
        raise ValueError(
            "Chrome 인증서 검증 실패 · Windows 시간과 사내 인증서 신뢰 설정을 확인하세요."
        )
    if "/sorry/" in url.path or any(
        s in text.lower() for s in ("unusual traffic", "비정상적인 트래픽", "captcha")
    ):
        raise ValueError("Google에서 자동 요청을 제한했습니다. 검색을 중단했습니다.")
    if url.scheme != "https" or url.netloc not in ("www.google.com", "google.com"):
        raise ValueError(
            "Google 로그인·동의 또는 외부 이동이 필요하여 입력을 중단했습니다."
        )


def ask(driver, query, timeout=45):
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.support.ui import WebDriverWait

    def visible(css):
        check_page(driver)
        return next(
            (
                el
                for el in driver.find_elements("css selector", css)
                if el.is_displayed() and el.is_enabled()
            ),
            None,
        )

    wait = WebDriverWait(driver, 8)
    driver.get("https://www.google.com/?hl=ko")
    from selenium.common.exceptions import TimeoutException

    try:
        tab = WebDriverWait(driver, 3).until(
            lambda d: (
                visible('a[href*="udm=50"],a[href*="/ai_mode"]')
                or next(
                    (
                        e
                        for e in d.find_elements(
                            "css selector", "a,button,[role=button],[role=tab]"
                        )
                        if e.is_displayed()
                        and (e.text.strip() or e.get_attribute("aria-label"))
                        in ("AI 모드", "AI Mode")
                    ),
                    None,
                )
            ),
            "AI 모드 탭",
        )
        tab.click()
    except TimeoutException:
        check_page(driver)
        driver.get("https://www.google.com/search?udm=50&hl=ko")
    wait.until(
        lambda d: "udm=50" in d.current_url or "/ai_mode" in d.current_url, "AI 모드 탭"
    )
    box = wait.until(
        lambda d: visible(
            "textarea,[contenteditable=true][role=textbox],input[name=q]"
        ),
        "AI 질문 입력창",
    )
    check_page(driver)
    if "udm=50" not in driver.current_url and "/ai_mode" not in driver.current_url:
        raise ValueError("AI 모드 전환을 확인하지 못해 질문을 전송하지 않았습니다.")
    box.click()
    # Insert multiline code in one operation. Enter is reserved for submission.
    driver.execute_cdp_cmd("Input.insertText", {"text": query})
    entered = driver.execute_script(
        "return arguments[0].value ?? arguments[0].innerText", box
    )
    if entered.replace("\r\n", "\n").strip() != query.replace("\r\n", "\n").strip():
        raise ValueError("입력창의 내용이 마스킹본과 달라 검색을 중단했습니다.")
    check_page(driver)
    box.send_keys(Keys.ENTER)
    last, changed = "", time.monotonic()

    def complete(d):
        nonlocal last, changed
        check_page(d)
        text = d.execute_script("""
          if([...document.querySelectorAll('[aria-busy=true],button[aria-label*="Stop"],button[aria-label*="중지"]')]
             .some(el=>el.getClientRects().length)) return '';
          const selectors = ['[data-message-author-role=assistant]', '[data-attrid="AIOverview"]',
                             '[data-answer-container]', '[data-sgrd]', '.Y3BBE'];
          for(const selector of selectors){
            const nodes=[...document.querySelectorAll(selector)].filter(n=>n.getClientRects().length && !n.parentElement.closest(selector));
            if(!nodes.length) continue;
            return nodes.map(n=>{
              const copy=n.cloneNode(true);
              copy.querySelectorAll('button,script,style,svg,[aria-hidden=true]').forEach(b=>b.remove());
              copy.querySelectorAll('pre').forEach(p=>p.replaceWith('\\n```python\\n'+(p.querySelector('code')||p).textContent+'\\n```\\n'));
              copy.querySelectorAll('br').forEach(b=>b.replaceWith('\\n'));
              copy.querySelectorAll('p,div,li,h2,h3').forEach(b=>b.append('\\n'));
              return copy.textContent.trim();
            }).join('\\n\\n');
          }
          return '';
        """)
        if text != last:
            last, changed = text, time.monotonic()
        if text and text.strip() != query.strip() and time.monotonic() - changed >= 3:
            return text

    return WebDriverWait(driver, timeout).until(complete, "AI 답변 본문")


def search(query):
    from selenium import webdriver
    from selenium.common.exceptions import (
        InsecureCertificateException,
        TimeoutException,
        WebDriverException,
    )

    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--lang=ko")
    options.add_argument("--window-size=1360,900")
    options.accept_insecure_certs = False
    try:
        with webdriver.Chrome(options=options) as driver:
            driver.set_page_load_timeout(15)
            return {"overview": ask(driver, query), "provider": "Google AI 모드"}
    except InsecureCertificateException:
        raise ValueError(
            "Chrome 인증서 검증 실패 · Windows 시간과 사내 인증서 신뢰 설정을 확인하세요."
        ) from None
    except TimeoutException as exc:
        stage = (
            exc.msg
            if exc.msg in ("AI 모드 탭", "AI 질문 입력창", "AI 답변 본문")
            else "Google 연결"
        )
        raise ValueError(
            f"{stage} 대기 시간 초과 · 네트워크 및 AI 모드 제공 여부를 확인하세요."
        ) from None
    except WebDriverException as exc:
        import re

        reason = re.search(r"net::ERR_[A-Z_]+", str(exc))
        raise ValueError(
            "Chrome 검색 실패 · "
            + (
                reason[0]
                if reason
                else "Chrome과 ChromeDriver 설치 및 버전을 확인하세요."
            )
        ) from None


if __name__ == "__main__":
    try:
        print(json.dumps(search(json.load(sys.stdin))))
    except ImportError:
        print(json.dumps({"error": "현재 Python 환경에 Selenium을 설치하세요."}))
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}))
