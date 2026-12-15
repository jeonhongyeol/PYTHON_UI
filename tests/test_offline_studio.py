import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.edits import edit
from engine.patch import describe
from engine.preview import preview
from engine.registry import run
from server import Workspace


class OfflineTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "das").mkdir()
        self.workspace = Workspace(root / "das", root / "state", root / "out")
        self.call = self.workspace.handle

    def test_sample_to_standalone(self):
        sample = '{"items":[{"id":1,"price":"20,000원"},{"id":1,"price":19000},{"id":3,"price":1}]}'
        result = self.call(
            "engine-preview",
            {
                "question": "가격 1만원 이상 내림차순 중복 제거 전체 페이지",
                "request": "curl 'https://example.org/api?page=1' -H 'Accept: application/json'",
                "sample": sample,
            },
        )
        self.assertEqual(result["rows"], [{"id": 1, "price": 20000}])
        scope = {"__name__": "fixture"}
        exec(result["code"], scope)  # noqa: S102 - fixed fixture and local template only
        with patch("requests.Session.request") as request, patch("time.sleep"):
            import json

            request.return_value.is_redirect = False
            request.return_value.json.side_effect = [json.loads(sample), {"items": []}]
            df, stats = scope["collect"](scope["CONFIG"])
            self.assertEqual(df.to_dict("records"), result["rows"])
            self.assertEqual(stats, result["stats"])
            self.assertEqual(request.call_count, 2)
        self.call("engine-feedback", {"question": "가격 저장", "code": result["code"]})

    def test_html(self):
        result = preview(
            {
                "sample": '<li><a href="/product">제품</a></li>',
                "path": "li",
                "request": "https://example.org/list",
                "question": "csv",
            }
        )
        self.assertEqual(
            result["rows"], [{"text": "제품", "url": "https://example.org/product"}]
        )

    def test_input_errors(self):
        for req in (
            "https://example.org/list?token=demo",
            "https://localhost/list",
            "curl $(echo test)",
        ):
            with self.assertRaises(ValueError):
                preview({"request": req, "sample": '[{"x":1}]', "question": "저장"})

    def test_local_history(self):
        case = {"question": "가격 변환", "code": "def price(value): return int(value)"}
        for _ in range(2):
            self.call("engine-feedback", case)
        self.assertEqual(
            len(self.call("engine-search", {"question": "가격"})["hits"]), 1
        )
        self.call("engine-feedback", dict(case, remove=True))
        self.assertFalse(self.call("engine-search", {"question": "가격"})["hits"])
        with self.assertRaises(ValueError):
            self.call("engine-feedback", dict(case, code="password='fixture'"))

    def test_edit_copy_5000(self):
        code = (
            "# 한글\r\n" * 4997
            + "def calc():\r\n    total = 10\r\n    return total\r\n"
        )
        symbol = self.call("engine-analyze", {"code": code})["symbols"][0]["id"]
        review = self.call(
            "engine-edit",
            {"code": code, "symbol": symbol, "question": "변수 total을 amount로 변경"},
        )
        self.assertEqual(review["code"], code.replace("total", "amount"))
        with self.assertRaises(ValueError):
            self.call(
                "engine-accept", {"code": code + "\n", "ticket": review["ticket"]}
            )
        saved = self.call("engine-accept", {"code": code, "ticket": review["ticket"]})
        restored = self.call(
            "engine-restore",
            {"version_id": saved["original_id"], "current": saved["code"]},
        )
        self.assertEqual(restored["code"], code)

    def test_retry_and_signature(self):
        info = describe(b"def calc(x):\n    return x\n")
        responses = iter(["def calc(): return 2", "def calc(x): return x+2"])
        out = edit(info, "calc", "2 더하기", [], lambda *_: next(responses))
        self.assertIn("x+2", out["code"])
        with self.assertRaises(ValueError):
            edit(
                info, "calc", "2 더하기", [], lambda *_: "def calc(x): return x+2\ny=1"
            )

    def test_qwen_unavailable(self):
        self.workspace.studio.qwen.folder = self.workspace.root / "empty-models"
        with self.assertRaisesRegex(ValueError, "미설치"):
            self.call("engine-qwen", {})


class HtmlTests(unittest.TestCase):
    def test_html_catalog(self):
        for label in ("a", "제품", "100"):
            soup = run(
                "HTM-01",
                f'''<p class="item">{label}</p><p class="item"></p>
            <a rel="next" href="/2">next</a><link rel="canonical" href="/main">
            <img src="x" data-src="y" srcset="x 1x, y 2x">
            <table><thead><tr><th>A</th><th>B</th></tr></thead>
            <tr><td rowspan="2">1</td><td>2</td></tr><tr><td>3</td></tr></table>
            <meta name="description" content="{label}"><meta property="og:title" content="{label}">
            <script type="application/ld+json">[1]</script><ol class="breadcrumb"><li>{label}</li></ol>
            <dl><dt>key</dt><dd>{label}</dd></dl>''',
            )

            def h(n, data=soup, **kw):
                return run(f"HTM-{n:02}", data, kw)

            self.assertIn(("p.item", 2), h(2))
            self.assertEqual(h(3, soup.p), "p.item")
            self.assertEqual(h(4, css="p"), 2)
            self.assertEqual(h(5, css="p")[0], h(6, css="p"))
            self.assertEqual(h(7, soup.p), label)
            self.assertEqual(h(8, soup.img, name="src"), "x")
            self.assertEqual(h(9), "/2")
            self.assertEqual(
                h(10, "/2", base="https://example.org"), "https://example.org/2"
            )
            self.assertEqual([h(11), h(12)], ["x", "y"])
            self.assertEqual(h(13)[-1], ["y", "2x"])
            self.assertEqual(h(15, h(14)[0]), ["A", "B"])
            self.assertEqual(h(16), [[[1, 2], [1, 3]]])
            self.assertEqual(h(17)["description"], label)
            self.assertEqual(h(18)["title"], label)
            self.assertEqual(h(19), [[1]])
            self.assertEqual(h(20), [label])
            self.assertEqual([h(21), h(22)], ["/2", "/main"])
            self.assertIsNone(h(23).script)
            self.assertEqual(h(24), {"key": label})
            self.assertEqual(h(25, css=".none", empty_css="p"), "empty")


class RuntimeChecks(unittest.TestCase):
    def test_model_api_with_synthetic_responses(self):
        from engine.qwen import Qwen

        model = Qwen("Model")
        with (
            patch.object(model, "start"),
            patch.object(
                model,
                "request",
                side_effect=[
                    {"prompt": "fixture"},
                    {"tokens": [1, 2]},
                    {
                        "choices": [
                            {"finish_reason": "stop", "message": {"content": "pass"}}
                        ]
                    },
                ],
            ) as req,
        ):
            self.assertEqual(model.run("system", "edit"), "pass")
            self.assertEqual(req.call_args.args[0], "/v1/chat/completions")
            self.assertFalse(
                req.call_args.args[1]["chat_template_kwargs"]["enable_thinking"]
            )
        with (
            patch.object(model, "start"),
            patch.object(
                model,
                "request",
                side_effect=[{"prompt": "fixture"}, {"tokens": [1] * 4096}],
            ),
            self.assertRaisesRegex(ValueError, "선택 범위"),
        ):
            model.run("system", "edit")

    def test_index_and_library(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "source"
        root.mkdir()
        path = root / "a.py"
        path.write_text("def price_text(x):\n    return str(x)\n")
        w = Workspace(root, base / "state", base / "out")
        w.catalogue.scan(root)
        self.assertIn(
            "price_text",
            w.handle("engine-search", {"question": "가격"})["hits"][0]["origin"],
        )
        path.write_text("x=2")
        self.assertEqual(w.handle("engine-search", {"question": "가격"})["hits"], [])
        self.assertEqual(len(w.handle("engine-library", {})["items"]), 200)

    def test_signed_review_does_not_execute(self):
        code = "def func():\n    return 1\n"
        with self.assertRaises(ValueError):
            edit(
                describe(code.encode()),
                "func",
                "셀리늄 수정",
                [],
                lambda *_: "def func(): return webdriver.Chrome()",
            )
