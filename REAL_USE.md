# PyNote 실사용 버전 (오프라인)

## 목적

외부 인터넷 없이, 코드가 PC 밖으로 나가지 않게, Python 입수·파싱·검증 코드를 **작성·수정·설명·오류 분석**하는 로컬 도우미입니다. GGUF 모델은 선택 사항이며, 기본 답변은 규칙 엔진과 프로젝트 색인으로 동작합니다.

## 200MB 이하 (프로그램 본체)

- **포함**: `script/`, `web/` (표준 라이브러리 + PySide6 선택 빌드)
- **제외**: `Model/` GGUF, 사용자 `D:\das` 코드, 색인 DB
- 상단 **점검** 또는 `/api/diagnose`에서 실제 MB를 확인합니다.
- 모델 파일은 `Model/`에만 두고, 실행 중 상주시키지 않습니다.

## 네트워크

- 페이지와 API는 `127.0.0.1`만 엽니다.
- 모델 받기는 사용자가 **모델** 화면에서 명시적으로 시작할 때만 Hugging Face HTTPS를 사용합니다.
- `PYNOTE_AUTO_DOWNLOAD=0`이 기본입니다.

## 챗봇·코드 도우미

| 질문 유형 | 동작 |
|-----------|------|
| 함수·파일 위치 | 폴더 **학습** 후 색인 검색 |
| 코드 설명 | 연 파일 + “설명” 질문 → 크롤링 호출 순서 요약 |
| 수집 방법 | requests → HTML 파싱 → das_common 순으로 안내. 그 밖 개발은 다루지 않음 |
| 조회·삭제 SQL | `users에서 name이 홍길동인 행 조회`, `orders에서 id가 3인 행 삭제`. WHERE 없는 DELETE, JOIN, UPDATE는 만들지 않음 |
| Traceback 붙여넣기 | 줄 번호·주변 코드·예외 유형 힌트 |
| 수정 요청 | diff 제안 → **적용** 시 디스크 저장 |
| 문법 오류 | 진단 + 가능 시 자동 수정안 |

## 자체 모듈 (유지보수)

- `script/app/runtime.py` — 시작 점검, 용량, 경로, 웹 파일
- `script/app/error_lab.py` — traceback·문법·설명 (실행 없음)
- `script/app/sql_coach.py` — 조회 SELECT, 조건 DELETE 작성 (실행 없음)
- `script/app/project.py` — 색인·파일 I/O
- `script/app/assistant.py` — 대화·자동완성
- `web/app.js` — 편집기·채팅·단축키

규칙을 바꿀 때는 위 파일만 수정하면 됩니다. 외부 API 키는 없습니다.

## Windows 실사용 절차

1. `D:\das\PYTHON_AI`에 복사 후 `start_windows.bat`
2. **점검**으로 오프라인·용량 확인
3. **학습**으로 `D:\das` 색인 (JSON/CSV는 필요할 때만)
4. 디렉터리에서 `.py` 열기 → 편집·저장
5. 채팅에 `@파일` 또는 Traceback 질문

## 예외 처리

- API 오류는 JSON `error`로 반환, 화면 토스트 표시
- 학습 중에는 수정 API 차단
- 96KB 초과 파일은 미리보기만, 저장 차단
- 잘못된 경로·링크·`Model` 폴더 접근 거부