"""Test: a file name with control bytes (ESC) is never echoed raw on stdout/stderr.
Scratch files go under TMPDIR if set, else the current directory."""
import json, os, subprocess, sys, tempfile, unittest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NC = os.path.join(ROOT, "normcheck.py")
BAD = "n\x1b[31mm.png"


class T(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="esc_", dir=os.environ.get("TMPDIR") or os.getcwd())
        self.d = self.td.name
        Image.new("RGB", (8, 8), (128, 128, 255)).save(os.path.join(self.d, BAD))
        Image.new("RGB", (8, 8), (128, 128, 255)).save(os.path.join(self.d, "ok.png"))

    def tearDown(self):
        self.td.cleanup()

    def run_nc(self, *args):
        return subprocess.run([sys.executable, "-I", NC, *args], cwd=self.d, capture_output=True, timeout=60)

    def clean(self, r):
        self.assertNotIn(b"\x1b", r.stdout + r.stderr)

    def test_argparse_extra_argument(self):
        r = self.run_nc("ok.png", BAD)
        self.clean(r)
        self.assertEqual(r.returncode, 2)
        self.assertIn(b"unrecognized arguments: n\\x1b[31mm.png", r.stderr)
        r = self.run_nc("ok.png", "--bad\x1b[31m")
        self.clean(r)
        self.assertEqual(r.returncode, 2)

    def test_report_line(self):
        r = self.run_nc(BAD)
        self.clean(r)
        self.assertIn(b"\\x1b", r.stdout)

    def test_missing_input(self):
        r = self.run_nc("no\x1b[1m.png")
        self.assertEqual(r.returncode, 2)
        self.clean(r)
        self.assertIn(b"\\x1b", r.stderr)

    def test_missing_height(self):
        r = self.run_nc("ok.png", "--height", "h\x1b[1m.png")
        self.assertEqual(r.returncode, 2)
        self.clean(r)
        self.assertIn(b"\\x1b", r.stderr)

    def test_flip_g_output_name(self):
        r = self.run_nc("ok.png", "--flip-g", "sub\x1b[1m/o.png")
        self.clean(r)
        r = self.run_nc("ok.png", "--flip-g", BAD)  # exists: refused
        self.assertEqual(r.returncode, 2)
        self.clean(r)

    def test_flipped_to_line(self):
        r = self.run_nc("ok.png", "--flip-g", "f\x1b[1m.png")
        self.clean(r)
        self.assertIn(b"f\\x1b[1m.png", r.stdout)

    def test_json_escapes(self):
        r = self.run_nc(BAD, "--json")
        self.clean(r)
        self.assertEqual(json.loads(r.stdout)["file"], BAD)


if __name__ == "__main__":
    unittest.main()
