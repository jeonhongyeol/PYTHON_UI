# 개발 진행

기준일: 2026-12-17. 요구사항은 main의 `b7c1a30`에 있는 `DEVELOPMENT_TASKS.md`다. 작업 브랜치에는 그 커밋이 없어서 같은 파일을 가져왔다. 문서의 “미완료”보다 현재 소스가 우선이다.

파싱 결과는 CSV까지다. ETL 적재는 이후 단계다. 메인은 편집기와 채팅이고, 자동 코드는 모델을 올리지 않는다.

## 단계

|단계|상태|현재 소스|
|---|---|---|
|Phase 0 기존 안정화|부분 검증|`tests.test_nocode` 112건과 `node --check web/app.js` 통과. 전체 unittest는 423건 중 실패 36, 오류 30, 건너뜀 5다. 같은 크기 덮어쓰기의 해시 무효화는 시각을 직접 바꿔 확인했다.|
|Phase 1 HTML|부분 검증|옵션 짧은 코드, 후보 종류·개수, 빈 표 건너뛰기, value만 선택, 여러 줄 머리글, `data-*` 후보 설명, 단순 표의 `pandas.read_html`, 후보의 `name`과 예상 행 수, 복수 select의 id/name, 헤더 없는 표의 `column_1` 안내, 링크 href와 이미지 src, 빈 셀 안내, thead/tbody 구분, 중첩 표 분리, 미리보기 200행, 표본 2MB와 생성 코드의 구분, CSV 수식 문자의 값 유지, 하위 CSS 지정 열은 검증 완료. 브라우저 클릭은 남아 있다.|
|Phase 2 JSON|부분 검증|점 있는 키, `json_normalize`, 빈 배열, 혼합 타입, 선행 0 문자열, 배열 인덱스 경로, 미리보기 200행, 표본 2MB와 생성 코드의 구분, 생성 CSV와 OpenAPI 응답 CSV의 수식 문자, 사용자가 고른 열 순서, 완전한 레코드의 건수·경로 범위 안내는 검증 완료. 브라우저에서 경로를 고르는 동작은 남아 있다.|
|Phase 3 PY|부분 검증|학습된 `requests.get`의 `timeout`은 생성 코드에 들어가고, 결과는 `learning.applied=learned`와 `PY/sample.py:12` 근거를 남긴다. 학습된 requests 인자는 `params`, `json`, `data`, `timeout`, `stream`만 사용한다. 인증값이 없는 학습 본문이 `requests` 오류를 잡으면 생성 코드도 그 예외를 다시 발생시킨다. 처리 본문, 함수 구조, 변수명, 날짜 처리, 저장 방식, 전체 흐름, 헤더·쿠키·주소 값은 복사하지 않는다. JSON 입수는 모의 응답의 상태와 JSON만 읽는다. HTML 입수는 저장된 `input.html`이 기본이고, requests 응답은 선택할 때만 만든다. 조회 기간 반복은 월별 수집 설정에 있다. 이 환경에는 `/das` 학습 원본과 사용자 PC의 학습 DB가 없다.|
|Phase 4 VALID|부분 검증|프로젝트 루트의 `VALID/das_common.py`가 있으면 그 정의를 쓰고, 없으면 `script/das_common.py`를 썼다고 알린다. `file_save`는 `file_nm`과 `down_path`만 받는다. 가공 CSV는 `dtype=str`, `keep_default_na=False`로 읽고 `write_csv`로 쓴다. 붙여넣은 버튼은 id, class, name, CSS, XPath 후보를 Chrome 없이 제안한다. 단계 오류가 나도 `with`가 공통 객체를 종료한다. 필수 인자가 없으면 생성을 보류하고 `webdriver.Chrome` 호출은 만들지 않는다. 학습 호출의 인자 이름이 정의와 다르면 추천하지 않는다. selenium을 직접 import한 학습 코드는 추천하지 않고, 남는 import는 `das_common`뿐이다. 생성자 인자가 정의와 다르면 추천하지 않는다. 학습 호출 순서는 원문 그대로다.|
|Phase 5 pandas·날짜|부분 검증|숫자, 중복, 정렬, 빈 값, 날짜, 파일명, 업무 기준일과 실행일, 기준일의 어제·전월 말일·당월 말일·전년 같은 날, 기준월의 조회 시작일과 종료일, 그 기간의 하루씩 파일명, 기준월부터 다음 달까지의 월별 파일명, `YYYYMM` 파일명, 슬래시 없는 `YYYY/MM/DD` 파일명, 고른 열의 앞뒤 공백, 글자 바꾸기, 한 글자 나누기, 달력에 없는 날짜와 그 안내를 테스트했다. 문자열 가공은 추가 가공 안에 있다. 임의 groupby 집계는 기본 화면에 없다. 열 합계는 빼 두었다.|
|Phase 6 유사 추천|부분 검증|역할별 추천과 고유값 제외를 테스트했다. 같은 역할의 학습 자료가 공통 레시피보다 앞이다. 기관 이름은 근거에 있을 때만 우선한다.|
|Phase 7 조립|부분 검증|PY/VALID 분리, Diff 확인 뒤 병합, `compile`을 테스트했다. 문법 오류가 있는 원본과 같은 이름 함수는 바꾸지 않는다. 미리보기는 200행이고 가공과 CSV는 전달된 전체 표본을 쓴다. 생성 `transform`이 실행된 경우에만 미리보기와 비교한다. 반복된 import는 한 번만 남는다. 정의되지 않은 이름은 쓰지 않는다. 함수 이름이 겹치면 조립을 거절한다. 쓰지 않는 패키지는 불러오지 않는다. 호출은 정의 뒤에 둔다. 함수 본문은 네 칸 들여쓰기이고, 없는 블록은 만들지 않는다. 호출은 필수 인자를 포함하고, 정의에 없는 인자는 만들지 않는다. PY와 VALID 역할은 섞지 않고, 없는 역할은 만들지 않는다. 마지막에 compile하고, 실패하면 코드를 만들지 않는다.|
|Phase 8 IDE|부분 검증|편집 뒤 문법 검사는 확정 오류와 경고를 구분한다. 프로젝트 검사는 깨진 Python·JSON만 확정 오류로 모으고, 정의되지 않은 이름과 텍스트 파일은 오류로 만들지 않는다. 선택적 import에는 경고를 만들지 않고, Windows 전용 모듈은 경고로만 알린다. 정적 분석은 실행 성공을 말하지 않는다. 같은 파일이 이미 실행 중이거나 AI 작업 중이면 새 실행을 시작하지 않는다. 파이프 읽기 실패와 잘린 출력은 구분하고, 빈 조각은 출력에 더하지 않는다. 새로고침은 실제 실행만 복구하고, 실행이 없으면 출력과 종료 코드를 만들지 않는다. 서버를 닫을 때는 PyNote가 시작한 실행과 그 자식만 끝내고, 실행이 없으면 프로세스를 끝내지 않는다. 실패한 실행만 종료 코드와 오류코드 613을 함께 보여 주고, 실행이 없거나 정상 종료면 613을 만들지 않는다. Traceback의 프로젝트 파일과 행만 눌러 이동하고, Traceback이 없으면 위치를 만들지 않는다. 실행 로그 질문은 실제 출력만 연결하고, 출력이 없으면 질문 글을 만들지 않는다. 업무 코드 생성은 서버에서 생성 코드를 실행하지 않는다. PY는 VALID 계약 검사로 막지 않고, 프로젝트 안의 `das_common.py`만 읽는다. 편집기 적용은 Python 파일의 Diff 확인을 거친다. 인터프리터 버전과 pandas·requests·beautifulsoup4·lxml 버전은 METADATA만 읽고, 패키지를 import하거나 설치하지 않는다. 실행에 쓰는 Python은 현재 인터프리터와 프로젝트 `.venv`/`venv` 안에서만 고른다. 헤드리스 Chrome이 로컬 페이지의 인터프리터 선택, GGUF 안내, 미리보기를 열었다.|
|Phase 9 AI|부분 검증|설명만 요청한 질문은 수정안을 만들지 않는다. 수정 요청이 함께 있으면 수정안을 만든다. 로컬 GGUF 측정은 `memory_manager.PeakRss`와 `pressure_reason`을 쓰고, 여유 RAM 또는 Windows 커밋이 512MiB 이하면 모델을 시작하지 않는다. 병합 검증이 실패하면 받은 수정 코드와 당시 원문을 복사할 수 있고 자동 적용하지 않는다. 600·601·602·604·605·606, 입력 분할, 출력 병합, 코드 병합은 Mock과 가상 모델 응답으로 확인했다. 노코드 생성은 모델을 시작하지 않는다. 로컬 GGUF는 사용자 PC의 `script/local_gguf_check.py`에서만 실행한다.|
|Phase 10 통합|부분 검증|헤드리스 Chrome으로 로컬 화면을 열었다. 전체 unittest는 이 환경에서 PySide6 부재, 여유 메모리 측정 실패, 색인 전 파일 열기 거절로 남아 있다. Windows 실기와 실제 기관 화면은 남아 있다.|

## 검증 완료

- 옵션 코드는 `value`만 고르면 그 열만 CSV와 `collect`에 남는다.
- 머리글이 여러 줄이면 마지막 머리글을 열 이름으로 쓰고, 데이터 사이의 머리글 행은 빼며 그 사실을 알린다. 생성 `collect`도 같은 행을 낸다.
- 키 `item.name`은 `response.body.items`처럼 쪼개지지 않는다. 화면 경로는 `response."item.name"`이고, 생성 코드의 `PATH`는 `['response', 'item.name']`이다. `["response", "item.name"]`으로 다시 골라도 같은 행이 나온다. 중첩 `meta.color`는 그대로 열로 남고, `api_key`는 빠진다.
- 점이 없는 키의 중첩 객체는 `pd.json_normalize(list(records), sep=".", errors="ignore", max_level=None)`로 펼친다. `meta.size`가 null이면 빈 칸, `ok`가 true이면 `true`다. 중첩 `api_key`는 빠지고, 생성 `collect`도 같은 행을 낸다. 키 이름에 점이 있으면 이 호출 대신 키 목록으로 읽는다.
- 빈 배열 `items`만 있으면 열 이름을 만들지 않고 거절한다. 옆에 `name`이 있으면 그 열만 남기고, `items`를 직접 고르면 거절한다.
- 배열에 문자열, null, 객체가 섞이면 객체만 남긴다. `"01"`은 `01`로 남고 숫자 `1`은 `1`이다. 행 수는 확인된 객체만이며 생성 `collect`도 같다.
- 목록 안의 목록은 `payload[0]`처럼 인덱스 경로로 읽는다. 생성 `PATH`는 `['payload', 0]`이고, `payload[1]`과 `["payload", 0]`로 다시 고를 수 있다. 범위를 벗어나면 거절한다.
- `data-code`가 두 요소에 있으면 후보는 `div[data-code]`이고 설명은 `data-code=01`이다. 행은 `연필`, `노트`다. `data-token` 값 `hidden`은 후보와 CSV에 없다.
- 머리글 한 줄짜리 표는 `pd.read_html(..., flavor="lxml", header=0, displayed_only=False, keep_default_na=False, thousands=None)`로 읽고 `"01"`을 `01`로 남긴다. 생성 `collect`도 같다. `attrs` 값은 복사하지 않는다. 병합 셀은 이 호출을 쓰지 않는다.
- `#region` 후보 설명은 `name=region`이고 예상 행 수는 2다. 머리글 한 줄과 데이터 두 행인 표의 예상 행 수도 2다. `name="password"`는 후보 설명에 없다.
- select가 `region`과 `kind`로 나뉘면 자동 선택은 `select[name="region"] option`이고 행은 `01, 서울`과 `02, 경기`다. `문구`와 `password`는 그 결과에 없다. `kind`를 고르면 `pen, 문구`만 남는다. 같은 class만 있는 select 둘은 첫 select의 `서울`만 남긴다.
- 머리글이 없는 표의 열은 `column_1`, `column_2`이고 행은 `연필, 1000`, `노트, 5000`이다. 안내 문구에 그 사실을 적는다. 생성 `collect`도 같은 열과 행을 낸다. `tr`만 있는 조각도 같다.
- `div.item` 안의 링크와 이미지는 `link`, `href`, `image` 열이다. `/pencil`와 `/pencil.png`는 남고, `token=hidden`과 계정이 섞인 이미지 주소는 빈 칸이다. 생성 `collect`도 같다. `a.item`의 `javascript:` 주소도 빈 칸이다.
- 가격이 비어 있으면 행은 `연필, 빈 칸`, `노트, 5000`이고 안내에 `빈 셀은 빈 칸`이 있다. 공백만 있는 칸도 빈 칸이다. 생성 `collect`도 같다. 칸 안에 `span`이 있는 표도 빈 칸을 남긴다.
- thead의 `상품명, 가격`이 열 이름이고 tbody가 둘이면 행은 `연필, 1000`, `노트, 5000`이다. 안내에 `thead와 tbody`가 있다. 생성 `collect`도 같다. thead가 두 줄이면 마지막 머리글만 열 이름이고 tbody의 `소계` 행은 빠진다.
- 바깥 표의 칸 안에 다른 표가 있으면 바깥 행은 `연필, 1000`만 남고 `빨강`과 `재고`는 CSV에 없다. 안내에 `안쪽 표`가 있다. 생성 `collect`도 같다. `#inner`를 고르면 `색, 재고`와 `빨강, 3`만 남고 `연필`은 없다.
- 데이터 201행이면 미리보기는 `항목0`부터 `항목199`까지 200행이고 `count`는 201이다. CSV 마지막 행은 `항목200`이다. 생성 `collect`도 201행이며 마지막은 `항목200, 200`이다. 안내에 `200행`과 `전체 행`이 있다.
- 2MB를 넘는 HTML 표본은 `2MB`가 들어 있는 오류로 거절한다. 병합 셀 표의 생성 코드에는 `MAX_HTML`, `2MB`, `load_soup`가 없고 `read_soup`가 있다. 그 코드의 `collect`는 2MB를 넘는 문서에서도 `A, 1`과 `A, 2`를 읽는다. 표 연결과 `tr` 조각 코드에도 `MAX_HTML`이 없다. 안내에 `2MB`와 `전체 문서`가 있다.
- `=cmd`, `+1`, `@sum`, `-12a`는 미리보기와 생성 `collect`에 그대로 남고 CSV에는 `'=cmd`, `'+1`, `'@sum`, `'-12a`로 저장된다. `-12`, `-12.5`, `1000`은 따옴표를 붙이지 않는다. 생성 `safe_cell`로 다시 쓰면 미리보기 CSV와 같다. 안내에 `CSV에만`과 `바꾸지 않습니다`가 있다. 수식 문자가 없는 표에는 그 안내가 없다.
- `div.item`에서 `span.name`과 `a.go`의 href만 지정하면 열은 `상품, 주소`이고 행은 `연필, /pencil`, `노트, 빈 칸`이다. `비밀메모`는 CSV와 생성 코드에 없다. 안내에 `하위 CSS`와 `없는 하위 요소는 빈 칸`이 있다. 전체 문서의 생성 `collect`도 같다. 중복 열 이름, 깨진 선택자, `data-token` 속성은 거절한다. `javascript:` 주소는 빈 칸이다.
- JSON `items`가 201개이면 미리보기는 `항목0`부터 `항목199`까지 200행이고 `count`는 201이다. CSV 마지막 행은 `항목200`이다. 생성 `collect`도 201행이며 마지막은 `항목200, 200`이다. 안내에 `200행`과 `전체 행`이 있다. 한 행짜리 JSON에는 그 안내가 없다.
- 2MB를 넘는 JSON 표본은 `2MB`가 들어 있는 오류로 거절한다. 작은 표본의 생성 코드에는 `MAX_TEXT`와 `2MB`가 없다. 그 코드의 `collect`는 2MB를 넘는 문서에서도 `연필, 01`만 읽고 `pad`는 열로 넣지 않는다. 안내에 `2MB`와 `전체 문서`가 있다.
- `=cmd`, `+1`, `@sum`, `-12a`는 JSON 미리보기와 생성 `collect`에 그대로 남고 CSV에는 `'=cmd`, `'+1`, `'@sum`, `'-12a`로 저장된다. `-12`와 `1000`은 따옴표를 붙이지 않는다. 생성 코드는 `to_csv` 대신 `safe_cell`로 쓰고, 그 결과 CSV는 미리보기 CSV와 같다. 안내에 `CSV에만`과 `바꾸지 않습니다`가 있다. `연필, 01`에는 그 안내가 없다.
- OpenAPI `GET /items` 코드에는 `to_csv`가 없고 `def safe_cell`이 있다. 안내에 `수식 문자`와 `바꾸지 않습니다`가 있다. 응답 `collect`는 `=cmd`, `+1`, `@sum`, `-12`, `-12a`, `1000`을 그대로 두고, 생성 `safe_cell`로 다시 쓴 CSV는 `'=cmd,'+1`, `'@sum,-12`, `'-12a,1000`이다. `-12.5`는 그대로다. `serviceKey`와 계정 주소는 코드에 없다.
- `price`, `name` 순으로 고르면 미리보기와 생성 `collect`는 `1000, 연필`과 `5000, 노트`다. CSV 머리글은 `price,name`이고 `code`는 없다. 생성 `COLUMNS`는 `['price', 'name']`이다. 안내에 `요청한 순서`가 있다. 없는 열과 `api_key`는 거절하고, 자동 결과 CSV에는 `hidden`이 없다. 화면 열 목록은 결과 순서를 유지하고 `위로`로 바꿀 수 있다.
- 완전한 `response.body.items` 두 행의 안내는 `완전한 레코드`와 `표본 범위 밖`을 말하고 `검증되었`는 없다. 생성 코드도 같다. `collect`는 `연필, 1000`과 `노트, 5000`이다. 잘린 표본도 같은 범위 안내를 남긴다. JSON 상태 문구는 `확인된 완전한 레코드`로 시작한다.
- JSON 입수 코드는 `response.raise_for_status()` 뒤에 `response.json()`만 읽고 `response.text`는 없다. 모의 200 응답의 CSV에는 `연필`과 `1000`이 있고, 500 응답은 `상태` 오류이며 JSON을 읽지 않는다. 헤더는 없다. HTML 입수 코드에는 `response.json`과 월 반복이 없다. `monthFrom`과 `monthTo`는 `월별 수집` 설정 안에 있고 자동 코드 창에는 없다.
- HTML 입수 코드는 `Path('input.html')`만 읽고 `import requests`와 `https://`가 없다. 안내에 `input.html`과 `네트워크 요청은 만들지 않습니다`가 있다. 저장 파일의 CSV에는 `연필, 1000`과 `노트, 5000`이 있다. 파일이 없으면 `FileNotFoundError`다. `requests`를 호출하는 대역을 넣어도 네트워크 호출은 없다.
- `file_save`만 있는 VALID 코드는 `common.file_save(file_nm=file_nm, down_path=down_path)`와 `down_path = 'download'`를 쓴다. `webdriver.Chrome`과 `chromedriver`는 없다. 안내에 그 사실이 있다. 대역 실행에서 저장 이름은 `sample_`로 시작하고 경로는 `download`다. `webdriver.Chrome`을 호출하면 실패하는 대역을 넣어도 그 호출은 없다.
- `/das/VALID/das_common.py`가 없으면 안내와 계약 제안은 `script/das_common.py`와 `VALID/das_common.py는 없습니다`를 말한다. `VALID/das_common.py 정의를 사용`은 없다. 그 파일이 있는 폴더의 제안은 `VALID/das_common.py 실제 정의`이고 `script/das_common.py`는 없다.
- `<button id="searchBtn" class="btn_search" name="query">`의 후보는 `id=searchBtn`, `class=btn_search`, `name=query`, `button#searchBtn`, `button.btn_search`, `//button[@id='searchBtn']`이다. 행에 `조회`가 있다. 생성 HTML 코드에는 `webdriver`와 `Chrome`이 없다. 안내에 `Chrome은 열지 않습니다`가 있다. `name="api_key"`는 후보에 없다. 고른 클릭은 `common.click_element(By.ID, 'searchBtn')`다.
- VALID `main`은 `with das_common(...)`이다. 클릭이 `단계 오류`를 내면 호출 순서는 `init`, `enter`, `click_element`, `exit`이고 예외는 그대로 전달된다. `webdriver.Chrome`은 호출되지 않는다. 안내에 `공통 객체를 종료`가 있다.
- `click_element`에 `by`가 없으면 `필수 인자 by`와 `webdriver.Chrome 호출은 만들지 않습니다`로 거절한다. `identifier`, `set_input_value`의 `value`, `select_dropdown_by_text`의 `text`도 같다. 잘못된 위치 `tag`는 `요소 위치` 오류다. `file_save`만 있는 코드는 `common.file_save`이고 `webdriver.Chrome(`은 없다. `webdriver.Chrome()`이 들어 있는 소스는 감사에서 보류된다.
- 학습된 `common.click_element(by, identifier)`, `By.ID, 'searchBtn'`, `file_save(file_nm=..., down_path=...)`, `timeout=10`은 추천에 남는다. `locator`, `identifier, by`, `name=file_nm`, `webdriver.Chrome()`은 추천에 없고 다른 코드로 바뀌지 않는다. 기본 클릭 예시는 그대로다.
- `from das_common import das_common`과 맞는 클릭, `file_save(file_nm=file_nm)`은 추천에 남는다. `from selenium import webdriver`, `import selenium`, `from selenium.webdriver.common.by import By`, selenium과 das_common이 같이 있는 코드는 추천에 없다. 추천 코드에 `selenium`과 `webdriver.Chrome`은 없다.
- `das_common(target_url, down_path)`, `headless=True, removefile=False`, 키워드 생성자, `with das_common(...)` 안의 클릭은 추천에 남는다. `das_common(url, path)`, `das_common(target_url)`, `browser='chrome'`, `webdriver.Chrome()`은 추천에 없고 다른 코드로 바뀌지 않는다.
- 학습 코드의 호출 순서는 `click_element`, `file_save`와 그 반대, `das_common`, `click_element`, `file_save`가 원문 그대로다. 클릭과 저장 사이의 `webdriver.Chrome()`은 추천에 없고, 그 줄을 뺀 순서로 다시 만들지 않는다.
- `name`의 앞뒤 공백을 지우면 ` 연필 `은 `연필`이고 `연 필`의 가운데 공백은 남는다. `code`의 ` 01 `은 그대로다. 생성 `transform`도 같다. 없는 열과 `api_key`는 거절한다. `pandas_sum`과 `.sum(`은 없다. 입력칸 `nocodeStripColumn`은 추가 가공 안에 있고 기본 체크 목록에는 없다.
- `name`에서 `시`를 빈 글자로 바꾸면 `서울시`는 `서울`이고 `연필`과 `code`의 `01`은 그대로다. `.`은 `-`로 그대로 바뀐다. 생성 `transform`도 같다. 없는 열, `password`, 빈 찾을 글자는 거절한다. `pandas_sum`은 없다. `nocodeReplaceColumn`은 추가 가공 안에 있다.
- `name`을 `-`로 나누면 열은 `name`, `name_2`, `code`다. `연필-문구`는 `연필`, `문구`이고 `01`은 `01`과 빈 칸이다. `a-b-c`는 `a`, `b-c`다. `.`은 `a`, `b`다. 이미 `name_2`가 있거나 기준이 두 글자면 거절한다. `pandas_sum`은 없다. `nocodeSplitColumn`은 추가 가공 안에 있다.
- 윤년 `20240229`는 `2024-02-29`다. `20230229`, `20240231`, `2024-02-31`, `20241301`은 빈 칸이다. `01`은 `01`로 남고 `code`의 `01`도 그대로다. 생성 `transform`도 같다. `pandas_sum`과 `to_datetime`은 없다.
- 달력에 없는 날짜가 하나면 안내는 `1건은 빈 칸이 됩니다`와 `원본 파일은 덮어쓰지 않습니다`다. 모두 유효한 날짜에는 그 안내가 없다. 생성 코드는 `save_new_csv`로 `crawled`에만 쓰고, 같은 경로면 `원본 파일은 덮어쓰지 않습니다`로 거절한다. `input.html` 내용은 실행 뒤에도 같다. `pandas_sum`은 없다.
- 업무 기준일 `2024-02-29`의 파일명은 `sample_20240229`다. `run_day`는 `date.today()`이고 `day`는 `base_day`다. `YYYY-MM-DD`면 파일명은 `2024-02-29_sample`이다. `2023-02-29`와 `20240231`은 거절한다. 기준일을 비우면 실행일만 쓴다. `pandas_sum`은 없다. `nocodeBaseDay`는 추가 가공 밖에 있다.
- 업무 기준일 `2024-03-01`의 어제 파일명은 `sample_20240229`다. `2024-01-01`의 어제는 `20231231`이고, `2023-03-01`의 어제는 `20230228`이다. 기준일만 고르면 `sample_20240301`이다. `pandas_sum`은 없다. `nocodeDayShift`는 추가 가공 밖에 있다.
- 업무 기준일 `2024-03-15`의 전월 말일 파일명은 `sample_20240229`다. `2024-03-31`도 같다. `2023-03-01`은 `20230228`이고, `2024-01-10`은 `20231231`이며, `2024-05-31`은 `20240430`이다. `pandas_sum`은 없다.
- 업무 기준일 `2024-02-10`의 당월 말일 파일명은 `sample_20240229`다. `2024-02-29`도 같다. `2023-02-10`은 `20230228`이고, `2024-01-15`는 `20240131`, `2024-04-01`은 `20240430`, `2024-12-01`은 `20241231`이다. `pandas_sum`은 없다.
- 업무 기준일 `2024-02-29`의 전년 같은 날 파일명은 `sample_20230228`이다. `2024-03-15`는 `20230315`이고, `2024-01-01`은 `20230101`, `2020-02-29`는 `20190228`, `2023-02-28`은 `20220228`이다. `pandas_sum`은 없다.
- 업무 기준일 `2024-02-10`의 기준월 조회 시작일은 `20240201`이고 종료일은 `20240229`다. 파일명은 `sample_20240210`으로 남는다. `2024-02-29`의 종료일도 `20240229`이고, `2023-02-10`은 `20230228`이다. `pandas_sum`은 없다.
- 업무 기준일 `2024-02-10`의 하루씩 파일명은 `sample_20240201`부터 `sample_20240229`까지 29개다. `2023-02-10`은 28개이고 `20230229`는 없다. 대표 파일명은 `sample_20240210`으로 남는다. `pandas_sum`은 없다.
- 업무 기준일 `2024-01-15`의 월별 파일명은 `sample_202401`과 `sample_202402`이다. 조회 종료일은 `20240229`다. `2023-01-15`의 종료일은 `20230228`이다. 화면 글자는 `달마다`다. `pandas_sum`은 없다.
- 날짜 형식 `YYYYMM`에서 업무 기준일 `2024-02-29`의 파일명은 `sample_202402`다. `2024-03-01`의 어제도 `sample_202402`다. `2023-02-28`은 `sample_202302`다. `pandas_sum`은 없다.
- 날짜 형식 `YYYY/MM/DD`에서 업무 기준일 `2024-02-29`의 값은 `2024/02/29`이고 파일명은 `sample_2024-02-29`다. 슬래시는 파일명에 없다. `pandas_sum`은 없다.
- 학습 근거 `VALID/agency/c.py:8`은 참고 파일 `VALID/agency/c.py`, 8행, 기관 `agency`로만 보인다. 줄 번호가 없거나 인증값이 섞인 위치는 근거에 없다. 공통 레시피의 `evidence`는 빈 목록이다. `pandas_sum`은 없다.
- GET 요청의 처리 방식은 `requests.request`뿐이다. JSON 목록은 호출이 없어 처리 방식이 없다. 학습된 GET은 `requests.get`만 남고 `requests.post`는 없다. `pandas_sum`은 없다.
- 고른 GET 재사용 블록은 `requests.request('GET', ...)`뿐이다. POST 코드와 JSON 목록은 그 블록에 없다. 클릭 블록에는 `file_save`가 없다. 인증값, `selenium`, `.sum(`은 블록에서 빠진다. `pandas_sum`은 없다.
- PY 학습 자료 `bok`와 `kosis`는 공통 레시피보다 앞에 있다. 기관을 비우면 기관 수가 많은 `bok`가 먼저다. `kosis`를 지정하면 그 근거가 앞으로 온다. 근거에 없는 `missing`과 `password`는 순서를 바꾸지 않는다. VALID 클릭은 PY 추천에 없다. `pandas_sum`은 없다.
- 숫자와 날짜 가공이 있는 PY 코드에서 `import pandas as pd`, `import json`, `import requests`, `import re`, `from pathlib import Path`은 각각 한 번이다. `from datetime import`도 한 번이고 `date`와 `datetime`만 있다. `timedelta`, `import os`, `import selenium`은 없다. HTML 입수에는 `import requests`가 없다. `pandas_sum`은 없다.
- 날짜 가공이 있는 PY 코드와 `file_save` VALID 코드에는 정의되지 않은 이름이 없다. 파서가 `missing_frame`을 쓰면 조립은 거절하고, 그 이름으로 변수를 만들지 않는다. `pandas_sum`은 없다.
- 중복 제거가 있는 PY 코드의 `transform`은 하나다. 파서에 `transform`이 이미 있으면 `이름이 겹칩니다: transform`으로 거절하고 `transform_2`는 만들지 않는다. `pandas_sum`은 없다.
- `file_save`만 있는 VALID 코드에는 `selenium`과 `pathlib`이 없다. 클릭이 있으면 `By`만 남고, 날짜 가공이 있으면 `Path`와 `pandas`가 남는다. `import os`와 `pandas_sum`은 없다.
- 저장 다음 클릭은 그 순서로 `run`에 남고, 저장만 있으면 클릭을 만들지 않는다. PY는 `collect`, `transform`, `main` 정의 뒤에 `main()`이 있고, 정렬 다음 중복 제거 순서를 유지한다. `pandas_sum`은 없다.
- 두 칸으로 들여 쓴 `collect`는 본문을 네 칸으로 맞춘다. 클릭 코드의 `with` 본문은 여덟 칸이고 `if True` 블록은 만들지 않는다. `pandas_sum`은 없다.
- 클릭은 `by`와 `identifier`를 넘기고, `file_save`는 `file_nm`과 `down_path`만 넘긴다. `requests.request`는 `METHOD`와 `URL`을 넘긴다. `by`가 없으면 생성을 보류하고 `by=`는 만들지 않는다. `api_key`, `headers`, `pandas_sum`은 없다.
- PY 코드에는 `requests.request`가 있고 `das_common`과 `selenium`은 없다. VALID 클릭에는 `das_common`이 있고 `requests`는 없다. `ETL`은 `PY 또는 VALID를 선택하세요`로 거절하고, 검사에도 `없는 역할입니다: ETL`만 남는다. `pandas_sum`은 없다.
- PY와 VALID 클릭 코드는 최종 `compile`을 통과하고 원문은 그대로다. 깨진 `def collect(`는 `최종 compile에 실패했습니다`만 남고 고친 코드는 만들지 않는다. `pandas_sum`은 없다.
- 프로젝트의 `VALID/das_common.py`가 있으면 `VALID/das_common.py 정의를 사용했습니다`라고 알린다. 서버의 생성과 추천은 `root=self.root`를 넘긴다. `/das` 고정 경로는 없다.
- 같은 이름 함수는 유지하고 `return "old"`도 남는다. 문법 오류 원본은 `preserved`이며 주석으로 바꾸지 않는다. 화면은 Diff를 먼저 보여 주고 `검토 후 병합` 전에는 편집기를 바꾸지 않는다.
- VALID 가공은 `dtype=str`, `keep_default_na=False`로 읽고 `write_csv`로 저장한다. `.to_csv(`는 없다.
- 미리보기 200행과 전체 201행을 함께 주면 건수는 `가` 200, `나` 1이다.
- 잘린 JSON `{"code":12`는 미리보기 행이 되지 않고 `숫자` 안내가 남는다. 완전한 `01`만 남는다.
- requests HTML 입수는 `requests.get`, `response.text`, `raise_for_status`를 만들고 `input.html`은 없다. 다른 입수 값은 `저장된 파일 또는 requests`로 거절한다. 조립과 추천은 `nocodeJobSerial`로 이전 응답을 버린다. `pandas_sum`은 없다.
- `01`, `01`, `NA`를 중복 제거한 PY 코드의 `checked`는 미리보기 `01`, `NA`와 같다. 행이 없는 PY와 클릭만 있는 VALID에는 `checked`가 없다. 실행되지 않은 `transform`과 `pandas_sum`은 비교 결과를 만들지 않는다. 화면 스크립트에는 `비교 결과 없음`과 `생성 transform 결과`가 없다.
- `print(1`은 확정 오류 `syntax`다. `unknown_value`와 없는 모듈은 경고다. `try/except ImportError` 안의 import는 경고가 없다. `winreg`는 Windows 전용 경고다. 화면에 `경고 없음`은 없다. `pandas_sum`은 없다.
- 프로젝트 검사에서 `bad.py`의 `print(1`만 확정 오류다. `unknown_value`가 있는 파일, 정상 JSON, 텍스트 파일은 오류 목록에 없다. 오류가 없는 폴더의 `files`는 빈 목록이다. `pandas_sum`은 없다.
- 같은 파일 `job.py`가 실행 중이면 `이미 실행`으로 거절하고 프로세스를 만들지 않는다. 다른 파일은 `다른 실행`, AI 작업 중은 `AI 작업`, 확인이 없으면 `실행 확인`으로 거절한다. 화면은 같은 파일이 실행 중이면 API를 호출하지 않는다. `pandas_sum`은 없다.
- 빈 출력 조각은 기존 글을 유지하고 잘림으로 표시하지 않는다. 한도를 넘긴 글자만 잘리고 끝의 `b`는 남는다. 파이프 오류는 `read_error`에만 있고 출력 `남음`은 유지된다. 오류가 없으면 `read_error` 키를 만들지 않는다. `pandas_sum`은 없다.
- 실행이 없으면 상태는 `active` 거짓만 있고 출력, 경로, 종료 코드는 없다. 실행 중인 `job.py`는 `active`이고 출력 `남음`을 복구한다. 끝난 실행도 출력과 종료 코드 0을 유지한다. 화면은 `active`가 아니면 실행 기록을 그리지 않는다. `pandas_sum`은 없다.
- 실행이 없으면 `PyNote 종료`로도 `reason`은 빈 글자이고 프로세스는 없다. 이미 끝난 프로세스도 다시 끝내지 않는다. 시작한 실행의 자식만 사라지고, 같이 떠 있던 다른 프로세스는 남는다. `pandas_sum`은 없다.
- 실행이 없으면 `error_code`가 없다. 종료 코드 0도 613이 없다. 종료 코드 1은 613과 `Python 실행 오류`다. 사용자 중지와 실행 중에는 613이 없다. 화면은 `data.error_code===613`일 때만 오류코드를 붙인다. `pandas_sum`은 없다.
- `끝난 출력`과 `ValueError: 없음`에는 위치가 없다. Traceback이 없는 `File` 줄도 위치가 없다. 프로젝트 밖 `/usr/lib/python3/site.py`와 `line 0`도 없다. `script/app/ide_runtime.py` 12행만 위치가 된다. 화면은 `data.locations`와 `openTrace`가 있다. `pandas_sum`은 없다.
- 빈 출력과 공백만 있는 출력은 질문이 없다. 613이어도 출력이 없으면 질문 글이 없다. `완료`는 `실행 결과를 확인해줘`이고 오류 수정 글은 없다. Traceback 출력은 그 원문과 오류 원인 질문이 된다. 24001자는 끝 24000자만 남는다. 화면은 빈 출력이면 `null`을 반환한다. `pandas_sum`은 없다.
- 생성 중 `open()`이 들어 있는 파서 코드는 파일을 만들지 않는다. 미리보기 `executed`는 거짓이다. `preview_compare`와 `_assemble`에는 `exec(`가 없다. `pandas_sum`은 없다.
- 모듈이 없거나 `das_common`이 비어 있어도 PY 코드는 `requests.request`를 만든다. 상위 폴더의 `das/VALID/das_common.py`만 고르고 `/das` 후보는 없다. `file_save(file_nm)`만 있는 모듈은 `down_path`와 `headless`와 `click_element`를 만들지 않는다. 안내에는 `file_save`와 `행`이 있다.
- 새 `main`이 기존 `collect`를 호출하면 병합을 보류하고 원문 `return 'old'`를 유지한다. 선택 영역은 `keep = 1`을 남기고 `value = 3`으로 바꾸는 Diff가 있다. `data.csv`는 `Python 파일`로 거절한다. 하루씩 반복과 `page`는 요청 반복을 만들고 컴파일된다. 가상환경 링크는 대상 실행 파일로 풀지 않는다. `pandas_sum`은 없다.
- `pandas` METADATA의 버전은 `2.2.2`다. 없는 `requests`는 빈 버전이다. `auto_install`은 거짓이다. 가상환경 링크의 경로는 유지되고 버전은 `숫자.숫자.숫자`다. 화면은 `interpreterLabel`과 `environment`를 쓴다. `pip install`과 `import_module`은 그 검사에 없다. `pandas_sum`은 없다.
- 인증값이 없는 학습 본문의 `except requests.RequestException`만 생성 코드에 남는다. `agency-only-marker`와 `secret.invalid`, `password`는 없다. 인증값만 있는 본문은 예외 처리를 만들지 않는다. `pandas_sum`은 없다.
- `코드 설명만 해주세요`와 `어떻게 수정하는지 알려줘`는 `merge_request`가 있어도 수정안을 만들지 않는다. `오류 원인을 알려주고 수정해줘`와 `어떻게 수정해야 하는지 수정해서 알려줘`는 수정안을 만든다. `수정하지 말고 원인을 알려줘`는 만들지 않는다. 실행이 없으면 `running`은 거짓이다. `pandas_sum`은 없다.
- 병합 검증이 실패하면 `manual_base`에 당시 원문을 두고 `proposal`은 비운다. 화면에는 `당시 원문 복사`와 `받은 수정 코드`가 있고 `자동 적용 안 함`이다. 편집 원문이 바뀌어도 `manualBase`를 남기고 적용하지 않는다. `pandas_sum`은 없다.
- 학습 DB의 `requests.get` 옵션 `timeout`은 생성 코드의 `timeout=(3, 20)`이 된다. `learning.applied`는 `learned`이고 근거는 `PY/sample.py` 12행이다. 학습 DB가 없으면 `applied`는 `template`이고 근거는 빈 목록이다. 헤더와 주소는 복사하지 않는다. `pandas_sum`은 없다.
- 여유 RAM 100MiB는 `시스템 RAM 긴급 보호`, 커밋 여유 100MiB는 `Windows 커밋 여유 부족`이다. 둘 다 `guard_memory`가 거절한다. 최대 RSS는 `PeakRss`가 현재 프로세스에서 정수 또는 빈 값으로 돌려준다. `pandas_sum`은 없다.
- 프로젝트 밖 `/bin/false`는 인터프리터로 고르지 못한다. 현재 Python은 선택 목록에 있고 실행 상태에 그 경로가 남는다. 화면은 `interpreterPick`과 `interpreter-select`가 있다. 헤드리스 Chrome은 `interpreterPick`, `localGgufNote`, `nocodePreview`와 인터프리터 `option`을 연다. `pandas_sum`은 없다.
- 출력 한도는 600, 입력 부족은 601, 이어쓰기 실패는 602, 겹치는 수정 범위는 604다. `check_budget`이 낸 메모리 보호는 605이고, llama-server 연결 실패와 AI 통신 실패는 606이다. 입력 조각과 출력 병합은 원문 순서를 유지한다. HTML, JSON, PY, VALID, 학습 추천의 중복 제거는 모델 없이 동작하고, 중복 행은 `연필, 1000` 한 행이 된다. 노코드 HTML·JSON·PY·VALID·추천은 `Phi.start`와 프로세스를 호출하지 않는다. 로컬 측정은 llama-server의 RSS를 읽고, 실패 로그 끝만 남기며, 토큰 환경 변수는 넘기지 않는다. `준비 완료`가 있으면 품질은 1이다. `source=llama`와 실제 벤치마크는 거절한다. CI에서 `--run`은 종료 코드 2다. 가상 서버 응답은 토큰 7과 2이고 품질은 비어 있다. `pandas_sum`은 없다.

## 다음

Phase 9에서 다음 항목은 서식 복원 전후의 AST와 compile이 같은지 확인하는 일이다. 열 합계는 만들지 않는다.

## 병합 전 추가 안정화

- 인터프리터 후보 검색과 패키지 메타데이터 조회에서 실행 파일을 자동 호출하지 않는다. 다른 가상환경의 import 성공 여부는 미검증으로 표시한다.
- 실행 중 환경 변경을 차단하며 이전 실행의 인터프리터 기록을 유지한다.
- GGUF 및 Python 시험 실행에 RAM/Windows 커밋 비상 보호를 적용한다. GGUF 로그를 제한하고 RSS는 샘플링 최대값으로 표시한다.
- 신규 회귀 테스트 추가. 실제 테스트 결과는 최신 GitHub Actions 및 TEST_REPORT를 기준으로 확인해야 한다.
