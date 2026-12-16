import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

from windows_check import check


class WindowsPythonTests(unittest.TestCase):
    def test_version(self):
        check((3, 13, 5), 2**63 - 1)
        check((3, 13, 12), 2**63 - 1)
        check((3, 14, 3), 2**63 - 1)
        check((3, 14, 4), 2**63 - 1)
        for version in ((3, 12, 9), (3, 13, 4), (3, 14, 2), (3, 15, 0)):
            with self.assertRaises(SystemExit):
                check(version, 2**63 - 1)
        with self.assertRaises(SystemExit):
            check((3, 14, 3), 2**31 - 1)

    def test_conda_precedes_old_venv(self):
        common = Path("windows_python.bat").read_text()
        self.assertLess(
            common.index("if defined CONDA_PREFIX"), common.index(".venv314")
        )
        self.assertIn(r"%CONDA_PREFIX%\python.exe", common)
        self.assertIn(r"%CONDA_PREFIX%\Library\bin", common)
        for name in ("start", "build", "install", "check"):
            script = Path(f"{name}_windows.bat").read_text()
            self.assertIn('call "%~dp0windows_python.bat"', script)
            self.assertIn('"%PY%"', script)
            self.assertNotIn("py -3", script)
            self.assertNotIn(".venv\\", script)

    @unittest.skipUnless(sys.version_info[:2] == (3, 14), "Python 3.14 syntax")
    def test_new_syntax(self):
        from app.minimal_edit import minimal_edit
        from engine.team import inspect_code

        src = 'def title( x ):\n    return  t"자료 {x}"\n'
        revised = minimal_edit(src, src.replace("자료", "통계"))
        self.assertEqual(revised, src.replace("자료", "통계"))
        self.assertIn("통과", inspect_code(revised, "검사"))
