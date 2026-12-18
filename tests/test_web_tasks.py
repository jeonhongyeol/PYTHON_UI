import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from server import Workspace
from test_models import gguf

OPTIONS = '<select id="region"><option value="">전체</option><option value="01">서울 &amp; 경기<option value="01">중복</option><option>기타</option></select>'


class ChatTasks(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = Workspace(
            self.base / "src",
            self.base / "state",
            self.base / "out",
            model_dir=self.base / "models",
        )
        self.phi = self.app.studio.phi

    def ask(self, q, **data):
        return self.app.handle("ask", dict(question=q, auto_roles=True, **data))

    def test_options(self):
        with patch.object(self.phi, "run", side_effect=AssertionError):
            result = self.ask(OPTIONS + " JSON으로 만들어줘")
            self.assertEqual(
                json.loads(result["example"])[1], {"value": "01", "text": "서울 & 경기"}
            )
            self.assertEqual(
                ast.literal_eval(self.ask("리스트 형태로", sample=OPTIONS)["example"]),
                ["", "01", "01", "기타"],
            )
            self.assertEqual(
                json.loads(self.ask("텍스트만 json으로", sample=OPTIONS)["example"])[2],
                "중복",
            )
            with self.assertRaises(ValueError):
                self.ask("value 키로 딕셔너리", sample=OPTIONS)

    def test_ai_html_fragment(self):
        fragment = r'<option value="\d+">서울 &amp; 경기<option value="\w">부산'
        expected = [
            {"value": r"\d+", "text": "서울 & 경기"},
            {"value": r"\w", "text": "부산"},
        ]
        with patch.object(self.app.studio, "chat", side_effect=AssertionError):
            self.assertEqual(
                json.loads(
                    self.ask(
                        "JSON으로 만들어줘",
                        sample=fragment,
                        manual_model="gemma4-12b",
                        chat_mode="ai",
                    )["example"]
                ),
                expected,
            )
            for q, context in [
                ("JSON으로 만들어줘\n" + fragment, {}),
                ("JSON으로 만들어줘", {"sample": fragment}),
                (
                    "JSON으로 만들어줘",
                    {"source_scope": "file", "focus": "html.txt", "code": fragment},
                ),
                (fragment + "</option> JSON으로 만들어줘", {}),
                (fragment + "\nJSON으로 만들어줘", {}),
            ]:
                result = self.ask(q, chat_mode="ai", **context)
                self.assertEqual(json.loads(result["example"]), expected)
        with patch.object(
            self.app.studio, "chat", return_value={"text": "코드"}
        ) as chat:
            result = self.ask(
                "JSON으로 만드는 파이썬 코드 작성", chat_mode="ai", sample=fragment
            )
            chat.assert_not_called()
            self.assertIn("def extract(html)", result["files"]["extract_html.py"])

    def test_html_without_model(self):
        page = """<script>alert(1)</script><style>secret</style>
        <a href="/x?a=1&amp;b=2">서울</a><a href="/x?a=1&amp;b=2">부산</a>
        <img src="local.png" alt="사진"><input type="hidden" value="secret">
        <input type="password" value="secret"><input name="year" value="2026">
        <select><option value="1">하나</option></select>
        <table><tr><th>기관</th><th>수</th></tr><tr><td>서울</td><td>01</td></tr></table>"""
        with (
            patch.object(self.app.studio, "chat", side_effect=AssertionError),
            patch.object(self.phi, "run", side_effect=AssertionError),
        ):
            for mode in ("tools", "ai"):

                def parse(q, mode=mode):
                    result = self.ask(q, sample=page, chat_mode=mode)
                    return (
                        json.loads(result["example"])
                        if result["language"] == "json"
                        else ast.literal_eval(result["example"])
                    )

                self.assertEqual(
                    parse("표를 JSON으로 추출해줘"), [["기관", "수"], ["서울", "01"]]
                )
                self.assertEqual(parse("href 리스트로 추출해줘"), ["/x?a=1&b=2"] * 2)
                self.assertEqual(
                    parse("이미지를 JSON으로 추출해줘"),
                    [{"src": "local.png", "alt": "사진"}],
                )
                self.assertEqual(parse("value 리스트로 추출해줘"), ["1"])
                self.assertNotIn("secret", str(parse("텍스트만 추출해줘")))
                self.assertEqual(parse("CSS: input\n속성: value\n리스트"), ["2026"])
                self.assertEqual(parse("CSS: table > tr td\n텍스트만"), ["서울", "01"])
                self.assertEqual(parse("CSS: .missing"), [])
                with self.assertRaisesRegex(ValueError, "CSS"):
                    parse("CSS: a[")
                result = self.ask(
                    "<tr><td>A</td><td>B</td></tr>\n파싱해줘", chat_mode=mode
                )
                self.assertEqual(json.loads(result["example"]), [["A", "B"]])
                result = self.ask("<div>서울 &amp; 부산", chat_mode=mode)
                self.assertEqual(json.loads(result["example"]), ["서울 & 부산"])
                result = self.ask(
                    "CSS: .item\n속성: data-id\nJSON으로",
                    sample='<p class="item" data-id="01">A</p>',
                    chat_mode=mode,
                )
                self.assertEqual(json.loads(result["example"]), ["01"])

    def test_generated_extraction_scripts(self):
        import subprocess

        script = self.base / "extract_html.py"
        saved = self.base / "input.html"
        page = '<a class="entry" data-code="001" href="/detail">시청</a>'
        fragment = '<option value="01">시청<option value="02">구청'
        cases = [
            ("파싱 코드 작성해줘", fragment),
            ("value 리스트로 추출", fragment),
            ("딕셔너리로 추출", fragment),
            ("표 추출 파이썬코드", "<tr><td>시청</td><td>01</td></tr>"),
            ("표 JSON", "<table><tr><th>시청</th></tr></table>" * 2),
            ("링크 추출해줘", page),
            ("href 리스트", page),
            ("이미지 JSON", '<img alt="시청" src="/a.png">'),
            ("텍스트 추출", "<style>skip</style><div>시청</div>"),
            ("CSS: a[class='entry']\n속성: data-code\n추출", page),
            ("CSS: a\n텍스트 리스트", page),
            ("속성 추출", page),
            ("파싱", '<input name="city" value="시청">'),
        ]
        with patch.object(self.phi, "run", side_effect=AssertionError):
            for task, markup in cases:
                with self.subTest(task=task):
                    reply = self.ask(task, sample=markup, chat_mode="ai")
                    code = reply["files"]["extract_html.py"]
                    self.assertNotIn("시청", code)
                    script.write_text(code, encoding="utf8")
                    saved.write_bytes(markup.encode("cp949"))
                    result = subprocess.run(
                        [sys.executable, "-I", "-X", "utf8", str(script)],
                        check=False,
                        capture_output=True,
                        encoding="utf8",
                        timeout=10,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    decode = (
                        json.loads if reply["language"] == "json" else ast.literal_eval
                    )
                    self.assertEqual(decode(result.stdout), decode(reply["example"]))

    def test_html(self):
        self.assertIn("<html", self.ask("HTML 기본 페이지 작성해줘")["example"])
        original = "<p>  내용 </p>\r\n"
        self.assertEqual(
            self.ask("HTML '내용'을 '결과'로 변경", sample=original)["example"],
            original.replace("내용", "결과"),
        )
        result = self.ask("코드작성해줘", sample="https://example.org/a\n" + OPTIONS)
        self.assertIn("#region option", result["example"])
        self.assertIn("https://example.org/a", result["example"])
        ast.parse(result["example"])

    def test_edit_sample(self):
        with (
            patch.object(self.phi, "available", return_value=["phi4-mini"]),
            patch.object(self.phi, "run", return_value="def f(): return 2") as run,
        ):
            out = self.ask(
                "https://example.org\n수정해줘",
                sample="<p>표본</p>",
                focus="a.py",
                code="def f():\n    return 1\n",
            )
            self.assertIn("표본", run.call_args.args[1])
            self.assertIn("https://example.org", run.call_args.args[1])
            self.assertEqual(out["proposal"], "def f():\n    return 2\n")
            self.assertTrue(out["review_only"])
        with (
            patch.object(self.phi, "available", return_value=["phi4-mini"]),
            patch.object(self.phi, "run", return_value='[{"old":"old","new":"new"}]'),
        ):
            self.assertEqual(
                self.ask("HTML 수정", sample="<b>old</b>")["example"], "<b>new</b>"
            )

    def test_sql(self):
        for q, part in [
            ("users와 orders를 id 기준 조인", "JOIN orders AS b"),
            ("sales에서 region별 amount 합계", "SUM(amount)"),
            ("users에 id, name 추가", "VALUES (?, ?)"),
            ("users에서 id가 3인 name을 서울로 변경", "WHERE id = 3"),
            ("SQL users 테이블 전체 조회 쿼리 작성해줘", "FROM users"),
            ("orders에서 id가 2인 state를 승인으로 변경", "state = '승인'"),
        ]:
            with self.subTest(q=q):
                self.assertIn(part, self.ask(q)["example"])
        self.assertNotIn("example", self.ask("UPDATE users SET name = 'a'"))

    def test_gemma_12b_profile(self):
        file = self.base / "model.gguf"
        models = self.app.studio.models
        for name in ("Gemma 4 E4B", "Gemma 4 31B", "unknown"):
            gguf(file, "gemma4", name)
            with self.assertRaises(ValueError):
                models.register("gemma4-12b", file)
        gguf(file, "gemma4", "Gemma 4 12B IT")
        with self.assertRaises(ValueError):
            models.register("gemma4-e4b", file)
        models.register("gemma4-12b", file)
        self.phi.threads = 4
        with self.phi.manual(models.gemma("gemma4-12b")):
            self.assertEqual(self.phi.available(), ["gemma4-12b"])
            self.assertEqual((self.phi.threads, self.phi.context), (1, 2048))
        self.assertEqual(self.phi.threads, 4)

    def test_manual_only(self):
        for model in ("gemma4-e2b", "gemma4-e4b", "gemma4-12b"):
            file = self.base / (model + ".gguf")
            gguf(file, "gemma4", model)
            self.app.studio.models.register(model, file)
            self.assertNotIn(model, self.phi.available())
            with patch.object(
                self.phi, "run", return_value="def add(x,y): return x+y"
            ) as run:
                self.ask("덧셈 함수 작성해줘", manual_model=model)
                self.assertEqual(run.call_args.kwargs["model"], model)
                result = self.app.handle("engine-speed", {"id": model})
                self.assertEqual(result["id"], model)
            self.assertEqual(self.phi.available(), [])
            self.assertEqual(self.phi.context, 4096)
            file.write_bytes(file.read_bytes() + b"changed")
            with self.assertRaises(ValueError):
                self.ask("코드 작성", manual_model=model)

    def test_comments_and_long_page(self):
        result = self.app.handle(
            "comments", {"code": 'x = "# literal"  # TODO 확인\n# FIXME'}
        )
        self.assertEqual([item["line"] for item in result["notes"]], [1, 2])
        result = self.ask(
            "https://example.org/\n테이블 크롤링 코드 작성",
            sample="<div>x</div>" * 22000 + "<table id='list'></table>",
        )
        self.assertIn("#list tr", result["example"])

    def test_manual_gate_and_timings(self):
        model = "gemma4-e4b"
        file = self.base / "speed.gguf"
        gguf(file, "gemma4")
        self.app.studio.models.register(model, file)

        def response(path, *args):
            if path == "/apply-template":
                return {"prompt": "data"}
            if path == "/tokenize":
                return {"tokens": [1, 2]}
            self.assertEqual(args[0]["model"], model)
            return {
                "choices": [
                    {
                        "message": {"content": "def add(x,y): return x+y"},
                        "finish_reason": "stop",
                    }
                ],
                "timings": {"predicted_ms": 1000, "predicted_n": 9},
            }

        with (
            patch.object(self.phi, "start"),
            patch.object(self.phi, "request", side_effect=response),
            patch("engine.phi.cpu_busy", return_value=False),
            patch(
                "engine.phi.snapshot",
                return_value={"available": 12 * 1024**3, "rss": 1024},
            ),
        ):
            with patch("builtins.print") as log:
                measured = self.app.handle("engine-speed", {"id": model})
            messages = " ".join(call.args[0] for call in log.call_args_list)
            self.assertIn("입력 2토큰", messages)
            self.assertIn("생성 9토큰", messages)
            self.assertIn("9.00토큰/초", messages)
            self.assertNotIn("def add", messages)
            self.assertEqual(measured["tokens_s"], 9)
        with (
            patch("engine.phi.cpu_busy", return_value=False),
            patch("engine.phi.shutil.which", return_value="llama-server"),
            patch("engine.phi.snapshot", return_value={"available": 1024, "rss": 1024}),
            patch("engine.phi.subprocess.Popen") as spawn,
        ):
            with self.assertRaisesRegex(ValueError, "메모리"):
                self.app.handle("engine-speed", {"id": model})
            spawn.assert_not_called()
        self.assertFalse(self.phi.workflow_active)
        self.assertEqual(self.phi.current, "phi4-mini")
