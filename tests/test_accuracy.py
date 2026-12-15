import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

"""Offline answer checks: exact evidence, cross-turn context and abstention."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.assistant import LocalAssistant
from app.project import Catalogue
from server import Workspace, options


class GroundingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        root = base / "das"
        root.mkdir()
        for owner in ("requests", "httpx", "cache", "driver", "payload"):
            (root / f"{owner}_job.py").write_text(
                f"def run_{owner}(url):\n    return {owner}.get(url)\n", encoding="utf-8")
        for folder, arg in (("api", "url"), ("local", "path")):
            (root / folder).mkdir()
            (root / folder / "job.py").write_text(
                f"def collect({arg}):\n    return {arg}\ncollect(sample)\n", encoding="utf-8")
        cls.workspace = Workspace(root, base / "state")
        cls.workspace.start(options({}), background=False)

    def ask(self, question, focus=None):
        return self.workspace.handle("ask", {"question": question, "focus": focus})

    def test_exact_calls_and_followups(self):
        with patch.object(self.workspace.catalogue, "search", side_effect=AssertionError("full scan")):
            for owner in ("requests", "httpx", "cache", "driver", "payload"):
                name = owner + ".get"
                for prompt in ("{} 어디서 호출해?", "{}의 사용처", "{}() 예시 보여줘"):
                    with self.subTest(owner=owner, prompt=prompt):
                        first = self.ask(prompt.format(name), "cache.get")
                        for result in (first, self.ask("그 함수 인자는?", first["focus"])):
                            self.assertEqual(result["focus"], name)
                            self.assertEqual([h["name"] for h in result["hits"]], [name])
                            self.assertIn(f"{owner}_job.py:2", result["text"])
                            self.assertIn(name+"(url)", result["text"])
                            self.assertIn("호출 1곳", result["text"])

    def test_ambiguous_name(self):
        self.assertIn("전체 이름", self.ask("get 어디서 호출해?")["text"])

    def test_definition_uses_index(self):
        with patch.object(self.workspace.catalogue, "search", side_effect=AssertionError("full scan")):
            answer = self.ask("run_requests 정의 알려줘")
        self.assertIn("requests_job.py:1", answer["text"])
        self.assertIn("requests.get(2행)", answer["text"])

    def test_unknown_owner(self):
        result = self.ask("other.get 호출 위치", "cache.get")
        self.assertFalse(result.get("hits"))
        self.assertNotIn("cache_job.py", result["text"])

    def test_unknown_does_not_borrow_context_or_guide(self):
        for question in ("missing_job 함수 어디서 호출해?", "run_reques 호출 위치",
                         "unknown_method 인자는?", "없는함수() 호출 위치",
                         "bad.get 어디서 호출해?", "run_reques 정의"):
            for focus in (None, "cache.get"):
                with self.subTest(question=question, focus=focus):
                    answer = self.ask(question, focus)
                    self.assertIsNone(answer["focus"])
                    self.assertFalse(answer["hits"])
                    self.assertIn("근거를 찾지 못했습니다", answer["text"])
                    self.assertNotIn("example", answer)

    def test_explicit_quoted_target(self):
        result = self.ask("'requests.get' 호출 위치", "cache.get")
        self.assertEqual(result["focus"], "requests.get")

    def test_duplicate_paths_and_followup(self):
        for query in ("collect 인자는?", "job.py collect 정의"):
            result = self.ask(query)
            self.assertIn("정의 2개", result["text"])
            self.assertNotIn("기존 호출 형태", result["text"])
        for query in ("local/job.py collect 인자는?", "local/job.py에서 collect() 정의"):
            result = self.ask(query)
            for answer in (result, self.ask("그 함수 호출 위치", result["focus"])):
                self.assertIn("collect(path)", answer["text"])
                self.assertNotIn("api/job.py", answer["text"])
                self.assertEqual({h["path"] for h in answer["hits"]}, {"local/job.py"})
        self.assertFalse(self.ask("other/job.py collect 정의")["hits"])

    def test_ambiguous_insert_rejected(self):
        with self.assertRaisesRegex(ValueError, "파일 경로"):
            self.workspace.handle("edit", {"question": "collect 호출 추가", "code": "pass"})

    def test_korean_candidate_followups(self):
        first = self.ask("collect 정의")
        self.assertIn("2. local/job.py:1", first["text"])
        for prompt in ("2번", "후보 2번 인자는?", "두 번째 함수의 인수는?"):
            result = self.ask(prompt, first["focus"])
            self.assertIn("collect(path)", result["text"])
            for followup in ("사용처는?", "어느 파일에 있어?", "어떤 인자가 필요해?", "처리 흐름은?"):
                answer = self.ask(followup, result["focus"])
                self.assertEqual(answer["focus"], "local/job.py::collect")
                self.assertNotIn("api/job.py", answer["text"])
        for invalid in ("0번", "세 번째 함수", "후보 99번"):
            with self.assertRaisesRegex(ValueError, "후보 번호"):
                self.ask(invalid, first["focus"])

    def test_unrelated_topic_does_not_inherit(self):
        for prompt in ("로그 파일 관리", "그래프 그리기", "버그 찾기", "다른 주제 예시"):
            self.assertNotEqual(self.ask(prompt, "cache.get").get("focus"), "cache.get")

    def test_destination_request_alias(self):
        for statement, prefix, completion, call in (
            ("import requests as req", "req.", "get(url)", "req.get(url)"),
            ("from requests import get as fetch", "fet", "fetch(url)", "fetch(url)"),
        ):
            result = self.workspace.handle("complete", {"prefix": prefix, "code": statement+"\n"+prefix})
            self.assertEqual(result["choices"][0]["text"], completion)
            result = self.workspace.handle("edit", {"question": "requests.get 호출 추가",
                                                   "code": statement+"\npass", "line": 2})
            self.assertEqual(result["code"], statement+"\n"+call)

    def test_shadowed_alias(self):
        for source in ("import requests as req\nreq = other", "import requests as req\ndef run(req): pass"):
            self.assertFalse(self.workspace.handle("complete", {"code": source, "prefix": "req.ge"})["choices"])
            with self.assertRaisesRegex(ValueError, "별칭"):
                self.workspace.handle("edit", {"code": source, "question": "requests.get 호출 추가"})


class FlowTests(unittest.TestCase):
    def test_function_alias_does_not_replace_outer_flow(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "job.py").write_text(
            "import requests as req\n"
            "def collect(url):\n"
            "    response = req.get(url, timeout=10)\n"
            "    response.raise_for_status()\n"
            "    return response.json()\n"
            "def other(url):\n"
            "    import httpx as req\n"
            "    return req.get(url)\n", encoding="utf-8")
        catalogue = Catalogue(base / "catalogue.db")
        catalogue.scan(base)
        assistant = LocalAssistant(catalogue)
        flow = assistant.answer("collect 처리 흐름")
        self.assertIn("requests.get", flow)
        self.assertIn("response.raise_for_status", flow)
        self.assertIn("response.json", flow)
        self.assertNotIn("httpx", flow)
        self.assertNotIn("이름이 일치하는 호출", flow)
        other = assistant.answer("other 실행 순서")
        self.assertIn("httpx.get", other)
        self.assertNotIn("requests.get", other)

    def test_nested_function_stays_out_of_the_outer_flow(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "job.py").write_text(
            "import requests as req\n"
            "def collect(url):\n"
            "    def fetch():\n"
            "        import httpx as req\n"
            "        return req.get(url)\n"
            "    response = fetch()\n"
            "    response.raise_for_status()\n"
            "    return response.json()\n"
            "def fetch_rows(code, *, category):\n"
            "    return code\n"
            "def parse(rows, /, encoding='utf-8'):\n"
            "    return rows\n", encoding="utf-8")
        catalogue = Catalogue(base / "catalogue.db")
        catalogue.scan(base)
        assistant = LocalAssistant(catalogue)
        flow = assistant.answer("collect 처리 흐름")
        self.assertIn("fetch(6행)", flow)
        self.assertIn("response.raise_for_status", flow)
        self.assertIn("response.json", flow)
        self.assertNotIn("httpx.get", flow)
        inner = assistant.answer("fetch 실행 순서")
        self.assertIn("httpx.get", inner)
        self.assertNotIn("requests.get", inner)
        keyword = assistant.answer("fetch_rows 인자는?")
        self.assertIn("fetch_rows(code, *, category)", keyword)
        self.assertIn("키워드로만", keyword)
        self.assertNotIn("category=category", keyword)
        positional = assistant.answer("parse 인자는?")
        self.assertIn("parse(rows, /)", positional)
        self.assertIn("위치로만", positional)
        self.assertNotIn("encoding", positional)
        completion = assistant.complete("fetch_ro")
        self.assertEqual(completion[0].text, "fetch_rows(code, category=category)")

    def test_alias_scope_and_split_arguments(self):
        from app.crawl_review import Program
        source = (
            "import requests as req\n"
            "from requests import get as fetch\n"
            "def collect(url):\n"
            "    return req.get(url, timeout=10)\n"
            "def other(url):\n"
            "    import httpx as req\n"
            "    return req.get(url)\n"
            "def rebound(url):\n"
            "    req = client\n"
            "    return req.get(url)\n"
            "def direct(url):\n"
            "    return fetch(url)\n"
            "def load(code, /, *, category):\n"
            "    return code\n"
        )
        names = [name for _, name in Program(source).calls]
        self.assertEqual(names, ["requests.get", "httpx.get", "req.get", "requests.get"])
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "job.py").write_text(source, encoding="utf-8")
        catalogue = Catalogue(base / "catalogue.db")
        catalogue.scan(base)
        assistant = LocalAssistant(catalogue)
        answer = assistant.answer("load 인자는?")
        self.assertIn("load(code, /, *, category)", answer)
        self.assertIn("위치로만", answer)
        self.assertIn("키워드로만", answer)
