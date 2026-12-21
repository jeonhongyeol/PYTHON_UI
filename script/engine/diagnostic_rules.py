"""Offline exception guide. Each row names equivalent exceptions, cause and action."""

RULES = {}
for row in """
SyntaxError|파이썬 구문을 해석할 수 없습니다|표시 위치와 바로 윗줄의 괄호·따옴표·콜론을 확인하세요.
IndentationError|블록 깊이가 맞지 않습니다|if, for, try, def 다음 본문과 else, except의 시작 열을 비교하세요.
TabError|탭과 공백이 섞였습니다|해당 블록의 들여쓰기만 주변과 동일한 문자로 맞추세요.
SyntaxWarning|향후 오류가 될 수 있는 표현입니다|경고 줄의 문자열 이스케이프나 is 비교를 확인하세요.
NameError|현재 범위에서 이름을 찾지 못했습니다|철자와 import 및 선언이 사용보다 먼저 실행되는지 확인하세요.
UnboundLocalError|지역변수 할당 전 참조입니다|조건이 거짓이거나 반복이 0회일 때도 값이 정의되는지 확인하세요.
AttributeError|객체에 해당 속성이 없습니다|실제 타입과 None 반환 여부를 확인하고 속성 이름을 대조하세요.
TypeError|값의 타입이나 함수 인자가 맞지 않습니다|호출부와 함수 정의의 필수 인자, 키워드, 반환형을 대조하세요.
ValueError|자료형은 맞지만 값이 허용 범위를 벗어났습니다|변환 직전 값의 공백·결측·형식을 확인하세요.
KeyError|요청한 키나 열이 없습니다|실제 키 목록과 대소문자·자료형을 대조하고 필수 키 누락을 기록하세요.
IndexError|순서가 있는 자료의 범위를 벗어났습니다|길이와 인덱스를 비교하고 빈 조회 결과를 먼저 처리하세요.
LookupError|키 또는 인덱스 조회 실패입니다|조회 대상과 검색 키, 인코딩 이름을 확인하세요.
ZeroDivisionError|분모가 0입니다|0과 결측을 구분하고 업무 기준에 따라 계산을 보류하세요.
OverflowError|표현 가능한 수치 범위를 초과했습니다|형 변환 전 최댓값과 단위, 날짜 범위를 확인하세요.
FloatingPointError|부동소수점 계산 오류입니다|계산 직전 0, NaN, 무한대와 연산 범위를 확인하세요.
InvalidOperation DivisionByZero|십진수 연산이 성립하지 않습니다|빈 문자열, 천 단위 기호, 분모와 Decimal 정밀도를 확인하세요.
AssertionError|코드의 검증 조건이 거짓입니다|assert 양쪽 값과 원본 행 수를 비교하고 검증은 유지하세요.
StopIteration|반복자에 남은 값이 없습니다|next 호출 전 빈 응답과 필터 조건을 점검하거나 명시적 기본값을 처리하세요.
StopAsyncIteration|비동기 반복이 끝났습니다|async for 또는 종료 분기를 사용하세요.
RecursionError|재귀 호출 한도를 넘었습니다|종료 조건과 순환 참조를 확인하고 반복문 전환을 검토하세요.
MemoryError ArrayMemoryError|메모리 할당에 실패했습니다|기간을 분할하고 chunksize로 읽어 배치 단위로 저장하세요.
EOFError|입력이 예상보다 일찍 끝났습니다|파일 크기와 전송 완료 여부, 자동 실행 중 input 호출을 확인하세요.
ModuleNotFoundError|모듈 탐색에 실패했습니다|실행한 sys.executable과 python -m pip show 결과, 로컬 모듈 경로를 대조하세요.
PackageNotFoundError|배포 패키지 메타정보가 없습니다|같은 가상환경에서 배포 이름과 import 이름을 구분해 설치를 확인하세요.
ImportError|모듈에서 필요한 항목을 가져오지 못했습니다|순환 import, 같은 이름의 파일, 라이브러리 버전을 확인하세요.
DLLLoadError|네이티브 라이브러리 로딩 실패입니다|Python 비트 수와 DLL 의존성, Conda 환경 경로를 확인하세요.
NotImplementedError|현재 구현에서 지원하지 않는 호출입니다|하위 클래스 구현과 라이브러리 지원 버전을 확인하세요.
RuntimeError|실행 상태에서 허용되지 않는 작업입니다|마지막 메시지와 앞선 예외, 초기화 순서를 확인하세요.
ExceptionGroup BaseExceptionGroup|여러 작업에서 예외가 발생했습니다|각 하위 traceback을 분리해 작업별 원인을 확인하세요.
KeyboardInterrupt|실행이 사용자 신호로 중단되었습니다|마지막 대기 위치와 부분 저장 파일을 확인한 뒤 재개하세요.
SystemExit|프로그램이 종료를 요청했습니다|종료 코드와 sys.exit 호출 조건을 확인하세요.
FileNotFoundError|파일이나 상위 경로가 없습니다|PyCharm 작업 디렉터리와 상대경로, 입수 파일 생성 시각을 대조하세요.
FileExistsError|생성 대상이 이미 있습니다|파일과 폴더를 구분하고 덮어쓰기 정책을 확인하세요.
PermissionError|파일 접근이 거부되었습니다|Excel 등에서 열린 파일과 쓰기 권한, 잠금 상태를 확인하세요.
NotADirectoryError|경로 중 폴더여야 할 부분이 파일입니다|파일명과 상위 디렉터리를 분리하세요.
IsADirectoryError|파일 대신 디렉터리를 열었습니다|출력 경로에 실제 파일명과 확장자를 붙이세요.
OSError IOError|운영체제 입출력 실패입니다|errno, 디스크 공간, 경로와 접근 권한을 확인하세요.
BlockingIOError|입출력 작업이 아직 준비되지 않았습니다|준비 신호와 제한 시간을 적용하세요.
BrokenPipeError|상대가 연결을 닫은 뒤 쓰기를 시도했습니다|수신 프로세스 종료 이유와 전송 순서를 확인하세요.
UnicodeDecodeError|바이트를 지정한 문자셋으로 읽지 못했습니다|원본 BOM과 Content-Type을 확인하고 utf-8-sig, cp949 등을 실제 형식에 맞게 지정하세요. 임의 삭제는 피하세요.
UnicodeEncodeError|출력 문자셋이 일부 문자를 지원하지 않습니다|파일과 콘솔의 encoding을 확인하고 호환되는 UTF-8 출력을 사용하세요.
UnicodeTranslateError|문자 매핑 변환 실패입니다|문제 범위와 변환 테이블을 확인하세요.
BadZipFile BadZipfile|정상 ZIP 구조가 아닙니다|다운로드가 HTML 오류인지, 파일이 잘렸는지 확인하세요. XLSX도 ZIP 구조입니다.
LargeZipFile|ZIP 크기 제한을 넘었습니다|ZIP64 지원 설정과 저장 공간을 확인하세요.
BadGzipFile|gzip 형식이 아닙니다|이미 자동 해제된 응답인지와 파일 헤더를 확인하세요.
ReadError CompressionError|압축 데이터 읽기 실패입니다|압축 형식과 전송 크기를 재확인하세요.
JSONDecodeError|응답이나 파일이 유효한 JSON이 아닙니다|빈 본문·HTML 오류 화면·BOM과 오류 지점의 쉼표 및 따옴표를 확인하세요.
XMLSyntaxError ParseError ExpatError SAXParseException|XML 구문이 깨졌습니다|응답이 HTML인지, 태그 닫힘과 문자 인코딩, 전송 누락을 확인하세요.
XPathEvalError XPathSyntaxError|XPath 표현식 또는 네임스페이스 오류입니다|실제 문서의 접두사 매핑과 XPath 따옴표를 확인하세요.
SelectorSyntaxError|CSS 선택자 문법이 잘못되었습니다|XPath와 CSS를 구분하고 특수문자를 이스케이프하세요.
FeatureNotFound|지정한 HTML 파서가 없습니다|설치된 파서 이름을 확인하고 호환되는 경우 html.parser를 사용하세요.
ParserRejectedMarkup|파서가 입력 문서를 거절했습니다|입력 바이트 형식과 실제 HTML 여부를 확인하세요.
PatternError|정규식 구문 오류입니다|괄호 짝, 문자 클래스와 역슬래시를 확인하세요.
HTTPError HTTPStatusError|HTTP 요청이 오류 상태를 반환했습니다|상태코드와 요청 방식, 응답 형식을 먼저 확인하세요.
RequestException ClientError|요청 처리에 실패했습니다|마지막 하위 예외와 요청 단계, 상태코드를 확인하세요.
ReadTimeout ReadTimeoutError ServerTimeoutError|응답 데이터를 기다리다 시간이 초과됐습니다|조회 기간을 줄이고 읽기 제한 시간을 분리하세요. 재시도는 멱등 요청에만 제한하세요.
ConnectTimeout ConnectTimeoutError|서버 연결 단계에서 시간이 초과됐습니다|주소, 포트, 프록시, 방화벽과 연결 제한 시간을 확인하세요.
Timeout TimeoutError|대기 제한 시간을 초과했습니다|어떤 호출에서 대기했는지 확인하고 작업량과 제한 시간을 조정하세요.
ConnectionError NewConnectionError MaxRetryError ClientConnectorError|서버 연결을 완료하지 못했습니다|안쪽 예외의 DNS·TLS·포트·프록시 오류를 먼저 해결하세요.
ConnectionRefusedError|연결이 거부되었습니다|서버 실행 상태와 수신 주소, 포트가 일치하는지 확인하세요.
ConnectionResetError RemoteDisconnected|서버가 연결을 중간에 닫았습니다|서버 상태와 세션 수명, 요청 빈도 및 부분 파일을 확인하세요.
ConnectionAbortedError|연결이 중단되었습니다|네트워크 상태와 클라이언트 보안 정책을 확인하세요.
gaierror NameResolutionError|호스트 이름을 해석하지 못했습니다|호스트 철자와 DNS 설정, 네트워크 연결을 확인하세요.
ProxyError|프록시 연결 실패입니다|시스템과 실행 환경의 프록시 주소 및 인증 정책을 확인하세요.
SSLError SSLCertVerificationError CertificateError|TLS 연결 또는 인증서 검증 실패입니다|시스템 시각, 호스트명, 인증서 체인과 신뢰 CA를 확인하세요. 검증을 끄지 마세요.
TooManyRedirects|리다이렉트 제한을 초과했습니다|로그인 화면 반복 여부와 Location 경로를 확인하세요.
InvalidURL MissingSchema InvalidSchema URLRequired InvalidUrl|요청 주소 형식이 잘못되었습니다|https 스킴과 호스트, 상대 링크 결합 방식을 확인하세요.
InvalidHeader|HTTP 헤더 값이 올바르지 않습니다|줄바꿈, 공백과 헤더 값 자료형을 확인하세요.
ChunkedEncodingError IncompleteRead ProtocolError|응답 일부만 수신했습니다|수신 바이트를 검증하고 불완전한 파일은 정상 파일과 분리하세요.
ContentDecodingError|압축 응답 해제 실패입니다|Content-Encoding과 중복 압축 해제 여부를 확인하세요.
URLError|URL 요청 실패입니다|reason의 DNS, 인증서, 네트워크 오류를 구분하세요.
EmptyDataError|읽을 열이 없습니다|파일 크기, skiprows, 실제 조회 결과와 헤더 행을 확인하세요.
ParserError|입력 구조를 해석하지 못했습니다|오류 행의 구분자·따옴표·열 수를 비교하고 행을 임의로 버리지 마세요.
MergeError|데이터 병합 조건이 맞지 않습니다|좌우 키 자료형, 중복과 validate 조건을 확인하세요.
InvalidIndexError DuplicateLabelError|인덱스 또는 열 이름이 중복되었을 수 있습니다|index.is_unique와 columns.duplicated()로 중복 위치를 확인하세요.
IndexingError|인덱싱 차원이나 조건식이 맞지 않습니다|불리언 마스크와 대상의 길이 및 인덱스를 정렬하세요.
OutOfBoundsDatetime OutOfBoundsTimedelta|시간 자료형 표현 범위를 벗어났습니다|원본 연도, 초와 밀리초 단위, 결측 대용값을 확인하세요.
DateParseError|날짜 해석 실패입니다|원본 주기와 날짜 문자열을 확인한 뒤 format을 명시하세요.
SettingWithCopyWarning ChainedAssignmentError SettingWithCopyError|연쇄 대입으로 원본 반영이 불확실합니다|한 번의 .loc[조건, 열] 대입 또는 독립 .copy()를 사용하세요.
DtypeWarning|열에 여러 자료형이 섞였습니다|표본과 결측 표기를 확인하고 코드 열의 선행 0을 보존할 dtype을 지정하세요.
IntCastingNaNError|결측이나 무한대를 정수로 변환할 수 없습니다|결측 정책을 정하고 nullable Int64 사용을 검토하세요.
UndefinedVariableError|query 또는 eval의 이름을 찾지 못했습니다|열 이름과 외부 변수의 @ 표기를 확인하세요.
InvalidFileException XLRDError|Excel 파일 형식이 맞지 않습니다|xls와 xlsx의 실제 형식, 엔진 및 응답이 HTML인지 확인하세요.
IllegalCharacterError|셀에 허용되지 않는 제어문자가 있습니다|해당 셀의 제어문자를 식별하고 원본 보존 후 처리하세요.
NoSuchElementException|화면 요소를 찾지 못했습니다|현재 URL, iframe과 로딩 완료를 확인하고 실제 ID와 표시 텍스트를 대조하세요.
TimeoutException|브라우저 대기 조건이 충족되지 않았습니다|대기 대상과 현재 창, 프레임을 확인하고 표시·클릭 가능 조건을 구분하세요.
StaleElementReferenceException|화면 갱신으로 요소 참조가 만료됐습니다|조회 후 DOM이 갱신될 때마다 해당 요소를 다시 찾으세요.
ElementClickInterceptedException|다른 요소가 클릭을 가립니다|로딩 마스크 또는 팝업이 사라질 때까지 기다리세요.
ElementNotInteractableException InvalidElementStateException|요소와 상호작용할 수 없습니다|숨은 복제 요소, disabled와 읽기 전용 상태를 확인하세요.
NoSuchFrameException|대상 프레임이 없습니다|기본 문서로 복귀한 후 프레임 로딩 순서와 이름을 확인하세요.
NoSuchWindowException|브라우저 창이 닫혔습니다|유효한 window_handles로 전환한 후 작업하세요.
SessionNotCreatedException NoSuchDriverException|브라우저 시작 실패입니다|Chrome과 드라이버 버전, 실행 경로 및 프로필 잠금을 확인하세요.
InvalidSessionIdException|브라우저 세션이 종료됐습니다|quit 이후 호출 또는 다른 작업과의 세션 공유를 확인하세요.
InvalidSelectorException|요소 선택자 구문 오류입니다|By 방식과 CSS 또는 XPath 구문을 대조하세요.
UnexpectedAlertPresentException NoAlertPresentException|알림창 상태가 예상과 다릅니다|알림 발생 조건을 확인한 후 명시적으로 전환하세요.
JavascriptException ScriptTimeoutException|브라우저 스크립트 실행 실패입니다|콘솔 오류와 비동기 완료 조건, 입력 요소 상태를 확인하세요.
MoveTargetOutOfBoundsException|마우스 이동 대상이 화면을 벗어났습니다|창 크기와 요소 위치를 확인하고 화면 안으로 스크롤하세요.
WebDriverException|브라우저 제어 실패입니다|드라이버 로그, 세션 종료와 브라우저 메모리를 점검하세요.
IntegrityError UniqueViolation ForeignKeyViolation|데이터 무결성 제약 위반입니다|중복 키, 부모 행과 NULL 허용 조건을 확인하고 실패 트랜잭션을 롤백하세요.
OperationalError|DB 연결 또는 실행 환경 오류입니다|잠금, 연결 상태, 테이블 및 실제 DB 경로를 확인하세요.
ProgrammingError UndefinedTable UndefinedColumn|SQL 구문 또는 객체 참조 오류입니다|스키마, 테이블과 열 이름, 바인딩 개수를 대조하세요.
DataError NumericValueOutOfRange|DB 값이 컬럼 범위를 벗어났습니다|숫자 자릿수와 문자열 길이, 날짜 타입을 확인하세요.
InterfaceError DatabaseError|DB 연결이나 드라이버 작업에 실패했습니다|연결 수명과 커서 상태, DB 오류 번호를 확인하세요.
PendingRollbackError InFailedSqlTransaction|이전 트랜잭션이 실패했습니다|처음 발생한 예외를 해결하고 롤백 후 새 작업을 시작하세요.
DeadlockDetected|트랜잭션 간 교착 상태입니다|잠금 순서를 일치시키고 트랜잭션 범위를 줄이세요.
NoResultFound MultipleResultsFound|조회 건수가 기대와 다릅니다|조회 키와 유일성 조건을 확인하세요.
CalledProcessError|하위 프로그램이 오류로 종료됐습니다|종료 코드와 표준 오류, 실행 경로를 확인하세요.
TimeoutExpired|하위 프로그램 대기 시간이 초과됐습니다|입력 대기와 작업량, 프로세스 정리 여부를 확인하세요.
CancelledError|비동기 작업이 취소됐습니다|취소 원인을 확인하고 finally에서 자원을 정리하세요.
BrokenProcessPool BrokenThreadPool|작업 풀이 비정상 종료됐습니다|작업별 메모리, 초기화 예외와 직렬화 가능 여부를 확인하세요.
PicklingError UnpicklingError|직렬화 형식에 문제가 있습니다|자료 구조와 생성 버전을 확인하고 신뢰할 수 없는 파일은 역직렬화하지 마세요.
DeprecationWarning FutureWarning|버전 변경으로 동작이 달라질 수 있습니다|경고에 표시된 대체 API와 설치 버전을 확인하세요.
RuntimeWarning|실행 중 경고가 발생했습니다|해당 연산의 결측·무한대 또는 await 누락을 확인하세요.
ArgumentError|함수 또는 옵션 인자가 맞지 않습니다|위치·키워드 인자와 파서의 옵션 중복을 확인하세요.
UnicodeError|유니코드 처리 오류입니다|입력과 출력 경계에서 bytes와 str, 사용한 코덱을 구분하세요.
BufferError|사용 중인 버퍼를 변경할 수 없습니다|memoryview 참조를 해제한 뒤 크기를 변경하세요.
ReferenceError|약한 참조의 원본 객체가 사라졌습니다|객체 수명과 참조 유지를 확인하세요.
FileNotFound|필요한 경로를 찾지 못했습니다|현재 디렉터리와 실제 파일명, 대소문자를 비교하세요.
ChildProcessError|하위 프로세스 상태를 확인할 수 없습니다|이미 종료되거나 대기 처리된 PID인지 확인하세요.
ProcessLookupError|대상 프로세스가 없습니다|프로세스 종료와 PID 조회 사이의 시간차를 처리하세요.
InterruptedError|시스템 호출이 중단되었습니다|신호 및 취소 요청 여부와 부분 처리된 데이터를 확인하세요.
UnsupportedOperation|스트림이 해당 동작을 지원하지 않습니다|파일 모드와 readable, writable, seekable 상태를 확인하세요.
TokenError|소스 토큰 분석이 끝나지 않았습니다|닫히지 않은 괄호와 삼중 따옴표, 선택 코드 경계를 확인하세요.
ResourceWarning|자원 관리 경고입니다|열린 파일, 연결과 세션을 with 문으로 정리하세요.
ImportWarning|모듈을 가져오는 과정의 경고입니다|중복된 패키지 경로와 모듈 이름을 확인하세요.
BytesWarning|문자열과 바이트를 혼용했습니다|비교 전에 같은 타입으로 변환하고 인코딩을 지정하세요.
EncodingWarning|기본 문자셋에 의존합니다|파일 열기 시 실제 인코딩을 명시하세요.
JSONEncodeError|값을 JSON으로 직렬화할 수 없습니다|날짜와 numpy 타입을 명시적으로 JSON 지원 자료형으로 바꾸세요.
CSVError|CSV 필드 해석 오류입니다|구분자, 인용 문자와 한 필드의 크기를 확인하세요.
InvalidChunkLength|청크 헤더가 올바르지 않습니다|전송 중단과 프록시 응답 형식을 점검하세요.
ContentTooShortError|받은 데이터가 예상 크기보다 작습니다|부분 다운로드를 정상 파일과 구분하고 수신 크기를 검증하세요.
ContentTypeError|응답 형식이 기대한 MIME과 다릅니다|변환 전 Content-Type과 로그인 페이지 여부를 확인하세요.
ClientResponseError|HTTP 응답 처리에 실패했습니다|응답 상태와 서버가 반환한 오류 코드를 확인하세요.
ClientPayloadError|전송 본문이 손상됐습니다|압축 해제 과정과 수신 완료 시점을 확인하세요.
ServerDisconnectedError|서버에서 연결을 종료했습니다|유휴 연결 재사용과 서버 유지 시간을 점검하세요.
RemoteProtocolError LocalProtocolError|HTTP 프로토콜 처리 실패입니다|요청 헤더와 응답 길이, HTTP 버전 호환성을 확인하세요.
PoolTimeout EmptyPoolError|연결 풀에서 여유 연결을 확보하지 못했습니다|응답을 닫고 동시 작업 수와 풀 크기를 맞추세요.
WriteTimeout|데이터 전송 시간이 초과됐습니다|업로드 크기와 서버의 부분 수신 여부를 확인하세요.
StreamConsumedError StreamConsumed|이미 읽은 스트림을 재사용했습니다|한 번만 읽고 필요한 내용을 재사용하세요.
UnrewindableBodyError|요청 본문을 다시 읽을 수 없습니다|파일 위치를 확인하고 재전송 전 중복 처리 위험을 확인하세요.
InvalidProxyURL|프록시 주소 형식이 잘못됐습니다|승인된 프록시 주소의 스킴과 포트를 확인하세요.
LocationParseError InvalidPort|주소를 분해할 수 없습니다|URL 조립 단계의 공백과 포트 숫자를 확인하세요.
SSLEOFError SSLZeroReturnError|TLS 연결이 끝났습니다|서버와 중간 장비의 연결 종료 원인 및 누락된 응답을 확인하세요.
BadStatusLine|유효한 HTTP 상태행이 없습니다|HTTP와 HTTPS 구분, 대상 포트와 프록시를 확인하세요.
InvalidJSONError|요청 또는 응답 JSON 형식 오류입니다|직렬화할 때 NaN, 무한대, 날짜 객체가 포함되는지 확인하세요.
InvalidCookieDomainException|쿠키의 도메인이 현재 페이지와 다릅니다|현재 주소와 허용된 쿠키 범위를 확인하세요.
UnableToSetCookieException|쿠키 저장 실패입니다|도메인, 만료 시간과 브라우저 정책을 확인하세요.
DetachedShadowRootException NoSuchShadowRootException|Shadow DOM 참조가 없거나 만료됐습니다|호스트 요소를 다시 찾고 shadow root 생성 시점을 확인하세요.
NoSuchCookieException|요청한 쿠키가 없습니다|현재 페이지와 세션 유효성을 확인하세요.
InvalidArgumentException|브라우저 명령의 인자 오류입니다|주소 스킴과 옵션의 자료형을 확인하세요.
InvalidCoordinatesException|대상 좌표가 유효하지 않습니다|요소 위치와 창 크기를 다시 조회하세요.
NoSuchAttributeException|요소 속성을 찾지 못했습니다|실제 DOM의 속성명과 동적 생성 시점을 확인하세요.
InvalidSwitchToTargetException|전환 대상이 올바르지 않습니다|창 핸들과 프레임 목록을 다시 확인하세요.
PerformanceWarning|비효율적인 데이터 접근이 감지됐습니다|반복 열 삽입과 정렬되지 않은 다중 인덱스를 점검하세요.
ParserWarning|읽기 엔진이나 형식이 자동 변경됐습니다|선택한 엔진이 구분자와 옵션을 지원하는지 확인하세요.
InvalidComparison|서로 비교할 수 없는 자료형입니다|날짜형과 문자열, 시간대 유무를 맞추세요.
UnsortedIndexError|다중 인덱스가 정렬되지 않았습니다|정렬 기준을 확인하고 sort_index 후 범위 조회하세요.
SpecificationError|집계 사양이 유효하지 않습니다|agg 함수와 출력 열 이름 매핑을 확인하세요.
DataLossWarning|변환 중 정보 손실 가능성이 있습니다|원본 정밀도와 변환 전후 값 차이를 비교하세요.
ArrowInvalid ArrowTypeError|Arrow 변환 중 형식 불일치입니다|열별 데이터 타입과 중첩 구조를 지정하고 혼합 자료형을 분리하세요.
ArrowMemoryError|Arrow 메모리 할당 실패입니다|필요한 열만 읽고 레코드 배치 크기를 줄이세요.
WorkbookAlreadySaved|이미 저장된 통합 문서입니다|쓰기 전용 문서는 모든 행을 작성한 후 한 번만 저장하세요.
InvalidWorksheetName|시트 이름이 유효하지 않습니다|금지 문자와 31자 제한을 확인하세요.
DuplicateWorksheetName|시트 이름이 중복됐습니다|대소문자를 무시한 기존 시트명과 비교하세요.
FileCreateError|출력 파일 생성 실패입니다|폴더, 권한과 다른 프로그램의 파일 잠금을 확인하세요.
OverlappingRange|셀 병합 범위가 겹칩니다|기존 표 또는 병합 셀의 범위와 대조하세요.
NoSuchTableError|대상 테이블을 확인할 수 없습니다|접속한 DB와 schema, 테이블 대소문자를 확인하세요.
NoSuchColumnError|결과에 지정한 열이 없습니다|SELECT의 컬럼 별칭과 결과 키를 비교하세요.
ObjectNotExecutableError|직접 실행할 수 없는 SQL 객체입니다|드라이버 버전과 SQLAlchemy text 사용 여부를 확인하세요.
ResourceClosedError|닫힌 결과 또는 연결에 접근했습니다|결과를 읽는 시점과 연결 컨텍스트 범위를 확인하세요.
InvalidRequestError|현재 세션에서 요청한 동작이 유효하지 않습니다|트랜잭션 시작 및 종료 상태를 점검하세요.
DBAPIError|DB 드라이버가 오류를 반환했습니다|원래 드라이버 예외와 SQLSTATE를 확인하세요.
StatementError|SQL 실행 준비 또는 실행 실패입니다|바인딩된 값의 타입과 누락된 파라미터를 확인하세요.
CompileError|SQL 표현식 컴파일 실패입니다|사용하는 DB 방언과 지원하는 자료형을 대조하세요.
AmbiguousForeignKeysError|외래 키 연결 경로가 여러 개입니다|명시적 조인 조건과 대상 키를 지정하세요.
NotNullViolation|필수 열에 NULL 값이 있습니다|입수 누락과 기본값 적용 순서를 확인하세요.
StringDataRightTruncation|문자열 최대 길이를 초과했습니다|컬럼 한도와 원본 문자열을 비교하세요. 임의 절단은 피하세요.
SerializationFailure|동시 트랜잭션 충돌입니다|롤백 후 전체 작업의 재시도 가능성을 점검하세요.
PoolError|DB 연결 풀이 부족하거나 닫혔습니다|연결 반환 누락과 동시 실행 수를 확인하세요.
DuplicateSectionError DuplicateOptionError|설정 섹션 또는 옵션이 중복됐습니다|설정 파일의 동일 섹션과 중복된 키를 대조하세요.
NoSectionError NoOptionError|설정 섹션 또는 항목이 없습니다|실제 읽은 설정 경로와 키 이름을 점검하세요.
MissingSectionHeaderError|설정 파일에서 섹션 헤더가 누락됐습니다|파일 인코딩과 대괄호 섹션 표기를 확인하세요.
TOMLDecodeError|TOML 문법이 잘못됐습니다|중복 키, 문자열 따옴표와 경로 이스케이프를 확인하세요.
YAMLError ScannerError|YAML 문서 해석 오류입니다|탭 혼용, 들여쓰기와 콜론 뒤 공백을 확인하세요.
CondaHTTPError|Conda 저장소 연결 실패입니다|채널 주소와 시스템 프록시, 신뢰 인증서를 확인하세요.
PackagesNotFoundError|현재 채널에서 지정한 패키지를 찾을 수 없습니다|패키지명, 플랫폼과 채널 제공 버전을 대조하세요.
UnsatisfiableError LibMambaUnsatisfiableError|패키지 의존성 조건이 충돌합니다|Python 버전과 고정된 버전 조건을 별도 환경에서 검증하세요.
EnvironmentNameNotFound|지정한 Conda 환경을 찾지 못했습니다|conda env list로 이름과 절대 경로를 확인하세요.
""".strip().splitlines():
    names, cause, solution = row.split("|")
    for name in names.split():
        RULES[name] = (cause, solution)

# Only match vendor numbers when the log contains the corresponding prefix.
DATABASE = {
    "ORA-00001": "고유 키 중복입니다. 대상 키와 처리 완료 이력을 대조하세요.",
    "ORA-00054": "다른 트랜잭션이 객체를 점유 중입니다. 잠금 보유 세션을 확인하세요.",
    "ORA-00060": "교착 상태입니다. 갱신 순서와 트랜잭션 범위를 확인하세요.",
    "ORA-00904": "유효하지 않은 식별자입니다. 컬럼 이름과 별칭 범위를 확인하세요.",
    "ORA-00907": "닫는 괄호가 없습니다. 함수와 하위 쿼리의 짝을 맞추세요.",
    "ORA-00911": "잘못된 문자가 있습니다. 드라이버에 전달한 SQL 종결자와 특수문자를 확인하세요.",
    "ORA-00918": "컬럼 참조가 모호합니다. 테이블 별칭을 붙이세요.",
    "ORA-00933": "SQL 종결 구문 오류입니다. SQL 방언과 절 순서를 확인하세요.",
    "ORA-00936": "표현식이 빠졌습니다. SELECT 목록의 쉼표와 동적 조건을 확인하세요.",
    "ORA-00942": "테이블 또는 뷰를 찾지 못했습니다. 스키마와 조회 권한을 확인하세요.",
    "ORA-00979": "집계하지 않은 선택 열과 GROUP BY 항목을 대조하세요.",
    "ORA-01008": "바인드 변수 누락입니다. 플레이스홀더와 인자 이름을 대조하세요.",
    "ORA-01017": "로그인 정보 또는 접근 권한을 확인하세요. 인증값은 로그에 남기지 마세요.",
    "ORA-01036": "바인드 변수 이름 또는 개수가 다릅니다. 실행 인자를 확인하세요.",
    "ORA-01400": "필수 열에 NULL이 들어갑니다. 누락된 매핑과 빈 문자열을 확인하세요.",
    "ORA-01403": "조회 결과가 없습니다. 조건과 데이터 존재 여부를 확인하세요.",
    "ORA-01427": "단일 행 하위 쿼리에서 여러 행을 반환했습니다. 조건의 유일성을 확인하세요.",
    "ORA-01438": "숫자 정밀도를 초과했습니다. 단위와 소수 자릿수를 대조하세요.",
    "ORA-01722": "숫자 변환 실패입니다. 공백, 구분 기호와 암시적 형 변환을 확인하세요.",
    "ORA-01843": "월 값이 잘못됐습니다. 날짜 포맷과 월 범위를 확인하세요.",
    "ORA-01861": "날짜 문자열과 지정한 형식이 다릅니다. 날짜형 바인딩을 검토하세요.",
    "ORA-02291": "부모 키가 없습니다. 코드표와 데이터 적재 순서를 확인하세요.",
    "ORA-12154": "서비스 이름을 해석할 수 없습니다. TNS 설정과 접속 별칭을 확인하세요.",
    "ORA-12514": "리스너에 등록된 서비스명과 접속 문자열을 대조하세요.",
    "ORA-12541": "리스너 연결 실패입니다. 서버와 포트, 서비스 상태를 확인하세요.",
    "ORA-12899": "열 길이를 초과했습니다. 멀티바이트 인코딩과 최대 길이를 확인하세요.",
    "SQLSTATE 08001": "DB 연결 실패입니다. DSN, 호스트, 포트, 드라이버를 확인하세요.",
    "SQLSTATE 22001": "문자열 길이를 초과했습니다. 원본과 컬럼 최대 길이를 비교하세요.",
    "SQLSTATE 22003": "수치 범위를 초과했습니다. 자료형 크기와 소수 자릿수를 확인하세요.",
    "SQLSTATE 22007": "시간 형식이 유효하지 않습니다. 날짜와 시간대 포맷을 대조하세요.",
    "SQLSTATE 23502": "필수 열 누락입니다. NULL과 필드 매핑을 점검하세요.",
    "SQLSTATE 23503": "외래 키 위반입니다. 부모 테이블의 키 존재 여부를 확인하세요.",
    "SQLSTATE 23505": "유일 키 중복입니다. 재입수 데이터의 중복 기준을 확인하세요.",
    "SQLSTATE 40001": "트랜잭션 충돌입니다. 롤백 후 재시도 가능 여부를 확인하세요.",
    "SQLSTATE 40P01": "교착 상태입니다. 잠금 순서를 통일하세요.",
    "SQLSTATE 42P01": "관계 객체가 없습니다. 스키마 검색 경로와 테이블명을 확인하세요.",
    "SQLSTATE 42703": "컬럼이 없습니다. 스키마 버전과 대소문자를 대조하세요.",
}
