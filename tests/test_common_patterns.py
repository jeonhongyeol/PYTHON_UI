import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from app import common_patterns as patterns
from server import Workspace


class Patterns(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "das"
        self.root.mkdir()
        self.app = Workspace(self.root, base / "state", base / "out")
        self.phi = self.app.studio.phi
        self.enterContext(
            patch.object(self.phi, "available", return_value=["phi4-mini"])
        )

    def write(self, path, code):
        f = self.root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(code, encoding="utf8")
        return f

    def rows(self, role="PY"):
        return self.app.handle("common-recipes", {"role": role, "new_project": True})

    def test_learned_line_opens_complete_original_function(self):
        source = (
            "# collection\n"
            "def C30_observation(rows):\n"
            "    logging.info('starting')\n"
            "    for row in rows:\n"
            "        print(row)\n"
            "    return len(rows)\n"
        )
        path = "PY/agency/job.py"
        file = self.write(path, source)
        for newline in ("\n", "\r\n"):
            original = source.replace("\n", newline)
            file.write_bytes(original.encode("utf-8"))
            result = self.app.handle("common-function-source", {"path": path, "line": 3})
            self.assertEqual((result["name"], result["start"], result["end"]), ("C30_observation", 2, 6))
            self.assertEqual(result["code"], original.split(newline, 1)[1])

    def test_agencies_not_folders_and_role_separation(self):
        for i in range(6):
            self.write(
                f"A/jobs/{i}/x.py",
                "import requests as r\nr.get('https://secret.invalid',headers=secret)\n"
                * 5,
            )
        self.write("VALID/A/x.py", "import requests\nrequests.get(url)")
        self.write("DL/B/x.py", "import requests\nrequests.get(url)")
        self.app.catalogue.scan(self.root)
        self.assertEqual(self.rows()["items"], [])
        for agency in ("B", "C"):
            self.write(
                f"{agency}/get.py",
                "from requests import get\nget(url, params=payload, timeout=15)",
            )
        self.app.catalogue.scan(self.root)
        (row,) = self.rows()["items"]
        self.assertEqual((row["agencies"], row["files"]), (3, 8))
        self.assertIn("params=params", row["example"])
        self.assertNotIn("headers=", row["example"])
        self.assertNotIn("secret", str(self.rows()))
        self.assertEqual(self.rows("VALID")["items"], [])
        self.assertEqual(self.app.catalogue.scan(self.root)[1], 9)

    def test_custom_transform_and_no_model_lookup(self):
        self.write("A/p.py", "a = text.strip().replace('private', '')")
        self.write("B/p.py", "b = name.strip().replace('internal', '-')")
        self.app.catalogue.scan(self.root)
        (row,) = self.rows()["items"]
        self.assertIn("def clean_strip_replace(text, old, new)", row["definition"])
        self.assertNotIn("private", str(row))
        with patch.object(
            self.phi, "run", side_effect=AssertionError("unexpected inference")
        ):
            reply = self.app.handle(
                "ask", {"chat_mode": "ai", "question": "strip replace 공통 함수 사용법"}
            )
        self.assertIn("text.strip().replace", reply["example"])
        self.assertIn("A/p.py:1", reply["text"])
        self.assertIsNone(patterns.choose([row], "replace strip"))
        for name in ("A", "B"):
            self.write(
                f"{name}/p.py",
                "from pynote_common import clean_strip_replace\na=clean_strip_replace(value, old, new)",
            )
        self.app.catalogue.scan(self.root)
        self.assertEqual(self.rows()["items"][0]["definition"], row["definition"])

    def test_all_definitions_and_examples(self):
        for key, spec in patterns.SPECS.items():
            definition, example, direct = patterns.render(key, spec.options.split())
            for code in (definition, example, direct):
                compile(code, "fixture", "exec")
        module = {}
        # Only execute generated library code; never execute the indexed projects.
        exec(patterns.render("frame.to_csv", [])[0], module)  # noqa: S102
        df = Mock()
        module["save_csv"](df, "local.csv", encoding="cp949", index=False)
        df.to_csv.assert_called_once_with("local.csv", encoding="cp949", index=False)

    def test_chat_delivery_deployment_and_removal(self):
        for name in ("A", "B"):
            self.write(
                f"{name}/read.py",
                "import pandas as pd\ndf=pd.read_csv(filename,encoding='cp949')",
            )
        self.app.catalogue.scan(self.root)

        def ask():
            with patch.object(self.phi, "run", return_value="ok") as model:
                result = self.app.handle(
                    "ask",
                    {"chat_mode": "ai", "question": "CSV 파일 읽는 코드 작성해줘"},
                )
            self.assertIn("2개 기관", result["source_status"])
            self.assertEqual(model.call_count, 1)
            return json.loads(model.call_args.args[1])["project_style"]

        self.assertIn("pd.read_csv", ask())
        module = self.rows()["module"]
        file = self.write("pynote_common.py", module)
        self.assertNotIn("pynote_common", ask())
        file.unlink()
        self.assertNotIn("pynote_common", ask())
        self.assertIsNone(
            self.phi.project_style.recipe("공통모듈 없이 csv 읽기", "", "")
        )
        (self.root / "B/read.py").unlink()
        self.app.catalogue.scan(self.root)
        self.assertFalse(self.rows()["items"])

    def test_same_api_role_options_and_invalidations(self):
        for name in ("A", "B"):
            self.write(f"{name}/x.py", "df.to_csv(path,index=False)")
            self.write(f"VALID/{name}/x.py", "df.to_csv(path,encoding='utf8')")
        self.app.catalogue.scan(self.root)
        lookup = self.phi.project_style.recipe
        self.assertIn("index=index", lookup("CSV 저장", "", "A/x.py")["example"])
        self.assertIn(
            "encoding=encoding", lookup("CSV 저장", "", "VALID/B/x.py")["example"]
        )
        self.assertEqual(self.rows()["module"].count("def save_csv("), 1)
        self.app.catalogue.prune_deleted(lambda p: p == "A/x.py")
        self.assertFalse(self.rows()["items"])
        self.app.catalogue.forget()
        self.assertFalse(self.rows("VALID")["module"])

    def test_body_sample_is_read_only_and_adapted(self):
        originals = {}
        for agency, name in (("A", "res"), ("B", "resp")):
            src = (
                f"import requests\ndef fetch(url):\n    {name} = requests.get(url, timeout=42)\n"
                f"    {name}.raise_for_status()\n    return {name}.json()['PRIVATE']\n"
            )
            originals[self.write(f"{agency}/job.py", src)] = src
        self.app.catalogue.scan(self.root)
        result = self.app.handle("common-recipes", {})
        self.assertNotIn("module", result)
        self.assertNotIn("pynote_common", str(result))
        self.assertNotIn("PRIVATE", str(result))
        self.assertNotIn("42", str(result))
        self.assertTrue(result["items"][0]["body"])
        row = self.phi.project_style.recipe(
            "GET 입수", "reply = requests.get(api_url, timeout=wait)", "A/job.py"
        )
        self.assertIn("reply = requests.get(api_url, timeout=wait)", row["example"])
        self.assertIn("reply.raise_for_status()", row["example"])
        self.assertIn("sample_value_", row["example"])
        reply = self.app.handle("ask", {"question": "GET 샘플 코드 보기"})
        self.assertIn("raise_for_status", reply["example"])
        for path, src in originals.items():
            self.assertEqual(path.read_text(), src)

    def test_selection_sample_requires_manual_review(self):
        code = "reply = requests.get(api_url, timeout=wait)"
        src = f"import requests\ndef get(api_url,wait):\n    {code}\n    reply.raise_for_status()\n    return reply.json()\n"
        for agency in ("A", "B"):
            self.write(agency + "/job.py", src)
        self.app.catalogue.scan(self.root)
        self.app.sync_source_index()
        start = src.index(code)
        body = {
            "question": "GET 입수 코드 수정해줘",
            "chat_mode": "ai",
            "source_scope": "selection",
            "focus": "A/job.py",
            "code_intent": "edit",
            "editor_base": src,
            "selection": {"from": start, "to": start + len(code), "start": 3, "end": 3},
            "code": code,
        }
        response = {
            "message": "ok",
            "changes": [{"old": code, "new": code.replace("wait", "10")}],
        }
        with patch.object(self.phi, "run", return_value=json.dumps(response)) as model:
            result = self.app.handle("ask", body)
        prompt = json.loads(model.call_args.args[1])
        self.assertIn("raise_for_status", prompt["project_style"])
        self.assertEqual(prompt["source_parts"], [code])
        self.assertFalse(result["merge_auto_allowed"])
        self.assertIn("직접 검토", result["source_status"])
