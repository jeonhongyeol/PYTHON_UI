"""Bounds for the offline assistant. These checks do not call the network."""
import ipaddress
import os
import re
import unicodedata
from urllib.parse import urlsplit

SECRET = re.compile(
    r"authorization|cookie|token|secret|password|api.?key|service.?key|bearer\s", re.I)
NAME = re.compile(r"[^\W\d]\w{0,40}\Z")
ROWS = re.compile(r"[A-Za-z_]\w{0,40}(?:\.[A-Za-z_]\w{0,40}){0,6}\Z")


def folded(value):
    return unicodedata.normalize("NFKC", str(value)).casefold()


def contains_secret(value):
    return bool(SECRET.search(folded(value)))


def public_https(url):
    """Allow agency HTTPS endpoints, including private networks, but not local metadata."""
    if not isinstance(url, str) or not 12 <= len(url) <= 500:
        raise ValueError("API 주소를 확인하세요.")
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".").lower()
    if (parts.scheme != "https" or not host or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment
            or re.search(r"[\s\\]", url) or host in {"localhost", "metadata.google.internal"}
            or host.endswith(".localhost")):
        raise ValueError("인증정보와 쿼리 문자열을 제외한 HTTPS 주소만 입력하세요.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip and (ip.is_loopback or ip.is_link_local or ip.is_multicast
               or ip.is_unspecified or ip.is_reserved):
        raise ValueError("로컬 주소와 링크-로컬 메타데이터 주소는 사용할 수 없습니다.")
    return url


def json_value(value, depth=0):
    if depth > 4:
        raise ValueError("파라미터 구조는 4단계까지만 허용합니다.")
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int) and abs(value) <= 10**12:
        return value
    if isinstance(value, float):
        if value != value or abs(value) == float("inf"):
            raise ValueError("파라미터가 올바른 숫자가 아닙니다.")
        return value
    if isinstance(value, str):
        if len(value) > 500 or "\x00" in value or contains_secret(value):
            raise ValueError("파라미터 값을 확인하세요. 인증정보는 넣을 수 없습니다.")
        return value
    if isinstance(value, list):
        if len(value) > 30:
            raise ValueError("목록 파라미터가 너무 깁니다.")
        return [json_value(item, depth + 1) for item in value]
    if isinstance(value, dict):
        if len(value) > 30:
            raise ValueError("파라미터 항목이 너무 많습니다.")
        clean = {}
        for key, item in value.items():
            if (not isinstance(key, str) or not NAME.fullmatch(key) or key.startswith("_")
                    or contains_secret(key)):
                raise ValueError("파라미터 이름은 문자로 시작하고 인증정보 이름을 사용할 수 없습니다.")
            clean[key] = json_value(item, depth + 1)
        return clean
    raise ValueError("파라미터는 문자, 숫자, 목록, 객체만 사용할 수 있습니다.")


def exclusive_write(path, content):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.write(fd, content.encode("utf-8"))
    finally:
        os.close(fd)
