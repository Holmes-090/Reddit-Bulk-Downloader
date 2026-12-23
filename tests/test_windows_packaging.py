"""Offline regression checks for the portable Windows build."""
from pathlib import Path
import runpy
import unittest


environment = runpy.run_path(str(
    Path(__file__).resolve().parents[1] / "packaging-tools" / "windows.py"
))["verification_environment"]


class WindowsVerification(unittest.TestCase):
    def test_windows_key_casing_and_path_isolation(self):
        for key in ("SYSTEMROOT", "SystemRoot", "systemroot", "windir"):
            with self.subTest(key=key):
                root = r"D:\Windows"
                source = {key: root, "Path": "old", "PYTHONHOME": "old",
                          "Tk_Library": "old", "VIRTUAL_ENV": "old",
                          "imageio_ffmpeg_exe": "old", "TCL_LIBRARY": "old",
                          "TEMP": "work"}
                env = environment(source)
                self.assertEqual(env["SYSTEMROOT"], root)
                self.assertEqual(env["PATH"], str(Path(root) / "System32"))
                self.assertEqual(env["TEMP"], "work")
                self.assertNotIn("old", env.values())
                self.assertEqual(source["Path"], "old")

    def test_missing_windows_directory(self):
        with self.assertRaisesRegex(RuntimeError, "SystemRoot or windir"):
            environment({"SYSTEMROOT": "", "PATH": "old"})
