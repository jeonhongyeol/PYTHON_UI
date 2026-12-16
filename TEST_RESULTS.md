# 검증 결과

## PyCharm 실행 결과 기반 수정

Chrome 통합 포함 176건 통과, 실패·생략 0건, 31.959초. Windows 경로와 라이브러리 호출이 있는 Traceback, 일반 출력과 기대값, 범위 불일치, 원본 충돌, BOM·CRLF 보존을 검사했다. Chrome에서 문법 오류 입력 후 수정안을 편집기에 적용하고 명시적으로 저장하기 전까지 원본 유지 여부를 확인했다. 모델 응답은 모의 데이터이며 Windows PyCharm 실기 검증은 수행하지 않았다.

## 개발 전용 기본 모드

Chrome 통합 포함 169건 통과, 실패·생략 0건, 31.343초. 별도로 Linux에서 python -S와 최소 패키지 경로로 Workspace 진단, 월별 소스 생성, 함수 변경을 확인했다. pandas, requests, openpyxl, Selenium, PySide6는 불러오지 않았다. 전체 테스트는 기존 기능 확인을 위해 전체 의존성 환경에서 실행했다. Windows 실기 검증은 남아 있다.

## 반응성 개선 및 월별 수집

Chrome 옵션 포함 165건 통과, 실패·생략 0건, 30.341초. 월별 채팅 규칙, GET 월 변경과 연도 경계, 숫자형 POST, 기존 파일 보존, 반복 응답 차단, 기간 오류, CPU 대기와 메모리 판단, 작업 종료 시 해제, 파일 해시 재사용을 확인했다. 실제 Chrome으로 월별 생성 화면도 확인했다. API 응답과 자원 압박은 모의 환경으로 검사했다.

별도 Linux 프로세스에서 이전 커밋 0276204의 export 함수와 변경된 함수를 비교했다. pandas DataFrame 2만 행, 10개 정수 열, 열마다 0부터 19999까지의 값으로 Excel 파일을 각각 한 번 저장했다. 저장 직후 resource.getrusage의 ru_maxrss를 측정하고 openpyxl로 다시 읽어 전체 숫자 합계가 1,999,900,000인지 확인했다.

|Excel 저장|프로세스 최대 RSS|저장 시간|
|---|---:|---:|
|변경 전|141.44 MiB|1.75초|
|변경 후|66.53 MiB|0.83초|

이 비교는 합성 표본 단일 측정이며 사용자 PC의 Windows, 모델 추론, 전체 앱 메모리 또는 실무 응답 시간을 나타내지 않는다.

## 역할 자동 분담

Chrome 통합 검사 포함 156건 통과, 실패·오류·생략 0건, 28.397초. Python 컴파일, 웹 JavaScript 구문 검사와 관련 파일 6개의 Ruff 검사 통과.

- 역할 분담 테스트 10건에서 단계 순서와 전달 자료, 실패 진단과 재작성, 함수 수정, 분석, 단일 모델 대체, 규칙 우선, 프로세스 종료 대기, 취소, 주석 전용 변경, 한국어 번역을 확인했다.
- Chromium에서 채팅 요청부터 담당 모델과 코드 표시까지 확인했다. 모델 응답과 프로세스 교체는 모의 객체로 검사했다.
- 추가 배포본의 크기와 SHA256을 공식 저장소 메타데이터와 대조했다. 실제 Windows 설치, 세 GGUF를 사용한 추론 속도·정확도·최대 RAM은 미검증이다.

## Phi-4-mini 변경 후

Chrome 옵션을 포함해 146건 통과, 실패·오류·생략 0건, 28.641초. bartowski 파일과 설치기 메타데이터 대조 및 Ollama 채팅·수정 요청 검사를 추가했다. 공식 배포 메타데이터와 GGUF 헤더에서 phi3 아키텍처를 확인했다. 전체 파일 다운로드 및 실측은 수행하지 않았다. Ollama는 앱과 독립된 프로세스다.

## 변경 전 판정

Linux 개발 환경에서 Python unittest **144건 통과, 오류 0, 실패 0, 생략 0**. 실행 시간 27.896초. Windows 제품 환경의 실측값과는 구분한다.

|검사|결과|
|---|---|
|착수 시 공통 함수 반영본|121건 중 119 통과, Chrome 옵션 검사 2건 생략|
|Chrome 옵션 활성화 첫 시도|테스트 브라우저가 로컬 파일에서 #email, #title을 찾지 못해 2건 실패. 내장 HTML도 동일|
|로컬 HTTP 테스트 표본|기존 HTML을 127.0.0.1의 임시 포트에서만 제공했다. 기존 입력·검증·선택·스크린샷과 잘못된 이메일 거부 테스트 통과. 제품의 기본 파일 처리 방식은 변경하지 않음|
|브라우저 업무 코드 검사|학습 통계와 미리보기의 중복 DOM ID를 분리했다. 예제 작성, 가격 결과 표시, 함수 선택, 변수명 변경 diff 화면 통과|
|업무 모듈|등록 ID 200개와 함수 200개의 일치 확인. 테스트 호출 기록에서 누락 0개. 테스트 메서드 한 개가 여러 ID를 검사함|
|생성 코드|합성 입력과 모의 HTTP 응답에서 미리보기와 생성 코드 결과·통계 일치. 실제 업무 API 접속 없음|
|기존 파일 변경|5천 행 CRLF 사본과 복원, 다른 원본 거절, 모의 모델 응답 재시도와 다른 문장 삽입 거절 확인|
|로컬 검색|사례 중복·삭제·민감값 거부, 한글 검색에서 프로젝트 함수 연결, 원본 변경 시 발췌 제외 확인|
|모델|미설치 오류와 모의 API의 토큰 예산·응답 처리 확인. 실제 모델 다운로드·추론 없음|
|정적 검사|Python compileall, node --check web/app.js, 신규 및 수정 파일 15개 Ruff 검사 통과|

## 재현

Python 3.12 환경에서 requirements.txt를 설치한 뒤 저장소 루트에서 실행한다. Chrome 검사에는 브라우저와 호환되는 ChromeDriver가 필요하다. 기본 실행 시 선택 검사 3개는 생략된다.

~~~bat
set QT_QPA_PLATFORM=offscreen
set TEST_CHROME=1
set TEST_HTTP_FIXTURE=1
set SE_OFFLINE=true
set PATH=%CD%\.venv\Scripts;%PATH%
.venv\Scripts\python.exe -m unittest discover -s tests
~~~

Windows의 기본 파일 URL 동작을 검증할 때는 TEST_HTTP_FIXTURE를 비우고 별도로 실행한다. 실패 행 격리 검사의 의도된 missing 오류 로그는 최종 unittest 실패와 구분한다.

## 검증하지 않은 항목

Windows 최초 설치와 재실행, 실제 GGUF 추론 정확도·속도, 8 GiB 목표 달성, 사용자의 실제 크롤러 100개 이상에 대한 회귀 검사, 모든 모듈 각각의 정상·경계·오류 3종은 확인하지 않았다. 실사용 전에 사본에서 확인해야 한다.

## 긴 질문과 코드 수정

Linux에서 TEST_HTTP_FIXTURE=1 TEST_CHROME=1 설정으로 unittest 183개 통과(31.290초). Chrome에서 한글 160만 자와 끝 표시를 전송하고 서버가 모델 처리 직전에 받은 원문과 비교했다. 분할·취합은 모의 모델로 한글, 이모지, CRLF, 누락·중복·순서 오류, 5천 줄 이상 코드 수정, 범위 충돌, 채팅 코드 블록과 긴 로그를 검사했다. 실제 모델 추론 품질이나 Windows 메모리는 측정하지 않았다. JavaScript 구문 검사 및 Python compileall 통과.

## 날짜별 Markdown 대화 기록

Linux에서 TEST_HTTP_FIXTURE=1 TEST_CHROME=1 전체 unittest 186개 통과(34.135초). 날짜별 추가 저장, 키워드 및 날짜 검색, 프로젝트 분리, CRLF·한글·이모지·백틱 보존, 손상 기록 제외, 민감정보 및 콘솔 제외, Workspace 재생성 후 모의 모델 후속 질문, 현재 소스 우선, Chrome에서 기록 선택·해제를 검사했다. 실제 모델과 Windows는 미검증이다.

## SQLite 대화 기록과 수정 사례 검색

Linux에서 TEST_HTTP_FIXTURE=1 TEST_CHROME=1 전체 unittest 190개 통과(36.311초). 기존 Markdown 무결성 확인과 중복 없는 이전, 분류별 검색, 페이지 이동, 검색 대체 경로, 오류 기록과 상태 변경 이력, 모의 모델에 성공 코드와 실패 메모만 전달하는 동작, Chrome에서 메모 저장 및 대화 선택을 검사했다. JavaScript 구문 검사와 Python compileall도 통과했다.

합성 데이터 10,000건(50개 기관, 한 줄 코드, KeyError 100건)을 사용했다. Journal.search에서 첫 12건을 조회하는 21회 중앙값은 KeyError 0.81ms, 월별 6.44ms, 기상자료 6.87ms였다. 모델 추론, 네트워크, UI 렌더링과 Windows 측정은 포함하지 않았다. 장문 실데이터 속도 또는 모델 정확도 향상을 보장하는 결과가 아니다.

## 기존 파일 최소 수정

Linux에서 TEST_HTTP_FIXTURE=1 TEST_CHROME=1 전체 unittest 195개 통과(37.156초). UTF-8, BOM, CP949, 혼합 개행, 탭, 빈 줄, 후행 공백, 마지막 개행 유무, 메서드와 문자열 변경을 검사했다. 기존 PyCharm 결과 검사도 원래 두 줄 함수의 서식을 요구하도록 변경했다.

별도 임시 Git 저장소에서 1,008줄의 UTF-8 BOM 혼합 개행 파일을 열고 모의 모델이 한 줄로 반환한 함수를 반영해 저장했다. git diff --numstat 결과는 1줄 삭제와 1줄 추가였고 git diff -U0에서 1006번째 줄만 표시됐다. 변경할 문자열 외 모든 바이트가 일치했다. Windows와 실제 모델은 미검증이다.

## Windows Anaconda 대상 Python 3.14.3

- Linux x64 CPython 3.14.3, SQLite 3.50.4에서 TEST_HTTP_FIXTURE=1 TEST_CHROME=1로 전체 unittest 198개 통과(36.403초). Python 3.14 템플릿 문자열 편집 및 정적 검사, 배치 파일 선택 순서와 버전 검사 포함.
- 첫 실행에서 표준 라이브러리만 사용하는 --scan-only 테스트가 bs4 import로 실패했다. HTML 모듈의 import 시점 수정 후 python -S 색인을 포함해 재검사했다.
- requirements-dev.txt만 설치한 별도 CPython 3.14.3 환경과 전체 의존성 환경에서 script/windows_check.py --smoke 통과. 임시 파일 CRLF 보존, SQLite FTS5, 한글 HTML, psutil, Ruff py314를 확인했다.
- uv pip compile로 Python 3.14.3, x86_64-pc-windows-msvc, --only-binary :all: 조건에서 두 requirements와 PyInstaller 6.22.3의 패키지 44개를 해석했다. Windows Anaconda의 실제 배치 실행과 EXE 빌드, 실모델 추론은 미검증이다.

## 웹 화면과 수동 Gemma 모델

Linux x64 CPython 3.14.3에서 TEST_HTTP_FIXTURE=1 TEST_CHROME=1로 전체 unittest 205개 통과(37.456초). Chrome으로 CP949 TXT 입력과 JSON 출력, 자동완성 선택, 주석 전환·목록 표시를 검사했다. 옵션 순서·중복·빈 값, HTML 구간 변경, 표본 기반 Python 수정안, SQL 기본 생성, Gemma 요청 종료 시 설정 복구 및 메모리 부족 시 실행 보류를 확인했다. GGUF 헤더와 모델 HTTP 응답은 시험용 데이터로 대체했다. Windows 실제 모델 추론 속도와 메모리는 미측정이다.

옵션 1,000개를 JSON으로 변환하고 임시 SQLite에 기록하는 서버 요청을 11회 실행했다. 중앙값은 경과 시간 22.25ms, CPU 시간 21.02ms였다. 요청 직후 측정한 프로세스 RSS 중 최댓값은 34.69MiB로 시작 대비 2.84MiB 증가했다. 순간 피크와 브라우저 렌더링, 모델 추론은 포함하지 않았다.

## Windows 자동 설치와 복구 경로

- Linux CPython 3.14.3 환경에서 편집기 패키지가 없는 별도 환경에 의존성을 설치했다. 임시 복사본에서 bs4를 제거한 뒤 오프라인 캐시 복구와 자체 진단에 성공했다.
- 임시 배포본에서 기본 포트를 점유한 채 오프라인으로 실행했다. 대체 포트에서 HTML과 상태 API, 모델 누락 경고를 확인했다. CursorKit 폴더가 없을 때 발생하던 상태 API 오류를 수정하고 동일 조건으로 재검증했다.
- Python 설치 파일과 Windows CPU용 llama.cpp ZIP을 내려받아 SHA-256을 대조했다. 기본 GGUF 세 개는 원격 메타데이터를 확인했다. 다운로드 중단, 잘못된 해시, 추론 재시도는 모의 응답으로 확인했다.
- Windows 배치와 Anaconda 실제 설치, 대용량 모델 전체 다운로드 및 실기기 추론은 미검증이다.
- Chrome 및 로컬 HTTP 테스트를 포함한 전체 217개 통과 (37.694초). node --check web/app.js 및 git diff --cached --check 통과.

## 로컬 경로 선택과 패키지 재사용

- Linux CPython 3.14.3, Chrome 및 HTTP 통합 검사 포함 221개 통과 (38.057초).
- 한글·공백 경로의 임시 가상환경에 psutil만 준비했다. pip가 없는 상태에서 캐시로 나머지 4개만 앱 전용 폴더에 추가하고 자체 진단 통과, 기존 환경의 psutil 유지 및 pip 미설치를 확인했다.
- 한글 CP949 로그 파일을 Chrome에서 첨부하고 문법 수정안 생성, 적용, 저장 전후 원본 상태를 확인했다. 실물 Windows 콘솔과 실제 모델 추론은 미검증이다.

## 자원 보호
Chrome 통합 포함 224개 통과 (38.695초). 16 GiB 중 63% 사용을 가정한 모델 진입 조건과 순간·지속 CPU 부하를 모의 검사했다. 실제 Windows i7-8700과 PyCharm 동시 구동은 미측정이다.

## Python 3.13.5 호환성
Linux CPython 3.13.5에서 Chrome과 로컬 HTTP 서버를 포함한 225개 중 224개 통과, 3.14 전용 문법 1개 제외. 별도 가상환경에서 기존 psutil 재사용과 캐시 설치 후 자체 진단 통과. 3.14.3에서도 자체 진단과 전용 문법 테스트 통과. Windows Anaconda 실기기 미검증.

## 전체 코드 검색과 삭제 동기화
Linux CPython 3.13.5, Chrome, 로컬 HTTP 통합 검사 포함 274개 중 273개 통과, 3.14 전용 문법 1개 제외. 새 검사에서 CP949 SQL 파일, 100줄 이후 결과, 96KB 초과 Python 읽기, 폴더별 SQLite 정리, 삭제된 파일의 열린 탭 정리, 재생성 및 미저장 초안 보존을 확인했다. 별도 임시 프로젝트에서 4,001개 폴더를 만든 뒤 마지막 파일 추가와 삭제 반영을 확인했다. Windows 실기기 미검증.

## 선택 코드의 로컬 관련 파일
Linux Python 3.13.5에서 Chrome 포함 277개 중 276개 통과, 3.14 전용 1개 제외. CSV 표본에 원래 행 번호를 추가한 뒤 참조·병합·색인 테스트 24개 재통과. 모의 모델에 전달된 설명 및 수정 요청에서 상대 경로, CP949, URL, 선행 변수 정의, 로컬 함수, 인증키 열 제외, 파일 변경·삭제 및 자동 참고 해제를 확인했다. 실기기 모델의 답변 정확도는 미검증이다.
