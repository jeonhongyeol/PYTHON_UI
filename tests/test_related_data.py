import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.related_data import related_data
from server import Workspace


class RelatedTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "project"
        self.focus = "jobs/main.py"
        (self.root / "jobs").mkdir(parents=True)
        (self.root / "url").mkdir()
        self.csv = self.root / "url/config.csv"
        self.csv.write_bytes(
            (
                "dataset,url,api_key\n"
                + "x,https://example.org/1,HIDDEN\n" * 9
                + "서울,https://example.org/2,HIDDEN\n"
            ).encode("cp949")
        )
        self.source = """from helper import fix
from pathlib import Path
filename = Path(__file__).parent / '..' / 'url' / 'config.csv'
df = pd.read_csv(filename)
url = fix(df['url'])
"""
        (self.root / self.focus).write_text(self.source, encoding="utf8")
        (self.root / "jobs/helper.py").write_text("def fix(x):\n    return x.strip()\n")
        self.app = Workspace(self.root, base / "state", base / "out")

    def ask(self, edit=False, enabled=True):
        code = "url = fix(df['url'])"
        left = self.source.index(code)
        payload = {
            "source_scope": "selection",
            "focus": self.focus,
            "chat_mode": "ai",
            "editor_base": self.source,
            "code": code,
            "selection": {"from": left, "to": left + len(code), "start": 5, "end": 5},
            "question": "서울 데이터 설명",
            "code_intent": "edit" if edit else "explain",
            "auto_related": enabled,
        }
        reply = json.dumps({"message": "ok", "changes": []}) if edit else "ok"
        with (
            patch.object(self.app.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(self.app.studio.phi, "run", return_value=reply) as run,
        ):
            result = self.app.handle("ask", payload)
        return result, json.loads(run.call_args.args[1])

    def test_selected_chat_and_edit(self):
        for edit in [False, True]:
            result, payload = self.ask(edit)
            refs = {
                item["path"]: item["code"]
                for item in payload["surrounding"]
                if "path" in item
            }
            self.assertIn("https://example.org/2", refs["url/config.csv"])
            data = json.loads(refs["url/config.csv"])
            self.assertEqual(data["columns"], ["dataset", "url"])
            self.assertEqual(data["rows_by_zero_based_index"]["9"][0], "서울")
            self.assertNotIn("HIDDEN", str(payload))
            self.assertIn("x.strip()", refs["jobs/helper.py"])
            self.assertIn("url/config.csv", result["source_status"])
            if edit:
                self.assertEqual(payload["source_parts"], ["url = fix(df['url'])"])
        self.assertIn("HIDDEN", self.csv.read_bytes().decode("cp949"))

    def test_disable_and_external_update(self):
        self.assertNotIn("example.org", str(self.ask(enabled=False)))
        self.csv.write_text("dataset,url\ny,https://new.example\n")
        self.assertIn("new.example", str(self.ask()))
        self.csv.unlink()
        self.assertNotIn("new.example", str(self.ask()))

    def test_boundaries(self):
        def read(expr):
            return related_data(self.root, self.focus, expr, 1, 1, "", 2000)

        self.assertTrue(read("pd.read_csv('../url/config.csv')"))
        self.assertTrue(read("pd.read_csv(os.path.join('..', 'url', 'config.csv'))"))
        self.assertTrue(read(r"pd.read_csv(r'..\url\config.csv')"))
        (self.root.parent / "outside.csv").write_text("name\nsecret\n")
        self.assertFalse(read("pd.read_csv('../../outside.csv')"))
        self.assertFalse(read("pd.read_csv('https://example.org/config.csv')"))
        self.assertFalse(read("pd.read_csv(unknown_variable)"))
        self.assertFalse(
            read("pd.read_csv('../url/config.csv')".replace("pd.read_csv", "print"))
        )
        self.assertFalse(read("x=1\npd.read_csv('../url/config.csv')"))
        (self.root / "url/other.json").write_text('{"dataset":"test","token":"HIDDEN"}')
        result = read("open('../url/other.json')")
        self.assertIn("dataset", str(result))
        self.assertNotIn("HIDDEN", str(result))
