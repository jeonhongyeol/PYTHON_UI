import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

"""The Windows installer is pinned to D:\\Allama and loopback."""
import unittest
from pathlib import Path


class InstallScriptTests(unittest.TestCase):
    def test_allama_install_contract(self):
        script = Path("install_allama.ps1").read_text(encoding="utf-8")
        starter = Path("start_windows.bat").read_text(encoding="utf-8")
        self.assertIn(r"D:\Allama", script)
        self.assertIn(r"D:\Allama\models", script)
        self.assertIn("127.0.0.1:11434", script)
        self.assertIn("qwen3.5:4b", script)
        self.assertIn("Ollama Inc", script)
        self.assertNotIn("0.0.0.0", script)
        self.assertNotIn("install_allama.ps1", starter)
        self.assertNotIn("--scan", starter)
        self.assertIn("PYNOTE_AUTO_DOWNLOAD=0", starter)
        self.assertIn("PYNOTE_LOCAL_URL=", starter)
