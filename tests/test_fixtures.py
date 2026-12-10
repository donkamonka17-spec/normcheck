"""Fixture tests: regenerate fixtures into a temp dir, run normcheck on each, compare to
tools/fixtures_expected.json (first version of the expected verdicts written before normcheck was run on them; three corrected afterwards, see README).

Exit codes are always hard. Verdict / green are hard only where the manifest says so.
"""
import filecmp
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import make_fixtures  # noqa: E402

NORMCHECK = os.path.join(ROOT, "normcheck.py")
MANIFEST = os.path.join(ROOT, "tools", "fixtures_expected.json")

def load_cases():
    with open(MANIFEST) as f:
        cases = json.load(f)["cases"]
    out = []
    for c in cases:
        c = dict(c)
        out.append(c)
    return out


def run(cwd, args):
    return subprocess.run([sys.executable, "-I", NORMCHECK] + args, cwd=cwd,
                          capture_output=True, text=True)


class FixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = os.path.join(cls.tmp.name, "fx")
        cls.lines = make_fixtures.write_all(cls.dir)
        cls.cache = {}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def result(self, case, extra=()):
        key = (case["id"], tuple(extra))
        if key not in self.cache:
            self.cache[key] = run(self.dir, case["args"] + list(extra))
        return self.cache[key]

    def test_chunk_lists(self):
        names = sorted(os.listdir(self.dir))
        self.assertEqual(len(names), 18)
        for n in names:
            with open(os.path.join(self.dir, n), "rb") as f:
                self.assertEqual(make_fixtures.chunk_names(f.read()), ["IHDR", "IDAT", "IEND"], n)

    def test_two_runs_identical(self):
        with tempfile.TemporaryDirectory() as t:
            other = os.path.join(t, "fx2")
            lines2 = make_fixtures.write_all(other)
            self.assertEqual(self.lines, lines2)
            cmp = filecmp.dircmp(self.dir, other)
            self.assertEqual((cmp.left_only, cmp.right_only, cmp.diff_files), ([], [], []))

    def test_refuses_overwrite(self):
        before = sorted(self.lines)
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "tools", "make_fixtures.py"), self.dir],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("refusing", r.stderr)
        got = []
        for n in os.listdir(self.dir):
            with open(os.path.join(self.dir, n), "rb") as f:
                got.append("%s  %s" % (hashlib.sha256(f.read()).hexdigest(), n))
        got.sort()
        self.assertEqual(got, before)

    def test_manifest_cases(self):
        for c in load_cases():
            with self.subTest(case=c["id"]):
                r = self.result(c)
                self.assertEqual(r.returncode, c["exit"], r.stdout + r.stderr)
                if c["exit"] == 2:
                    self.assertTrue(r.stderr.strip())
                    self.assertEqual(r.stdout.strip(), "")  # prediction held: no stdout report
                    continue
                if c["verdict_hard"] and c["verdict"]:
                    self.assertIn("verdict: " + c["verdict"], r.stdout)
                if c["green_hard"] and c["green"]:
                    self.assertIn("green convention: " + c["green"], r.stdout)

    def test_json_matches_text(self):
        for c in load_cases():
            if c["exit"] == 2:
                continue
            with self.subTest(case=c["id"]):
                t = self.result(c)
                j = self.result(c, ["--json"])
                self.assertEqual(j.returncode, t.returncode)
                d = json.loads(j.stdout)
                self.assertIn("verdict: " + d["verdict"], t.stdout)
                self.assertEqual(t.stdout.count("\nproblem: "), len(d["problems"]))
                self.assertEqual(d["plausible_normal_map"], d["verdict"] == "plausible normal map")

    def js(self, args):
        r = run(self.dir, args + ["--json"])
        return r, json.loads(r.stdout)

    def test_f10_equals_f02(self):
        _, a = self.js(["F02.png", "--height", "HS.png"])
        _, b = self.js(["F10.png", "--height", "HS.png"])
        for d in (a, b):
            d.pop("file")
        # alpha note is the only allowed difference
        self.assertEqual(b.pop("note"), "alpha channel ignored")
        self.assertEqual(a, b)

    def test_f04_vs_f02(self):
        _, a = self.js(["F02.png", "--height", "HS.png"])
        _, b = self.js(["F04.png", "--height", "HS.png"])
        ga, gb = a["green_convention"], b["green_convention"]
        self.assertEqual(ga["guess"], "OpenGL (+Y up)")
        self.assertEqual(gb["guess"], "DirectX (-Y up)")
        self.assertAlmostEqual(ga["corr_x"], gb["corr_x"], places=9)
        self.assertAlmostEqual(ga["corr_y"], -gb["corr_y"], places=9)
        self.assertAlmostEqual(a["unit_length_error_mean"], b["unit_length_error_mean"], places=6)
        self.assertAlmostEqual(a["mean_y"], -b["mean_y"], places=9)

    def test_f12_wrap_numbers(self):
        # documented: wrap and neighbour steps are averaged over the three channels (about 167 / 3)
        _, d = self.js(["F12.png", "--tiling"])
        w = d["wrap_edge"]
        self.assertTrue(w["mismatch"])
        self.assertAlmostEqual(w["left_right_edge"], 167 / 3, delta=0.5)
        self.assertAlmostEqual(w["left_right_inner"], 1.26, delta=0.05)


if __name__ == "__main__":
    unittest.main()
