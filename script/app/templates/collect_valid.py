"""VALID 검증 입수. das_common.py 공통 함수만 사용합니다."""
import json
import logging
import os
from selenium.common.exceptions import WebDriverException
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from das_common import das_common

ROOT = Path(__file__).resolve().parents[1]
TIMEOUT = 20


def unsafe_name(name):
    stem = name.casefold().split(".", 1)[0]
    return stem in {"con", "prn", "aux", "nul"} or (
        len(stem) == 4 and stem[:3] in {"com", "lpt"} and stem[3:].isdigit())


def collect(target):
    url = target["url"]
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".").lower()
    if (parts.scheme != "https" or not host or parts.username is not None
            or host in {"localhost", "metadata.google.internal"} or host.endswith(".localhost")):
        raise ValueError("인증정보 없는 외부 HTTPS 주소를 지정하세요.")
    with das_common(url, down_path=str(ROOT / "crawled"), headless=True, removefile=False) as bot:
        bot.wait_for_page_load(timeout=TIMEOUT)
        return bot.find_element("css selector", "body", timeout=TIMEOUT).text


def main():
    config = json.loads((ROOT / "url/config.json").read_text(encoding="utf-8-sig"))
    folder = ROOT / "crawled"
    folder.mkdir(exist_ok=True)
    failures = 0
    for index, target in enumerate(config["targets"], 1):
        temp = None
        try:
            name = target["name"]
            if not name.isidentifier() or unsafe_name(name):
                raise ValueError("잘못된 파일명")
            text = collect(target)
            with NamedTemporaryFile("w", encoding="utf-8", dir=folder, delete=False) as stream:
                temp = Path(stream.name)
                stream.write(text)
            os.replace(temp, folder / (name + ".txt"))
            print(f"{name} 검증 입수 완료")
        except (KeyError, TypeError, ValueError, AttributeError, OSError, WebDriverException) as exc:
            failures += 1
            logging.error("%d번째 대상 검증 입수 실패: %s", index, type(exc).__name__)
        finally:
            if temp:
                temp.unlink(missing_ok=True)
    return int(bool(failures))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(f"config.json 확인 필요: {type(exc).__name__}") from None
