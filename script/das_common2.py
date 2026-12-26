# -*- coding: utf-8 -*-
"""
:history:
    2023.12.27     전홍열      파일 생성
    2024.01.04     전홍열      스크린샷 관련코드 추가 수정..
    2024.01.04     전홍열      select_dropdown_by_index 추가.
    2024.01.05     전홍열      예외처리 TimeoutException 에서 Exception 변경
    2024.01.05     전홍열      스크린샷 파일이름 변경
    2024.01.25     전홍열      click_element_with_action_chains 추가.
    2024.01.25     전홍열      setup_common_logging 수정  ->  setup_common_logging()로 가능하도록 수정
    2024.01.31     전홍열      wait_for_element_to_disappear 프로그래스바 사라질때까지 기다라는 함수 추가.
    2024.02.27     전홍열      time.sleep(retry_sleep) 코드 위치 수정.로그파일 15일 기준삭제
    2024.03.04     전홍열      setup_common_logging()최초 logfile폴더 없을경우 에러발생으로 코드 수정
    2024.05.21     전홍열      click_link_by_text 추가 arguments[0].click(); 링크 클릭속성 추가.
    2024.06.18     전홍열      update_checkList 멀티 접속 가능하도록 수정.
    2024.06.19     전홍열      update_checkList 멀티 접속 가능하도록 수정. multiprocessing에서 동작하도록 수정
    2024.06.20     전홍열      단일프로세서에서 multiprocessing에서 에러로 수정.
    2024.08.19     전홍열      drag_and_drop_element 추가 및 get_dropdown_options 추가 logfile 저장위치 변경
    2024.08.20     전홍열      버그 수정
    2024.01.23     전홍열      get_selected_option추가.
    2025.03.06     전홍열      removefile 코드 수정
    2025.10.15     전홍열      로깅 개선: print 호출자 파일/라인 표기 및 시작 로그 표기 개선
    2025.12.02     전홍열         _cleanup_stale_chrome_processes 수정: 다른 스크립트 영향 방지
                               - 기본값을 고아 프로세스만 정리하도록 변경
                               - 부모 프로세스가 살아있으면 종료하지 않음
                               - max_age 기본값 120초 → 3600초(1시간)로 증가
    2025.12.02     전홍열         세션 끊김 방지 추가 개선:
                               - _tmp_keep_minutes 기본값 30분 → 120분(2시간)
                               - _cleanup_old_profiles 기본값 1일 → 7일
                               - 환경변수 TMPDIR/TEMP/TMP 전역 변경 제거
                               - 잠금 파일 있는 프로필 삭제 방지
    2025.12.04     전홍열      HTTP 사이트 접속 지원 추가:
                               - Chrome 자동 HTTPS 업그레이드 비활성화
                               - HSTS 캐시 파일 자동 삭제
                               - HTTP-only 사이트 접속 가능하도록 개선
    2026.07.22     전홍열      DAS_CHROME_PROFILE_ROOT 환경변수로 프로필 루트 경로 지정 지원
    2026.09.02     전홍열      iframe 드래그 및 화면 밖 클릭 요소 처리
    2026.12.18     전홍열      iframe·팝업 포커스와 해제 함수 추가
    2026.12.22     전홍열      UC Mode(undetected-chromedriver) 지원 추가
                               - uc_mode 파라미터로 undetected_chromedriver 사용 가능
                               - UC 미설치 시 일반 Selenium으로 폴백
                               - UC 전용 옵션 호환 처리
    ============== ========== ========================================================================

:desc:
    Python Selenium 공통 함수 정의
    UC Mode(undetected-chromedriver) 지원
"""
import atexit
import builtins
import inspect
import logging
import multiprocessing
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import warnings
import zipfile
from datetime import datetime, timedelta
from glob import glob
from pathlib import Path
from collections import defaultdict

import pandas as pd
from PIL import Image, ImageDraw, ImageFont
from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException, SessionNotCreatedException, ElementClickInterceptedException, StaleElementReferenceException
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait, Select
from webdriver_manager.chrome import ChromeDriverManager
from tqdm import tqdm  # 프로그래스 바를 위한 tqdm 임포트

# UC Mode (undetected-chromedriver) 지원
try:
    import undetected_chromedriver as uc
    UC_AVAILABLE = True
except ImportError:
    UC_AVAILABLE = False
    uc = None


def installed_chrome_major():
    """UC Mode가 실행할 Chrome의 메이저 버전. 확인하지 못하면 None."""
    path = uc.find_chrome_executable() if UC_AVAILABLE else None
    if not path:
        return None
    if os.name != "nt":
        try:
            text = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        found = re.search(r"(\d+)\.\d+\.\d+", text)
        return int(found.group(1)) if found else None
    # Windows의 chrome.exe는 --version을 출력하지 않고 창을 열므로 레지스트리와 버전 폴더에서 읽는다.
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Google\Chrome\BLBeacon") as key:
            return int(str(winreg.QueryValueEx(key, "version")[0]).split(".")[0])
    except (ImportError, OSError, ValueError):
        pass
    majors = {
        int(item.name.split(".")[0])
        for item in Path(path).parent.iterdir()
        if item.is_dir() and re.fullmatch(r"\d+(\.\d+){3}", item.name)
    }
    # 업데이트 대기 중이면 버전 폴더가 둘 이상이라 어느 쪽이 실행될지 정할 수 없다.
    return majors.pop() if len(majors) == 1 else None


def reported_chrome_major(error):
    """드라이버 버전 불일치 오류에 적힌 실제 Chrome의 메이저 버전. 다른 오류면 None."""
    found = re.search(r"current browser version is (\d+)", str(error), re.I)
    return int(found.group(1)) if found else None


SELENIUM_VER = webdriver.__version__

screenshot_path = '../screenshot'

# 스크립트 기준 집계를 위한 정규식
_PY_SCRIPT_RE = re.compile(r".+\.py$", re.IGNORECASE)

# CustomFormatter 클래스 정의
class CustomFormatter(logging.Formatter):
    def format(self, record):
        """
        로그 포맷을 설정하는 클래스입니다. custom_filename과 custom_lineno 필드를 추가합니다.
        :param record: 로그 레코드
        """
        if not hasattr(record, 'custom_filename'):
            record.custom_filename = os.path.basename(record.pathname)  # 로그 파일명
        if not hasattr(record, 'custom_lineno'):
            record.custom_lineno = record.lineno  # 로그 라인 번호
        return super().format(record)  # 부모 클래스의 format 호출

# TqdmLoggingHandler 클래스를 전역 영역에 정의
class TqdmLoggingHandler(logging.Handler):
    def __init__(self, level=logging.NOTSET):
        super().__init__(level)

    def emit(self, record):
        try:
            msg = self.format(record)
            tqdm.write(msg)
            self.flush()
        except Exception:
            self.handleError(record)

class das_common:
    # 전역 잠금 객체 생성 (threading.Lock)
    thread_lock = threading.Lock()

    # PyNote 단일 사용자용. 모듈을 import할 때 관리 서버를 시작하지 않는다.
    process_lock = None

    enable_csv_error_handling = False

    def __init__(
        self,
        target_url,
        down_path,
        headless=True,
        removefile=False,
        is_Debug=False,
        site_compat_chrome=True,
        is_user_agent_normal_chrome=False,
        uc_mode=False,
        uc_version_main=None,
    ):
        """
        DasCommon 클래스의 생성자입니다.
        :param target_url: 최초 이동 URL
        :param down_path: 다운로드 경로
        :param headless: headless 모드 여부
        :param removefile: 시작 시 기존 다운로드 파일 삭제 여부
        :param is_Debug: 디버그 모드 여부
        :param site_compat_chrome: True면 고정 UA·웹보안 해제·렌더러 제한·이미지차단 등을 생략해
            CAPTCHA/SPA UI 리소스가 정상 표시되도록 합니다.
        :param is_user_agent_normal_chrome: True면 User-Agent/Sec-CH-UA의 HeadlessChrome을 일반 Chrome으로 변경합니다.
        :param uc_mode: True면 undetected-chromedriver(UC Mode) 사용. 봇 탐지 우회에 유리합니다.
                        undetected_chromedriver가 설치되어 있지 않으면 일반 Selenium으로 폴백합니다.
        :param uc_version_main: UC Mode에서 Chrome 메이저 버전을 명시할 때 사용 (예: 131).
                                None이면 PC에 설치된 Chrome 버전을 찾아 맞춥니다.
        """
        self.screenshot_path = '../screenshot'
        self.down_path = down_path
        self.is_Debug = is_Debug
        self._site_compat_chrome = site_compat_chrome
        self._is_user_agent_normal_chrome = is_user_agent_normal_chrome
        self._uc_mode = bool(uc_mode) and UC_AVAILABLE
        self._uc_version_main = uc_version_main
        self.screenshot_counter = 1
        self._current_chrome_pids = set()  # 현재 세션의 Chrome 프로세스 PID 저장
        self._service_pid = None  # 현재 세션의 chromedriver 서비스 PID 저장

        if uc_mode and not UC_AVAILABLE:
            logging.warning(
                "[das_common] uc_mode=True 이지만 undetected_chromedriver가 설치되어 있지 않습니다. "
                "일반 Selenium으로 폴백합니다. (pip install undetected-chromedriver)"
            )

        # ===== [NEW] /tmp 세션 관리 정책 (시그니처 변경 없이 환경변수로 제어) =====
        # DAS_TMP_MANAGED=0 이면 비활성
        self._tmp_managed = os.getenv("DAS_TMP_MANAGED", "1") != "0"
        # 보존 시간(분): 최근 N분 이내는 건드리지 않음 (기본 120분 = 2시간)
        self._tmp_keep_minutes = int(os.getenv("DAS_TMP_KEEP_MIN", "120"))
        # 부모 TMP 경로: 기본은 OS 기본 temp 디렉토리
        self._tmp_parent = Path(os.getenv("DAS_TMP_PARENT", tempfile.gettempdir()))
        self._session_tmp: Path | None = None

        # 드라이버 생성 및 첫 페이지 이동
        self.driver = self.setup_driver(target_url, down_path, headless, removefile)

        # 비정상 종료 대비 안전 정리
        atexit.register(self._cleanup_tmp_safe)

    # ----------------------- WebDriver 준비 -----------------------
    def setup_driver(self, target_url, down_path, headless=True, removefile=False):
        """
        WebDriver 설정 함수 (Chrome 또는 Edge)
        UC Mode(undetected-chromedriver) 지원
        """
        last_exception = None
        for attempt in range(2):
            legacy_headless = headless and attempt == 1
            try:
                # 옵션 생성 모드 분기 (레거시/신규)
                # - DAS_CHROME_OPTIONS_MODE=legacy : 기존 스크립트(das_common.py 구버전) 스타일
                # - 기본값(new) : 현재 공통 모듈의 최신 스타일 유지
                options_mode = os.getenv("DAS_CHROME_OPTIONS_MODE", "new").strip().lower()

                # HTTP-only 사이트의 https 자동 업그레이드(HSTS/HTTPS Upgrades) 회피용
                http_target = str(target_url).strip().lower().startswith("http://")

                # UC Mode일 때는 uc.ChromeOptions, 아니면 일반 ChromeOptions
                if self._uc_mode and UC_AVAILABLE:
                    options = uc.ChromeOptions()
                else:
                    options = ChromeOptions()

                _site_compat = getattr(self, "_site_compat_chrome", False)

                if options_mode == "legacy":
                    if headless:
                        options.add_argument("--headless")
                        options.add_argument("--disable-gpu")
                    options.add_argument("--start-maximized")
                    options.add_argument("--window-size=1920,1080")
                    options.add_argument("--lang=ko")
                    prefs = {"intl.accept_languages": "ko"}
                    if headless and not _site_compat:
                        # headless 메모리 절약용 이미지 차단 (호환모드/CAPTCHA UI에는 적용하지 않음)
                        prefs["profile.managed_default_content_settings.images"] = 2
                    if _site_compat:
                        # 공유 프로필에 이미지 차단이 남아있어도 CAPTCHA/UI 리소스 표시
                        prefs["profile.default_content_setting_values.images"] = 1
                        prefs["profile.managed_default_content_settings.images"] = 1
                    options.add_experimental_option("prefs", prefs)
                else:
                    if headless:
                        # UC Mode에서는 headless=True 인자로 처리하는 편이 안정적
                        if not self._uc_mode:
                            options.add_argument("--headless" if legacy_headless else "--headless=new")
                        options.add_argument("--disable-gpu")
                    options.add_argument("--start-maximized")
                    options.add_argument("--window-size=1920,1080")
                    options.add_argument("--lang=ko")
                    prefs = {"intl.accept_languages": "ko"}
                    if headless and not _site_compat:
                        prefs["profile.managed_default_content_settings.images"] = 2
                    if _site_compat:
                        prefs["profile.default_content_setting_values.images"] = 1
                        prefs["profile.managed_default_content_settings.images"] = 1
                    options.add_experimental_option("prefs", prefs)


                # [수정] 크롬 일반 알림, 비밀번호 저장 및 '유출된 비밀번호 경고(비밀번호 변경)' 팝업 방지
                prefs.update({
                        "credentials_enable_service": False,
                        "profile.password_manager_enabled": False,
                        "profile.password_manager_leak_detection": False,  # <-- 핵심 추가 옵션
                        "profile.default_content_setting_values.notifications": 2
                })

                options.add_experimental_option("prefs", prefs)

                options.add_argument("--remote-debugging-port=0")

                # ✅ 프로필/캐시를 세션별로 분리해서 HTTPS-First/HSTS 캐시 영향 최소화
                # - 과거 HTTPS 접속 이력이 있는 공유 프로필을 쓰면 HTTP가 HTTPS로 자동 전환될 수 있습니다.
                # - 따라서 tmp 관리가 켜져 있으면 HTTP/HTTPS 모두 세션별 신규 프로필을 사용합니다.
                if self._tmp_managed:
                    self._prepare_session_profile()
                    if self._session_tmp:
                        options.add_argument(f"--user-data-dir={self._session_tmp / 'chrome_profile'}")
                        options.add_argument(f"--disk-cache-dir={self._session_tmp / 'cache'}")
                        options.add_argument(f"--data-path={self._session_tmp / 'data'}")
                options.add_argument("--no-first-run")
                options.add_argument("--no-default-browser-check")
                options.add_argument("--disable-dev-shm-usage")

                if headless and not _site_compat:
                    options.add_argument("--disable-software-rasterizer")
                options.add_argument("--disable-extensions")
                options.add_argument("--disable-plugins")
                options.add_argument("--disable-background-networking")

                # 추가 메모리 절약 옵션들 (일부 React SPA에서 빈 화면을 유발할 수 있어 호환 모드에서는 생략)
                if not _site_compat:
                    options.add_argument("--disable-features=IsolateOrigins,site-per-process")
                    options.add_argument("--renderer-process-limit=2")  # 렌더러 프로세스 제한

                logging.debug(
                    f"[das_common] Chrome driver attempt {attempt + 1}/2 "
                    f"(legacy_headless={legacy_headless}, uc_mode={self._uc_mode})"
                )

                # ===== 드라이버 생성 =====
                if self._uc_mode and UC_AVAILABLE:
                    # --- UC Mode (undetected-chromedriver) ---
                    uc_kwargs = {
                        "options": options,
                        "headless": headless,
                        "use_subprocess": True,
                    }
                    if self._uc_version_main is None:
                        self._uc_version_main = installed_chrome_major()
                    if self._uc_version_main is not None:
                        uc_kwargs["version_main"] = int(self._uc_version_main)

                    # user-data-dir는 이미 options에 추가됨
                    driver = uc.Chrome(**uc_kwargs)

                    # UC는 service.process 접근 방식이 다를 수 있음
                    self._service_pid = None
                    try:
                        if hasattr(driver, "browser_pid") and driver.browser_pid:
                            self._service_pid = driver.browser_pid
                        elif getattr(driver, "service", None) and getattr(driver.service, "process", None):
                            self._service_pid = driver.service.process.pid
                    except Exception:
                        pass
                else:
                    # --- 일반 Selenium ---
                    if SELENIUM_VER >= '4.6.0':
                        # Selenium 4.6+ : Selenium Manager가 자동으로 chromedriver 관리
                        driver = webdriver.Chrome(options=options)
                    elif SELENIUM_VER >= '4.0.0':
                        # Selenium 4.0~4.5 : ChromeService 사용
                        service = ChromeService()
                        driver = webdriver.Chrome(service=service, options=options)
                    else:
                        # Selenium 4.0 미만 : webdriver-manager 사용
                        service = ChromeService(executable_path=ChromeDriverManager().install())
                        driver = webdriver.Chrome(service=service, options=options)

                    # chromedriver 서비스 PID 저장 (트리 종료용)
                    self._service_pid = None
                    try:
                        if driver and getattr(driver, "service", None) and driver.service.process:
                            self._service_pid = driver.service.process.pid
                    except Exception:
                        pass

                if not os.path.exists(down_path):
                    os.makedirs(down_path, exist_ok=True)

                if removefile:
                    for f in os.listdir(down_path):
                        file_path = os.path.join(down_path, f)
                        try:
                            if os.path.isdir(file_path):
                                shutil.rmtree(file_path)
                            else:
                                os.remove(file_path)
                        except Exception as e:
                            logging.error(f"Error removing file or directory {f}: {e}")

                try:
                    params = {'behavior': 'allow', 'downloadPath': os.path.abspath(down_path)}
                    driver.execute_cdp_cmd('Page.setDownloadBehavior', params)
                except Exception as e:
                    if self.is_Debug:
                        print(f"[das_common] setDownloadBehavior warn: {e}")

                # User-Agent와 브라우저 제어 헤더는 Chrome이 실제 환경에 맞게 생성한다.
                # UC Mode에서는 CDP 헤더 오버라이드를 최소화 (탐지 우회 목적)
                if not self._uc_mode:
                    try:
                        driver.execute_cdp_cmd('Network.enable', {})
                        driver.execute_cdp_cmd('Network.setExtraHTTPHeaders', {
                            'headers': {
                                'Accept-Language': 'ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7',
                            }
                        })
                    except Exception as e:
                        logging.debug(f"[das_common] 기본 HTTP 헤더 설정 실패: {e}")

                # headless 크롬의 HeadlessChrome 표기(User-Agent, Sec-CH-UA)를 일반 크롬으로 변경
                # UC Mode에서는 자체적으로 처리하므로 생략
                if self._is_user_agent_normal_chrome and not self._uc_mode:
                    browser_info = driver.execute_cdp_cmd('Browser.getVersion', {})
                    ua = browser_info['userAgent'].replace('HeadlessChrome', 'Chrome')
                    full_version = browser_info['product'].split('/')[1]
                    major_version = full_version.split('.')[0]
                    driver.execute_cdp_cmd('Network.setUserAgentOverride', {
                        'userAgent': ua,
                        'userAgentMetadata': {
                            'brands': [
                                {'brand': 'Not A(Brand', 'version': '99'},
                                {'brand': 'Google Chrome', 'version': major_version},
                                {'brand': 'Chromium', 'version': major_version},
                            ],
                            'fullVersion': full_version,
                            'platform': {'win32': 'Windows', 'darwin': 'macOS'}.get(sys.platform, 'Linux'),
                            'platformVersion': '',
                            'architecture': '',
                            'model': '',
                            'mobile': False,
                        },
                    })

                # page load가 끝나지 않으면 chromedriver 응답이 120초 client timeout까지 걸려
                # ReadTimeoutError가 나므로, 그보다 짧게 page_load_timeout을 두고 DOM 확보 후 진행
                try:
                    driver.set_page_load_timeout(90)
                except Exception:
                    pass
                try:
                    driver.get(target_url)
                except TimeoutException:
                    logging.warning(f"[das_common] page load timeout, continue with current DOM: {target_url}")
                    try:
                        driver.execute_script("window.stop();")
                    except Exception:
                        pass
                time.sleep(5)
                # HTTP로 요청했는데 HTTPS로 자동 업그레이드된 경우, 쿠키/캐시 제거 후 HTTP로 재접속
                if http_target:
                    try:
                        cur = (driver.current_url or "").strip()
                        if cur.lower().startswith("https://"):
                            # 호스트가 같을 때만(서버 리다이렉트가 아닌 브라우저 업그레이드 케이스 위주)
                            try:
                                from urllib.parse import urlparse
                                if urlparse(cur).netloc == urlparse(target_url).netloc:
                                    driver.delete_all_cookies()
                                    try:
                                        driver.execute_cdp_cmd("Network.clearBrowserCache", {})
                                        driver.execute_cdp_cmd("Network.clearBrowserCookies", {})
                                    except Exception:
                                        pass
                                    try:
                                        driver.get(target_url)
                                    except TimeoutException:
                                        logging.warning(f"[das_common] HTTP retry page load timeout: {target_url}")
                                        try:
                                            driver.execute_script("window.stop();")
                                        except Exception:
                                            pass
                                    time.sleep(2)
                            except Exception:
                                pass
                    except Exception:
                        pass
                try:
                    driver.set_window_size(1920, 1080)
                except Exception:
                    pass

                # 현재 세션의 ChromeDriver PID 저장 (정리 시 제외하기 위해)
                self._current_chrome_pids = self._get_current_chrome_pids(driver)

                if self._uc_mode:
                    logging.info("[das_common] UC Mode(undetected-chromedriver)로 드라이버 생성 완료")
                return driver

            except SessionNotCreatedException as e:
                last_exception = e
                logging.warning(f"Chrome 세션 생성 실패(시도 {attempt + 1}/2): {e}")
                major = reported_chrome_major(e) if self._uc_mode else None
                if major and attempt == 0:
                    logging.warning(f"[das_common] 설치된 Chrome {major} 버전에 맞는 드라이버로 다시 시도합니다.")
                    self._uc_version_main = major
                try:
                    if 'driver' in locals() and driver is not None:
                        driver.quit()
                except Exception:
                    pass
                self._cleanup_failed_profile()
                time.sleep(2)

            except WebDriverException as e:
                last_exception = e
                if any(kw in str(e).lower() for kw in ("chrome not reachable", "tab crashed")) and attempt == 0:
                    logging.warning("Chrome 프로세스에 접근할 수 없어 재시도합니다. (legacy headless 모드 전환)")
                    try:
                        if 'driver' in locals() and driver is not None:
                            driver.quit()
                    except Exception:
                        pass
                    self._cleanup_failed_profile()
                    time.sleep(2)
                    continue
                try:
                    if 'driver' in locals() and driver is not None:
                        driver.quit()
                except Exception:
                    pass
                self._cleanup_failed_profile()
                raise

            except Exception:
                try:
                    if 'driver' in locals() and driver is not None:
                        driver.quit()
                except Exception:
                    pass
                self._cleanup_failed_profile()
                raise

        if last_exception:
            raise last_exception
        raise RuntimeError("Chrome 드라이버 초기화 실패: 알 수 없는 오류")


    def _get_current_chrome_pids(self, driver):
        """현재 WebDriver 세션과 연결된 Chrome/ChromeDriver 프로세스 PID 목록 반환"""
        pids = set()
        try:
            import psutil
        except ImportError:
            return pids

        try:
            # 드라이버 서비스 프로세스 ID 추가
            service = getattr(driver, 'service', None)
            if service and hasattr(service, 'process') and service.process:
                pids.add(service.process.pid)

            # UC Mode: browser_pid 추가
            if hasattr(driver, 'browser_pid') and driver.browser_pid:
                pids.add(driver.browser_pid)

            # 현재 프로세스의 직접 자식 프로세스만 찾기 (재귀적 검색으로 인한 오탐 방지)
            current_process = psutil.Process()
            for child in current_process.children(recursive=False):
                try:
                    name = child.name().lower()
                    if 'chrome' in name or 'chromedriver' in name:
                        pids.add(child.pid)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        except Exception:
            pass

        return pids

    def _check_driver_connection(self):
        """WebDriver 연결 상태 확인"""
        try:
            if not hasattr(self, 'driver') or self.driver is None:
                return False
            # 간단한 명령으로 연결 상태 확인
            self.driver.current_url
            return True
        except (WebDriverException, Exception):
            return False

    def _handle_connection_error(self, operation_name, retry_count=0):
        """연결 끊김 에러 처리 및 재시도"""
        if not self._check_driver_connection():
            logging.warning(f"[das_common] WebDriver 연결 끊김 감지 ({operation_name})")
            # 연결이 끊어진 경우 예외 발생
            raise WebDriverException(f"WebDriver connection lost during {operation_name}")

    # ------------------------- TMP 정리 유틸 -------------------------
    def _rm_rf(self, path: Path):
        """디렉토리를 강제로 삭제하는 헬퍼 함수"""
        def _onerror(func, p, exc_info):
            try:
                os.chmod(p, 0o700)
                func(p)
            except Exception:
                pass
        if path.exists():
            shutil.rmtree(path, onerror=_onerror)

    def _cleanup_orphan_tmp(self):
        """드라이버 시작 전 고아 임시 파일 정리"""
        try:
            if not self._tmp_managed:
                return

            cutoff = datetime.now() - timedelta(minutes=self._tmp_keep_minutes)
            # Chrome, Chromium, 및 Python multiprocessing 임시 파일 패턴
            patterns = [
                ".org.chromium.Chromium.*",
                ".com.google.Chrome.*",
                "das_chrome_*",
                "pymp-*"
            ]

            cleaned_count = 0
            for pattern in patterns:
                for p in self._tmp_parent.glob(pattern):
                    try:
                        # 상위가 정확히 tmp_parent이고 디렉토리일 때만
                        if not p.is_dir() or p.parent != self._tmp_parent:
                            continue

                        # 수정 시간 체크
                        mtime = datetime.fromtimestamp(p.stat().st_mtime)
                        if mtime < cutoff:
                            if self.is_Debug:
                                print(f"[das_common] cleanup orphan tmp: {p.name}")
                            self._rm_rf(p)
                            cleaned_count += 1
                    except Exception as e:
                        if self.is_Debug:
                            print(f"[das_common] failed to cleanup {p.name}: {e}")
                        continue

            if self.is_Debug and cleaned_count > 0:
                print(f"[das_common] cleaned {cleaned_count} orphan tmp directories")

        except Exception as e:
            if self.is_Debug:
                print(f"[das_common] cleanup_orphan_tmp error: {e}")

    def _prepare_session_profile(self):
        """Selenium 세션별 프로필 디렉토리 생성"""
        self._cleanup_failed_profile()
        try:
            # DAS_CHROME_PROFILE_ROOT 지정 시 해당 경로 사용 (예: VALID/ECB/profile)
            profile_root_env = os.getenv("DAS_CHROME_PROFILE_ROOT", "").strip()
            if profile_root_env:
                profile_root = Path(profile_root_env)
            else:
                profile_root = Path(__file__).parent / "profile"
            profile_root.mkdir(parents=True, exist_ok=True)

            use_shared_profile = os.getenv("DAS_CHROME_SHARED_PROFILE", "0") == "1"
            if use_shared_profile:
                self._session_tmp = profile_root / "shared"
                self._session_tmp.mkdir(exist_ok=True)
                # 비정상 종료로 남은 Singleton 잠금이 있으면 공유 프로필 기동 실패 → 제거
                chrome_profile_dir = self._session_tmp / "chrome_profile"
                for lock_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
                    lock_file = chrome_profile_dir / lock_name
                    if lock_file.exists() or lock_file.is_symlink():
                        try:
                            lock_file.unlink()
                            print(f"[das_common] removed stale chrome lock: {lock_file.name}")
                        except Exception as e:
                            if self.is_Debug:
                                print(f"[das_common] failed to remove lock {lock_file.name}: {e}")
            else:
                unique_id = f"{int(time.time() * 1000000)}_{uuid.uuid4().hex[:8]}"
                self._session_tmp = profile_root / f"chrome_{unique_id}"
                self._session_tmp.mkdir(exist_ok=True)

            # 오래된 프로필 정리 - 현재 사용 중인 프로필 제외 (7일로 증가)
            self._cleanup_old_profiles(profile_root, days=7)

            # HSTS 캐시 파일 삭제 (HTTP를 HTTPS로 강제 리다이렉트하는 캐시)
            if self._session_tmp:
                hsts_file = self._session_tmp / "chrome_profile" / "Default" / "TransportSecurity"
                if hsts_file.exists():
                    try:
                        hsts_file.unlink()
                        if self.is_Debug:
                            print(f"[das_common] HSTS 캐시 파일 삭제: {hsts_file}")
                    except Exception as e:
                        if self.is_Debug:
                            print(f"[das_common] HSTS 파일 삭제 실패: {e}")

            # 주의: 환경변수를 전역적으로 변경하지 않음 (다른 세션에 영향 줄 수 있음)
            # Chrome은 --user-data-dir 옵션으로 직접 프로필 경로를 지정하므로 환경변수 설정 불필요
            # 환경변수 설정이 필요한 경우에만 활성화 (DAS_SET_TMP_ENV=1)
            if os.getenv("DAS_SET_TMP_ENV", "0") == "1" and self._session_tmp:
                os.environ["TMPDIR"] = str(self._session_tmp)
                os.environ["TEMP"] = str(self._session_tmp)
                os.environ["TMP"] = str(self._session_tmp)

            if self._session_tmp and (use_shared_profile or self.is_Debug):
                print(f"[das_common] chrome profile path: {self._session_tmp}")
        except Exception as e:
            if self.is_Debug:
                print(f"[das_common] profile setup failed: {e}")
            self._session_tmp = None

    def _close_failed_uc_browser(self):
        """UC Mode는 Chrome을 먼저 띄우고 드라이버를 붙이므로, 연결에 실패하면 이 세션의 Chrome을 직접 닫는다."""
        if not self._uc_mode or not self._session_tmp:
            return
        try:
            import psutil
        except ImportError:
            return
        profile = f"--user-data-dir={self._session_tmp / 'chrome_profile'}"
        opened = []
        for child in psutil.Process().children(recursive=True):
            try:
                if profile in child.cmdline():
                    child.kill()
                    opened.append(child)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        psutil.wait_procs(opened, timeout=5)

    def _cleanup_failed_profile(self):
        """드라이버 생성 실패 시 임시 프로필 정리"""
        self._close_failed_uc_browser()
        if self._session_tmp and isinstance(self._session_tmp, Path):
            try:
                if self._session_tmp.name != "shared":
                    self._rm_rf(self._session_tmp)
            except Exception:
                pass
        self._session_tmp = None

    def _cleanup_stale_chrome_processes(self):
        """
        남아있는 Chrome/ChromeDriver 프로세스를 정리

        주의: 다른 스크립트에서 실행 중인 ChromeDriver에 영향을 주지 않도록
              현재 프로세스의 자식 프로세스만 대상으로 함

        환경변수:
            DAS_DISABLE_CHROME_KILL=1: 이 기능 완전 비활성화
            DAS_CHROME_KILL_ORPHANS_ONLY=1: 고아 프로세스만 정리 (기본값)
            DAS_CHROME_KILL_ALL=1: 기존 방식처럼 모든 오래된 프로세스 정리 (위험)
            DAS_CHROME_KILL_AGE: 프로세스 age 임계값 (초, 기본 3600)
        """
        if os.getenv("DAS_DISABLE_CHROME_KILL") == "1":
            return

        # 기본값을 고아 프로세스만 정리하도록 변경 (다른 스크립트 영향 방지)
        kill_orphans_only = os.getenv("DAS_CHROME_KILL_ORPHANS_ONLY", "1") == "1"
        kill_all = os.getenv("DAS_CHROME_KILL_ALL", "0") == "1"

        # DAS_CHROME_KILL_ALL이 명시적으로 설정된 경우에만 전역 정리
        if kill_all:
            kill_orphans_only = False

        max_age = int(os.getenv("DAS_CHROME_KILL_AGE", "3600"))  # 기본값 1시간으로 증가

        try:
            import psutil  # type: ignore
        except ImportError:
            psutil = None
            # psutil 없으면 안전하게 아무것도 하지 않음 (다른 프로세스 영향 방지)
            if self.is_Debug:
                print("[das_common] psutil not available, skipping chrome cleanup")
            return

        try:
            if psutil:
                now = time.time()
                current_pid = os.getpid()

                # 현재 프로세스의 모든 자식 PID 수집
                try:
                    current_process = psutil.Process(current_pid)
                    child_pids = set()
                    for child in current_process.children(recursive=True):
                        child_pids.add(child.pid)
                except Exception:
                    child_pids = set()

                # Windows에서는 Chrome 프로세스를 종료하지 않고 chromedriver만 종료
                if os.name == "nt":
                    targets = ("chromedriver",)
                else:
                    targets = ("chrome", "chromedriver", "google-chrome", "chromium")

                cleaned_count = 0
                for proc in psutil.process_iter(["name", "create_time", "cmdline", "ppid"]):
                    try:
                        name = (proc.info.get("name") or "").lower()
                        if not any(target in name for target in targets):
                            continue

                        proc_pid = proc.pid

                        # 현재 세션의 ChromeDriver는 절대 종료하지 않음
                        if hasattr(self, '_current_chrome_pids') and self._current_chrome_pids:
                            if proc_pid in self._current_chrome_pids:
                                if self.is_Debug:
                                    print(f"[das_common] skip current session chrome process: {proc_pid}")
                                continue

                        # 고아 프로세스만 정리 모드 (기본값)
                        if kill_orphans_only:
                            # 부모 프로세스가 살아있는지 확인
                            ppid = proc.info.get("ppid", 0)
                            try:
                                parent = psutil.Process(ppid)
                                if parent.is_running():
                                    # 부모가 살아있으면 정리하지 않음
                                    continue
                            except (psutil.NoSuchProcess, psutil.AccessDenied):
                                # 부모가 없거나 접근 불가 = 고아 프로세스
                                pass
                        else:
                            # 전역 정리 모드일 때만 age 체크
                            create_time = proc.info.get("create_time", now)
                            if now - create_time < max_age:
                                continue

                        # 프로세스 종료
                        try:
                            proc.terminate()
                            proc.wait(timeout=3)
                            cleaned_count += 1
                            if self.is_Debug:
                                print(f"[das_common] terminated chrome process: {proc_pid} ({name})")
                        except Exception:
                            try:
                                proc.kill()
                                cleaned_count += 1
                            except Exception:
                                pass
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        continue

                if self.is_Debug and cleaned_count > 0:
                    print(f"[das_common] cleaned {cleaned_count} chrome processes")

        except Exception as e:
            logging.debug(f"Chrome 프로세스 정리 중 오류: {e}")

    # ------------------------- 스크립트 기준 과다 프로세스 정리 -------------------------
    @staticmethod
    def _is_chrome_proc(proc) -> bool:
        try:
            name = (proc.name() or "").lower()
            if "chrome" in name:
                return True
            cmd0 = " ".join(proc.cmdline()).lower()
            return "chrome" in cmd0
        except Exception:
            return False

    @staticmethod
    def _is_chromedriver_proc(proc) -> bool:
        try:
            name = (proc.name() or "").lower()
            if "chromedriver" in name:
                return True
            cmd0 = " ".join(proc.cmdline()).lower()
            return "chromedriver" in cmd0
        except Exception:
            return False

    @staticmethod
    def _find_python_owner_script(proc, max_hops: int = 30):
        """
        주어진 프로세스(proc)에서 부모 체인을 타고 올라가며 python 프로세스를 찾고,
        그 python이 실행한 .py 스크립트를 반환합니다.

        반환:
          (script_name, python_pid, python_cmdline)
          - 못 찾으면 ("PARENT_MISSING", None, None)
          - python은 찾았는데 .py를 못 찾으면 ("PYTHON_NO_SCRIPT", pid, cmdline)
        """
        try:
            import psutil  # type: ignore
        except ImportError:
            return "PARENT_MISSING", None, None

        cur = proc
        hops = 0
        while cur and hops < max_hops:
            hops += 1
            try:
                pname = (cur.name() or "").lower()
                cmdline = cur.cmdline()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                break

            if "python" in pname or (cmdline and "python" in os.path.basename(cmdline[0]).lower()):
                script = None
                for tok in (cmdline[1:] if cmdline else []):
                    if tok.startswith("-"):
                        continue
                    if _PY_SCRIPT_RE.match(tok):
                        script = os.path.basename(tok)
                        break

                py_pid = cur.pid
                py_cmd = " ".join(cmdline) if cmdline else pname
                if script:
                    return script, py_pid, py_cmd
                return "PYTHON_NO_SCRIPT", py_pid, py_cmd

            try:
                cur = cur.parent()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                break

        return "PARENT_MISSING", None, None

    def _cleanup_chrome_processes_by_script_threshold(self):
        """
        스크립트 기준으로 Chrome/ChromeDriver 프로세스 개수를 집계하고,
        특정 스크립트의 TOTAL이 임계값 이상이면 해당 스크립트 소유 프로세스를 일괄 종료합니다.

        환경변수:
          - DAS_CHROME_SCRIPT_KILL_DISABLE=1 : 기능 비활성화
          - DAS_CHROME_SCRIPT_KILL_THRESHOLD : 임계값(기본 500)
          - DAS_CHROME_SCRIPT_KILL_TARGETS : 타깃 스크립트 목록 (예: "ONS.py,ABC.py") / 미지정 시 전체 스크립트 대상으로 판단
          - DAS_CHROME_SCRIPT_KILL_EXCLUDE : 제외 스크립트 목록 (예: "RTMS_ALL.py")
          - DAS_CHROME_SCRIPT_KILL_LOG_PATH : 로그 파일 경로(기본: das_common.py와 같은 폴더의 das_common_kill_log.txt)
        """
        if os.getenv("DAS_CHROME_SCRIPT_KILL_DISABLE") == "1":
            return

        try:
            threshold = int(os.getenv("DAS_CHROME_SCRIPT_KILL_THRESHOLD", "500"))
        except Exception:
            threshold = 500

        if threshold <= 0:
            return

        try:
            import psutil  # type: ignore
        except ImportError:
            if self.is_Debug:
                print("[das_common] psutil not available, skipping script-based chrome cleanup")
            return

        # 기본은 ONS.py만 대상으로 함 (원치 않게 다른 스크립트를 죽이는 것을 방지)
        # - "*" 로 설정하면 모든 스크립트를 대상으로 판단
        # - "A.py,B.py" 형태면 지정 스크립트만 대상으로 판단
        targets_raw = os.getenv("DAS_CHROME_SCRIPT_KILL_TARGETS", "ONS.py").strip()
        target_scripts = None
        if targets_raw and targets_raw != "*":
            target_scripts = {s.strip() for s in targets_raw.split(",") if s.strip()}

        exclude_raw = os.getenv("DAS_CHROME_SCRIPT_KILL_EXCLUDE", "RTMS_ALL.py").strip()
        exclude_scripts = {s.strip() for s in exclude_raw.split(",") if s.strip()}

        log_path = os.getenv(
            "DAS_CHROME_SCRIPT_KILL_LOG_PATH",
            str(Path(__file__).parent / "das_common_kill_log.txt")
        )

        # 1) 집계 + (script -> pid 리스트) 구성
        agg = defaultdict(lambda: {"chrome": 0, "chromedriver": 0})
        owned_pids = defaultdict(list)  # script -> [(pid, name, cmdline, kind)]

        for p in psutil.process_iter(attrs=["pid", "name"]):
            try:
                is_cd = self._is_chromedriver_proc(p)
                is_ch = self._is_chrome_proc(p)
                if not (is_cd or is_ch):
                    continue

                script, py_pid, py_cmd = self._find_python_owner_script(p)
                if script in exclude_scripts:
                    continue

                kind = "chromedriver" if is_cd else "chrome"
                agg[script][kind] += 1

                try:
                    cmdline = " ".join(p.cmdline())
                except Exception:
                    cmdline = ""
                try:
                    pname = p.name() or ""
                except Exception:
                    pname = ""

                owned_pids[script].append((p.pid, pname, cmdline, kind))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            except Exception:
                continue

        # 2) 임계값 초과 스크립트 선별
        rows = []
        offenders = []
        for script, d in agg.items():
            total = int(d.get("chrome", 0)) + int(d.get("chromedriver", 0))
            cd = int(d.get("chromedriver", 0))
            ch = int(d.get("chrome", 0))
            if total <= 0:
                continue
            rows.append((total, cd, ch, script))

            if script in ("PARENT_MISSING", "PYTHON_NO_SCRIPT"):
                continue
            if target_scripts is not None and script not in target_scripts:
                continue
            if total >= threshold:
                offenders.append((total, cd, ch, script))

        if not offenders:
            return

        rows.sort(reverse=True)
        offenders.sort(reverse=True)

        # 3) 종료 수행 + 로그 저장
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        killed = []  # (pid, name, kind, script, cmdline)

        def _terminate_proc(pid: int):
            try:
                proc = psutil.Process(pid)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                return False
            try:
                proc.terminate()
                proc.wait(timeout=2)
                return True
            except Exception:
                try:
                    proc.kill()
                    return True
                except Exception:
                    return False

        # 스크립트별로 소유 pids를 전부 종료
        for total, cd, ch, script in offenders:
            for pid, pname, cmdline, kind in owned_pids.get(script, []):
                ok = _terminate_proc(pid)
                if ok:
                    killed.append((pid, pname, kind, script, cmdline))

        # 로그 파일 append
        try:
            with open(log_path, "a", encoding="utf-8") as fp:
                fp.write(f"\n\n[{now_str}] das_common: script-based chrome cleanup triggered (threshold={threshold})\n")
                fp.write("===== Chrome/ChromeDriver 프로세스 집계 (스크립트 기준) =====\n")
                fp.write(f"{'TOTAL':>7}  {'CD':>5}  {'CHROME':>7}  SCRIPT\n")
                fp.write("-" * 60 + "\n")
                # 상위 50개만 기록
                for total, cd, ch, script in rows[:50]:
                    fp.write(f"{total:7d}  {cd:5d}  {ch:7d}  {script}\n")

                fp.write("\n===== 임계값 초과 스크립트(종료 대상) =====\n")
                fp.write(f"{'TOTAL':>7}  {'CD':>5}  {'CHROME':>7}  SCRIPT\n")
                fp.write("-" * 60 + "\n")
                for total, cd, ch, script in offenders:
                    fp.write(f"{total:7d}  {cd:5d}  {ch:7d}  {script}\n")

                fp.write("\n===== 실제 종료된 프로세스 목록 =====\n")
                fp.write(f"{'PID':>7}  {'KIND':>11}  {'SCRIPT':<20}  NAME  CMDLINE\n")
                fp.write("-" * 120 + "\n")
                for pid, pname, kind, script, cmdline in killed[:5000]:
                    # cmdline 너무 길면 잘라서 기록
                    cmd_show = (cmdline[:500] + " ...") if len(cmdline) > 500 else cmdline
                    fp.write(f"{pid:7d}  {kind:>11}  {script:<20}  {pname}  {cmd_show}\n")

                fp.write(f"\n[SUMMARY] killed_count={len(killed)}\n")
        except Exception as e:
            logging.debug(f"[das_common] failed to write kill log: {e}")

        # 콘솔/기본 로그에도 간단 출력
        logging.warning(
            f"[das_common] script-based chrome cleanup: offenders={[(o[3], o[0]) for o in offenders]} "
            f"killed={len(killed)} log='{log_path}'"
        )

    def _cleanup_old_profiles(self, profile_root: Path, days: int = 7):
        """
        오래된 프로필 디렉토리 정리 (기본 7일)

        주의: 현재 사용 중인 프로필은 삭제하지 않음
              - 잠금 파일이 있는 프로필은 건너뜀
              - 최근 수정된 프로필은 건너뜀
        """
        try:
            cutoff = datetime.now() - timedelta(days=days)
            cleaned_count = 0

            # chrome_*, pid_*_tid_*, pid_* 패턴 모두 정리
            for pattern in ["chrome_*", "pid_*_tid_*", "pid_*"]:
                for profile_dir in profile_root.glob(pattern):
                    try:
                        if not profile_dir.is_dir():
                            continue

                        # shared 프로필은 건드리지 않음
                        if profile_dir.name == "shared":
                            continue

                        # 현재 세션 프로필은 건드리지 않음
                        if self._session_tmp and profile_dir == self._session_tmp:
                            continue

                        # Chrome 잠금 파일 확인 (사용 중인 프로필)
                        lock_file = profile_dir / "chrome_profile" / "SingletonLock"
                        lock_cookie = profile_dir / "chrome_profile" / "SingletonCookie"
                        lock_socket = profile_dir / "chrome_profile" / "SingletonSocket"
                        if lock_file.exists() or lock_cookie.exists() or lock_socket.exists():
                            if self.is_Debug:
                                print(f"[das_common] skip locked profile: {profile_dir.name}")
                            continue

                        # 수정 시간 체크
                        mtime = datetime.fromtimestamp(profile_dir.stat().st_mtime)
                        if mtime < cutoff:
                            if self.is_Debug:
                                print(f"[das_common] cleanup old profile: {profile_dir.name}")
                            self._rm_rf(profile_dir)
                            cleaned_count += 1
                    except Exception as e:
                        if self.is_Debug:
                            print(f"[das_common] failed to cleanup profile {profile_dir.name}: {e}")
                        continue

            if self.is_Debug and cleaned_count > 0:
                print(f"[das_common] cleaned {cleaned_count} old profile directories")

        except Exception as e:
            if self.is_Debug:
                print(f"[das_common] cleanup_old_profiles error: {e}")

    def _cleanup_tmp_safe(self):
        """세션 종료/프로세스 종료 시 TMP 정리 (예외는 조용히 무시)"""
        try:
            # 프로필 디렉토리는 유지 (재사용을 위해)
            # /tmp의 고아 Chrome/Chromium 임시 파일만 정리
            if self._tmp_managed:
                # /tmp(또는 지정 tmp_parent)의 고아 Chromium/Chrome 임시 폴더만 정리
                # (프로필 디렉토리는 프로세스별로 유지되며 7일 후 자동 정리)
                cutoff = datetime.now() - timedelta(minutes=self._tmp_keep_minutes)
                patterns = [".org.chromium.Chromium.*", ".com.google.Chrome.*"]

                cleaned_count = 0
                for pattern in patterns:
                    for p in self._tmp_parent.glob(pattern):
                        try:
                            if not p.is_dir() or p.parent != self._tmp_parent:
                                continue
                            mtime = datetime.fromtimestamp(p.stat().st_mtime)
                            if mtime < cutoff:
                                if self.is_Debug:
                                    print(f"[das_common] cleanup orphan tmp: {p.name}")
                                self._rm_rf(p)
                                cleaned_count += 1
                        except Exception:
                            continue

                if self.is_Debug and cleaned_count > 0:
                    print(f"[das_common] cleaned {cleaned_count} orphan tmp directories on exit")

        except Exception:
            pass

    def _kill_service_tree(self, timeout=3):
        """내가 실행한 chromedriver 프로세스 트리(Chrome 포함)만 종료"""
        try:
            import psutil
        except ImportError:
            return

        if not getattr(self, "_service_pid", None):
            return

        try:
            root = psutil.Process(self._service_pid)

            # 1) 자식(Chrome/zygote/renderer/gpu/utility…) 먼저 종료
            try:
                children = root.children(recursive=True)
            except Exception:
                children = []

            for p in children:
                try:
                    p.terminate()
                except Exception:
                    pass

            gone, alive = psutil.wait_procs(children, timeout=timeout)

            for p in alive:
                try:
                    p.kill()
                except Exception:
                    pass

            # 2) 마지막에 chromedriver 종료
            try:
                root.terminate()
                root.wait(timeout=timeout)
            except Exception:
                try:
                    root.kill()
                except Exception:
                    pass

        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
        finally:
            self._service_pid = None

    def quit(self):
        """드라이버 종료 + 잔여 프로세스 정리"""
        try:
            # 1) 정상 종료 경로 먼저
            try:
                if getattr(self, "driver", None):
                    self.driver.quit()
            except Exception:
                pass

            # 2) 남아있는 트리 정리(핵심)
            self._kill_service_tree(timeout=3)
        finally:
            # 기존 TMP 정리 로직 유지
            self._cleanup_tmp_safe()

    # with 컨텍스트 지원
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.quit()
        return False  # 예외 전파

    @staticmethod
    def setup_common_logging(script_name=None, log_path='Log', log_file=None, reset_log_file=False,
                             console_log=True, log_level=logging.INFO, force_reset=False):
        # 이미 로거가 설정되어 있고 force_reset이 False이면 skip
        logger = logging.getLogger()
        if logger.handlers and not force_reset:
            return

        if script_name is None:
            frame = inspect.stack()[1]
            script_name = os.path.splitext(os.path.basename(frame.filename))[0]

        agency_id = script_name
        log_path = os.path.abspath(os.path.join(os.path.dirname(__file__), log_path))

        if log_file is None:
            log_file = f'{os.path.splitext(agency_id)[0]}_{datetime.now().strftime("%Y%m%d")}.log'

        log_filename = os.path.join(log_path, log_file)

        if not os.path.exists(log_path):
            os.makedirs(log_path)

        if reset_log_file:
            try:
                if os.path.exists(log_filename):
                    os.remove(log_filename)
            except Exception as e:
                print(f"Error removing log file: {e}")

        log_format = '%(asctime)s %(levelname)s [%(custom_filename)s:%(custom_lineno)d]: %(message)s'
        log_datefmt = '%Y-%m-%d %H:%M:%S'

        for handler in logging.root.handlers[:]:
            logging.root.removeHandler(handler)

        logger.setLevel(log_level)

        formatter = CustomFormatter(log_format, datefmt=log_datefmt)

        # 파일 핸들러를 UTF-8 인코딩으로 설정
        try:
            file_handler = logging.FileHandler(log_filename, encoding='utf-8')
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
        except Exception as e:
            print(f"Error creating file handler: {e}")

        if console_log:
            # TqdmLoggingHandler 추가
            tqdm_handler = TqdmLoggingHandler()
            tqdm_handler.setLevel(log_level)
            tqdm_handler.setFormatter(formatter)
            logger.addHandler(tqdm_handler)

        def log_print(*args, **kwargs):
            # 공통 모듈을 건너뛴 실제 호출자 프레임을 사용해 파일/라인을 표기
            frame = inspect.currentframe().f_back
            try:
                current_module_filename = os.path.basename(__file__)
                while frame and os.path.basename(frame.f_code.co_filename) == current_module_filename:
                    frame = frame.f_back
                if frame is None:
                    frame = inspect.currentframe().f_back  # 폴백
                filename = os.path.basename(frame.f_code.co_filename)
                lineno = frame.f_lineno
                pathname = frame.f_code.co_filename
                func_name = frame.f_code.co_name
            except Exception:
                frame = inspect.currentframe().f_back
                filename = os.path.basename(frame.f_code.co_filename)
                lineno = frame.f_lineno
                pathname = frame.f_code.co_filename
                func_name = frame.f_code.co_name

            message = ' '.join(map(str, args))

            # LogRecord를 직접 생성하여 pathname과 lineno를 정확히 설정
            record = logging.LogRecord(
                name=logger.name,
                level=logging.INFO,
                pathname=pathname,
                lineno=lineno,
                msg=message,
                args=(),
                exc_info=None,
                func=func_name
            )
            record.custom_filename = filename
            record.custom_lineno = lineno

            # 핸들러를 통해 로그 출력
            logger.handle(record)

        builtins.print = log_print

    def take_screenshot_with_text(self, element, text):
        """
        스크린샷을 찍고 이미지에 텍스트를 추가하는 함수.
        :param element: 스크린샷을 찍을 요소
        :param text: 스크린샷에 추가할 텍스트
        """
        if not os.path.exists(self.screenshot_path):
            os.makedirs(self.screenshot_path)

        screenshot_filename = os.path.join(self.screenshot_path, f"screenshot_{self.screenshot_counter}.png")
        self.driver.save_screenshot(screenshot_filename)
        self.add_text_to_image(screenshot_filename, text)
        self.screenshot_counter += 1
        logging.info(f"Screenshot with text saved as '{screenshot_filename}'")

    def add_text_to_image(self, image_path, text):
        """
        이미지에 텍스트를 추가하는 함수.
        :param image_path: 텍스트를 추가할 이미지 파일 경로
        :param text: 이미지에 추가할 텍스트
        """
        img = Image.open(image_path)
        draw = ImageDraw.Draw(img)

        # 한글을 지원하는 글꼴 경로를 지정합니다.
        try:
            # 한글을 지원하는 글꼴 파일을 사용
            font = ImageFont.truetype("malgun.ttf", 32)  # Windows의 경우
            # font = ImageFont.truetype("/Library/Fonts/NotoSansCJKkr-Regular.otf", 32)  # Mac의 경우
        except IOError:
            font = ImageFont.load_default()

        # 텍스트 크기 계산
        text_bbox = draw.textbbox((0, 0), text, font=font)
        text_width, text_height = text_bbox[2] - text_bbox[0], text_bbox[3] - text_bbox[1]

        # 텍스트를 이미지 아래쪽에 배치
        text_position = (10, img.height - text_height - 20)  # 여백을 추가

        # 텍스트 배경을 검정색으로 칠하기 (여백 포함)
        padding = 10
        draw.rectangle(
            [text_position, (text_position[0] + text_width + padding, text_position[1] + text_height + padding)],
            fill="black"
        )

        # 텍스트 그리기
        draw.text((text_position[0] + padding // 2, text_position[1] + padding // 2), text, fill="white", font=font)

        # 이미지 저장
        img.save(image_path)

    def highlight_element(self, element, highlight_color='red', function_call_text=None):
        """
        요소를 강조하고 스크린샷을 찍는 함수.
        :param element: 강조할 요소
        :param highlight_color: 강조할 색상
        :param function_call_text: 스크린샷에 표시할 함수 호출 정보
        """
        if self.is_Debug:
            original_style = element.get_attribute('style')
            self.driver.execute_script(f"arguments[0].style.border='3px solid {highlight_color}'", element)
            time.sleep(1)

            # 스크린샷 파일 경로 설정
            screenshot_filename = os.path.join(self.screenshot_path, f"screenshot_{self.screenshot_counter}.png")
            self.take_screenshot(element)  # 먼저 스크린샷을 찍음

            if function_call_text:
                # add_text_to_image 호출 시 두 개의 인수만 전달
                self.add_text_to_image(screenshot_filename, function_call_text)
            else:
                self.take_screenshot(element)

            self.driver.execute_script("arguments[0].setAttribute('style', arguments[1]);", element, original_style)

    def validate_element(self, by, identifier, expected="", **wait):
        element = self.find_element(by, identifier, **wait)
        if expected not in (element.get_attribute("textContent") or ""):
            raise AssertionError(f"{identifier}: 기대 문구 없음")
        if element.tag_name in ("input", "select", "textarea", "form"):
            if not self.driver.execute_script("return arguments[0].checkValidity()", element):
                raise AssertionError(f"{identifier}: HTML 폼 유효성 검사 실패")
        print("PASS", identifier)

    def take_screenshot(self, element):
        """
        기본 스크린샷을 찍는 함수.
        :param element: 스크린샷을 찍을 요소
        """
        if not os.path.exists(self.screenshot_path):
            os.makedirs(self.screenshot_path)

        screenshot_filename = os.path.join(self.screenshot_path, f"screenshot_{self.screenshot_counter}.png")
        self.driver.save_screenshot(screenshot_filename)
        self.screenshot_counter += 1
        logging.info(f"Screenshot saved as '{screenshot_filename}'")
        return screenshot_filename

    def click_element(self, by, identifier, timeout=10, retry=3, retry_sleep=3):
        """
        지정된 요소가 클릭 가능할 때까지 기다리고 클릭하기 위한 함수입니다.
        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 요소 식별자
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        """
        attempts = 0
        function_call_text = f"click_element({by}, {identifier})"

        while attempts < retry:
            try:
                # 연결 상태 확인
                if not self._check_driver_connection():
                    raise WebDriverException("WebDriver connection lost")

                # 요소를 화면 안으로 이동한 후 클릭 가능할 때까지 기다림
                element = WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((by, identifier)))
                self.driver.execute_script(
                    "arguments[0].scrollIntoView({block: 'nearest', inline: 'nearest'});", element)
                element = WebDriverWait(self.driver, timeout).until(EC.element_to_be_clickable((by, identifier)))

                # 요소 강조 및 스크린샷 찍기
                self.highlight_element(element, highlight_color='red', function_call_text=function_call_text)

                # 요소 클릭
                try:
                    element.click()
                except ElementClickInterceptedException:
                    # 고정 오버레이(예: go_top) 등에 클릭이 가로채이는 케이스 우회
                    try:
                        self.driver.execute_script(
                            "arguments[0].scrollIntoView({block: 'center', inline: 'center'});",
                            element
                        )
                        time.sleep(0.2)
                    except Exception:
                        pass

                    # 자주 등장하는 '맨위로' 버튼/오버레이 숨김 (없으면 무시)
                    try:
                        self.driver.execute_script(
                            "var els=document.querySelectorAll('.go_top');"
                            "for (var i=0;i<els.length;i++){els[i].style.display='none';}"
                        )
                        time.sleep(0.1)
                    except Exception:
                        pass

                    # stale 대비: 요소를 다시 찾아 JS 클릭
                    element = WebDriverWait(self.driver, timeout).until(EC.presence_of_element_located((by, identifier)))
                    self.driver.execute_script("arguments[0].click();", element)
                break
            except (WebDriverException, ConnectionError) as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(f"Failed to click element after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)
            except (StaleElementReferenceException,) as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(f"Failed to click element after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(f"Failed to click element after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)

    def focus_frame(self, by, identifier, timeout=10, retry=3, retry_sleep=1):
        """클릭 전에 iframe으로 포커스를 옮긴다."""
        attempts = 0
        while attempts < retry:
            try:
                element = WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((by, identifier)))
                self.driver.switch_to.frame(element)
                return element
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(f"Failed to focus frame after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)

    def release_frame(self):
        """iframe 포커스를 한 단계 해제한다."""
        try:
            self.driver.switch_to.parent_frame()
        except Exception:
            self.driver.switch_to.default_content()

    def focus_popup(self, by, identifier, timeout=10, retry=3, retry_sleep=1):
        """클릭 전에 팝업 창 또는 팝업 요소로 포커스를 옮긴다."""
        attempts = 0
        while attempts < retry:
            try:
                element = WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((by, identifier)))
                self._popup_origin = self.driver.current_window_handle
                handles = self.driver.window_handles
                if len(handles) > 1 and handles[-1] != self._popup_origin:
                    self.driver.switch_to.window(handles[-1])
                return element
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(f"Failed to focus popup after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)

    def release_popup(self):
        """팝업 포커스를 닫고 원래 창으로 돌아간다."""
        origin = getattr(self, "_popup_origin", None)
        current = self.driver.current_window_handle
        if origin and origin in self.driver.window_handles and current != origin:
            self.driver.close()
            self.driver.switch_to.window(origin)
        self._popup_origin = None

    def click_element_with_action_chains(self, by, identifier, timeout=10, retry=3, retry_sleep=3):
        """
        지정된 요소를 Action Chains를 이용하여 클릭하는 함수.
        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 요소 식별자
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        """
        attempts = 0
        function_call_text = f"click_element_with_action_chains({by}, {identifier})"
        while attempts < retry:
            try:
                # 지정된 요소가 나타날 때까지 기다림
                element = WebDriverWait(self.driver, timeout).until(EC.presence_of_element_located((by, identifier)))

                # 요소 강조 및 스크린샷 찍기
                self.highlight_element(element, highlight_color='orange', function_call_text=function_call_text)

                # ActionChains를 사용하여 요소 클릭
                actions = ActionChains(self.driver)
                actions.move_to_element(element).click().perform()
                break
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(
                        f"Failed to click element with Action Chains after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)

    def send_keys_to_element(self, by, identifier, keys, timeout=10, retry=3, retry_sleep=3):
        """
        지정된 요소에 키보드를 입력하는 함수.
        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 요소 식별자
        :param keys: 전송할 키 입력
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        """
        attempts = 0
        function_call_text = f"send_keys_to_element({keys})"
        while attempts < retry:
            try:
                # 지정된 요소가 나타날 때까지 기다림
                element = WebDriverWait(self.driver, timeout).until(EC.presence_of_element_located((by, identifier)))

                # 요소 강조 및 스크린샷 찍기
                self.highlight_element(element, highlight_color='blue', function_call_text=function_call_text)
                element.send_keys(keys)
                break
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(f"Failed to send keys to element after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)

    def set_input_value(self, by, identifier, value, timeout=10, retry=3, retry_sleep=3):
        """
        입력 필드에 값을 설정하는 함수.
        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 요소 식별자
        :param value: 설정할 값
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        """
        attempts = 0
        function_call_text = f"set_input_value({value})"

        while attempts < retry:
            try:
                # 입력 필드를 찾고, 설정할 값을 입력
                element = WebDriverWait(self.driver, timeout).until(EC.presence_of_element_located((by, identifier)))

                # 요소 강조 및 스크린샷 찍기 (디버그 모드일 경우)
                if self.is_Debug:
                    self.highlight_element(element, highlight_color='blue', function_call_text=function_call_text)

                # 기존 값을 지우고 새로운 값 설정
                element.clear()
                element.send_keys(value)
                break  # 성공 시 반복을 종료
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(f"Failed to set input value after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)
    def find_element(self, by, identifier, timeout=10, retry=3, retry_sleep=3):
        """
        지정된 요소를 찾기 위한 함수.
        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 요소 식별자
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        :raises: Exception 요소를 찾지 못하면 예외 발생
        """
        attempts = 0
        function_call_text = f"find_element({by}, {identifier})"

        while attempts < retry:
            try:
                # 연결 상태 확인
                if not self._check_driver_connection():
                    raise WebDriverException("WebDriver connection lost")

                element = WebDriverWait(self.driver, timeout).until(EC.presence_of_element_located((by, identifier)))

                return element
            except (WebDriverException, ConnectionError) as e:
                attempts += 1
                if attempts == retry:
                    raise type(e)(f"Failed to find element after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise type(e)(f"Failed to find element after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)

    def find_elements(self, by, identifier, timeout=10, retry=3, retry_sleep=3, return_empty_if_not_found=False):
        """
        지정된 요소들을 찾기 위한 함수.
        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 요소 식별자
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        :param return_empty_if_not_found: True면 요소를 찾지 못했을 때 빈 리스트 반환, False면 예외 발생
        :raises: Exception 요소들을 찾지 못하면 예외 발생 (return_empty_if_not_found=False일 때)
        :return: 찾은 요소들의 리스트, 또는 빈 리스트 (return_empty_if_not_found=True일 때)
        """
        attempts = 0
        function_call_text = f"find_elements({by}, {identifier})"

        while attempts < retry:
            try:
                elements = WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_all_elements_located((by, identifier)))

                return elements
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    if return_empty_if_not_found:
                        return []
                    raise Exception(f"Failed to find elements after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)

    def option_check(self, by, identifier, text):
        """
        드롭다운에서 주어진 텍스트가 있는지 확인합니다.

        :param by: 요소를 찾는 방법 (예: By.ID, By.XPATH 등)
        :param identifier: 드롭다운 요소의 식별자
        :param text: 드롭다운에서 확인할 텍스트
        :return: 텍스트가 드롭다운 목록에 있으면 True, 없으면 False를 반환
        """
        try:
            select_element = Select(self.find_element(by, identifier))
            options = [option.text for option in select_element.options]
            return text in options
        except Exception as e:
            logging.error(f"Error in option_check: {e}")
            return False

    def select_dropdown_by_text(self, by, identifier, text, timeout=10, retry=3, retry_sleep=3):
        """
        드롭다운에서 텍스트로 옵션을 선택하는 함수.
        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 요소 식별자
        :param text: 선택할 텍스트
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        """
        attempts = 0
        function_call_text = f"select_dropdown_by_text({text})"

        while attempts < retry:
            try:
                # 지정된 드롭다운 요소가 나타날 때까지 기다림
                element = WebDriverWait(self.driver, timeout).until(EC.presence_of_element_located((by, identifier)))
                select_element = Select(element)

                # 디버그 모드일 경우 요소 강조 및 스크린샷 찍기
                if self.is_Debug:
                    self.highlight_element(element, highlight_color='yellow', function_call_text=function_call_text)

                # 텍스트로 옵션 선택
                select_element.select_by_visible_text(text)
                break  # 성공 시 반복을 종료
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(
                        f"Failed to select dropdown by text after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)
    def select_dropdown_by_value(self, by, identifier, value, timeout=10, retry=3, retry_sleep=10):
        """
        드롭다운에서 값으로 옵션을 선택하는 함수.
        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 드롭다운 요소 식별자
        :param value: 선택할 값
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        """
        attempts = 0
        function_call_text = f"select_dropdown_by_value({value})"
        while attempts < retry:
            try:
                # 지정된 드롭다운 요소가 나타날 때까지 기다림
                element = WebDriverWait(self.driver, timeout).until(EC.presence_of_element_located((by, identifier)))

                select_element = Select(element)
                self.highlight_element(element, highlight_color='cyan', function_call_text=function_call_text)
                select_element.select_by_value(value)
                break
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(
                        f"Failed to select dropdown by value after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)

    def select_dropdown_by_index(self, by, identifier, index, timeout=10, retry=3, retry_sleep=3):
        """
        드롭다운에서 인덱스로 옵션을 선택하는 함수.
        :param by: 요소를 찾는 방법 (예: By.ID, By.XPATH)
        :param identifier: 드롭다운 요소의 식별자
        :param index: 선택할 인덱스 (index가 -1이면 마지막 옵션을 선택)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        """
        attempts = 0
        function_call_text = f"select_dropdown_by_index({index})"

        while attempts < retry:
            try:
                # 드롭다운 요소 찾기
                element = self.find_element(by, identifier, timeout=timeout, retry=retry, retry_sleep=retry_sleep)
                select_element = Select(element)

                # 요소 강조 표시 (디버깅 용도)
                self.highlight_element(element, highlight_color='pink', function_call_text=function_call_text)

                # 인덱스 값이 -1인 경우 마지막 옵션 선택
                if index == -1:
                    select_element.select_by_index(len(select_element.options) - 1)
                else:
                    select_element.select_by_index(index)

                break  # 성공적으로 선택했다면 루프 종료

            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(f"Failed to select dropdown by index after {retry} attempts. Error: {e}")
                time.sleep(retry_sleep)  # 재시도 전 대기 시간

    def get_dropdown_options(self, by, identifier, option_type='text', timeout=10, retry=3, retry_sleep=3):
        """
        드롭다운에서 텍스트, 값 또는 인덱스를 반환하는 함수.
        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 드롭다운 요소 식별자
        :param option_type: 가져올 옵션의 유형 ('text', 'value', 'index')
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        """
        attempts = 0
        function_call_text = f"get_dropdown_options({option_type})"

        while attempts < retry:
            try:
                # 지정된 드롭다운 요소가 나타날 때까지 기다림
                element = WebDriverWait(self.driver, timeout).until(EC.presence_of_element_located((by, identifier)))

                select_element = Select(element)
                self.highlight_element(element, highlight_color='lightgreen', function_call_text=function_call_text)

                if option_type == 'value':
                    options = [option.get_attribute('value') for option in select_element.options]
                elif option_type == 'index':
                    options = list(range(len(select_element.options)))
                else:
                    options = [option.text for option in select_element.options]

                return options
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(
                        f"Failed to retrieve dropdown options after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)

    def drag_and_drop_element(self, element_to_drag, by_target, target_identifier, timeout=10, retry=3,
                              retry_sleep=3, highlight_color='red'):
        """
        지정된 요소를 드래그하여 타겟 요소로 드롭하는 함수.

        :param element_to_drag: 드래그할 요소
        :param by_target: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param target_identifier: 타겟 요소의 식별자
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param is_Debug: 디버그 모드 활성화 여부
        :param retry_sleep: 재시도 간 대기 시간 (초)
        :param highlight_color: 디버그 모드에서 강조할 색상 (기본값: 'red')

        :raises: Exception 요소를 찾지 못하거나 드래그 앤 드롭이 실패하면 예외 발생
        """
        attempts = 0
        function_call_text = "drag_and_drop_element"

        while attempts < retry:
            try:
                # 타겟 요소 찾기
                target_element = WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((by_target, target_identifier)))

                if self.is_Debug:
                    # 드래그할 요소와 타겟 요소 강조 및 스크린샷 찍기
                    self.highlight_element(element_to_drag, highlight_color=highlight_color,
                                           function_call_text=function_call_text)
                    self.highlight_element(target_element, highlight_color='blue',
                                           function_call_text=function_call_text)

                in_iframe = self.driver.execute_script("return window.self !== window.top;")
                self.driver.execute_script(
                    "arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});", element_to_drag)
                if not in_iframe:
                    self.driver.execute_script(
                        "arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});", target_element)
                time.sleep(0.3)
                target_html = target_element.get_attribute('innerHTML')

                if in_iframe:
                    self.driver.execute_script("""
                        const source = arguments[0];
                        const target = arguments[1];
                        const sourceRect = source.getBoundingClientRect();
                        const targetRect = target.getBoundingClientRect();
                        const startX = sourceRect.left + sourceRect.width / 2;
                        const startY = sourceRect.top + sourceRect.height / 2;
                        const endX = targetRect.left + targetRect.width / 2;
                        const endY = targetRect.top + targetRect.height / 2;

                        function dispatchMouse(element, type, x, y, buttons) {
                            const event = new MouseEvent(type, {
                                bubbles: true,
                                cancelable: true,
                                view: window,
                                button: 0,
                                buttons: buttons,
                                clientX: x,
                                clientY: y
                            });
                            Object.defineProperty(event, 'which', {value: 1});
                            element.dispatchEvent(event);
                        }

                        dispatchMouse(source, 'mousedown', startX, startY, 1);
                        for (let step = 1; step <= 20; step += 1) {
                            const x = startX + (endX - startX) * step / 20;
                            const y = startY + (endY - startY) * step / 20;
                            dispatchMouse(document, 'mousemove', x, y, 1);
                        }
                        dispatchMouse(document, 'mouseup', endX, endY, 0);
                    """, element_to_drag, target_element)
                    WebDriverWait(self.driver, timeout).until(
                        lambda driver: target_element.get_attribute('innerHTML') != target_html)
                else:
                    actions = ActionChains(self.driver)
                    actions.click_and_hold(element_to_drag).move_to_element(target_element).perform()
                    actions.release(target_element).perform()

                # 스크린샷 찍기
                if self.is_Debug:
                    self.take_screenshot_with_text(target_element, "Drag and Drop")

                # 성공 시 반복 종료
                break

            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(f"Failed to drag and drop element after {retry} attempts: {str(e)}")
                time.sleep(retry_sleep)
                print(f"Attempt {attempts} failed: {str(e)}")  # 실패 로그 출력

    def wait_for_element_to_disappear(self, by, identifier, timeout=300):
        """
        지정된 요소가 사라질 때까지 기다립니다.

        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 요소 식별자
        :param timeout: 타임아웃 시간 (초)
        :raises: TimeoutException 요소가 사라지지 않고 타임아웃이 발생하면 예외를 발생시킵니다.
        """
        try:
            WebDriverWait(self.driver, timeout).until(
                EC.invisibility_of_element_located((by, identifier))
            )
            #print("로딩 팝업이 사라졌습니다.")
        except TimeoutException:
            print("로딩 팝업이 사라지는 데 시간이 너무 오래 걸립니다.")
            raise TimeoutException("Element did not disappear within the specified time.")

    def file_save(self, file_nm, down_path=None, extension=None, is_Debug=False, pre_sleep=3, before_files=None, since_ts=None, timeout=600, stable_wait=1, start_wait=180):
        """
        다운로드된 최신 파일을 지정된 이름으로 저장합니다.
        :param file_nm: 저장할 파일의 이름 (확장자 포함하지 않음)
        :param down_path: 파일을 저장할 경로 (기본값은 self.down_path)
        :param extension: 파일 확장자 (예: '.csv', '.xlsx'). None인 경우 자동으로 결정
        :param is_Debug: 디버그 모드 활성화 여부
        :param pre_sleep: 다운로드 폴더에서 파일을 찾기 전 기본 대기(초). 기본 3초
        :param before_files: 다운로드 시작 직전 down_path의 파일명(basename) 스냅샷(set/list). 주어지면 "새로 생긴 파일"만 이동합니다.
        :param since_ts: 다운로드 트리거 기준 시각(epoch seconds). before_files가 없을 때 보조적으로 사용됩니다.
        :param timeout: 다운로드 완료 대기 시간(초). 기본 600초(10분)
        :param stable_wait: 다운로드 완료 판단을 위한 파일 크기 안정화 대기 시간(초). 기본 1초
        :param start_wait: 다운로드 시작(파일 생성) 대기 시간(초). 기본 180초
        """
        save_path = down_path if down_path else self.down_path
        # since_ts를 30초 여유 있게 (클릭과 file_save 호출 사이 시간 차이 고려)
        start_ts = since_ts if since_ts is not None else (time.time() - 30)

        # 다운로드 이전 상태 스냅샷(덮어쓰기/mtime 보존 케이스 대비)
        # - before_files가 있으면 그 목록에 대해서만 상태를 기록
        # - 없으면 현재 폴더의 전체 파일 상태를 기록
        before_state = {}
        try:
            snapshot_names = list(before_files) if before_files else os.listdir(save_path)
            for fname in snapshot_names:
                fpath = os.path.join(save_path, fname)
                if not os.path.isfile(fpath):
                    continue
                try:
                    st = os.stat(fpath)
                    before_state[fname] = (st.st_size, st.st_mtime, st.st_ctime)
                except OSError:
                    continue
        except Exception:
            before_state = {}

        time.sleep(pre_sleep)
        try:
            if self.wait_for_download_completion(
                save_path,
                timeout=timeout,
                since_ts=start_ts,
                existing_files=before_files,
                existing_state=before_state,
                stable_wait=stable_wait,
                start_wait=start_wait
            ):
                # "다운로드 직전 스냅샷"이 있으면 새로 생긴 파일만 후보로 사용
                temp_exts = ('.crdownload', '.part', '.tmp', '.download')
                candidates = []
                try:
                    names = os.listdir(save_path)
                except Exception:
                    names = []

                before_set = set(before_files) if before_files else None
                for fname in names:
                    if fname.endswith(temp_exts):
                        continue
                    fpath = os.path.join(save_path, fname)
                    if not os.path.isfile(fpath):
                        continue
                    if before_set is not None:
                        # 새 파일(이름이 새로 생김) 또는 기존 파일의 변경(덮어쓰기) 모두 인정
                        if fname in before_set:
                            base = before_state.get(fname)
                            if base is None:
                                # 베이스 상태가 없으면 보수적으로 제외(기존 로직 유지)
                                continue
                            try:
                                st = os.stat(fpath)
                                cur = (st.st_size, st.st_mtime, st.st_ctime)
                            except OSError:
                                continue
                            if cur == base:
                                continue
                    else:
                        # 스냅샷이 없을 때는 호출 시각 이후 생성/수정된 파일만 후보로 본다.
                        try:
                            mtime = os.path.getmtime(fpath)
                            ctime = os.path.getctime(fpath)
                            if mtime < start_ts and ctime < start_ts:
                                continue
                        except OSError:
                            continue
                    candidates.append(fpath)

                latest_file = max(candidates, key=os.path.getmtime) if candidates else None
                if latest_file is None:
                    # fallback (기존 로직) 사용 시 이전 파일을 잘못 이동해 덮어쓰는 케이스가 있어,
                    # 스냅샷/시간 조건을 만족하는 파일이 없으면 명확히 실패 처리합니다.
                    logging.warning("No new file detected to move (possible download reuse).")
                    raise Exception("No new file downloaded.")
                if latest_file:
                    if is_Debug:
                        logging.info(f"Latest downloaded file: {latest_file}")

                    # 확장자 결정
                    if not extension:
                        extension = os.path.splitext(latest_file)[1]
                        if extension == '.htm' or extension == '.html':
                            extension = '.xls'  # .htm 또는 .html 확장자를 .xls로 변경

                    new_file_name = f"{file_nm}{extension}"

                    try:
                        dest_path = os.path.join(save_path, new_file_name)
                        shutil.move(latest_file, dest_path)
                        # 다운로드/이동 직후 바로 읽으면(특히 네트워크/컨테이너/마운트 환경)
                        # 파일 크기가 아직 안정화되지 않아 부분 파일을 읽는 경우가 있습니다.
                        # 단순 sleep을 늘리기보다 "크기 안정화"를 확인합니다.
                        self.wait_for_file_stable(dest_path, timeout=30, stable_wait=2.0)
                        if is_Debug:
                            logging.info(f"File saved as: {dest_path}")
                    except FileNotFoundError as e:
                        logging.error(f"File not found: {e}")
                        raise e
                else:
                    logging.warning("No new file downloaded.")
                    raise Exception("No new file downloaded.")
            else:
                logging.error("Download timed out.")
                raise Exception("Download did not complete within the specified time.")
        except WebDriverException as e:
            logging.error(f"Error in file_save: {e}")
            raise

    @staticmethod
    def wait_for_download_completion(down_path, timeout=300, since_ts=None, existing_files=None, existing_state=None, stable_wait=1.0, start_wait=180):
        """
        다운로드가 완료될 때까지 기다리는 함수.
        :param down_path: 다운로드 경로
        :param timeout: 타임아웃 시간 (초)
        :param since_ts: 다운로드 트리거 기준 시각(epoch seconds). 주어지면 이 시각 이후의 파일만 완료 대상으로 간주합니다.
        :param existing_files: 다운로드 트리거 직전 파일명(basename) 스냅샷. 주어지면 새로 생긴 파일만 완료 대상으로 간주합니다.
        :param existing_state: 다운로드 트리거 직전 파일 상태 스냅샷(dict: {fname: (size, mtime, ctime)}).
                               주어지면 "기존 파일 덮어쓰기/mtime 보존" 케이스에서도 변경 감지가 가능합니다.
        :param stable_wait: 파일 크기가 변하지 않아야 하는 시간(초). 기본 1초
        :param start_wait: 다운로드 시작(파일 생성)을 기다리는 최대 시간(초). 이 시간 내에 파일이 안 생기면 에러. 기본 180초
        :return: 다운로드가 완료되었으면 True, 아니면 False
        """
        # 브라우저/OS에 따라 임시 확장자가 다릅니다. (Chrome: .crdownload, Firefox: .part 등)
        temp_exts = ('.crdownload', '.part', '.tmp', '.download')
        start = time.time()

        last_candidate = None
        last_size = None
        stable_since = None

        # 다운로드가 시작되었는지(파일이 감지되었는지) 여부
        download_started = False

        # 폴더의 "기준 상태" 스냅샷(기존 파일 덮어쓰기/mtime 보존 대비)
        baseline = {}
        try:
            for fname in os.listdir(down_path):
                fpath = os.path.join(down_path, fname)
                if not os.path.isfile(fpath):
                    continue
                try:
                    st = os.stat(fpath)
                    baseline[fname] = (st.st_size, st.st_mtime, st.st_ctime)
                except OSError:
                    continue
        except Exception:
            baseline = {}

        while (time.time() - start) < timeout:
            try:
                names = os.listdir(down_path)
            except Exception:
                time.sleep(0.5)
                continue

            # 1. 임시 파일 또는 새 파일이 있는지 확인
            before_set = set(existing_files) if existing_files else None
            has_active_temp = False
            found_any_new_file = False
            completion_candidates = []  # (fpath, size)

            for fname in names:
                fpath = os.path.join(down_path, fname)
                if not os.path.isfile(fpath):
                    continue

                try:
                    st = os.stat(fpath)
                    size = st.st_size
                    mtime = st.st_mtime
                    ctime = st.st_ctime
                except OSError:
                    # 접근 불가면 대상에서 제외(다음 루프에서 재시도)
                    continue

                # 기존 파일 덮어쓰기/변경도 "다운로드 시작"으로 간주해야 함
                # - existing_state가 있으면(다운로드 트리거 직전 스냅샷) 이를 최우선 기준으로 변경 여부 판단
                # - 없으면 함수 진입 시점(baseline) 대비 변경 여부 판단
                base = None
                if existing_state and fname in existing_state:
                    base = existing_state.get(fname)
                else:
                    base = baseline.get(fname)

                is_changed = (base is None) or (base != (size, mtime, ctime))

                # 기존 필터(existing_files/since_ts)는 보조 신호로 사용하고,
                # baseline 대비 변경이 감지되면 무조건 "새로운 이벤트"로 본다.
                is_newish = False
                if is_changed:
                    is_newish = True
                elif before_set is not None:
                    if fname not in before_set:
                        is_newish = True
                elif since_ts is not None:
                    if mtime >= since_ts or ctime >= since_ts:
                        is_newish = True

                if not is_newish:
                    continue

                found_any_new_file = True

                if fname.endswith(temp_exts):
                    has_active_temp = True
                else:
                    completion_candidates.append((fpath, size))

            if found_any_new_file:
                download_started = True

            # 다운로드 시작 타임아웃 체크
            if not download_started:
                if (time.time() - start) > start_wait:
                    raise Exception(f"Download did not start within {start_wait} seconds (no new file detected).")
                # 아직 시작 안 됐으면 계속 대기
                time.sleep(0.5)
                continue

            # 2. 임시 파일이 있으면 "다운로드 중" -> 대기
            if has_active_temp:
                last_candidate = None
                last_size = None
                stable_since = None
                time.sleep(0.5)
                continue

            # 3. 임시 파일 없고, 새 파일(완료 후보)만 남았을 때
            if not completion_candidates:
                time.sleep(0.5)
                continue

            # 완료 후보 중 "가장 최근에 변한" 파일을 선택(mtime만 의존하면 Last-Modified 보존에서 틀릴 수 있음)
            def _cand_key(item):
                fpath, _size = item
                try:
                    st2 = os.stat(fpath)
                    return (st2.st_mtime, st2.st_ctime)
                except OSError:
                    return (0, 0)

            candidate, size = max(completion_candidates, key=_cand_key)
            try:
                # 여기서 다시 확인(이 사이에 파일이 바뀔 수 있음)
                size = os.path.getsize(candidate)
            except OSError:
                time.sleep(0.5)
                continue

            now = time.time()
            if candidate != last_candidate or size != last_size:
                last_candidate = candidate
                last_size = size
                stable_since = now
            else:
                # 크기가 stable_wait 이상 안정적이면 완료로 판단 (mtime 조건 제거 - 너무 엄격함)
                if stable_since is not None and (now - stable_since) >= stable_wait:
                    return True

            time.sleep(0.5)

        raise Exception("Download did not complete within the specified time.")

    @staticmethod
    def wait_for_file_stable(file_path, timeout=30, stable_wait=2.0, poll_interval=0.5):
        """
        파일이 생성되고, 크기가 stable_wait 동안 변하지 않을 때까지 대기합니다.
        다운로드 직후/이동 직후의 부분 파일 읽기(멀티바이트 잘림)를 방지하기 위함입니다.
        """
        start = time.time()
        last_size = None
        stable_since = None

        while (time.time() - start) < timeout:
            if not os.path.exists(file_path):
                time.sleep(poll_interval)
                continue

            try:
                size = os.path.getsize(file_path)
                mtime = os.path.getmtime(file_path)
            except OSError:
                time.sleep(poll_interval)
                continue

            now = time.time()
            if last_size != size:
                last_size = size
                stable_since = now
            else:
                if stable_since is not None and (now - stable_since) >= stable_wait and (now - mtime) >= stable_wait:
                    return True

            time.sleep(poll_interval)

        raise Exception(f"File did not become stable within timeout: {file_path}")

    @staticmethod
    def get_latest_downloaded_file(down_path):
        """
        최신 다운로드된 파일을 가져오는 함수.
        :param down_path: 다운로드 경로
        :return: 최신 파일의 경로 또는 None
        """
        try:
            temp_exts = ('.crdownload', '.part', '.tmp', '.download')
            list_of_files = [
                os.path.join(down_path, f)
                for f in os.listdir(down_path)
                if not f.endswith(temp_exts) and os.path.isfile(os.path.join(down_path, f))
            ]
            if not list_of_files:
                return None
            # 수정 시간(mtime)을 기준으로 최신 파일 선택 (생성 시간 대신)
            return max(list_of_files, key=os.path.getmtime)
        except Exception as e:
            logging.error(f"Error in get_latest_downloaded_file: {e}")
            return None

    def click_link_by_text(self, by, identifier, timeout=10, retry=3, retry_sleep=3):
        """
        지정된 텍스트가 포함된 링크를 클릭하는 함수.
        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 링크 요소 식별자
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        """
        attempts = 0
        function_call_text = f"click_link_by_text({by}, {identifier})"
        while attempts < retry:
            try:
                # 지정된 링크 요소가 나타날 때까지 기다림
                element = WebDriverWait(self.driver, timeout).until(EC.presence_of_element_located((by, identifier)))

                # 요소 강조 및 스크린샷 찍기
                self.highlight_element(element, highlight_color='lightblue', function_call_text=function_call_text)

                # 링크 클릭 (JavaScript로 클릭)
                self.driver.execute_script("arguments[0].click();", element)
                break
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(f"Failed to click link after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)

    def move_to_element(self, by, identifier, offset_x=0, offset_y=0, timeout=10, retry=3, retry_sleep=3):
        """
        지정된 요소로 마우스를 이동하는 함수.
        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 이동할 요소 식별자
        :param offset_x: 이동할 x축 오프셋
        :param offset_y: 이동할 y축 오프셋
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        """
        attempts = 0
        function_call_text = f"move_to_element({by}, {identifier})"

        while attempts < retry:
            try:
                # 지정된 요소가 나타날 때까지 기다림
                element = WebDriverWait(self.driver, timeout).until(EC.presence_of_element_located((by, identifier)))

                # 요소 강조 및 스크린샷 찍기
                self.highlight_element(element, highlight_color='orange', function_call_text=function_call_text)

                # 마우스 이동
                actions = ActionChains(self.driver)
                if offset_x or offset_y:
                    actions.move_to_element_with_offset(element, offset_x, offset_y).perform()
                else:
                    actions.move_to_element(element).perform()
                break
            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(f"Failed to move to element after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)

    def get_selected_option(self, by, identifier, timeout=10, retry=3, retry_sleep=3):
        """
        드롭다운에서 현재 선택된 옵션의 값을 반환하는 함수입니다.
        :param by: By 클래스의 속성 (예: By.ID, By.XPATH)
        :param identifier: 드롭다운 요소 식별자
        :param timeout: 타임아웃 시간 (초)
        :param retry: 재시도 횟수
        :param retry_sleep: 재시도 간 대기 시간 (초)
        :return: 선택된 옵션의 값
        """
        attempts = 0
        function_call_text = f"get_selected_option({by}, {identifier})"

        while attempts < retry:
            try:
                # 드롭다운 요소가 나타날 때까지 기다림
                element = WebDriverWait(self.driver, timeout).until(EC.presence_of_element_located((by, identifier)))
                select_element = Select(element)

                # 선택된 옵션의 값을 가져오기
                selected_option = select_element.first_selected_option
                return selected_option.get_attribute('value')  # 값 가져오기

            except Exception as e:
                attempts += 1
                if attempts == retry:
                    raise Exception(
                        f"Failed to retrieve selected option after {retry} attempts: {identifier}. Error: {e}")
                time.sleep(retry_sleep)

    def wait_for_page_load(self, timeout=30):
        """
        페이지 로딩이 완료될 때까지 기다리는 함수입니다.
        :param timeout: 타임아웃 시간 (초)
        """
        try:
            # JavaScript를 사용하여 페이지 로딩 상태 확인
            WebDriverWait(self.driver, timeout).until(
                lambda driver: driver.execute_script("return document.readyState") == "complete"
            )
            print("페이지 로딩이 완료되었습니다.")
        except TimeoutException:
            print("페이지 로딩이 완료되지 않았습니다.")
            raise TimeoutException("Page did not load within the specified time.")

    @staticmethod
    def init_checkList():
        """
        체크리스트를 초기화하는 함수입니다.
        """
        if len(sys.argv) > 1:
            option1 = sys.argv[1]
            print(option1)
            das_common.remove_fail_checkList()

            if len(sys.argv) > 2:
                option2 = sys.argv[2]
                print(option2)
                if option1 == 'retry' and option2 == 'clearAll':
                    if os.path.exists(f'../crawled'):
                        shutil.rmtree(f'../crawled')
                    current_retry_count = das_common.get_current_retry_count('ALL')
                    print(current_retry_count)
                    new_retry_count = current_retry_count + 1
                    check_list_path = '../checklist/'
                    file_checklist = '../parsed/meta/checklist.csv'
                    df_checklist = pd.read_csv(file_checklist, dtype=str, na_filter=False, index_col=False)
                    if not os.path.exists(check_list_path):
                        os.makedirs(check_list_path)
                    das_common.remove_checkList()
                    df_checklist.to_csv(f'{check_list_path}/status_list.csv', index=False)
                    time.sleep(1)
                    das_common.update_checkList('ALL', period=datetime.now().strftime('%Y%m%d'),
                                                start_time=datetime.now().strftime('%Y%m%d/%H:%M:%S'),
                                                retry_count=new_retry_count)

            if option1 == 'all':
                check_list_path = '../checklist/'
                file_checklist = '../parsed/meta/checklist.csv'
                df_checklist = pd.read_csv(file_checklist, dtype=str, na_filter=False, index_col=False)
                if not os.path.exists(check_list_path):
                    os.makedirs(check_list_path)
                das_common.remove_checkList()
                df_checklist.to_csv(f'{check_list_path}/status_list.csv', index=False)
                time.sleep(1)
                das_common.update_checkList('ALL', period=datetime.now().strftime('%Y%m%d'),
                                            start_time=datetime.now().strftime('%Y%m%d/%H:%M:%S'))
            elif option1 == 'retry':
                print("retry")
                current_retry_count = das_common.get_current_retry_count('ALL')
                print(current_retry_count)
                new_retry_count = current_retry_count + 1
                das_common.update_checkList('ALL', period=datetime.now().strftime('%Y%m%d'),
                                            start_time=datetime.now().strftime('%Y%m%d/%H:%M:%S'),
                                            retry_count=new_retry_count)

    @staticmethod
    def update_checkList(dataset_id, period=None, start_time=None, end_time=None, result=None, error_line=None,
                         error_message=None, error_file=None, error_time=None, retry_count=None,
                         use_process_lock=False):

        lock = das_common.process_lock if use_process_lock and das_common.process_lock else das_common.thread_lock

        try:
            check_list_path = '../checklist/'
            file_checklist = '../checklist/status_list.csv'

            # 디렉토리가 없으면 생성
            if not os.path.exists(check_list_path):
                os.makedirs(check_list_path, exist_ok=True)

            with lock:
                # status_list.csv 파싱 오류 시 무시하고 넘어가기 (모든 경우)
                df_checklist = pd.DataFrame()
                try:
                    # pandas 신버전: on_bad_lines 사용
                    try:
                        df_checklist = pd.read_csv(file_checklist, dtype=str, on_bad_lines='skip')
                    except TypeError:
                        # pandas 구버전 호환성: error_bad_lines 사용
                        df_checklist = pd.read_csv(file_checklist, dtype=str, error_bad_lines=False, warn_bad_lines=False)
                    except pd.errors.ParserError:
                        # 파싱 오류 발생 시에도 조용히 처리 (에러 메시지 출력 안 함)
                        try:
                            df_checklist = pd.read_csv(file_checklist, dtype=str, on_bad_lines='skip', engine='python')
                        except Exception:
                            df_checklist = pd.DataFrame()
                except Exception:
                    # 기타 오류 발생 시에도 빈 DataFrame 반환하여 계속 진행 (에러 메시지 출력 안 함)
                    df_checklist = pd.DataFrame()

                index = df_checklist[df_checklist['dataset_id'] == dataset_id].index if not df_checklist.empty else pd.Index([])

                if index.empty:
                    return False

                row_index = index[0]

                if df_checklist.at[row_index, 'check_dataset'] == 'N':
                    return False

                if dataset_id != "ALL" and result is None:
                    is_success = df_checklist.at[index[0], 'result'] == 'S'
                    if is_success:
                        return True

                period_val = df_checklist.at[row_index, 'period']
                agency_id_val = df_checklist.at[row_index, 'agency_id']
                # period나 agency_id가 비어있거나 NaN인 경우 처리
                if pd.isna(period_val) or period_val == '':
                    period_val = 'unknown'
                if pd.isna(agency_id_val) or agency_id_val == '':
                    agency_id_val = 'unknown'
                file_name = f"{period_val}_{agency_id_val}"

                fields_to_update = {
                    'period': period,
                    'start_time': start_time,
                    'end_time': end_time,
                    'error_time': error_time,
                    'result': result,
                    'error_line': error_line,
                    'error_message': error_message,
                    'error_file': error_file,
                    'retry_count': retry_count
                }

                for field, value in fields_to_update.items():
                    if value is not None:
                        df_checklist.at[row_index, field] = value

                if end_time is not None:
                    start_time = df_checklist.at[row_index, 'start_time']
                    if start_time is not None and start_time != '' and not pd.isna(start_time):
                        try:
                            # float나 NaN인 경우 문자열로 변환
                            if isinstance(start_time, float):
                                start_time = str(int(start_time)) if not pd.isna(start_time) else None
                            if isinstance(end_time, float):
                                end_time = str(int(end_time)) if not pd.isna(end_time) else None

                            if start_time and end_time:
                                datetime_format = '%Y%m%d/%H:%M:%S'
                                start = datetime.strptime(str(start_time), datetime_format)
                                end = datetime.strptime(str(end_time), datetime_format)
                                duration = max(1, (end - start).total_seconds() / 60)
                                df_checklist.at[row_index, 'build_time'] = f'{int(duration)}M'
                        except (ValueError, TypeError) as e:
                            print(f"Error in date formatting: {e}")

                # ✅ 저장: tmp로 쓴 뒤 원자적 교체 (라인 붙는 현상 방지)
                def safe_write_csv(path):
                    try:
                        tmp_path = path + ".tmp"
                        df_checklist.to_csv(tmp_path, index=False)
                        # 파일이 제대로 생성되었는지 확인
                        if os.path.exists(tmp_path):
                            if os.path.exists(path):
                                os.replace(tmp_path, path)
                            else:
                                shutil.move(tmp_path, path)
                        else:
                            # tmp 파일 생성 실패 시 직접 저장
                            df_checklist.to_csv(path, index=False)
                    except Exception as e:
                        # 예외 발생 시 직접 저장 시도
                        try:
                            df_checklist.to_csv(path, index=False)
                        except Exception as e2:
                            print(f"Error saving checklist file {path}: {e2}")

                if dataset_id == "ALL" and result is not None:
                    suffix = 'success' if result == 'S' else 'fail'
                    safe_write_csv(file_checklist)
                    safe_write_csv(f'{check_list_path}/{file_name}_{suffix}.csv')
                else:
                    safe_write_csv(file_checklist)

                return False

        except Exception as e:
            # CSV 파싱 오류는 이미 내부에서 처리되므로, 여기서는 조용히 처리
            # (CSV 파싱 오류가 아닌 다른 오류만 로깅)
            if 'tokenizing' not in str(e).lower() and 'parser' not in str(e).lower():
                print(f"An error occurred in update_checkList: {e}")
            return False

    @staticmethod
    def remove_checkList():
        """
        체크리스트를 제거하는 함수입니다.
        """
        check_list_path = '../checklist/'
        [os.remove(f) for f in glob(check_list_path + '/*.csv')]

    @staticmethod
    def remove_fail_checkList():
        """
        실패한 체크리스트를 제거하는 함수입니다.
        """
        check_list_path = '../checklist/*fail.csv'
        [os.remove(f) for f in glob(check_list_path)]

    @staticmethod
    def start_checkList(dataset_ids):
        """
        체크리스트의 시작을 알리는 함수입니다.
        """
        if len(sys.argv) > 1:
            if isinstance(dataset_ids, str):
                dataset_ids = [dataset_ids]
            for dataset_id in dataset_ids:
                result = das_common.update_checkList(dataset_id, period=datetime.now().strftime('%Y%m%d'),
                                                     start_time=datetime.now().strftime('%Y%m%d/%H:%M:%S'))
            if result:
                return result

    @staticmethod
    def end_checkList(dataset_ids, result='S'):
        """
        체크리스트의 종료를 알리는 함수입니다.
        """
        if len(sys.argv) > 1:
            if isinstance(dataset_ids, str):
                dataset_ids = [dataset_ids]
            for dataset_id in dataset_ids:
                das_common.update_checkList(dataset_id,
                                            end_time=datetime.now().strftime('%Y%m%d/%H:%M:%S'), result=result)

    @staticmethod
    def dataset_all_checkList():
        """
        모든 체크리스트를 확인하는 함수입니다.
        """
        file_checklist = '../checklist/status_list.csv'
        df_checklist = pd.read_csv(file_checklist, dtype=str)
        is_all_success = df_checklist[(df_checklist['dataset_id'] != 'ALL') &
                                      (df_checklist['dataset_id'] != 'P') &
                                      (df_checklist['check_dataset'] != 'N') &
                                      (df_checklist['result'] != 'S')].empty

        return is_all_success

    @staticmethod
    def error_checkList(dataset_id, current_file, traceback_str):
        """
        체크리스트에 오류를 기록하는 함수입니다.
        """
        exception_message = traceback_str.strip().split('\n')[-1]
        regex_pattern = rf'File "([^"]*{re.escape(current_file)})", line (\d+), in .+\n\s+(.+)'
        matches = re.findall(regex_pattern, traceback_str)

        if matches:
            last_match = matches[-1]
            file_name = os.path.basename(last_match[0])
            line_number = last_match[1]
            code_executed = last_match[2]
            print(code_executed)
        else:
            file_name = current_file
            line_number = 'Unknown'
            code_executed = 'Unknown'

        result = das_common.update_checkList(dataset_id,
                                             error_time=datetime.now().strftime('%Y%m%d/%H:%M:%S'),
                                             error_line=line_number, error_file=file_name,
                                             error_message=code_executed, result='F')
        if not result:
            return

    @staticmethod
    def get_current_retry_count(dataset_id):
        """
        현재 재시도 횟수를 가져오는 함수입니다.
        """
        file_checklist = '../checklist/status_list.csv'
        df_checklist = pd.read_csv(file_checklist, dtype=str)
        index = df_checklist[df_checklist['dataset_id'] == dataset_id].index
        if not index.empty:
            row_index = index[0]
            try:
                return int(df_checklist.at[row_index, 'retry_count'])
            except (ValueError, TypeError):
                return 0
        return 0

    @staticmethod
    def retry_function(func, max_retries=3):
        """
        함수 실행 중 에러가 발생할 경우 재시도하는 함수.
        """
        RETRY_WAIT = 30
        for attempt in range(1, max_retries + 1):
            try:
                func()
                return
            except Exception as e:
                logging.error(f"Exception on attempt {attempt} in function {func.__name__}: {e}")
                if attempt == max_retries:
                    logging.error(f"Maximum retries reached for function {func.__name__}. Aborting.")
                    raise
                time.sleep(RETRY_WAIT)
    @staticmethod
    def is_file_downloaded_today(file_path):
        """특정 파일이 오늘 수정되었는지 확인합니다."""
        if not os.path.exists(file_path):
            return False
        file_mtime = datetime.fromtimestamp(os.path.getmtime(file_path))
        today = datetime.now()
        return file_mtime.date() == today.date()

    @staticmethod
    def is_any_file_downloaded_today(directory):
        """디렉토리 내에 오늘 수정된 파일이 있는지 확인합니다."""
        if not os.path.exists(directory):
            return False
        today = datetime.now().date()
        for filename in os.listdir(directory):
            filepath = os.path.join(directory, filename)
            if os.path.isfile(filepath):
                file_mtime = datetime.fromtimestamp(os.path.getmtime(filepath))
                if file_mtime.date() == today:
                    return True
        return False

    @staticmethod
    def initialize_directory(directory):
        """지정된 디렉토리의 모든 파일을 삭제합니다."""
        for filename in os.listdir(directory):
            filepath = os.path.join(directory, filename)
            try:
                if os.path.isfile(filepath):
                    os.unlink(filepath)
            except Exception as e:
                logging.error(f"파일 {filepath} 삭제 중 오류 발생: {e}")

    def collect_combobox_options(self, by=None, identifier=None, element=None, max_attempts=30):
        """
        가상 스크롤 콤보박스의 모든 옵션을 키보드로 이동하면서 수집하는 함수.
        항상 UP으로 첫 번째 옵션부터 찾아서 DOWN으로 수집합니다.

        :param by: By 클래스의 속성 (예: By.XPATH) - element가 None일 때 필수
        :param identifier: 콤보박스 요소 식별자 - element가 None일 때 필수
        :param element: 콤보박스 요소를 직접 전달 (옵션)
        :param max_attempts: 최대 시도 횟수
        :return: 수집된 옵션 리스트
        """
        from selenium.webdriver.common.keys import Keys

        try:
            # 콤보박스 가져오기 (직접 전달 또는 찾기)
            if element is not None:
                combo = element
            else:
                combo = self.find_element(by, identifier)

            combo.click()
            time.sleep(2)

            # 옵션 리스트 대기
            wait = WebDriverWait(self.driver, 10)
            wait.until(EC.presence_of_element_located((By.XPATH, '//li[@role="option"]')))
            time.sleep(1)

            # UP 키를 여러 번 눌러서 첫 번째 옵션으로 이동 (HOME이 작동 안 할 수 있음)
            for _ in range(15):
                combo.send_keys(Keys.UP)
                time.sleep(0.1)
            time.sleep(0.5)

            # 옵션 수집 (DOWN으로 아래로 이동하면서)
            all_options = []
            prev_count = 0
            same_count = 0

            for attempt in range(max_attempts):
                # 현재 DOM의 모든 옵션 수집
                current_options = self.driver.execute_script("""
                    var options = document.querySelectorAll('li[role="option"]');
                    var texts = [];
                    for(var i = 0; i < options.length; i++) {
                        var text = options[i].textContent.trim();
                        if(text && texts.indexOf(text) === -1) {
                            texts.push(text);
                        }
                    }
                    return texts;
                """)

                # 새로운 옵션 추가
                for opt in current_options:
                    if opt not in all_options:
                        all_options.append(opt)

                # 옵션 수 변화 체크
                if len(all_options) == prev_count:
                    same_count += 1
                    if same_count >= 5:
                        break
                else:
                    same_count = 0

                prev_count = len(all_options)
                combo.send_keys(Keys.DOWN)
                time.sleep(0.3)

            # 옵션 수집 완료 후 맨 위로 다시 이동 (다음 선택을 위해)
            for _ in range(15):
                combo.send_keys(Keys.UP)
                time.sleep(0.1)
            time.sleep(0.5)

            # 콤보박스 닫기
            combo.send_keys(Keys.ESCAPE)
            time.sleep(0.5)

            return all_options

        except Exception as e:
            logging.error(f"콤보박스 옵션 수집 실패: {e}")
            return []

    def select_combobox_option_by_text(self, by=None, identifier=None, element=None, option_text='',
                                       fuzzy_match=False, timeout=10):
        """
        콤보박스에서 텍스트로 옵션을 선택하는 함수 (JavaScript 방식).

        :param by: By 클래스의 속성 (예: By.XPATH) - element가 None일 때 필수
        :param identifier: 콤보박스 요소 식별자 - element가 None일 때 필수
        :param element: 콤보박스 요소를 직접 전달 (옵션)
        :param option_text: 선택할 옵션 텍스트
        :param fuzzy_match: True면 포함 여부로 매칭 (예: '5년' in '5 년')
        :param timeout: 타임아웃 시간
        :return: 성공 여부 (True/False)
        """
        from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
        from selenium.webdriver.common.keys import Keys

        try:
            # 콤보박스 가져오기 (직접 전달 또는 찾기)
            if element is not None:
                combo = element
            else:
                combo = self.find_element(by, identifier)

            # element 유효성 확인 (stale 체크)
            try:
                combo.is_displayed()
            except StaleElementReferenceException:
                logging.warning(f"Element가 stale해졌습니다. 다시 찾습니다.")
                if by is not None and identifier is not None:
                    # 여러 개 있을 경우 두 번째 것 찾기
                    all_combos = self.find_elements(by, identifier)
                    if len(all_combos) >= 2:
                        combo = all_combos[1]
                        logging.info("두 번째 콤보박스로 재설정")
                    elif len(all_combos) == 1:
                        combo = all_combos[0]
                        logging.info("첫 번째 콤보박스로 재설정")
                    else:
                        logging.error("콤보박스를 찾을 수 없습니다.")
                        return False
                else:
                    logging.error("Element가 stale하지만 by/identifier가 없어서 다시 찾을 수 없습니다.")
                    return False

            # 콤보박스가 클릭 가능할 때까지 대기
            wait = WebDriverWait(self.driver, timeout)
            try:
                wait.until(EC.element_to_be_clickable((By.XPATH, f'//*[@title="{combo.get_attribute("title")}"]')))
            except:
                pass  # 타임아웃되어도 계속 진행

            # 이미 열려있는 옵션 리스트가 있으면 ESC로 닫기
            try:
                existing_options = self.driver.find_elements(By.XPATH, '//li[@role="option"]')
                if len(existing_options) > 0:
                    combo.send_keys(Keys.ESCAPE)
                    time.sleep(0.5)
            except:
                pass

            combo.click()
            time.sleep(3)  # 2초 -> 3초로 증가

            # 옵션 리스트 대기 (타임아웃 증가)
            wait = WebDriverWait(self.driver, timeout * 2)
            try:
                wait.until(EC.presence_of_element_located((By.XPATH, '//li[@role="option"]')))
                time.sleep(1)
            except TimeoutException:
                logging.error(f"옵션 리스트가 나타나지 않습니다 (option_text: {option_text})")
                # 한 번 더 시도
                combo.click()
                time.sleep(3)
                try:
                    wait = WebDriverWait(self.driver, timeout)
                    wait.until(EC.presence_of_element_located((By.XPATH, '//li[@role="option"]')))
                    time.sleep(1)
                except:
                    return False

            # 콤보박스 열린 후 맨 위로 이동 (이전 선택 위치에서 시작하지 않도록)
            for _ in range(15):
                combo.send_keys(Keys.UP)
                time.sleep(0.05)
            time.sleep(0.3)

            # JavaScript로 옵션 찾아서 클릭
            if fuzzy_match:
                # 포함 여부로 매칭
                success = self.driver.execute_script("""
                    var options = document.querySelectorAll('li[role="option"]');
                    for(var i = 0; i < options.length; i++) {
                        var text = options[i].textContent.trim();
                        if(text.includes(arguments[0]) || arguments[0].includes(text)) {
                            options[i].scrollIntoView({block: 'center'});
                            options[i].click();
                            return true;
                        }
                    }
                    return false;
                """, option_text)
            else:
                # 정확히 일치
                success = self.driver.execute_script("""
                    var options = document.querySelectorAll('li[role="option"]');
                    for(var i = 0; i < options.length; i++) {
                        if(options[i].textContent.trim() === arguments[0]) {
                            options[i].scrollIntoView({block: 'center'});
                            options[i].click();
                            return true;
                        }
                    }
                                        return false;
                """, option_text)

            time.sleep(1)
            return success

        except Exception as e:
            import traceback
            error_detail = traceback.format_exc()
            logging.error(f"콤보박스 옵션 선택 실패 ({option_text}): {e}")
            logging.error(f"상세 에러: {error_detail}")
            return False

    def select_combobox_option_by_keyboard(self, by, identifier, option_text, max_attempts=20, timeout=10, combo_index=0, options_list=None):
        """
        콤보박스에서 키보드로 이동하면서 포커스 확인 후 옵션을 선택하는 함수.
        옵션 리스트가 제공되면 인덱스를 사용해 정확하게 선택합니다.

        :param by: By 클래스의 속성 (예: By.XPATH)
        :param identifier: 콤보박스 요소 식별자
        :param option_text: 선택할 옵션 텍스트
        :param max_attempts: 최대 시도 횟수
        :param timeout: 타임아웃 시간
        :param combo_index: 여러 개의 콤보박스가 있을 때 인덱스 (0부터 시작)
        :param options_list: 수집한 옵션 리스트 (없으면 기존 방식 사용)
        :return: 성공 여부 (True/False)
        """
        from selenium.webdriver.common.keys import Keys

        try:
            # 콤보박스 클릭 (여러 개 있을 경우 인덱스 사용)
            combos = self.find_elements(by, identifier)
            if len(combos) == 0:
                logging.error(f"콤보박스를 찾을 수 없음: {identifier}")
                return False

            if combo_index >= len(combos):
                logging.error(f"콤보박스 인덱스 {combo_index}가 범위를 벗어남 (총 {len(combos)}개)")
                return False

            combo = combos[combo_index]

            # 옵션 리스트가 제공된 경우 인덱스 기반 선택
            if options_list and len(options_list) > 0:
                if option_text not in options_list:
                    logging.error(f"옵션 '{option_text}'가 리스트에 없음: {options_list}")
                    return False

                target_index = options_list.index(option_text)

                # 재시도 루프
                for attempt in range(max_attempts):
                    try:
                        # 콤보박스가 열려있을 수 있으므로 ESC로 확실히 닫기
                        try:
                            combo.send_keys(Keys.ESCAPE)
                            time.sleep(0.3)
                        except:
                            pass

                        # 콤보박스 클릭
                        combo.click()
                        time.sleep(2)

                        # 옵션 리스트 대기
                        wait = WebDriverWait(self.driver, timeout)
                        wait.until(EC.presence_of_element_located((By.XPATH, '//li[@role="option"]')))
                        time.sleep(1)

                        # UP 키를 여러 번 눌러서 첫 번째 옵션으로 이동
                        for _ in range(20):
                            combo.send_keys(Keys.UP)
                            time.sleep(0.15)
                        time.sleep(0.5)

                        # 목표 인덱스만큼 DOWN 키 누르기
                        for _ in range(target_index):
                            combo.send_keys(Keys.DOWN)
                            time.sleep(0.25)
                        time.sleep(0.5)

                        # ENTER로 선택
                        combo.send_keys(Keys.ENTER)
                        time.sleep(3)

                        # 선택된 값 확인 (element를 새로 찾아서 확인)
                        try:
                            # element를 새로 찾기 (stale 방지)
                            combos_refresh = self.find_elements(by, identifier)
                            if combo_index < len(combos_refresh):
                                combo_refresh = combos_refresh[combo_index]
                                selected_text = combo_refresh.text or combo_refresh.get_attribute('title') or ''

                                # 선택 성공 여부 확인
                                if option_text == selected_text or option_text in selected_text:
                                    print(f'✓ 선택 성공: "{option_text}" (확인값: "{selected_text}")')
                                    return True
                                else:
                                    print(f'✗ 선택 실패 (시도 {attempt + 1}): 목표="{option_text}" / 현재="{selected_text}"')
                        except Exception as e:
                            print(f'✗ 검증 실패 (시도 {attempt + 1}): {e}')

                        # 틀리면 ESC로 닫고 재시도
                        combo.send_keys(Keys.ESCAPE)
                        time.sleep(0.5)

                    except Exception as e:
                        logging.error(f"선택 시도 {attempt + 1} 실패: {e}")
                        try:
                            combo.send_keys(Keys.ESCAPE)
                            time.sleep(0.5)
                        except:
                            pass

                return False

            # 옵션 리스트가 없는 경우 기존 방식 (DOWN으로 하나씩 찾기)
            combo.click()
            time.sleep(2)

            # 옵션 리스트 대기
            wait = WebDriverWait(self.driver, timeout)
            wait.until(EC.presence_of_element_located((By.XPATH, '//li[@role="option"]')))
            time.sleep(1)

            # UP 키를 여러 번 눌러서 첫 번째 옵션으로 이동
            for _ in range(20):
                combo.send_keys(Keys.UP)
                time.sleep(0.15)
            time.sleep(0.5)

            # 포커스된 옵션 찾는 함수
            def get_focused_option_internal():
                try:
                    focused_text = self.driver.execute_script("""
                        var options = document.querySelectorAll('li[role="option"]');
                        for(var i = 0; i < options.length; i++) {
                            if(options[i].getAttribute('aria-selected') === 'true') {
                                return options[i].textContent.trim();
                            }
                        }

                        for(var i = 0; i < options.length; i++) {
                            var classes = options[i].className || '';
                            if(classes.includes('focused') || classes.includes('selected') ||
                               classes.includes('active') || classes.includes('highlight')) {
                                return options[i].textContent.trim();
                            }
                        }

                        var activeId = arguments[0].getAttribute('aria-activedescendant');
                        if(activeId) {
                            var activeElement = document.getElementById(activeId);
                            if(activeElement) return activeElement.textContent.trim();
                        }
                        return null;
                    """, combo)
                    return focused_text
                except:
                    return None

            # 첫 번째 옵션부터 DOWN 키로 이동하면서 옵션 찾기
            for attempt in range(max_attempts):
                # 현재 포커스된 옵션 확인
                focused_text = get_focused_option_internal()

                if focused_text == option_text:
                    combo.send_keys(Keys.ENTER)
                    time.sleep(2.5)
                    return True

                # 다음 옵션으로 이동
                combo.send_keys(Keys.DOWN)
                time.sleep(0.5)

            # 찾지 못하면 ESC로 닫기
            combo.send_keys(Keys.ESCAPE)
            time.sleep(0.5)
            return False

        except Exception as e:
            import traceback
            error_detail = traceback.format_exc()
            logging.error(f"콤보박스 키보드 선택 실패 ({option_text}): {e}")
            logging.error(f"상세 에러: {error_detail}")
            return False

    @staticmethod
    def setup_logging_and_progress_bar(total_tasks):
        # 프로그래스 바 초기화만 수행
        is_console = sys.stdout.isatty()

        if is_console:
            progress_bar = tqdm(
                total=total_tasks,
                unit='개',
                bar_format='{desc} {percentage:3.0f}%|{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]',
                leave=True,
                dynamic_ncols=True,
                disable=not is_console,
            )
        else:
            progress_bar = DummyProgressBar()

        return progress_bar

    @staticmethod
    def safe_quit_driver(driver):
        """
        직접 생성한 webdriver를 안전하게 종료하는 정적 메서드
        das_common 인스턴스를 사용하지 않고 직접 webdriver.Chrome()을 생성한 경우 사용

        :param driver: 종료할 webdriver 객체
        """
        if driver is None:
            return

        try:
            import psutil
        except ImportError:
            # psutil이 없으면 기본 quit() 사용
            try:
                driver.quit()
            except Exception:
                pass
            return

        try:
            # 1. chromedriver 서비스 PID를 루트로 사용
            service = getattr(driver, 'service', None)
            root_pid = None
            if service and hasattr(service, 'process') and service.process:
                root_pid = service.process.pid

            # UC Mode: browser_pid 사용
            if root_pid is None and hasattr(driver, 'browser_pid') and driver.browser_pid:
                root_pid = driver.browser_pid

            # 루트 PID가 없으면 기본 quit()만 시도
            if not root_pid:
                try:
                    driver.quit()
                except Exception:
                    pass
                return

            root = psutil.Process(root_pid)

            # 2. 자식(Chrome/renderer/gpu/utility 등) 전체를 먼저 수집
            try:
                children = root.children(recursive=True)
            except Exception:
                children = []

            # 3. WebDriver에 정상 종료 요청
            try:
                driver.quit()
            except Exception:
                pass

            # 4. 자식 프로세스들 종료 (terminate → wait → kill)
            for p in children:
                try:
                    p.terminate()
                except Exception:
                    pass

            gone, alive = psutil.wait_procs(children, timeout=3)

            for p in alive:
                try:
                    p.kill()
                except Exception:
                    pass

            # 5. 마지막으로 chromedriver 프로세스 종료
            try:
                root.terminate()
                root.wait(timeout=3)
            except Exception:
                try:
                    root.kill()
                except Exception:
                    pass

        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
        except Exception as e:
            logging.warning(f"안전한 Chrome 종료 중 오류: {e}")
            # 실패 시 기본 quit() 사용
            try:
                driver.quit()
            except Exception:
                pass

class DummyProgressBar:
    def set_description(self, desc):
        pass

    def update(self, n=1):
        pass

    def close(self):
        pass
