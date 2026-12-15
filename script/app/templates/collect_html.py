"""기관별 공개 HTML 입수. JSON API가 아니면 이 파일을 사용합니다."""
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
TIMEOUT = 20
ATTEMPTS = 2


def unsafe_name(name):
    stem = name.casefold().split(".", 1)[0]
    return stem in {"con", "prn", "aux", "nul"} or (
        len(stem) == 4 and stem[:3] in {"com", "lpt"} and stem[3:].isdigit())


def collect(target, common):
    url = target["url"]
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".").lower()
    if (parts.scheme != "https" or not host or parts.username is not None
            or host in {"localhost", "metadata.google.internal"} or host.endswith(".localhost")):
        raise ValueError("인증정보 없는 외부 HTTPS 주소를 지정하세요.")
    params = {**common, **target.get("params", {})}
    for attempt in range(ATTEMPTS):
        try:
            response = requests.get(url, params=params, timeout=TIMEOUT, allow_redirects=False)
            if response.status_code in (301, 302, 303, 307, 308):
                raise ValueError("리다이렉트는 따라가지 않습니다.")
            response.raise_for_status()
            if len(response.content) > 5_000_000:
                raise ValueError("응답이 5 MB를 초과합니다.")
            kind = response.headers.get("content-type", "")
            if "json" in kind:
                raise ValueError("JSON 응답입니다. requests API 입수 코드를 사용하세요.")
            return BeautifulSoup(response.content, "html.parser").get_text("\n", strip=True)
        except (requests.Timeout, requests.ConnectionError):
            if attempt + 1 >= ATTEMPTS:
                raise


def main():
    import json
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
            text = collect(target, config.get("common_params", {}))
            with NamedTemporaryFile("w", encoding="utf-8", dir=folder, delete=False) as stream:
                temp = Path(stream.name)
                stream.write(text)
            os.replace(temp, folder / (name + ".txt"))
            print(f"{name} 입수 완료")
        except (KeyError, TypeError, ValueError, AttributeError, OSError, requests.RequestException) as exc:
            failures += 1
            logging.error("%d번째 대상 입수 실패: %s", index, type(exc).__name__)
        finally:
            if temp:
                temp.unlink(missing_ok=True)
    return int(bool(failures))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(f"config.json 확인 필요: {type(exc).__name__}") from None
