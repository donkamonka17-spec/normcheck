#!/usr/bin/env python3
"""normcheck: sanity-check a tangent-space normal map (stdlib + Pillow)."""
import argparse
import array
import json
import math
import os
import stat
import sys
import tempfile
import warnings

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

MAX_ROWS_SAMPLE = 1024  # rows analysed at most (evenly strided)
# Green guess is only given at or above this |r| for both axes. Chosen from a
# synthetic attack (below 0.3 the guess was weak and mismatched heights produced wrong
# answers), NOT re-fitted on the 6 real maps (their |r| are 0.47..0.95, not used to choose it).
MIN_CORR = 0.3


class CannotRun(Exception):
    pass


def _q(text):
    """text with control and other unprintable characters shown as escapes (\\x1b),
    so a hostile file name cannot drive the terminal; plain text is unchanged."""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in str(text))


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse echoes unknown arguments raw; show them through _q
        self.print_usage(sys.stderr)
        self.exit(2, "%s: error: %s\n" % (self.prog, _q(message)))


PNG_SIG = b"\x89PNG\r\n\x1a\n"


def png_bit_depth(path):
    """Bit depth from the PNG IHDR, or None if the file is not a PNG (or too short).
    Pillow reads 16-bit RGB/RGBA PNGs as 8-bit without saying so, so look at the header."""
    try:
        with open(path, "rb") as f:
            head = f.read(26)
    except OSError:
        return None
    if len(head) < 26 or head[:8] != PNG_SIG or head[12:16] != b"IHDR":
        return None
    return head[24]


def _need_regular(path, what):
    """Refuse a FIFO, device or socket before opening it (opening a FIFO blocks forever)."""
    try:
        st = os.stat(path)
    except OSError:
        return  # missing or unreadable: the normal open reports it
    if not stat.S_ISREG(st.st_mode) and not stat.S_ISDIR(st.st_mode):
        raise CannotRun("cannot read %s as an image (not a regular file)" % what)


def _open_image(path):
    """Image.open + load; a Pillow DecompressionBombWarning (which would print a system
    path on stderr) becomes a CannotRun with no path."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            im = Image.open(path)
            im.load()
        except Image.DecompressionBombWarning:
            raise CannotRun("image is very large (over %d pixels), refusing" % Image.MAX_IMAGE_PIXELS)
    return im


def load_rgb(path, what="file"):
    """Return (width, height, rows, note) with rows = list of bytes (RGB, 8 bit)."""
    if Image is None:
        raise CannotRun("Pillow is not installed")
    _need_regular(path, what)
    try:
        im = _open_image(path)
    except CannotRun:
        raise
    except FileNotFoundError:
        raise CannotRun("%s not found: %s" % (what, path))
    except Exception as e:
        raise CannotRun("cannot read %s as an image (%s)" % (what, e))
    note = None
    mode = im.mode
    if png_bit_depth(path) == 16:
        raise CannotRun("%s is a 16-bit PNG (%s): that is not an 8-bit RGB normal map" % (what, mode))
    if mode.startswith("I;16") or mode in ("I", "F") or mode == "RGB;16":
        raise CannotRun("%s is a single-channel %s image (16-bit or float): "
                        "that is not an 8-bit RGB normal map" % (what, mode))
    if mode == "RGBA":
        note = "alpha channel ignored"
        im = im.convert("RGB")
    elif mode != "RGB":
        raise CannotRun("%s is %s, not RGB: a normal map needs three 8-bit channels" % (what, mode))
    w, h = im.size
    raw = im.tobytes()
    rows = [raw[y * w * 3:(y + 1) * w * 3] for y in range(h)]
    return w, h, rows, note


def sample_rows(h):
    if h <= MAX_ROWS_SAMPLE:
        return list(range(h))
    step = h / float(MAX_ROWS_SAMPLE)
    return [int(i * step) for i in range(MAX_ROWS_SAMPLE)]


def analyse(rows, w, h):
    n = 0
    err_sum = 0.0
    off = 0
    neg = 0
    sx = sy = 0.0
    lens = []
    for y in sample_rows(h):
        r = rows[y]
        rr, gg, bb = r[0::3], r[1::3], r[2::3]
        for i in range(w):
            x = rr[i] / 127.5 - 1.0
            yy = gg[i] / 127.5 - 1.0
            z = bb[i] / 127.5 - 1.0
            L = math.sqrt(x * x + yy * yy + z * z)
            e = abs(L - 1.0)
            err_sum += e
            if e > 0.05:
                off += 1
            if bb[i] < 128:
                neg += 1
            sx += x
            sy += yy
            n += 1
    return {
        "pixels_analysed": n,
        "unit_length_error_mean": err_sum / n,
        "fraction_length_off_gt_5pct": off / n,
        "fraction_z_negative": neg / n,
        "mean_x": sx / n,
        "mean_y": sy / n,
    }


def edge_mismatch(rows, w, h):
    """Mean abs vector difference across the wrap edge vs. between neighbours inside."""
    def d(a, b):
        return sum(abs(a[i] - b[i]) for i in range(3)) / 3.0
    if w < 3 or h < 3:
        return None
    ys = sample_rows(h)
    lr = [d(rows[y][-3:], rows[y][0:3]) for y in ys]
    # interior reference: average neighbour step over all interior columns
    tot = 0.0
    cnt = 0
    for y in ys:
        r = rows[y]
        for x in range(0, w - 1, max(1, w // 64)):
            tot += d(r[3 * x:3 * x + 3], r[3 * x + 3:3 * x + 6])
            cnt += 1
    inner_lr = tot / cnt
    tb = 0.0
    for x in range(0, w, max(1, w // 256)):
        tb += d(rows[h - 1][3 * x:3 * x + 3], rows[0][3 * x:3 * x + 3])
    tb /= len(range(0, w, max(1, w // 256)))
    tot = 0.0
    cnt = 0
    for y in range(0, h - 1, max(1, h // 64)):
        for x in range(0, w, max(1, w // 64)):
            tot += d(rows[y][3 * x:3 * x + 3], rows[y + 1][3 * x:3 * x + 3])
            cnt += 1
    inner_tb = tot / cnt
    sum_lr = sum(lr) / len(lr)
    floor = 1.0  # grey levels: below this ratio comparisons are meaningless
    return {
        "left_right_edge": sum_lr, "left_right_inner": inner_lr,
        "top_bottom_edge": tb, "top_bottom_inner": inner_tb,
        "mismatch": (sum_lr > 2.0 * max(inner_lr, floor)) or (tb > 2.0 * max(inner_tb, floor)),
    }


def plausibility(stats, w, h, rows):
    """Heuristic verdict. Returns (is_normal_map, reasons)."""
    reasons = []
    if stats["fraction_z_negative"] > 0.05:
        reasons.append("%.1f%% of pixels have blue below 128 (z < 0)" % (100 * stats["fraction_z_negative"]))
    if 0.05 < stats["unit_length_error_mean"] <= 0.15:
        reasons.append("mean unit-length error %.3f is elevated (lossy, rescaled or not normalised?)" % stats["unit_length_error_mean"])
    if stats["unit_length_error_mean"] > 0.15:
        reasons.append("mean unit-length error %.3f is large" % stats["unit_length_error_mean"])
    if stats["fraction_length_off_gt_5pct"] > 0.8:
        reasons.append("%.0f%% of pixels are more than 5%% off unit length" % (100 * stats["fraction_length_off_gt_5pct"]))
    # a photo-like file fails several of these; a flipped-Z map fails only z.
    hard = (stats["fraction_z_negative"] > 0.5 or stats["unit_length_error_mean"] > 0.15
            or stats["fraction_length_off_gt_5pct"] > 0.8)
    return (not hard), reasons


def to_gray(path):
    if Image is None:
        raise CannotRun("Pillow is not installed")
    _need_regular(path, "height map")
    try:
        im = _open_image(path)
    except CannotRun:
        raise
    except FileNotFoundError:
        raise CannotRun("height map not found: %s" % path)
    except Exception as e:
        raise CannotRun("cannot read height map (%s)" % e)
    if im.mode in ("RGBA", "LA", "PA"):
        im = im.convert(im.mode[:-1] if im.mode != "PA" else "RGB")
    if im.mode in ("RGB", "P", "1"):
        im = im.convert("L")
    if im.mode == "I;16":
        vals = array.array("H", im.tobytes())
        if sys.byteorder == "big":
            vals.byteswap()
    elif im.mode == "I":
        vals = array.array("i", im.tobytes())
    elif im.mode == "F":
        vals = array.array("f", im.tobytes())
    elif im.mode == "L":
        vals = im.tobytes()
    else:
        raise CannotRun("height map mode %s not supported" % im.mode)
    w, h = im.size
    return w, h, [vals[y * w:(y + 1) * w] for y in range(h)]


def convention(rows, w, h, hpath):
    """Guess green convention from height map. Returns dict."""
    hw, hh, hrows = to_gray(hpath)
    if (hw, hh) != (w, h):
        return {"guess": "unknown", "why": "height map size %dx%d differs from normal map %dx%d" % (hw, hh, w, h)}
    sxx = syy = sxy_x = sxy_y = 0.0
    sgx = sgy = 0.0
    n = 0
    for y in sample_rows(h)[1:-1] if h > 2 else []:
        r = rows[y]
        gy = [(hrows[y + 1][x] - hrows[y - 1][x]) / 2.0 for x in range(w)]
        for x in range(1, w - 1):
            gx = (hrows[y][x + 1] - hrows[y][x - 1]) / 2.0
            nx = r[3 * x] - 127.5
            ny = r[3 * x + 1] - 127.5
            # surface normal ~ (-dh/dx, -dh/dy_up, 1); dy_up = -drow  => ny ~ +dh/drow (OpenGL)
            sxx += gx * gx
            syy += gy[x] * gy[x]
            sxy_x += nx * gx
            sxy_y += ny * gy[x]
            sgx += nx * nx
            sgy += ny * ny
            n += 1
    if n == 0 or sxx == 0 or syy == 0 or sgx == 0 or sgy == 0:
        return {"guess": "unknown", "why": "height or normal map has no slopes to compare"}
    if not all(math.isfinite(v) for v in (sxx, syy, sxy_x, sxy_y, sgx, sgy)):
        return {"guess": "unknown", "why": "height map has non-finite values (NaN or inf)"}
    cx = sxy_x / math.sqrt(sxx * sgx)   # expect negative if height is "up"
    cy = sxy_y / math.sqrt(syy * sgy)   # expect positive (OpenGL) if height is "up"
    if abs(cx) < MIN_CORR or abs(cy) < MIN_CORR:
        return {"guess": "unknown", "corr_x": cx, "corr_y": cy,
                "why": "weak slope correlation (|r| < %.1f): height map may not be registered "
                       "pixel-for-pixel with the normal map" % MIN_CORR}
    polarity = -1.0 if cx > 0 else 1.0   # cx>0 means height map is inverted (dark = high)
    g = cy * polarity
    guess = "OpenGL (+Y up)" if g > 0 else "DirectX (-Y up)"
    return {"guess": guess, "corr_x": cx, "corr_y": cy, "height_inverted": cx > 0}


def flip_g(path, out):
    d = os.path.dirname(out) or "."
    if not os.path.isdir(d):
        raise CannotRun("--flip-g output directory does not exist (nothing written)")
    if os.path.lexists(out):
        try:
            same = os.path.samefile(path, out)
        except OSError:  # broken symlink: it is not the input
            same = False
        if same:
            raise CannotRun("--flip-g output is the input file; refusing to overwrite")
        raise CannotRun("--flip-g output already exists (file or symlink), refusing to overwrite")
    try:
        im = _open_image(path)
    except CannotRun:
        raise
    except Exception:
        raise CannotRun("--flip-g could not read the input file (nothing written)")
    if im.mode not in ("RGB", "RGBA"):
        raise CannotRun("--flip-g needs an RGB or RGBA 8-bit file, got %s" % im.mode)
    bands = list(im.split())
    bands[1] = bands[1].point([255 - i for i in range(256)])
    new = Image.merge(im.mode, bands)
    try:
        fd, tmp = tempfile.mkstemp(prefix=".normcheck-", suffix=".png", dir=d)
    except OSError:
        raise CannotRun("--flip-g cannot write to the output directory (nothing written)")
    os.close(fd)
    try:
        try:
            new.save(tmp, format="PNG")
        except OSError:
            raise CannotRun("--flip-g could not write the output file (nothing written)")
        # mkstemp gives 0600; use the mode a normal new file would get (respects umask)
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(tmp, 0o666 & ~mask)
        try:
            os.link(tmp, out)  # fails if out appeared meanwhile: no clobber
        except FileExistsError:
            raise CannotRun("--flip-g output already exists (file or symlink), refusing to overwrite")
        except OSError:
            raise CannotRun("--flip-g could not create the output file (nothing written)")
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


def run(args):
    w, h, rows, note = load_rgb(args.file)
    res = {"file": args.file, "width": w, "height": h}
    if note:
        res["note"] = note
    stats = analyse(rows, w, h)
    res.update(stats)
    if w * h < 16:
        res["small_image_warning"] = "only %d pixel(s): statistics are not meaningful" % (w * h)
    plaus, reasons = plausibility(stats, w, h, rows)
    res["plausible_normal_map"] = plaus
    res["verdict"] = "plausible normal map" if plaus else "not a normal map"
    problems = list(reasons)
    if args.height is not None:
        res["green_convention"] = convention(rows, w, h, args.height)
    else:
        res["green_convention"] = {"guess": "unknown", "why": "no --height given"}
    if args.tiling:
        em = edge_mismatch(rows, w, h)
        res["wrap_edge"] = em if em else {"mismatch": False, "why": "image too small"}
        if em and em["mismatch"]:
            problems.append("wrap-edge mismatch (tiling would show a seam)")
    res["problems"] = problems
    if args.flip_g is not None:
        try:
            flip_g(args.file, args.flip_g)
            res["flipped_to"] = args.flip_g
        except CannotRun as e:
            res["flip_error"] = str(e)
    return res, bool(problems)


def text_report(r):
    L = ["file: %s (%dx%d)" % (_q(r["file"]), r["width"], r["height"])]
    if "note" in r:
        L.append("note: " + r["note"])
    if "small_image_warning" in r:
        L.append("warning: " + r["small_image_warning"])
    L.append("verdict: %s" % r["verdict"])
    L.append("unit-length error: mean %.4f, %.1f%% of pixels off by more than 5%%" % (
        r["unit_length_error_mean"], 100 * r["fraction_length_off_gt_5pct"]))
    L.append("z < 0 (blue below 128): %.2f%% of pixels" % (100 * r["fraction_z_negative"]))
    L.append("mean x %+.4f, mean y %+.4f" % (r["mean_x"], r["mean_y"]))
    g = r["green_convention"]
    L.append("green convention: %s%s" % (g["guess"], " (%s)" % g["why"] if "why" in g else
             " (r_x %+.2f, r_y %+.2f; needs a height map registered pixel-for-pixel)" % (g["corr_x"], g["corr_y"])
             if "corr_x" in g else ""))
    if "wrap_edge" in r:
        e = r["wrap_edge"]
        if "left_right_edge" in e:
            L.append("wrap edge: left/right %.2f (inner %.2f), top/bottom %.2f (inner %.2f) grey levels -> %s" % (
                e["left_right_edge"], e["left_right_inner"], e["top_bottom_edge"], e["top_bottom_inner"],
                "MISMATCH" if e["mismatch"] else "ok"))
    if "flip_error" in r:
        L.append("flip-g failed: " + _q(r["flip_error"]))
    if "flipped_to" in r:
        L.append("wrote green-flipped copy: %s" % _q(r["flipped_to"]))
    for p in r["problems"]:
        L.append("problem: " + p)
    if r["problems"] and "flip_error" not in r and r["verdict"] == "plausible normal map":
        L.append("exit 1: the verdict is plausible, but see the problem lines above")
    return "\n".join(L)


def main(argv=None):
    p = _Parser(prog="normcheck", description="Sanity-check a tangent-space normal map (heuristics).")
    p.add_argument("file")
    p.add_argument("--height", metavar="FILE", help="height map of the same size, to guess the green convention")
    p.add_argument("--tiling", action="store_true", help="check wrap-edge mismatch (left/right, top/bottom)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--flip-g", metavar="OUT", help="write a copy with green inverted (PNG, new file only)")
    try:
        a = p.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        res, problem = run(a)
    except CannotRun as e:
        print("normcheck: cannot run: %s" % _q(e), file=sys.stderr)
        return 2
    except Exception as e:
        print("normcheck: cannot run: %s: %s" % (type(e).__name__, _q(e)), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2, sort_keys=True) if a.json else text_report(res))
    if "flip_error" in res:
        print("normcheck: cannot run: %s (the report above is valid; no new copy was written)" % _q(res["flip_error"]), file=sys.stderr)
        return 2
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main())
