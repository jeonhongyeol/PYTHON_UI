"""Isolated Chrome session. Receives only the masked question on stdin."""

import json
import os
import sys
import time
from urllib.parse import urlsplit


def progress(stage):
    # Only fixed stage names cross the process boundary, never the question or URL.
    if __name__ == "__main__" and len(sys.argv) == 2:
        from pathlib import Path

        try:
            (Path(sys.argv[1]) / stage).touch()
        except OSError:
            pass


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


def flow_answer(driver, query):
    """Use only a flow advertised by this live Google page. Keep srtst in Chrome."""
    check_page(driver)
    if not driver.execute_script(
        """return !!document.querySelector('form[action*="/flowr"],a[href*="/flowr"]')"""
    ):
        return None
    progress("flow")
    result = driver.execute_async_script(
        r"""
      const [q, done] = arguments;
      if (location.origin !== 'https://www.google.com') return done(null);
      for (const node of document.querySelectorAll('form[action],a[href*="/flowr"]')) {
        const url = new URL(node.action || node.href, location.href);
        if (url.origin !== location.origin || !['/saync/flowr','/async/flowr'].includes(url.pathname)) continue;
        const params = new URLSearchParams(url.search);
        if (node.tagName === 'FORM') {
          if (node.method !== 'get') continue;
          for (const [k,v] of new FormData(node)) params.set(k,v);
        }
        if (!params.get('srtst')?.trim() || (params.get('q') && params.get('q') !== q)) continue;
        params.set('q',q);
        url.search = params;
        fetch(url, {mode:'same-origin',credentials:'same-origin',redirect:'error',
                    cache:'no-store',signal:AbortSignal.timeout(15000)})
          .then(async r=>{
            if (!r.ok) return done({error:true});
            const body=await r.text();
            if (/captcha|unusual traffic|비정상적인 트래픽/i.test(body)) return done({blocked:true});
            let answer;
            try {
              const obj=JSON.parse(body);
              answer=obj.answer ?? obj.overview;
            } catch {
              const template=document.createElement('template');
              template.innerHTML=body;
              const el=template.content.querySelector('[data-answer-container],[data-message-author-role=assistant]');
              if(el){
                el.querySelectorAll('script,style,button').forEach(n=>n.remove());
                el.querySelectorAll('pre').forEach(n=>n.replaceWith('\\n```\\n'+n.textContent+'\\n```\\n'));
                el.querySelectorAll('br').forEach(n=>n.replaceWith('\\n'));
                answer=el.textContent;
              }
            }
            if(typeof answer!=='string'||!answer.trim()||answer.trim()===q.trim()||answer.includes(params.get('srtst'))) return done({unsupported:true});
            done({answer:answer.trim()});
          }).catch(()=>done({error:true}));
        return;
      }
      done(null);
    """,
        query,
    )
    if result is None:
        return None
    if result.get("blocked"):
        raise ValueError("Google에서 자동 요청을 제한했습니다. 검색을 중단했습니다.")
    if not result.get("answer"):
        raise ValueError(
            "Google flowr 응답을 확인하지 못했습니다. 중복 전송을 중단했습니다."
        )
    return result["answer"]


def type_question(box, query):
    """Type like a person. Newlines use Shift+Enter so the search box does not submit."""
    from selenium.webdriver.common.keys import Keys

    box.click()
    box.send_keys(Keys.CONTROL, "a")
    lines = query.replace("\r\n", "\n").split("\n")
    for index, line in enumerate(lines):
        if line:
            box.send_keys(line)
        if index < len(lines) - 1:
            box.send_keys(Keys.SHIFT, Keys.ENTER)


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
    progress("opening")
    driver.get("https://www.google.com/?hl=ko")
    progress("input")
    box = wait.until(
        lambda d: visible('textarea[name="q"],input[name="q"]'), "Google 검색창"
    )
    check_page(driver)
    time.sleep(0.4)
    type_question(box, query)
    box.send_keys(Keys.ESCAPE)
    time.sleep(0.4)
    progress("tab")

    def ai_button(d):
        check_page(d)
        for element in d.find_elements(
            "css selector", "a,button,[role=button],[role=tab]"
        ):
            if not element.is_displayed() or not element.is_enabled():
                continue
            if any(
                (label or "").strip() in ("AI 모드", "AI Mode")
                for label in (
                    element.text,
                    element.get_attribute("aria-label"),
                    element.get_attribute("title"),
                )
            ):
                return element
        return None

    button = wait.until(ai_button, "AI 모드 탭")
    check_page(driver)
    if box.get_property("value").replace("\r\n", "\n") != query.replace("\r\n", "\n"):
        raise ValueError("검색창과 마스킹본이 달라 AI 모드를 클릭하지 않았습니다.")
    progress("submit")
    button.click()
    progress("waiting")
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


def chrome_executable():
    """Return the installed Chrome that a person would open on this PC."""
    import shutil
    from pathlib import Path

    if sys.platform == "win32":
        roots = (
            os.environ.get("PROGRAMFILES"),
            os.environ.get("PROGRAMFILES(X86)"),
            os.environ.get("LOCALAPPDATA"),
        )
        for root in roots:
            if not root:
                continue
            candidate = Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if candidate.is_file():
                return str(candidate)
        found = shutil.which("chrome.exe") or shutil.which("chrome")
    else:
        found = shutil.which("google-chrome") or shutil.which("google-chrome-stable")
    if found:
        return found
    raise ValueError("설치된 Chrome을 찾지 못했습니다.")


def open_debug_port():
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_debug_port(port, process, timeout=15):
    import socket

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise ValueError("Chrome 검색 실패 · Chrome이 바로 종료됐습니다.")
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            return
        except OSError:
            time.sleep(0.1)
    raise ValueError("Chrome 검색 실패 · Chrome 창을 열지 못했습니다.")


def finish_search(driver, query, visible, started):
    from selenium.common.exceptions import TimeoutException, WebDriverException

    driver.set_page_load_timeout(15)
    try:
        answer = ask(driver, query)
    except (ValueError, TimeoutException):
        if visible:
            progress("inspect")
            deadline = min(started + 85, time.monotonic() + 30)
            try:
                while time.monotonic() < deadline and driver.window_handles:
                    time.sleep(0.5)
            except WebDriverException:
                pass
        raise
    progress("received")
    return {"overview": answer, "provider": "Google AI 모드"}


def search_with_open_chrome(query):
    """Start the installed Chrome like a normal window, then type and click."""
    import subprocess
    from pathlib import Path

    from selenium import webdriver

    profile = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "PythonUI" / "google-chrome"
    profile.mkdir(parents=True, exist_ok=True)
    port = open_debug_port()
    process = subprocess.Popen(
        [
            chrome_executable(),
            f"--user-data-dir={profile}",
            f"--remote-debugging-port={port}",
            "--remote-debugging-address=127.0.0.1",
            "--no-first-run",
            "--no-default-browser-check",
            "--lang=ko-KR",
            "--window-size=1360,900",
            "--window-position=40,40",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    driver = None
    try:
        progress("chrome")
        wait_debug_port(port, process)
        options = webdriver.ChromeOptions()
        options.add_experimental_option("debuggerAddress", f"127.0.0.1:{port}")
        options.accept_insecure_certs = False
        driver = webdriver.Chrome(options=options)
        return finish_search(driver, query, True, time.monotonic())
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()


def search(query):
    from selenium import webdriver
    from selenium.common.exceptions import (
        InsecureCertificateException,
        TimeoutException,
        WebDriverException,
    )

    if sys.platform == "win32":
        try:
            return search_with_open_chrome(query)
        except InsecureCertificateException:
            raise ValueError(
                "Chrome 인증서 검증 실패 · Windows 시간과 사내 인증서 신뢰 설정을 확인하세요."
            ) from None
        except TimeoutException as exc:
            stage = (
                exc.msg
                if exc.msg in ("AI 모드 탭", "Google 검색창", "AI 답변 본문")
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

    options = webdriver.ChromeOptions()
    # Windows always shows a normal Chrome window. Linux stays headless only without a display.
    visible = not sys.platform.startswith("linux") or bool(
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    )
    if not visible:
        options.add_argument("--headless=new")
    options.add_argument("--lang=ko-KR")
    options.add_argument("--window-size=1360,900")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--no-first-run")
    options.add_argument("--no-default-browser-check")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)
    options.add_experimental_option("prefs", {"intl.accept_languages": "ko-KR,ko"})
    from pathlib import Path

    profile = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "PythonUI" / "google-chrome"
    profile.mkdir(parents=True, exist_ok=True)
    options.add_argument(f"--user-data-dir={profile}")
    options.accept_insecure_certs = False
    try:
        progress("chrome")
        with webdriver.Chrome(options=options) as driver:
            driver.execute_cdp_cmd(
                "Page.addScriptToEvaluateOnNewDocument",
                {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"},
            )
            return finish_search(driver, query, visible, time.monotonic())
    except InsecureCertificateException:
        raise ValueError(
            "Chrome 인증서 검증 실패 · Windows 시간과 사내 인증서 신뢰 설정을 확인하세요."
        ) from None
    except TimeoutException as exc:
        stage = (
            exc.msg
            if exc.msg in ("AI 모드 탭", "Google 검색창", "AI 답변 본문")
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
