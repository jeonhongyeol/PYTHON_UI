# 검증 결과

## 판정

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
