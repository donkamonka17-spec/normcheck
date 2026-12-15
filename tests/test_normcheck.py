"""Tests on synthetic maps, all generated here (simulated, not real maps)."""
import io, json, math, os, tempfile, unittest, contextlib
import sys
from PIL import Image
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import normcheck

N = 48


def height(kind, n=N):
    h = []
    for y in range(n):
        row = []
        for x in range(n):
            if kind == "sphere":
                dx, dy = x - n / 2, y - n / 2
                r2 = dx * dx + dy * dy
                v = math.sqrt(max(0.0, (n / 3) ** 2 - r2))
            elif kind == "bumps":
                v = 6 * math.sin(2 * math.pi * 3 * x / n) * math.sin(2 * math.pi * 2 * y / n)
            else:
                v = 0.0
            row.append(v)
        h.append(row)
    return h


def normals(h, flip_g=False, flip_z=False, wrap=True, strength=1.0):
    n = len(h)
    img = Image.new("RGB", (n, n))
    px = img.load()
    for y in range(n):
        for x in range(n):
            xp, xm = (x + 1) % n, (x - 1) % n
            yp, ym = (y + 1) % n, (y - 1) % n
            gx = (h[y][xp] - h[y][xm]) / 2 * strength
            grow = (h[yp][x] - h[ym][x]) / 2 * strength
            vx, vy, vz = -gx, grow, 1.0     # OpenGL: ny = +dh/drow
            L = math.sqrt(vx * vx + vy * vy + vz * vz)
            vx, vy, vz = vx / L, vy / L, vz / L
            if flip_g:
                vy = -vy
            if flip_z:
                vz = -vz
            px[x, y] = tuple(max(0, min(255, int(round((c + 1) * 127.5)))) for c in (vx, vy, vz))
    return img


def gray_height(h, mode="L"):
    n = len(h)
    lo = min(min(r) for r in h)
    hi = max(max(r) for r in h) or 1
    span = (hi - lo) or 1
    if mode == "I;16":
        img = Image.new("I;16", (n, n))
        for y in range(n):
            for x in range(n):
                img.putpixel((x, y), int((h[y][x] - lo) / span * 65535))
        return img
    img = Image.new("L", (n, n))
    for y in range(n):
        for x in range(n):
            img.putpixel((x, y), int((h[y][x] - lo) / span * 255))
    return img


class Base(unittest.TestCase):
    @staticmethod
    def rb(path):
        with open(path, "rb") as fh:
            return fh.read()

    def setUp(self):
        self.td = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(self.td.cleanup)

    def p(self, name):
        return os.path.join(self.td.name, name)

    def save(self, img, name):
        path = self.p(name)
        img.save(path)
        return path

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = normcheck.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def js(self, *argv):
        code, out, err = self.run_cli(*argv, "--json")
        return code, json.loads(out)


class TestMaps(Base):
    def test_flat(self):
        f = self.save(Image.new("RGB", (N, N), (128, 128, 255)), "flat.png")
        code, r = self.js(f)
        self.assertEqual(code, 0)
        self.assertTrue(r["plausible_normal_map"])
        self.assertAlmostEqual(r["mean_x"], 0, delta=0.01)
        self.assertEqual(r["fraction_z_negative"], 0)

    def test_sphere(self):
        f = self.save(normals(height("sphere")), "s.png")
        code, r = self.js(f)
        self.assertEqual(code, 0)
        self.assertLess(r["unit_length_error_mean"], 0.02)
        self.assertLess(r["fraction_length_off_gt_5pct"], 0.05)

    def test_bumps(self):
        f = self.save(normals(height("bumps")), "b.png")
        code, r = self.js(f)
        self.assertEqual(code, 0)
        self.assertEqual(r["verdict"], "plausible normal map")

    def test_flipped_z(self):
        f = self.save(normals(height("bumps"), flip_z=True), "z.png")
        code, r = self.js(f)
        self.assertEqual(code, 1)
        self.assertGreater(r["fraction_z_negative"], 0.9)
        self.assertTrue(any("z < 0" in p for p in r["problems"]))

    def test_noise_photo(self):
        import random
        rnd = random.Random(1)
        img = Image.new("RGB", (N, N))
        img.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(N * N)])
        code, r = self.js(self.save(img, "noise.png"))
        self.assertEqual(code, 1)
        self.assertEqual(r["verdict"], "not a normal map")

    def test_photo_like_gradient(self):
        img = Image.new("RGB", (N, N))
        img.putdata([(x * 5, 200 - y * 3, 90) for y in range(N) for x in range(N)])
        code, r = self.js(self.save(img, "grad.png"))
        self.assertEqual(code, 1)
        self.assertFalse(r["plausible_normal_map"])

    def test_mean_xy_tilt(self):
        f = self.save(Image.new("RGB", (N, N), (200, 60, 230)), "tilt.png")
        code, r = self.js(f)
        self.assertGreater(r["mean_x"], 0.5)
        self.assertLess(r["mean_y"], -0.4)

    def test_tiny(self):
        f = self.save(Image.new("RGB", (1, 1), (128, 128, 255)), "t.png")
        code, r = self.js(f)
        self.assertEqual(code, 0)
        self.assertIn("small_image_warning", r)
        code, r = self.js(f, "--tiling")
        self.assertIn("wrap_edge", r)


def raw_png(path, ctype, depth, w=8, h=8):
    """Write a PNG by hand (Pillow cannot write 16-bit RGB). ctype 2 = RGB, 6 = RGBA."""
    import struct, zlib
    vals = [128, 128, 255, 255][:{2: 3, 6: 4}[ctype]]
    px = b"".join((v * 257).to_bytes(2, "big") if depth == 16 else bytes([v]) for v in vals)
    row = b"\x00" + px * w

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(row * h)) + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(data)


class TestFormats(Base):
    def test_16bit_gray(self):
        f = self.save(gray_height(height("bumps"), "I;16"), "g16.png")
        code, out, err = self.run_cli(f)
        self.assertEqual(code, 2)
        self.assertIn("16-bit", err)

    def test_grayscale(self):
        f = self.save(Image.new("L", (N, N), 128), "g.png")
        code, out, err = self.run_cli(f)
        self.assertEqual(code, 2)
        self.assertIn("not RGB", err)

    def test_rgb16(self):
        img = Image.new("I;16", (4, 4), 30000)
        code, out, err = self.run_cli(self.save(img, "x.png"))
        self.assertEqual(code, 2)

    def test_16bit_rgb_png_refused(self):
        f = self.p("rgb16.png")
        raw_png(f, 2, 16)
        code, out, err = self.run_cli(f)
        self.assertEqual(code, 2)
        self.assertIn("16-bit", err)
        self.assertEqual(out, "")

    def test_16bit_rgba_png_refused(self):
        f = self.p("rgba16.png")
        raw_png(f, 6, 16)
        code, out, err = self.run_cli(f)
        self.assertEqual(code, 2)
        self.assertIn("16-bit", err)

    def test_8bit_rgb_rgba_png_unaffected(self):
        for ctype in (2, 6):
            f = self.p("ok%d.png" % ctype)
            raw_png(f, ctype, 8)
            code, out, err = self.run_cli(f)
            self.assertEqual(code, 0, err)

    def test_non_png_header_check_does_not_crash(self):
        self.assertIsNone(normcheck.png_bit_depth(self.save(Image.new("RGB", (4, 4)), "x.jpg")))
        short = self.p("short.png")
        with open(short, "wb") as f:
            f.write(b"\x89PNG\r\n")
        self.assertIsNone(normcheck.png_bit_depth(short))
        code, out, err = self.run_cli(short)
        self.assertEqual(code, 2)

    def _fifo_case(self, make_args):
        import signal
        fifo = self.p("pipe")
        os.mkfifo(fifo)
        ok = self.save(Image.new("RGB", (8, 8), (128, 128, 255)), "ok.png")
        def boom(*a):
            raise AssertionError("opening the FIFO blocked")
        old = signal.signal(signal.SIGALRM, boom)
        signal.alarm(5)
        try:
            code, out, err = self.run_cli(*make_args(ok, fifo))
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("not a regular file", err)

    def test_fifo_as_image_refused(self):
        self._fifo_case(lambda ok, fifo: [fifo])

    def test_fifo_as_height_refused(self):
        self._fifo_case(lambda ok, fifo: [ok, "--height", fifo])

    def test_rgba(self):
        img = normals(height("bumps")).convert("RGBA")
        code, r = self.js(self.save(img, "a.png"))
        self.assertEqual(code, 0)
        self.assertIn("alpha", r["note"])

    def test_palette(self):
        img = normals(height("bumps")).quantize(16)
        code, out, err = self.run_cli(self.save(img, "p.png"))
        self.assertEqual(code, 2)

    def test_missing_file(self):
        code, out, err = self.run_cli(self.p("nope.png"))
        self.assertEqual(code, 2)
        self.assertIn("not found", err)

    def test_not_an_image(self):
        path = self.p("x.png")
        with open(path, "wb") as fh:
            fh.write(b"hello")
        code, out, err = self.run_cli(path)
        self.assertEqual(code, 2)

    def test_bad_option(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(normcheck.main(["--bogus"]), 2)


class TestConvention(Base):
    def setUp(self):
        super().setUp()
        self.h = height("bumps")
        self.hp = self.save(gray_height(self.h), "h.png")

    def test_opengl(self):
        f = self.save(normals(self.h), "n.png")
        code, r = self.js(f, "--height", self.hp)
        self.assertTrue(r["green_convention"]["guess"].startswith("OpenGL"))

    def test_directx(self):
        f = self.save(normals(self.h, flip_g=True), "n.png")
        code, r = self.js(f, "--height", self.hp)
        self.assertTrue(r["green_convention"]["guess"].startswith("DirectX"))

    def test_inverted_height_still_ok(self):
        inv = Image.eval(gray_height(self.h), lambda v: 255 - v)
        f = self.save(normals(self.h), "n.png")
        code, r = self.js(f, "--height", self.save(inv, "hi.png"))
        self.assertTrue(r["green_convention"]["guess"].startswith("OpenGL"))
        self.assertTrue(r["green_convention"]["height_inverted"])

    def test_height_16bit(self):
        hp = self.save(gray_height(self.h, "I;16"), "h16.png")
        code, r = self.js(self.save(normals(self.h, flip_g=True), "n.png"), "--height", hp)
        self.assertTrue(r["green_convention"]["guess"].startswith("DirectX"))

    def test_unknown_without_height(self):
        code, r = self.js(self.save(normals(self.h), "n.png"))
        self.assertEqual(r["green_convention"]["guess"], "unknown")

    def test_unknown_flat_height(self):
        flat = self.save(Image.new("L", (N, N), 10), "fh.png")
        code, r = self.js(self.save(normals(self.h), "n.png"), "--height", flat)
        self.assertEqual(r["green_convention"]["guess"], "unknown")

    def test_unknown_size_mismatch(self):
        small = self.save(Image.new("L", (8, 8), 10), "sm.png")
        code, r = self.js(self.save(normals(self.h), "n.png"), "--height", small)
        self.assertEqual(r["green_convention"]["guess"], "unknown")

    def test_missing_height(self):
        code, out, err = self.run_cli(self.save(normals(self.h), "n.png"), "--height", self.p("zz.png"))
        self.assertEqual(code, 2)


class TestTilingAndFlip(Base):
    def test_wrap_ok(self):
        f = self.save(normals(height("bumps")), "n.png")
        code, r = self.js(f, "--tiling")
        self.assertFalse(r["wrap_edge"]["mismatch"])
        self.assertEqual(code, 0)

    def test_wrap_mismatch(self):
        # left half tilted one way, right half the other: the wrap edge jumps
        img = Image.new("RGB", (N, N), (60, 128, 230))
        img.paste((200, 128, 230), (N // 2, 0, N, N))
        code, r = self.js(self.save(img, "m.png"), "--tiling")
        self.assertTrue(r["wrap_edge"]["mismatch"])
        self.assertEqual(code, 1)

    def test_flip_g(self):
        src = self.save(normals(height("bumps")), "n.png")
        out = self.p("flipped.png")
        before = self.rb(src)
        code, r = self.js(src, "--flip-g", out)
        self.assertEqual(code, 0)
        self.assertEqual(self.rb(src), before)
        a, b = Image.open(src), Image.open(out)
        for pt in [(3, 5), (20, 30)]:
            self.assertEqual(b.getpixel(pt)[1], 255 - a.getpixel(pt)[1])
            self.assertEqual(b.getpixel(pt)[0], a.getpixel(pt)[0])
        self.assertEqual([f for f in os.listdir(self.td.name) if f.startswith(".normcheck")], [])

    def test_flip_g_unwritable_dir(self):
        if os.geteuid() == 0:
            self.skipTest("root ignores directory permissions")
        src = self.save(normals(height("bumps")), "n.png")
        ro = self.p("ro")
        os.mkdir(ro)
        os.chmod(ro, 0o555)
        try:
            code, out, err = self.run_cli(src, "--flip-g", os.path.join(ro, "o.png"))
        finally:
            os.chmod(ro, 0o755)
        self.assertEqual(code, 2)
        self.assertIn("verdict:", out)  # report printed first
        self.assertNotIn("Traceback", err)
        self.assertNotIn("Errno", err)
        self.assertNotIn(ro, err)
        self.assertEqual(os.listdir(ro), [])

    def test_flip_g_refuses_input(self):
        src = self.save(normals(height("bumps")), "n.png")
        before = self.rb(src)
        code, out, err = self.run_cli(src, "--flip-g", src)
        self.assertEqual(code, 2)
        self.assertEqual(self.rb(src), before)

    def test_flip_g_refuses_existing(self):
        src = self.save(normals(height("bumps")), "n.png")
        other = self.save(Image.new("RGB", (2, 2)), "o.png")
        code, out, err = self.run_cli(src, "--flip-g", other)
        self.assertEqual(code, 2)

    def test_flip_g_changes_guess(self):
        h = height("bumps")
        hp = self.save(gray_height(h), "h.png")
        src = self.save(normals(h), "n.png")
        out = self.p("f.png")
        self.run_cli(src, "--flip-g", out)
        code, r = self.js(out, "--height", hp)
        self.assertTrue(r["green_convention"]["guess"].startswith("DirectX"))

    def test_text_output(self):
        code, out, err = self.run_cli(self.save(normals(height("sphere")), "n.png"))
        self.assertIn("verdict: plausible normal map", out)


class TestFixes(Base):
    def setUp(self):
        super().setUp()
        self.h = height("bumps")
        self.src = self.save(normals(self.h), "n.png")

    def test_flip_missing_dir_reports_anyway(self):
        code, out, err = self.run_cli(self.src, "--flip-g", self.p("nodir/o.png"))
        self.assertEqual(code, 2)
        self.assertIn("verdict: plausible normal map", out)
        self.assertIn("does not exist", err)
        self.assertNotIn(self.td.name, err)
        self.assertNotIn("nodir", err)
        self.assertNotIn("/", err.replace("normcheck: cannot run: ", ""))

    def test_flip_failure_has_no_exit1_line(self):
        flat = self.save(normals(height("bumps")), "m.png")
        code, out, err = self.run_cli(flat, "--flip-g", self.p("nodir/o.png"))
        self.assertEqual(code, 2)
        self.assertNotIn("exit 1:", out)
        self.assertIn("no new copy was written", err)

    def test_exit1_line_when_plausible_with_problem(self):
        img = Image.new("RGB", (N, N), (60, 128, 230))
        img.paste((200, 128, 230), (N // 2, 0, N, N))
        code, out, err = self.run_cli(self.save(img, "m.png"), "--tiling")
        self.assertEqual(code, 1)
        self.assertIn("verdict: plausible normal map", out)
        self.assertTrue(out.rstrip().endswith("see the problem lines above"))

    def test_flip_broken_symlink_not_replaced(self):
        link = self.p("dangling.png")
        os.symlink(self.p("gone.png"), link)
        code, out, err = self.run_cli(self.src, "--flip-g", link)
        self.assertEqual(code, 2)
        self.assertTrue(os.path.islink(link))
        self.assertFalse(os.path.exists(self.p("gone.png")))

    def test_flip_no_clobber_race(self):
        out = self.p("race.png")
        real = os.link

        def late(a, b, *k, **kw):
            with open(b, "wb") as fh:
                fh.write(b"other")
            return real(a, b, *k, **kw)
        orig = os.link
        os.link = late
        try:
            code, o, e = self.run_cli(self.src, "--flip-g", out)
        finally:
            os.link = orig
        self.assertEqual(code, 2)
        self.assertEqual(self.rb(out), b"other")
        self.assertEqual([f for f in os.listdir(self.td.name) if f.startswith(".normcheck")], [])

    def test_flip_mode_respects_umask(self):
        out = self.p("m.png")
        old = os.umask(0o022)
        try:
            self.run_cli(self.src, "--flip-g", out)
        finally:
            os.umask(old)
        self.assertEqual(os.stat(out).st_mode & 0o777, 0o644)

    def test_no_dead_lr_in(self):
        with open(normcheck.__file__) as fh:
            self.assertNotIn("lr_in", fh.read())

    def test_weak_correlation_is_unknown(self):
        import random
        rnd = random.Random(1)
        noisy = Image.new("L", (N, N))
        for y in range(N):
            for x in range(N):
                noisy.putpixel((x, y), rnd.randrange(256))
        code, r = self.js(self.src, "--height", self.save(noisy, "nz.png"))
        g = r["green_convention"]
        self.assertEqual(g["guess"], "unknown")
        self.assertIn("registered", g["why"])

    def test_shifted_height_not_confident(self):
        hp = gray_height(self.h)
        shifted = Image.new("L", (N, N))
        shifted.paste(hp, (N // 4, 0))   # about 25% shift: not registered
        code, r = self.js(self.src, "--height", self.save(shifted, "sh.png"))
        g = r["green_convention"]
        if g["guess"] != "unknown":
            self.assertGreaterEqual(min(abs(g["corr_x"]), abs(g["corr_y"])), normcheck.MIN_CORR)

    def test_guess_text_line_carries_correlations(self):
        hp = self.save(gray_height(self.h), "h.png")
        code, out, err = self.run_cli(self.src, "--height", hp)
        line = [l for l in out.splitlines() if l.startswith("green convention")][0]
        self.assertIn("OpenGL", line)
        self.assertIn("r_x", line)
        self.assertIn("registered", line)

    def test_threshold_constant(self):
        self.assertEqual(normcheck.MIN_CORR, 0.3)

    # --- later fixes ---
    def test_nan_height_is_unknown_and_json_valid(self):
        import struct
        vals = [1.0] * 64
        vals[27] = float("nan")
        hm = Image.frombytes("F", (8, 8), struct.pack("<64f", *vals))
        hp = self.p("nan.tif")
        hm.save(hp)
        small = self.save(normals(height("bumps", 8)), "s.png")
        code, out, err = self.run_cli(small, "--height", hp, "--json")

        def refuse(c):
            raise ValueError(c)
        d = json.loads(out, parse_constant=refuse)  # bare NaN would raise
        self.assertEqual(d["green_convention"]["guess"], "unknown")
        self.assertIn("non-finite", d["green_convention"]["why"])
        code, out, err = self.run_cli(small, "--height", hp)
        self.assertIn("green convention: unknown (height map has non-finite", out)

    def test_flip_long_name_clean_message_report_first(self):
        code, out, err = self.run_cli(self.src, "--flip-g", self.p("a" * 300 + ".png"))
        self.assertEqual(code, 2)
        self.assertIn("verdict: plausible normal map", out)
        self.assertIn("could not create the output file", err)
        self.assertNotIn(self.td.name, err)
        self.assertNotIn("Errno", err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_decompression_bomb_warning_is_clean_refusal(self):
        import struct, zlib

        def chunk(t, d):
            c = struct.pack(">I", len(d)) + t + d
            return c + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
        png = (normcheck.PNG_SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", 10000, 10000, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", b"") + chunk(b"IEND", b""))
        p = self.p("big.png")
        with open(p, "wb") as f:
            f.write(png)
        code, out, err = self.run_cli(p)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("very large", err)
        self.assertNotIn("Warning", err)
        self.assertNotIn(self.td.name, err.replace(p, ""))

    def test_empty_names_not_silently_ignored(self):
        code, out, err = self.run_cli(self.src, "--flip-g", "")
        self.assertEqual(code, 2)
        self.assertIn("could not create", err)
        code, out, err = self.run_cli(self.src, "--height", "")
        self.assertEqual(code, 2)
        self.assertIn("height map not found", err)


if __name__ == "__main__":
    unittest.main()
