import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.file_merge import merge_reply, reference_parts, wants_edit
from server import Workspace


class FileMergeTests(unittest.TestCase):
    def setUp(self):
        self.source = "import pandas as pd\n\ndef clean(df):\n    return df\n\nprint('keep')\n"

    def reply(self, old, new):
        return json.dumps({"message": "수정했습니다.", "changes": [{"old": old, "new": new}]}, ensure_ascii=False)

    def test_exact_changes_and_unchanged_original(self):
        result = merge_reply(self.source, self.reply("    return df", "    return df.drop_duplicates()"),
                             "test.py", [self.source])
        self.assertEqual(result["changes"], [{"old": "    return df", "new": "    return df.drop_duplicates()"}])
        self.assertIn("+    return df.drop_duplicates()", result["diff"])
        self.assertNotIn("-print('keep')", result["diff"])
        self.assertNotIn("code", result)

    def test_local_layout_preserved_in_diff_and_spans(self):
        source = "def collect( url ):\n    response  = requests.get( url )\n    data      = response.json()\n\n    return data\n\nprint('keep')\n"
        old = source[:source.index("\n\nprint")]
        new = "def collect(url):\n    response = requests.get(url, timeout=30)\n    data = response.json()\n    return data"
        expected = old.replace("get( url )", "get( url, timeout=30 )")
        result = merge_reply(source, self.reply(old, new), "test.py", [source])
        self.assertEqual(result["spans"][0]["new"], expected)
        self.assertGreater(result["layout_restored"], 0)
        self.assertNotIn("-    data", result["diff"])
        self.assertNotIn("-def collect", result["diff"])

    def test_layout_only_edit_is_noop_unless_requested(self):
        source = "x  = 1\nprint(x)\n"
        old, new = "x  = 1", "x = 1"
        result = merge_reply(source, self.reply(old, new), "test.py", [source])
        self.assertEqual(result["spans"], [])
        result = merge_reply(source, self.reply(old, new), "test.py", [source], request="공백 정리")
        self.assertEqual(result["spans"][0]["new"], new)

    def test_invalid_or_ambiguous_patch_never_merges(self):
        for old, new in (
            ("    return wrong", "    return df"),
            ("return df", "return df.drop_duplicates()"),
            ("    return df", "    return ("),
            (self.source, "print(1)\n"),
        ):
            with self.subTest(old=old), self.assertRaises(ValueError):
                merge_reply(self.source, self.reply(old, new), "test.py", [self.source])
        newline = merge_reply(self.source, self.reply("    return df\n", "    return df.drop_duplicates()"), "test.py", [self.source])
        self.assertTrue(newline["spans"][0]["new"].endswith("\n"))
        repeated = self.source + "\ndef other(df):\n    return df\n"
        with self.assertRaises(ValueError):
            merge_reply(repeated, self.reply("    return df", "    return None"), "test.py", [repeated])
        with self.assertRaises(ValueError):
            merge_reply(self.source, self.reply("    return df", "    return None"), "test.py", ["print('keep')"])
        overlap = json.dumps({"message": "", "changes": [
            {"old": "def clean(df):\n    return df", "new": "def clean(df):\n    return None"},
            {"old": "    return df", "new": "    return 1"},
        ]})
        with self.assertRaises(ValueError):
            merge_reply(self.source, overlap, "test.py", [self.source])

    def test_local_indent_alignment_preserves_relative_nesting(self):
        from engine.file_merge import finalize_changes
        old = "    value = load()"
        source = "def collect():\n" + old + "\n    return value\n"
        start = source.index(old)
        new = "value = load()\nif skip_today(value):\n    return value"
        result = finalize_changes(source, "collect.py", "오늘 파일 확인",
                                  [(start, start+len(old), old, new)])
        self.assertEqual(result["spans"][0]["new"],
                         "    value = load()\n    if skip_today(value):\n        return value")
        self.assertTrue(any("들여쓰기를 보정" in warning for warning in result["warnings"]))

    def test_large_context_and_read_only(self):
        self.assertTrue(wants_edit("clean 함수의 중복 제거 기능을 추가해 주세요"))
        self.assertFalse(wants_edit("수정 방법을 설명해 주세요"))
        self.assertFalse(wants_edit("왜 이 함수에서 데이터가 삭제되는지 설명해 주세요"))
        self.assertFalse(wants_edit("중복 제거하는 함수가 어디에 있나요?"))
        self.assertTrue(wants_edit("중복 제거 기능을 넣어 주세요"))
        self.assertFalse(wants_edit("수정하지 말고 설명만 해주세요"))
        source = "# filler\n" * 500 + self.source
        parts, omitted = reference_parts(source, "clean 함수 수정", 1000)
        self.assertTrue(omitted)
        self.assertTrue(any("def clean(df):" in item for item in parts))
        self.assertTrue(all(item in source for item in parts))

    def test_korean_question_preserves_exact_current_source(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "src"
        root.mkdir()
        (root / "test.py").write_text("stale_disk = 1\n", encoding="utf8")
        app = Workspace(root, base / "state", base / "out")
        source = "# 한글 주석\n" * 400 + self.source
        question = "이 코드에서 데이터가 어떻게 처리되는지 설명해 주세요."
        with (
            patch.object(app.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(app.studio.phi, "run", return_value="원문 설명입니다.") as run,
        ):
            for scope, code in (("file", source), ("selection", source[100:])):
                result = app.handle("ask", {
                    "chat_mode": "ai", "source_scope": scope, "focus": "test.py",
                    "code": code, "question": question, "chat_style": "fast",
                    "selection": {"start": 1, "end": 400},
                    "mentions": ["test.py"],
                })
                payload = json.loads(run.call_args.args[1])
                self.assertEqual(payload["source"], code)
                self.assertEqual(payload["request"], question)
                self.assertEqual(payload["source_scope"], scope)
                self.assertIn("생략 없이", result["source_status"])
                self.assertNotIn("merge_changes", result)
                self.assertNotIn("stale_disk", run.call_args.args[1])
            self.assertEqual(run.call_count, 2)

    def test_explicit_context_overflow_falls_back_to_all_ranges(self):
        from engine.studio import Studio
        from engine.phi import InputContextError

        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        studio = Studio(base)
        source = "".join(f"def f{i}():\n    return {i}\n\n" for i in range(80))
        consumed = []
        def generate(system, raw, **kwargs):
            payload = json.loads(raw)
            if len(payload["source"]) > 420:
                raise InputContextError("fixture")
            consumed.append(payload["source"])
            return "구간 분석입니다."
        with (
            patch.object(studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(studio.phi, "run", side_effect=generate),
        ):
            result = studio.chat("전체 코드 설명", source, source_scope="file")
        self.assertGreater(result["chunk_count"], 1)
        self.assertEqual("".join(consumed), source)
        self.assertIn("생략 없이", result["source_status"])

    def test_split_patches_keep_exact_offsets_and_validate_together(self):
        from engine.studio import Studio
        from engine.phi import InputContextError

        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        studio = Studio(base)
        source = "# 😀\n" + "".join(f"def f{i}():\n    return 0\n\n" for i in range(12))
        consumed = []
        def generate(system, raw, **kwargs):
            payload = json.loads(raw)
            part = payload["source_parts"][0]
            if part.count("    return 0") > 1:
                raise InputContextError("fixture")
            consumed.append(part)
            changes = [{"old": "    return 0", "new": "    return 1"}] if "    return 0" in part else []
            return json.dumps({"message": "구간 검토", "changes": changes})
        with (
            patch.object(studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(studio.phi, "run", side_effect=generate),
        ):
            result = studio.file_edit("모든 함수 반환값 변경", source, "test.py")
        self.assertEqual("".join(consumed), source)
        self.assertEqual(len(result["merge_spans"]), 12)
        self.assertGreater(result["chunk_count"], 1)
        self.assertTrue(result["merge_warnings"])
        raw = source.encode("utf-16-le")
        for span in reversed(result["merge_spans"]):
            lo, hi = 2 * span["start"], 2 * span["end"]
            self.assertEqual(raw[lo:hi].decode("utf-16-le"), span["old"])
            raw = raw[:lo] + span["new"].encode("utf-16-le") + raw[hi:]
        self.assertEqual(raw.decode("utf-16-le"), source.replace("return 0", "return 1"))

    def test_chunk_boundaries_preserve_every_character(self):
        from engine.chunked_source import ranges, subdivide, boundaries
        source = "# 한글 😀\n" + "def f():\n    return 1\n\n" * 50
        for editing in (False, True):
            parts = list(ranges(source, 0, len(source), 180, editing=editing))
            self.assertEqual("".join(source[a:b] for a, b in parts), source)
            self.assertEqual(parts[0][0], 0)
            self.assertEqual(parts[-1][1], len(source))
            self.assertTrue(all(a[1] == b[0] for a, b in zip(parts, parts[1:])))
        self.assertIsNone(subdivide("single line", 0, 11, editing=True, edges=boundaries("single line")))

    def test_selection_merge_uses_exact_offset_even_when_code_repeats(self):
        source = "# 😀 한글\n\ndef first(df):\n    return df\n\ndef second(df):\n    return df\n"
        old = "    return df"
        start = source.rindex(old)
        end = start + len(old)
        result = merge_reply(source, self.reply(old, "    return df.drop_duplicates()"),
                             "test.py", [old], selection=(start, end))
        self.assertEqual(result["spans"][0]["start"], len(source[:start].encode("utf-16-le")) // 2)
        self.assertEqual(result["spans"][0]["end"], len(source[:end].encode("utf-16-le")) // 2)
        self.assertIn("+    return df.drop_duplicates()", result["diff"])
        self.assertNotIn("-def first", result["diff"])
        with self.assertRaises(ValueError):
            merge_reply(source, self.reply("def first(df):", "def other(df):"),
                        "test.py", [old], selection=(start, end))
        with self.assertRaises(ValueError):
            merge_reply(source, self.reply(old, "    return ("), "test.py", [old], selection=(start, end))

    def test_selected_route_checks_full_buffer_but_model_gets_only_selection(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "src"
        root.mkdir()
        path = root / "test.py"
        source = "# 😀\n\ndef first(df):\n    return df\n\ndef second(df):\n    return df\n"
        path.write_text(source, encoding="utf8")
        selected = "    return df"
        start = source.rindex(selected)
        left = len(source[:start].encode("utf-16-le")) // 2
        app = Workspace(root, base / "state", base / "out")
        body = {"chat_mode": "ai", "source_scope": "selection", "focus": "test.py",
                "code": selected, "editor_base": source,
                "selection": {"start": 7, "end": 7, "from": left, "to": left + len(selected)},
                "question": "중복 제거 기능을 추가해 주세요"}
        with (
            patch.object(app.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(app.studio.phi, "run", return_value=self.reply(selected, "    return df.drop_duplicates()")) as run,
        ):
            result = app.handle("ask", body)
            run.assert_called_once()
            payload = json.loads(run.call_args.args[1])
            self.assertEqual(payload["source_parts"], [selected])
            self.assertNotIn("def first", run.call_args.args[1])
            self.assertIn("def second", run.call_args.args[1])
            self.assertIn("surrounding", payload)
            self.assertEqual(result["merge_spans"][0]["start"], left)
            self.assertEqual(path.read_text(encoding="utf8"), source)
            with self.assertRaises(ValueError):
                app.handle("ask", {**body, "editor_base": source.replace("return df", "return 99")})
            run.assert_called_once()
        with patch.object(app.studio, "chat", return_value={"text": "설명"}) as chat:
            explained = app.handle("ask", {**body, "question": "코드 설명만 해주세요", "merge_request": True,
                                           "conversation": [{"role": "assistant", "content": "drop_duplicates()를 사용하세요."}]})
            chat.assert_called_once()
            self.assertNotIn("merge_spans", explained)
            self.assertNotIn("merge_changes", explained)
            self.assertEqual(path.read_text(encoding="utf8"), source)

    def test_selection_context_and_explicit_analysis_mode(self):
        from engine.code_context import selection_bounds, selection_context
        source = "# 😀\nimport pandas as pd\n\ndef clean(rows):\n    df = pd.DataFrame(rows)\n    return df\n"
        selected = "    return df"
        start = source.index(selected)
        left = len(source[:start].encode("utf-16-le")) // 2
        selection = {"start": 6, "end": 6, "from": left, "to": left + len(selected)}
        bounds = selection_bounds(source, selected, selection)
        context = selection_context(source, bounds)
        context_text = "\n".join(item["code"] for item in context)
        self.assertIn("def clean(rows):", context_text)
        self.assertIn("df = pd.DataFrame(rows)", context_text)
        self.assertIn("import pandas as pd", context_text)
        self.assertNotIn(selected, context_text)
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "src"
        root.mkdir()
        (root / "test.py").write_text(source, encoding="utf8")
        app = Workspace(root, base / "state", base / "out")
        with (
            patch.object(app.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(app.studio.phi, "run", return_value="현재 함수 설명입니다.") as run,
        ):
            result = app.handle("ask", {
                "chat_mode": "ai", "source_scope": "selection", "focus": "test.py",
                "code": selected, "editor_base": source, "selection": selection,
                "code_intent": "explain", "question": "중복 제거 기능 추가해 주세요",
            })
            payload = json.loads(run.call_args.args[1])
            self.assertEqual(payload["source"], selected)
            self.assertEqual(payload["surrounding"], context)
            self.assertEqual(list(payload)[-1], "request")
            self.assertIn("주변 함수 문맥 포함", result["source_status"])
            self.assertNotIn("merge_changes", result)
            run.assert_called_once()

    def test_warn_on_new_unresolved_name(self):
        result = merge_reply(self.source,
                             self.reply("    return df", "    return missing_dataframe"),
                             "test.py", [self.source])
        self.assertIn("missing_dataframe", result["warnings"][0])

    def test_date_check_returns_first_response_patch(self):
        from engine.file_merge import wants_merge
        from engine.team import date_guidance

        question = "오늘 받은 파일 생성일 체크"
        self.assertTrue(wants_merge(question))
        self.assertTrue(wants_merge("코드 더 간단하게"))
        self.assertFalse(wants_merge("이 함수의 동작을 설명해 주세요"))
        self.assertFalse(wants_merge("수정하지 말고 설명만 해주세요"))
        self.assertIn("date.today()", date_guidance(question))
        self.assertIn("st_birthtime", date_guidance(question))
        self.assertIn("st_mtime", date_guidance(question))
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "src"
        root.mkdir()
        source = "from datetime import date\n\ndef today():\n    return None\n"
        (root / "test.py").write_text(source, encoding="utf8")
        app = Workspace(root, base / "state", base / "out")
        with (
            patch.object(app.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(app.studio.phi, "run", return_value=self.reply("    return None", "    return date.today()")) as run,
        ):
            result = app.handle("ask", {
                "chat_mode": "ai", "source_scope": "file", "focus": "test.py",
                "code": source, "question": question, "code_intent": "auto",
            })
            run.assert_called_once()
            self.assertIn("date.today()", run.call_args.args[0])
            self.assertEqual(result["merge_changes"][0]["new"], "    return date.today()")
            self.assertTrue(result["merge_spans"])
            self.assertFalse(result["merge_auto_allowed"])
            self.assertEqual((root / "test.py").read_text(encoding="utf8"), source)

    def test_fast_patch_uses_first_available_budget_without_unrelated_history(self):
        from engine.studio import Studio

        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        studio = Studio(base)
        with (
            patch.object(studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(studio.phi, "run", return_value=self.reply("    return df", "    return df.drop_duplicates()")) as run,
        ):
            result = studio.file_edit("중복 제거 기능을 추가해 주세요", self.source, "test.py",
                                      style="fast", history=[{"role": "user", "content": "unrelated previous topic"}])
            run.assert_called_once()
            self.assertIsNone(run.call_args.kwargs["limit"])
            payload = json.loads(run.call_args.args[1])
            self.assertEqual(payload["source_parts"], [self.source])
            self.assertNotIn("conversation", payload)
            self.assertIn("변경만 반환", run.call_args.args[0])
            self.assertTrue(result["merge_spans"])
            self.assertIn("@@", result["diff"])

    def test_patch_releases_worker_before_merge(self):
        from unittest.mock import Mock
        from engine.studio import Studio

        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        studio = Studio(base)
        child = Mock()
        child.poll.return_value = None

        def generate(*args, **kwargs):
            studio.phi.child = child
            return self.reply("    return df", "    return df.drop_duplicates()")

        with (
            patch.object(studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(studio.phi, "run", side_effect=generate) as run,
        ):
            result = studio.file_edit("중복 제거", self.source, "test.py")
            run.assert_called_once()
            self.assertTrue(result["merge_spans"])
            child.terminate.assert_called_once()
            child.wait.assert_called_once()
            self.assertIsNone(studio.phi.child)

    def test_diff_preserves_rows_without_trailing_newline(self):
        from server import unified

        for diff in (unified("x = 1", "x = 2"),
                     merge_reply("x = 1", self.reply("x = 1", "x = 2"),
                                 "test.py", ["x = 1"])["diff"]):
            self.assertIn("-x = 1\n", diff)
            self.assertIn("+x = 2\n", diff)

    def test_full_file_route_returns_patch_without_writing(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "src"
        root.mkdir()
        file = root / "test.py"
        file.write_text(self.source, encoding="utf8")
        app = Workspace(root, base / "state", base / "out")
        request = {"chat_mode": "ai", "source_scope": "file", "focus": "test.py", "code": self.source,
                   "question": "clean 함수에서 중복을 제거하도록 수정해 주세요"}
        with (
            patch.object(app.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(app.studio.phi, "run", return_value=self.reply("    return df", "    return df.drop_duplicates()")) as run,
        ):
            result = app.handle("ask", request)
            run.assert_called_once()
            self.assertEqual(result["target"], "test.py")
            self.assertEqual(len(result["merge_changes"]), 1)
            self.assertNotIn("proposal", result)
            self.assertEqual(file.read_text(encoding="utf8"), self.source)
        with patch.object(app.studio, "chat", return_value={"text": "설명"}) as chat:
            result = app.handle("ask", {**request, "question": "코드 설명만 해주세요"})
            chat.assert_called_once()
            self.assertNotIn("merge_changes", result)
