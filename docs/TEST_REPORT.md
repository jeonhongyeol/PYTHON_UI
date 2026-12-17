# 테스트 기록

요구사항 파일은 main `b7c1a30`의 `DEVELOPMENT_TASKS.md`를 읽었다. 작업 브랜치 작업 트리에는 그 파일이 없어 같은 내용을 가져왔다.

## 2026-12-17

명령:

```text
node --check web/app.js
PYTHONPATH=script python3 -m unittest tests.test_nocode -q
```

결과: JavaScript 문법 확인 통과. `tests.test_nocode` 112건 통과, 약 7.1초.

```text
PYTHONPATH=script python3 -m unittest discover -s tests -q
```

결과: 423건 실행, 실패 36, 오류 30, 건너뜀 5, 약 18.9초. 새 코드가 만든 같은 크기 해시 무효화 실패는 파일 시각을 바꿔 다시 통과했다. 남은 실패는 PySide6가 없는 모듈, 여유 메모리를 측정하지 못하는 모델 전환, 색인 전 Python 열기, BeautifulSoup가 없는 생성 스크립트 실행이다.

추가 확인:

- `columns=["value"]`이면 코드의 `COLUMNS`는 `['value']`이고 행은 `01`만 남는다.
- 두 줄 머리글과 중간의 머리글 행은 마지막 열 이름 `상품명, 가격`과 데이터 `연필, 1000`만 남긴다. 생성 `collect`도 같다.
- `{"response":{"item.name":[{"id":"A","값.1":"서울","meta":{"color":"red"}}]}}`의 경로는 `response."item.name"`이고 행은 `A, 서울, red`다. 생성 `collect`도 같다. 키 배열 `["response", "item.name"]`로 `값.1`만 고르면 `서울`만 남는다.
- `items` 안의 `meta.color=red`, `meta.size=null`, `ok=true`는 `연필, red, 빈 칸, true`가 된다. 생성 코드에 `pd.json_normalize(list(records), sep=".", errors="ignore", max_level=None)`이 있고, 생성 `collect`도 같은 행이다. 중첩 `api_key`는 CSV에 없다.
- `{"items":[]}`는 `빈 배열`이 들어 있는 `ValueError`다. `{"items":[],"name":"연필"}`는 `name`만 남고, 경로는 `$`이며 `items`를 직접 고르면 거절한다. 생성 `collect`도 `연필`만 낸다.
- `[{"name":"연필","code":"01"},"문자",{"name":"노트","code":1},null]`은 `연필, 01`과 `노트, 1`만 남긴다. 행 수는 2이고 생성 `collect`도 같다.
- `{"payload":[[{"name":"연필","price":"1000"}],[{"name":"노트","price":"5000"}]]}`의 경로는 `payload[0]`이고 행은 `연필, 1000`이다. 생성 `PATH`는 `['payload', 0]`이며 생성 `collect`도 같다. `payload[1]`은 `노트, 5000`이고 `payload[3]`은 거절한다.
- `<div data-code="01">연필</div><div data-code="02">노트</div>`의 후보는 `div[data-code]`이고 `candidate_info`의 `attr`은 `data-code=01`이다. 행은 `연필`, `노트`다. `data-token="hidden"`은 후보 설명과 CSV에 없다. 화면 후보 문구는 `info.attr`을 붙인다.
- `<table><tr><th>코드</th><th>이름</th></tr><tr><td>01</td><td>서울</td></tr></table>`은 `pandas.read_html`로 읽고 행은 `01, 서울`이다. 생성 코드에 `flavor="lxml"`, `header=0`이 있고 `def grid`와 `attrs=`는 없다. 생성 `collect`도 `01, 서울`이다. `코드`만 고르면 `01`만 남는다. `rowspan` 표는 `read_html`을 쓰지 않는다.
- `<select name="region" id="region">`의 `#region` 후보는 `name=region`, 예상 행 수 2다. 상품 두 행 표의 예상 행 수도 2다. `name="password"`는 후보 설명에 없고 옵션 행은 `01, 서울`이다. 화면 문구는 `info.name`과 `info.rows`를 붙인다.
- `name="region"`과 `name="kind"`가 같이 있으면 자동 선택자는 `select[name="region"] option`이고 행은 `01, 서울`, `02, 경기`다. 생성 `collect`도 같다. `kind`를 고르면 `pen, 문구`다. `password`는 코드와 후보 설명에 없다. class만 같은 select 둘은 첫 select의 `서울`만 CSV에 남는다.
- `<table><tr><td>연필</td><td>1000</td></tr><tr><td>노트</td><td>5000</td></tr></table>`의 열은 `column_1`, `column_2`이고 안내에 `머리글이 없어`와 `column_1`이 있다. 생성 `collect`도 같다. `tr`만 있는 조각도 같은 열과 행이다.
- `div.item`의 링크와 이미지는 `연필, /pencil, /pencil.png`와 `노트, 빈 칸, 빈 칸`이다. `token=hidden`은 CSV에 없고 `pass@`는 생성 코드에 없다. 생성 `collect`도 같다. `a.item`의 `javascript:` 주소는 빈 칸이다.
- `<td></td>`인 가격은 빈 칸이고 안내에 `빈 셀은 빈 칸`이 있다. 행은 `연필, 빈 칸`, `노트, 5000`이며 생성 `collect`도 같다. 공백 칸도 빈 칸이다. `span`이 있는 칸과 빈 칸이 같이 있으면 행은 `연필, 빈 칸`이다.
- thead 한 줄과 tbody 둘의 열은 `상품명, 가격`이고 행은 `연필, 1000`, `노트, 5000`이다. 안내에 `thead와 tbody`가 있고 생성 `collect`도 같다. thead가 `그룹`과 `상품명, 가격`이면 열은 마지막 머리글이고 tbody의 `소계` 행은 빠진다.
- `#outer` 칸 안의 `#inner` 표는 바깥 CSV에 없다. 바깥 행은 `연필, 1000`이고 안내에 `안쪽 표`가 있다. 생성 `collect`도 같다. `#inner`를 고르면 `빨강, 3`만 있고 `연필`은 없다.
- 데이터 201행의 미리보기는 200행이고 마지막 미리보기 행은 `항목199`다. `count`는 201이고 CSV는 머리글을 포함해 202줄이며 마지막은 `항목200`이다. 생성 `collect`는 201행이고 마지막은 `항목200, 200`이다. 안내에 `200행`과 `전체 행`이 있다.
- `rowspan` 표의 생성 코드에는 `MAX_HTML`, `2MB`, `def load_soup`가 없고 `def read_soup`가 있다. 2.1MB 주석을 붙인 같은 문서는 표본 파서가 `2MB` 오류로 거절하고, 생성 `collect`는 `A, 1`과 `A, 2`를 읽는다. 안내에 `2MB`와 `전체 문서`가 있다. 표 연결 코드와 `tr` 조각 코드에도 `MAX_HTML`이 없다.
- `=cmd`, `+1`, `@sum`, `-12a`의 미리보기 행과 생성 `collect`는 원문 그대로다. CSV 데이터 행은 `'=cmd,'+1`, `'@sum,-12`, `'-12a,1000`이다. 생성 `safe_cell`은 ` -note`에 따옴표를 붙이고 `-12.5`는 그대로 둔다. 그 함수로 다시 쓴 CSV는 미리보기 CSV와 같다. 안내에 `CSV에만`과 `바꾸지 않습니다`가 있고, `연필, 1000` 표에는 그 안내가 없다.
- `div.item`에 `span.name`과 `a.go` href를 지정하면 행은 `연필, /pencil`, `노트, 빈 칸`이다. `비밀메모`는 CSV와 코드에 없고 `span.name`과 `a.go`는 코드에 있다. 안내에 `하위 CSS`와 `없는 하위 요소는 빈 칸`이 있다. 전체 문서의 생성 `collect`도 같다. 같은 열 이름은 `중복`, 깨진 선택자는 `하위 CSS`, `data-token`은 `인증` 오류다. 생성 `field_value`는 `data-token`을 빈 칸으로 두고 글은 `연필`로 남긴다. `javascript:` 주소는 빈 칸이고 CSV에 `alert`가 없다.
- JSON `items` 201개의 미리보기는 200행이고 마지막은 `항목199, 199`다. `count`는 201이고 CSV는 머리글을 포함해 202줄이며 마지막은 `항목200`이다. 생성 `collect`는 201행이고 마지막은 `항목200, 200`이다. 안내에 `200행`과 `전체 행`이 있다. 한 행짜리 JSON에는 그 안내가 없다.
- `{"items":[{"name":"연필","code":"01"}]}`의 생성 코드에는 `MAX_TEXT`와 `2MB`가 없다. 2.1MB `pad`를 붙인 같은 문서는 표본 파서가 `2MB` 오류로 거절하고, 생성 `collect`는 `연필, 01`만 읽는다. 안내에 `2MB`와 `전체 문서`가 있다.
- JSON `=cmd`, `+1`, `@sum`, `-12a`의 미리보기와 생성 `collect`는 원문 그대로다. CSV 데이터 행은 `'=cmd,'+1`, `'@sum,-12`, `'-12a,1000`이다. 생성 코드에 `to_csv`는 없고 `def safe_cell`이 있다. 그 함수로 다시 쓴 CSV는 미리보기 CSV와 같고 `-12.5`는 그대로다. 안내에 `CSV에만`과 `바꾸지 않습니다`가 있고, `연필, 01`에는 그 안내가 없다.
- 잘린 OpenAPI `GET /items` 코드에 `to_csv`는 없고 `def safe_cell`이 있다. 안내에 `수식 문자`와 `바꾸지 않습니다`가 있다. 생성 `collect`는 `=cmd, +1`, `@sum, -12`, `-12a, 1000`을 그대로 두고, `safe_cell`로 다시 쓴 CSV는 `'=cmd,'+1`, `'@sum,-12`, `'-12a,1000`이다. `-12.5`는 그대로다. `serviceKey`와 `user:pass`는 코드에 없다.
- `columns=["price","name"]`이면 행은 `1000, 연필`, `5000, 노트`이고 CSV 머리글은 `price,name`이다. `code`는 CSV에 없고 생성 `COLUMNS`는 `['price', 'name']`이다. 생성 `collect`의 열 순서도 같다. 안내에 `요청한 순서`가 있다. `없는열`은 `컬럼` 오류, `api_key`는 `인증` 오류다. 자동 결과 CSV에는 `hidden`이 없다.
- 완전한 `response.body.items` 두 행은 `partial`이 아니고 `count`는 2다. 안내와 생성 코드에 `표본 범위 밖`이 있고 `검증되었`는 없다. 생성 `collect`는 `연필, 1000`, `노트, 5000`이다. 잘린 표본도 `완전한 레코드`와 `표본 범위 밖`을 말한다.
- JSON 입수 코드에 `response.raise_for_status()`와 `response.json()`이 있고 `response.text`와 `for month`는 없다. 안내에 `JSON만`과 `월별 수집`이 있다. 모의 `requests.request`의 200 JSON은 CSV에 `연필`, `1000`을 남긴다. 주소는 `https://example.invalid/api`이고 헤더는 없다. 500 응답은 `상태` 오류이고 `json` 호출은 없다. HTML 입수 코드에는 `response.json`이 없다. `monthFrom`은 `monthlyOptions` 안에 있고 `nocodeDialog`에는 없다.
- HTML 입수 코드에 `Path('input.html')`과 `네트워크 요청은 만들지 않습니다`가 있고 `import requests`, `requests.`, `https://`는 없다. 저장한 표의 CSV는 `연필`, `1000`, `노트`, `5000`을 담는다. 파일을 지우면 `FileNotFoundError`다. `requests.request`가 예외를 내는 대역을 넣어도 그 예외는 나지 않는다.
- `file_save`만 있는 VALID 코드에 `common.file_save(file_nm=file_nm, down_path=down_path)`와 `down_path = 'download'`가 있다. `webdriver.Chrome`과 `chromedriver`는 없다. 안내에 `file_save`와 `webdriver.Chrome`이 있다. 대역 실행의 저장 인자는 `sample_`로 시작하는 이름과 `download`다. `webdriver.Chrome`이 예외를 내는 대역을 넣어도 그 예외는 나지 않는다.
- `contract_source(Path("/das"))`는 `script`이고 경로는 `script/das_common.py`로 끝난다. VALID 업무 안내에는 `VALID/das_common.py는 없습니다`와 `script/das_common.py`가 있고 `VALID/das_common.py 정의를 사용`은 없다. 같은 문구가 계약 제안에도 있다. 임시 `VALID/das_common.py`가 있으면 출처는 `valid`이고 제안은 `VALID/das_common.py 실제 정의`이며 `script/das_common.py`는 없다.
- 버튼 표본의 후보는 `id/searchBtn`, `class/btn_search`, `name/query`, `css/button#searchBtn`, `css/button.btn_search`, `xpath=//button[@id='searchBtn']`이다. 후보 목록에 `button.btn_search`가 있고 행에 `조회`가 있다. HTML 생성 코드에 `webdriver`와 `Chrome`은 없다. 안내에 `Chrome은 열지 않습니다`가 있다. `api_key` 이름은 후보에 없다. VALID 클릭 코드는 `common.click_element(By.ID, 'searchBtn')`이고 `webdriver.Chrome`은 없다.
- `searchBtn` 클릭이 `단계 오류`를 내면 `main`은 `RuntimeError`를 다시 낸다. 대역 호출 순서는 `init`, `enter`, `click_element`, `exit`다. 클릭 인자는 `id`, `searchBtn`이다. 코드와 안내에 `공통 객체를 종료`가 있고 `webdriver.Chrome`은 없다. `Chrome` 생성자가 예외를 내는 대역을 넣어도 그 예외는 나지 않는다.
- `click_element`에 `by`가 없으면 `click_element의 필수 인자 by가 없습니다`와 `webdriver.Chrome 호출은 만들지 않습니다`가 있는 `ValueError`다. 오류 문구에 `webdriver.Chrome(`은 없다. `by`만 있으면 `identifier`가 빠졌다고 하고 `필수 인자 by`는 없다. `set_input_value`의 빈 입력은 `value`, `select_dropdown_by_text`의 빈 선택은 `text`다. `by=tag`는 `요소 위치` 오류다. `webdriver.Chrome()` 소스는 같은 보류 문구로 거절된다. `file_save` 코드는 `common.file_save(file_nm=file_nm, down_path=down_path)`이고 `webdriver.Chrome(`은 없다.
- 학습 추천에는 `common.click_element(by, identifier)`, `By.ID, 'searchBtn'`, `file_save(file_nm=file_nm, down_path=down_path)`, `timeout=10`이 있다. `locator`, `identifier, by`, `name=file_nm`은 없다. `webdriver.Chrome()`이 섞인 학습 코드는 추천 목록 전체에 없고, 맞는 클릭 한 줄만 남는다. 기본 예시는 `learned`가 아니다.
- 학습 추천에는 `from das_common import das_common`과 `common.click_element(by, identifier)`, `common.file_save(file_nm=file_nm)`이 있다. `from selenium import webdriver`, `import selenium`, `from selenium.webdriver.common.by import By`, selenium과 das_common이 같이 있는 코드는 학습 추천에 없고 `from das_common import das_common` 클릭만 남는다. 추천 전체 코드에 `selenium`과 `webdriver.Chrome`은 없다.
- 학습 추천에는 `das_common(target_url, down_path)`, `headless=True, removefile=False`, `target_url=target_url, down_path=down_path`, `with das_common(target_url, down_path)` 안의 클릭이 있다. `das_common(url, path)`, `das_common(target_url)`, `browser='chrome'`, `webdriver.Chrome()`은 학습 추천에 없고 맞는 생성자 한 줄만 남는다. 추천 전체 코드에 `webdriver.Chrome`과 `browser=`는 없다.
- 학습 추천의 `calls`는 `click_element, file_save`, `file_save, click_element`, `das_common, click_element, file_save`이고 코드 문자열도 그 순서다. 클릭과 저장 사이에 `webdriver.Chrome()`이 있으면 그 학습 코드는 빠지고, 클릭 다음 저장만 한 번 남는다. 추천 코드에 `webdriver.Chrome`은 없다.
- `name`만 앞뒤 공백을 지우면 행은 `연필,  01 `과 `연 필, 02`다. 생성 코드는 `pandas_strip(frame, 'name')`이고 `transform`도 `연필`, `연 필`, 빈 칸이다. `code`의 ` 01 `은 그대로다. 없는 열과 `api_key`는 거절한다. 코드에 `pandas_sum`과 `.sum(`은 없다. `nocodeStripColumn`은 `nocodePandasAdvanced` 안에 있고 첫 체크 목록에는 없다.
- `name`에서 `시`를 빈 글자로 바꾸면 행은 `연필, 01`과 `서울, 02`다. 생성 코드는 `pandas_replace(frame, 'name', '시', '')`이고 `transform`의 `a.b`는 그대로다. `code`의 `01`도 그대로다. `.`을 `-`로 바꾸면 `a-b`다. 없는 열, `password`, 빈 찾을 글자는 거절한다. 코드에 `pandas_sum`과 `.sum(`은 없다. `nocodeReplaceColumn`은 추가 가공 안에 있고 첫 체크 목록에는 없다.
- `name`을 `-`로 나누면 열은 `name`, `name_2`, `code`이고 행은 `연필, 문구, 01`, `01, 빈 칸, 02`, `a, b-c, 03`이다. 생성 코드는 `pandas_split(frame, 'name', '-')`이고 `transform`의 `a.b`는 한 칸에 남는다. `.`으로 나누면 `a, b`다. 이미 `name_2`가 있으면 거절하고, 기준 `--`도 거절한다. 코드에 `pandas_sum`과 `.sum(`은 없다. `nocodeSplitColumn`은 추가 가공 안에 있고 첫 체크 목록에는 없다.
- 날짜 변환에서 `20240229`는 `2024-02-29`, `20240131`은 `2024-01-31`, `2024-03-01`과 `2024/12/31`은 같은 날이다. `20230229`와 `20240231`은 빈 칸이다. 생성 `transform`도 `20230229`, `2024-02-31`, `20241301`을 빈 칸으로 두고 `01`은 `01`로 남긴다. `code`의 `01`은 그대로다. 코드에 `strptime`이 있고 `to_datetime`, `pandas_sum`, `.sum(`은 없다.
- `20240231`이 하나인 HTML 표의 안내는 `1건은 빈 칸이 됩니다`와 `원본 파일은 덮어쓰지 않습니다`다. 유효한 날짜만 있으면 그 안내가 없다. 생성 `main`은 `crawled`에 CSV를 쓰고 `input.html` 바이트는 그대로다. 같은 경로로 `save_new_csv`를 호출하면 `원본 파일은 덮어쓰지 않습니다`로 거절하고 파일은 바뀌지 않는다. 코드에 `pandas_sum`과 `.sum(`은 없다.
- 업무 기준일 `2024-02-29`의 예시 파일명은 `sample_20240229`다. 생성 코드는 `run_day = date.today()`, `base_day = date(2024, 2, 29)`, `day = base_day.strftime(DATE_FORMAT)`이고 실행하면 `file_nm`은 `sample_20240229`다. `run_day`와 `base_day`는 다르다. `20240229`를 `YYYY-MM-DD`로 쓰면 `file_nm`은 `2024-02-29_sample`이다. 기준일이 없으면 `date.today().strftime`만 있고 `base_day`는 없다. `2023-02-29`와 `20240231`은 거절한다. 코드에 `pandas_sum`과 `.sum(`은 없다. `nocodeBaseDay`는 추가 가공과 첫 체크 목록 밖에 있다.
- 업무 기준일 `2024-03-01`과 어제 선택의 예시 파일명은 `sample_20240229`다. 생성 코드는 `day = (base_day - timedelta(days=1)).strftime(DATE_FORMAT)`이고 실행 `file_nm`은 `sample_20240229`다. `2024-01-01`의 어제는 `sample_20231231`이고 `2023-03-01`의 어제는 `sample_20230228`이다. 어제를 고르지 않으면 `timedelta`가 없고 `file_nm`은 `sample_20240301`이다. `day_shift`가 `2`면 거절한다. 코드에 `pandas_sum`과 `.sum(`은 없다. `nocodeDayShift`는 추가 가공과 첫 체크 목록 밖에 있다.
- 업무 기준일 `2024-03-15`와 전월 말일의 예시 파일명은 `sample_20240229`다. 생성 코드는 `day = (date(base_day.year, base_day.month, 1) - timedelta(days=1)).strftime(DATE_FORMAT)`이고 실행 `file_nm`은 `sample_20240229`다. `2024-03-31`도 `sample_20240229`다. `2023-03-01`은 `sample_20230228`, `2024-01-10`은 `sample_20231231`, `2024-05-31`은 `sample_20240430`이다. 안내에 `전월 말일 20240229`가 있다. 코드에 `pandas_sum`과 `.sum(`은 없다. `전월 말일` 선택은 추가 가공 밖에 있다.
- 업무 기준일 `2024-02-10`과 당월 말일의 예시 파일명은 `sample_20240229`다. 생성 코드는 `calendar.monthrange(base_day.year, base_day.month)[1]`이고 실행 `file_nm`은 `sample_20240229`다. `2024-02-29`도 `sample_20240229`다. `2023-02-10`은 `sample_20230228`, `2024-01-15`는 `sample_20240131`, `2024-04-01`은 `sample_20240430`, `2024-12-01`은 `sample_20241231`이다. 안내에 `당월 말일 20240229`가 있다. 코드에 `pandas_sum`과 `.sum(`은 없다. `당월 말일` 선택은 추가 가공 밖에 있다.
- 업무 기준일 `2024-02-29`와 전년 같은 날의 예시 파일명은 `sample_20230228`이다. 생성 코드는 `calendar.monthrange(base_day.year - 1, base_day.month)[1]`이고 실행 `file_nm`은 `sample_20230228`이다. `2024-03-15`는 `sample_20230315`, `2024-01-01`은 `sample_20230101`, `2020-02-29`는 `sample_20190228`, `2023-02-28`은 `sample_20220228`이다. 안내에 `전년 같은 날 20230228`이 있다. 코드에 `pandas_sum`과 `.sum(`은 없다. `전년 같은 날` 선택은 추가 가공 밖에 있다.
- 업무 기준일 `2024-02-10`과 기준월의 조회 시작일은 `20240201`이고 종료일은 `20240229`다. 생성 코드는 `start_day = date(base_day.year, base_day.month, 1)`과 `calendar.monthrange(base_day.year, base_day.month)[1]`이고, `startDt`는 `start_day`, `endDt`는 `end_day`다. 예시 파일명은 `sample_20240210`으로 남는다. `2024-02-29`의 종료일도 `20240229`다. `2023-02-10`은 `20230201`부터 `20230228`까지고, `2024-01-15`는 `20240131`, `2024-04-01`은 `20240430`, `2024-12-31`은 `20241201`부터 `20241231`까지다. `YYYY-MM-DD`면 `2024-02-01`과 `2024-02-29`다. 어제를 파일명에 써도 3월 1일의 조회 기간은 `20240301`부터 `20240331`까지다. 조회 기간을 끄면 `startDt`는 `day`다. 코드에 `pandas_sum`과 `.sum(`은 없다. `기준월` 선택은 추가 가공 밖에 있다.
- 업무 기준일 `2024-02-10`과 하루씩 반복의 파일명은 `sample_20240201`부터 `sample_20240229`까지 29개다. 생성 코드는 `(period_end - period_start).days + 1`이고 실행 `days`의 마지막은 `20240229`다. 대표 `file_nm`은 `sample_20240210`이다. `startDt`는 `start_day`, `endDt`는 `end_day`다. `2024-02-29`도 29개다. `2023-02-10`은 28개이고 `20230229`는 없다. `2024-01-15`는 31개, `2024-04-01`은 30개, `2024-12-31`은 `20241201`부터 `20241231`까지 31개, `2020-02-01`의 마지막은 `20200229`다. `YYYY-MM-DD`와 `{날짜}_{작업}`이면 첫 파일명은 `2024-02-01_sample`이다. 반복을 끄면 `file_names`는 없다. 코드에 `pandas_sum`과 `.sum(`은 없다. `하루씩` 선택은 추가 가공 밖에 있다.
- 업무 기준일 `2024-01-15`와 달마다 반복의 파일명은 `sample_202401`, `sample_202402`다. 생성 코드는 `next_index = base_day.year * 12 + base_day.month`이고 실행 `end_day`는 `20240229`다. 대표 `file_nm`은 `sample_20240115`다. `startDt`는 `start_day`, `endDt`는 `end_day`다. `2024-02-10`은 `202402`, `202403`이고 종료일은 `20240331`이다. `2023-01-15`는 `202301`, `202302`이고 종료일은 `20230228`이며 `202402`는 없다. `2024-12-01`은 `202412`, `202501`이고, `2023-12-31`은 `202312`, `202401`이다. `YYYY-MM-DD`와 `{날짜}_{작업}`이면 `2024-01_sample`, `2024-02_sample`이고 종료일은 `2024-02-29`다. 반복을 끄면 `months`는 없다. 코드에 `pandas_sum`과 `.sum(`은 없다. 화면 글자 `달마다`는 추가 가공 밖에 있고, 자동 코드 창의 `월별 수집` 문구와 겹치지 않는다.
- 날짜 형식 `%Y%m`과 업무 기준일 `2024-02-29`의 예시 파일명은 `sample_202402`다. 생성 코드는 `DATE_FORMAT = '%Y%m'`과 `day = base_day.strftime(DATE_FORMAT)`이고 실행 `file_nm`은 `sample_202402`다. `day`는 `20240229`가 아니다. 안내에 `20240229는 202402`가 있다. `2024-03-01`의 어제도 `sample_202402`다. `2023-02-28`은 `sample_202302`이고, `2024-01-01`은 `202401_sample`, `2024-12-31`은 `sample_202412`다. `YYYYMM` 문자열 형식은 거절한다. 코드에 `pandas_sum`과 `.sum(`은 없다. `YYYYMM` 선택은 추가 가공 밖에 있다.
- 날짜 형식 `%Y/%m/%d`와 업무 기준일 `2024-02-29`의 예시 파일명은 `sample_2024-02-29`다. 생성 코드는 `DATE_FORMAT = '%Y/%m/%d'`과 `day.replace('/', '-')`이고 실행 `day`는 `2024/02/29`, `file_nm`은 `sample_2024-02-29`다. 파일명에 `/`는 없다. 안내에 `2024/02/29는 2024-02-29`가 있다. `2024-03-01`의 어제도 `day`는 `2024/02/29`이고 파일명은 `sample_2024-02-29`다. `2023-02-28`은 `sample_2023-02-28`이고, `2024-01-01`은 `2024-01-01_sample`, `2024-12-31`은 `sample_2024-12-31`이다. 코드에 `pandas_sum`과 `.sum(`은 없다. `YYYY/MM/DD` 선택은 추가 가공 밖에 있다.
- `VALID/agency/c.py:8`과 `branch/sample.py:21`만 참고 근거가 된다. 기관은 `agency`와 `branch`다. `notes/only.py`, `:12`, `token/a.py:3`, `../secret/a.py:4`, `/tmp/a.py:4`, `C:/agency/a.py:4`는 근거가 없다. 학습 `requests.get`의 `evidence`는 `VALID/agency/c.py` 8행뿐이다. 공통 레시피의 `evidence`는 빈 목록이고 항목에 `file` 키는 없다. 화면은 `evidence`가 있을 때만 `참고`를 붙인다. `참고 파일 없음`과 `unknown.py`는 없다. 코드에 `pandas_sum`은 없다.
- 공통 GET 요청의 `ways`는 `requests.request`뿐이다. JSON 목록의 `ways`는 빈 목록이다. CSV 저장은 `frame.to_csv`이고, VALID 클릭은 `common.click_element`다. `rows = data['items']`, `frame['price'].sum()`, `pandas_sum(frame)`의 처리 방식은 없다. 학습된 GET의 `ways`는 `requests.get`뿐이고 `requests.request`와 `requests.post`는 없다. 화면은 `ways`가 있을 때만 `처리`를 붙인다. `처리 방식 없음`은 없다.
- 고른 GET의 `block`은 `response = requests.request('GET', url, params=params, timeout=(3, 20))`뿐이다. POST 코드는 그 블록에 없다. JSON 목록의 `block`은 빈 문자열이다. VALID 클릭 블록은 `common.click_element(By.ID, identifier)`이고 `file_save`는 없다. `import requests`와 `requests.get(url)`은 남고 `password`, `selenium`, `.sum(`은 빠진다. `rows = data['items']`의 블록은 빈 문자열이다. 화면은 `item.block`만 `placeInEditor`에 넘긴다. `placeInEditor(item.code,false)`와 `재사용 없음`은 없다.
- PY 학습 `bok`(9개 기관)와 `kosis`(2개 기관)는 질문 없이도 그 순서로 공통 레시피보다 앞에 있다. 질문 `get`의 학습 결과는 `bok`다. 기관 `kosis`를 주면 첫 학습 결과는 `kosis`다. `missing`과 `password`는 `bok`를 유지한다. VALID `click_element`는 PY 결과에 없다. 코드에 `pandas_sum`은 없다. `nocodeAgency`는 추가 가공 밖에 있고, 화면은 기관 칸이 있을 때만 `payload.agency`를 보낸다. `agency:"kosis"`는 없다.
- 숫자와 날짜 가공이 있는 PY 코드에서 `import pandas as pd`, `import json`, `import requests`, `import re`, `from pathlib import Path`은 각각 한 번이다. `from datetime import`는 한 줄이고 `date`와 `datetime`이 있다. `timedelta`는 없다. `import os`와 `import selenium`은 없다. HTML 입수 코드에는 `import requests`가 없고 `import pandas as pd`는 한 번이다. 코드에 `pandas_sum`과 `.sum(`은 없다. `compile`은 통과한다.
- 날짜 가공 PY 코드와 `file_save` VALID 코드의 미정의 이름은 없다. `missing_frame`을 반환하는 파서는 `정의되지 않은 이름입니다: missing_frame`으로 거절되고, 오류 문장에 `=`가 없어 변수를 만들지 않는다. `pandas_sum`은 없다.
- 중복 제거 PY 코드의 `def transform`은 한 번이고 겹치는 이름은 없다. 파서에 `def transform`이 있으면 `이름이 겹칩니다: transform`으로 거절된다. `transform_2`와 `pandas_sum`은 없다. `file_save` VALID 코드도 겹치는 이름이 없다.
- `file_save`만 있는 VALID 코드에는 `selenium`, `pathlib`, `import pandas`, `import os`가 없다. `from das_common import das_common`과 `from datetime import date`는 남는다. 클릭 코드는 `from selenium.webdriver.common.by import By`만 있고 `pathlib`은 없다. 날짜 가공 VALID 코드는 `Path`와 `import pandas as pd`가 있고 `selenium`은 없다. `pandas_sum`은 없다. `compile`은 통과한다.
- 저장 다음 클릭의 `run` 호출은 `file_save`, `click_element` 순이다. 저장만 있으면 `click_element`가 없다. `def run`과 `def main`은 각 호출보다 앞이다. PY는 `def collect`, `def transform`, `def main`, `main()` 순이고 `transform` 안에서는 `sort_values`가 `drop_duplicates`보다 앞이다. 정의보다 앞선 호출과 `pandas_sum`은 없다.
- 두 칸 들여쓰기의 `collect`는 `    import pandas as pd`와 `    return pd.DataFrame()`이 된다. 클릭 코드는 `    with das_common(`과 `        run(common)`을 유지한다. `if True`와 `pandas_sum`은 없다. `compile`은 통과한다.
- 클릭 코드는 `common.click_element(By.ID, 'go')`와 `das_common(target_url, down_path, headless=True, removefile=False)`이다. `file_save`는 `file_nm`과 `down_path`만 받는다. PY의 `requests.request`는 `METHOD`, `URL`, `timeout`이다. `by`가 없으면 `필수 인자`로 거절되고 `by=`는 없다. `api_key`, `headers`, `extension=`, `pandas_sum`은 없다.
- PY 코드의 역할은 `PY`이고 `requests.request`만 있다. `das_common`, `selenium`, `webdriver.Chrome`은 없다. VALID 클릭의 역할은 `VALID`이고 `from das_common import das_common`이 있으며 `requests`는 없다. `ETL`은 `PY 또는 VALID를 선택하세요`와 `없는 역할입니다: ETL`로 거절된다. `pandas_sum`은 없다.
- PY와 VALID 클릭 코드는 최종 `compile`을 통과하고 같은 문자열이 반환된다. `def collect(`만 있는 코드는 `최종 compile에 실패했습니다`로 거절되고 오류에 `def `와 `pandas_sum`은 없다.
- 프로젝트 `VALID/das_common.py`를 주면 정의 안내가 `VALID/das_common.py`다. 서버는 `root=self.root`를 넘긴다.
- 병합은 기존 `collect`의 `return "old"`와 `def main` 하나를 유지한다. `def broken(:` 원본은 `preserved`이고 생성 `collect`를 넣지 않는다. 화면에는 `검토 후 병합`과 `nocodeJobSerial`이 있다.
- VALID 중복 제거 코드는 `dtype=str`, `keep_default_na=False`, `def write_csv(`가 있고 `.to_csv(`는 없다.
- 미리보기 200행과 `data_rows` 201행의 건수는 `가` 200, `나` 1, `count` 2다.
- `{"items":[{"code":"01"},{"code":12`의 미리보기와 `data_rows`는 `01`만 있고 `숫자` 안내가 있다.
- requests HTML 코드는 `requests.get(`, `response.text`, `raise_for_status()`가 있고 `input.html`은 없다. `html_fetch`가 `browser`이면 `저장된 파일 또는 requests`로 거절한다. `pandas_sum`은 없다.
- `01`이 두 번이고 `NA`가 있는 중복 제거의 `checked.rows`는 `01`, `NA`이고 `match`는 참이다. 행이 없는 PY와 클릭 VALID에는 `checked`가 없다. 예외가 나는 `transform`과 `pandas_sum`의 비교 결과는 `None`이다. `web/app.js`에는 `비교 결과 없음`과 `생성 transform 결과`가 없다.
- `print(1`의 검사는 `severity` `error`, `kind` `syntax`다. `unknown_value`와 `missing_mod`는 `warning`이다. `except ImportError` 안의 import 결과는 빈 목록이다. `winreg`는 `platform` 경고이고 메시지에 `Windows`가 있다. `web/app.js`에는 `확정 오류`가 있고 `경고 없음`은 없다. `pandas_sum`은 없다.
- 프로젝트 검사의 오류 파일은 `bad.py` 하나다. `ok.py`의 `unknown_value`, `data.json`, `note.txt`는 확정 오류가 아니다. 정상 파일만 있는 폴더는 `files`가 빈 목록이고 `count`는 0이다. 화면에는 `checkProject`와 `project-syntax`가 있다. `pandas_sum`은 없다.
- 실행 중인 `job.py`를 다시 실행하면 `이미 실행`이고 `process`는 `None`이다. 다른 파일은 `다른 실행`, AI 작업 중은 `AI 작업`, 확인이 없으면 `실행 확인`, 경로가 없으면 `실행할 파일`이다. 화면과 서버에 같은 거절이 있다. `pandas_sum`은 없다.
- 빈 조각은 `abc`를 유지하고 잘림이 아니다. 한도를 넘기면 길이는 160000이고 끝은 `b`다. 파이프 오류의 출력은 `남음`이고 `truncated`는 거짓이다. 조용한 상태에는 `read_error`가 없다. 화면은 `data.read_error`와 `출력이 잘렸습니다`를 구분한다. `pandas_sum`은 없다.
- 실행이 없으면 `active`는 거짓이고 `output`, `exit_code`, `path`가 없다. 실행 중인 `job.py`는 `running`이고 출력은 `남음`이다. 종료 코드 0도 `active`로 남는다. 화면에는 `restoreRun`이 있고 `active`가 아니면 반환한다. `pandas_sum`은 없다.
- 실행이 없으면 `shutdown_runner` 뒤 `reason`은 빈 글자이고 `process`는 `None`이다. 끝난 프로세스는 대상이 아니다. 시작한 실행의 자식 pid는 사라지고 다른 `sleep` 프로세스는 `poll()`이 `None`이다. 서버는 `shutdown_runner(workspace.runner)`를 호출한다. `pandas_sum`은 없다.
- 실행이 없으면 `error_code`가 없다. 종료 코드 0도 없다. 종료 코드 1은 `613`, 제목 `Python 실행 오류`, 안내 `Traceback과 종료 코드`다. 사용자 중지의 종료 코드 `-9`와 실행 중에는 `error_code`가 없다. 화면은 `data.error_code===613`과 `종료 코드 `를 함께 둔다. `pandas_sum`은 없다.
- Traceback이 없는 출력, `ValueError`만 있는 출력, 프로젝트 밖 파일, `line 0`은 위치가 빈 목록이거나 `locations` 키가 없다. 프로젝트 파일 12행만 `script/app/ide_runtime.py`로 남는다. 화면에는 `runLocations`와 `openTrace`가 있다. `pandas_sum`은 없다.
- 빈 문자열, 공백, `None`은 빈 결과다. `완료`의 질문은 `실행 결과를 확인해줘`이고 로그는 `완료`다. Traceback은 원문 로그와 `오류 원인` 질문이다. 24001자는 24000자로 잘리고 끝은 `가`다. 화면은 `if(!text.trim())return null`이다. `pandas_sum`은 없다.
- 모듈 수준 `open()`이 있는 생성은 `ran.txt`를 만들지 않는다. `executed`는 거짓이다. 빈 `das_common`이 있어도 PY는 생성된다. `das/VALID/das_common.py`의 `file_save`는 `file_nm`만 넘긴다. 이름 충돌 병합은 원문을 유지한다. 선택 Diff와 날짜·페이지 반복, 가상환경 링크 보존을 확인했다. `pandas_sum`은 없다.
- `pandas` METADATA는 버전 `2.2.2`다. 없는 `requests`는 빈 버전이고 `auto_install`은 거짓이다. 가상환경 `python` 링크의 경로는 유지된다. 화면은 `interpreterLabel`을 쓴다. `pandas_sum`은 없다.
- 학습 본문의 `except requests.RequestException`만 생성 코드에 남고 `agency-only-marker`는 없다. 주소와 `password`가 있는 본문은 예외 처리를 만들지 않는다. `pandas_sum`은 없다.
- 설명만, `어떻게`, `수정 방법` 질문은 `merge_request`가 있어도 수정안을 만들지 않는다. 추가 요청과 `코드 더 간단하게`는 수정안을 만든다. 선택 설명 질문은 채팅으로 가고 `merge_spans`가 없다. 실행이 없으면 `running`은 거짓이다. `pandas_sum`은 없다.
- 병합 실패 화면은 `당시 원문 복사`, `받은 수정 코드`, `자동 적용 안 함`을 두고 `proposal`을 비운다. `pandas_sum`은 없다.
- 600, 601, 602, 604와 `check_budget`의 605, llama-server 연결의 606은 통과한다. 중복 행은 `연필, 1000` 한 행이고 추천 첫 항목은 `drop_duplicates`다. HTML·JSON·PY·VALID·추천은 모델을 시작하지 않는다. 가상 응답의 토큰은 7과 2이고 품질은 비어 있다. `준비 완료` 품질은 1이다. `HF_TOKEN`은 로컬 측정 환경에 없다. CI의 `--run`은 종료 코드 2다. `pandas_sum`은 없다.

추가 확인:

- `#category` 옵션 코드에는 `load_soup`와 `MAX_HTML`이 없고, 전체 문서의 옵션 3개를 읽는다.
- 빈 표 다음의 select를 옵션으로 읽는다.

이번 추가 확인:

- JSON 객체 표본을 HTML 파서에 넣으면 `JSON 파싱`이 들어 있는 `ValueError`가 난다.
- 페이지 원문에 `HTML 표 → CSV`, `입수·검증 코드`, `nocodeCsvName`이 있다.

이번 추가 확인:

- 학습 `requests.get`의 `timeout`은 생성 코드에 있고 근거는 `PY/sample.py:12`다. 학습 DB가 없으면 `learning.applied`는 `template`이다.
- RAM 100MiB와 Windows 커밋 100MiB는 GGUF 시작 전에 거절된다. 최대 RSS는 `memory_manager.PeakRss`가 측정한다.
- `/usr/bin/google-chrome-stable --headless=new --dump-dom`이 로컬 페이지에서 `interpreterPick` 옵션, `localGgufNote`, `nocodePreview`를 확인했다.

확인하지 않은 것: 실제 기관 화면, 로컬 GGUF 추론, 사용자 PC의 학습 DB, `/das` 학습 원본. `tests.test_team`의 모델 전환은 이 환경에서 여유 메모리를 측정하지 못하면 실패한다.

## 추가 main 병합 검증

- 기준 main: b7c1a3022988d5b93525aec9c8e19e5436a62d8b.
- 45c2cf86: GitHub Actions PR 및 push에서 노코드 113건 통과.
- 9f986798: GitHub Actions PR 노코드 114건 통과 (8.147초).
- 동일 Linux 환경 전체 회귀: main 325건, 실패 4, 오류 10, skip 5; 후보 439건, 실패 3, 오류 10, skip 5. 양쪽 모두 Qt libEGL.so.1 누락 9건, HTML 지역 변수 오류 1건이 확인됨. 후보의 실패 3건은 기존 main에도 있음. 이 수치만으로 완전 검증 완료라고 판단하지 않는다.
- 72fdf3c9 push에서 Chrome dump-dom 25초 timeout 오류 1건, PR에서는 통과. Chrome 시작 옵션 및 제한 시간을 보완한다.
- HTML parse_html 지역 import shadow 제거, HTML만 입력한 경우 빈 task 허용, Linux Qt 시스템 의존성 추가. 수정 후 결과는 최신 Actions에서 확인해야 한다.
- 실제 Windows 사용자 환경, GGUF 추론, 실제 업무 학습 DB는 미검증.

## Linux 통합 및 Windows 후속 수정

- 7ca24202 PR Linux 후보 전체: 471건 실행, 실패/오류 0, skip 7 (24.854초). Actions 50185246752, job 154768194583.
- 기존 9f986798 Windows 후보: 470건, 실패 9, 오류 19, skip 8. 기존 main 356건, 실패 9, 오류 3, skip 7. 로그에서 임시 디렉터리 CWD 정리, SQLite 연결 수명, POSIX 전용 테스트, Windows 경로 및 줄바꿈 차이, 포트 중복 바인딩 문제를 확인했다.
- CHECKLIST SQLite 연결 닫기, Windows 독점 소켓 바인딩, 닫힌 HTML 뒤의 발췌 표본 보존, 테스트 CWD/DB/경로/프로세스 정리를 개선했다. 수정 결과는 새 커밋 CI에서 확인해야 한다.

- 최초 HTML 후속 수정 a0a13186의 노코드 CI에서 기존 CSS `body > table`이 달라지는 회귀 1건을 발견했다. 파서를 전환하지 않고 후속 HTML 조각을 기존 문서 안에 보존하는 방식으로 재수정한다. Linux 로컬 bs4/lxml에서 원래 표 선택자와 추가 표 선택자를 함께 확인했다. 전체 결과는 최신 CI에서 확인한다.
- baseline은 기존 main의 비교 기록이며 후보의 테스트 실패를 숨기지 않는다. 기준 브랜치의 기존 실패는 후보의 필수 검사를 막지 않도록 PR 비교 작업만 비차단으로 설정한다.
- 082bbf88 push의 Windows 후보만 `test_hash_cache` 1건이 실패했다. 같은 크기 덮어쓰기 뒤 1ns 시각 변경은 Windows에서 반영되지 않아 캐시가 남았다. 같은 테스트의 PR Windows 후보는 통과했다. 시각은 1초 단위로 올린다. Linux와 Windows 기준 비교 실패는 기존 main 기록이다.
