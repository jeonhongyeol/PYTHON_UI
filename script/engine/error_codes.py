"""Stable PyNote application error numbers (not HTTP status codes)."""
import json
import re
import traceback

ERRORS = {
    600: ("AI 출력 한도", "질문 범위와 분할 생성 상태를 확인하세요."),
    601: ("AI 입력 컨텍스트 부족", "참고 코드 범위를 줄이거나 모델 컨텍스트 설정을 확인하세요."),
    602: ("AI 답변 병합 실패", "수정 대상과 답변 연결 지점을 확인하세요."),
    603: ("코드 문법 또는 구조 오류", "표시된 행의 코드 및 들여쓰기를 확인하세요."),
    604: ("원본 변경 또는 수정 범위 불일치", "현재 파일을 동기화하고 다시 선택하세요."),
    605: ("메모리 또는 자원 보호", "사용 가능한 RAM과 모델 설정을 확인하세요."),
    606: ("AI 모델 또는 연결 오류", "로컬 모델 설치 및 실행 상태를 확인하세요."),
    607: ("요청 또는 표본 형식 오류", "입력 형식과 지정 범위를 확인하세요."),
    608: ("작업 중단", "취소 또는 중단 상태를 확인하세요."),
    609: ("파일 또는 폴더 오류", "경로와 접근 권한을 확인하세요."),
    610: ("다른 작업 실행 중", "진행 중인 작업을 종료하세요."),
    611: ("AI 수정안 형식 오류", "수정안 JSON 및 변경 범위를 확인하세요."),
    612: ("Python 모듈 또는 패키지 확인", "현재 Python 환경과 프로젝트 import 경로를 확인하세요."),
    613: ("Python 실행 오류", "실행 콘솔의 Traceback과 종료 코드를 확인하세요."),
    699: ("예상하지 못한 내부 오류", "오류 정보 복사로 발생 위치와 예외 종류를 전달하세요."),
}

def error_info(exc, action=""):
    name = type(exc).__name__
    message = str(exc)
    code = 699
    if name == "ResponseLimitError":
        code = 602 if getattr(exc, "continuation_failed", False) else 600
    elif name == "InputContextError":
        code = 601
    elif re.search(r"CPU 긴급 보호|CPU 고부하|CPU 사용량이 계속 높아|Windows 커밋 여유 부족|메모리|RAM|자원 보호|자원 부족", message, re.I):
        code = 605
    elif re.search(r"중지|취소|작업이 중단", message):
        code = 608
    elif re.search(r"다른 AI 작업|작업이 진행 중|학습 중", message):
        code = 610
    elif re.search(r"디스크 원본|원문이 바뀌|원문이 변경|선택 위치|수정 범위|선택 범위|원본.*불일치", message):
        code = 604
    elif re.search(r"병합|이어쓰기|연결 지점", message):
        code = 602
    elif isinstance(exc, json.JSONDecodeError):
        code = 607
    elif isinstance(exc, SyntaxError):
        code = 603
    elif re.search(r"수정안.*JSON|변경 형식|changes.*형식|JSON.*수정안", message):
        code = 611
    elif re.search(r"모델.*(?:설치|로딩|연결)|AI 통신|Ollama|llama-server", message, re.I):
        code = 606
    elif isinstance(exc, OSError):
        code = 609
    elif isinstance(exc, (ValueError, RecursionError)):
        code = 607
    title, hint = ERRORS[code]
    if code == 605:
        if "CPU 사용량이 계속 높아" in message:
            title = "CPU 사용량이 높아 실행 보류"
            hint = "작업 관리자에서 CPU 사용량이 높은 프로그램을 확인하고 부하가 내려간 뒤 질문을 다시 보내세요."
        elif "CPU 긴급 보호" in message or "CPU 고부하" in message:
            title = "시스템 CPU 보호로 AI 중단"
            hint = ("입력 형식 검사와 별개의 보호 동작입니다. CPU 부하가 내려간 뒤 다시 보내세요. "
                    "같은 모델은 다음 시작 시 스레드를 최대 2개로 줄입니다. 반복되면 성능 설정에서 스레드를 1개로 조정하세요.")
        elif "커밋 여유 부족" in message:
            title = "Windows 커밋 메모리 부족"
            hint = "작업 관리자 → 성능 → 메모리에서 커밋됨을 확인하세요. 메모리를 많이 쓰는 프로그램을 닫고 여유가 생기면 다시 보내세요."
        elif "앱 메모리 한도" in message:
            title = "앱 메모리 한도 도달"
            hint = "성능 설정에서 컨텍스트를 4096으로 줄이거나 더 작은 모델을 선택하세요."
    frames = traceback.extract_tb(exc.__traceback__)
    location = ""
    if frames:
        frame = frames[-1]
        # Do not expose absolute paths or source lines.
        location = frame.filename.replace("\\", "/").rsplit("/", 1)[-1] + ":" + str(frame.lineno) + " " + frame.name
    return {"code": code, "title": title, "hint": hint, "action": str(action)[:60],
            "exception": name, "location": location}
