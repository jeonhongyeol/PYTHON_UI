# 개발 진행

기준일: 2026-12-17. 요구사항은 main의 `b7c1a30`에 있는 `DEVELOPMENT_TASKS.md`다. 작업 브랜치에는 그 커밋이 없어서 같은 파일을 가져왔다. 문서의 “미완료”보다 현재 소스가 우선이다.

파싱 결과는 CSV까지다. ETL 적재는 이후 단계다. 메인은 편집기와 채팅이고, 자동 코드는 모델을 올리지 않는다.

## 단계

|단계|상태|현재 소스|
|---|---|---|
|Phase 0 기존 안정화|부분 검증|`tests.test_nocode` 44건과 `node --check web/app.js` 통과. 전체 unittest와 브라우저 클릭은 이 환경에서 다시 돌리지 않았다.|
|Phase 1 HTML|부분 검증|옵션 짧은 코드, 후보 종류·개수, 빈 표 건너뛰기, value만 선택, 여러 줄 머리글, `data-*` 후보 설명, 단순 표의 `pandas.read_html`, 후보의 `name`과 예상 행 수, 복수 select의 id/name, 헤더 없는 표의 `column_1` 안내, 링크 href와 이미지 src, 빈 셀 안내, thead/tbody 구분, 중첩 표 분리, 미리보기 200행, 표본 2MB와 생성 코드의 구분, CSV 수식 문자의 값 유지, 하위 CSS 지정 열은 검증 완료. 브라우저 클릭은 남아 있다.|
|Phase 2 JSON|부분 검증|점 있는 키, `json_normalize`, 빈 배열, 혼합 타입, 선행 0 문자열, 배열 인덱스 경로는 검증 완료. 브라우저에서 경로를 고르는 동작은 남아 있다.|
|Phase 3 PY|부분 검증|학습된 requests 인자만 사용한다. 헤더·쿠키·주소 값은 복사하지 않는다. 이 환경에는 `/das` 학습 원본이 없다.|
|Phase 4 VALID|부분 검증|`script/das_common.py` 계약과 대역 호출을 테스트했다. 실제 `/das/VALID/das_common.py` 우선 선택은 이 환경에 그 트리가 없어 미실행이다.|
|Phase 5 pandas·날짜|부분 검증|숫자, 중복, 정렬, 빈 값, 날짜, 파일명을 테스트했다. 문자열 치환과 임의 groupby 집계는 기본 화면에 없다. 열 합계는 빼 두었다.|
|Phase 6 유사 추천|부분 검증|역할별 추천과 고유값 제외를 테스트했다. 기관 파일·라인 근거 표시는 학습 DB가 있을 때로 제한된다.|
|Phase 7 조립|부분 검증|PY/VALID 분리, 편집기 병합, `compile`을 테스트했다.|
|Phase 8 IDE|구현 완료·미검증|편집, 검사, 실행 콘솔은 기존 코드에 있다. 이번 턴에 통합 재실행하지 않았다.|
|Phase 9 AI|구현 완료·미검증|질문·병합·서식 복원은 기존 코드에 있다. 로컬 GGUF는 미실행이다.|
|Phase 10 통합|미구현|Windows/Linux 실기와 전체 회귀는 남아 있다.|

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

## 다음

Phase 2에서 남은 코드 항목은 JSON 미리보기는 200행까지만 보이고 CSV와 생성 코드는 전체 행을 유지한다고 안내하는 일이다.
