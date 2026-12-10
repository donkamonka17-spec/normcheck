"""Deterministic fixture generator for normcheck (stdlib only).

Usage: python3 tools/make_fixtures.py OUTDIR
Writes the PNG fixtures into OUTDIR (created if missing), refuses to overwrite
any existing file, prints a sorted "sha256  name" list on stdout.

PNGs hold only IHDR, one IDAT, IEND. Own writer: struct + zlib level 9,
filter type 0 on every row. Fixture number N uses random.Random(1210 + N).
The expected verdicts (tools/fixtures_expected.json) were first written before the tool was run on
any fixture and corrected afterwards in three entries (see README). Nothing here runs normcheck.
"""
import hashlib
import math
import os
import random
import struct
import sys
import zlib

SEED_BASE = 1210
R_S = 28.0
C_S = 31.5


def enc(v):
    """Float in -1..1 to byte, round-half-up, clamped."""
    b = int(math.floor((v + 1.0) * 127.5 + 0.5))
    return 0 if b < 0 else 255 if b > 255 else b


def png(width, height, ctype, depth, rows):
    """rows: list of bytes objects (raw scanlines without filter byte)."""
    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + r for r in rows)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, ctype, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


def chunk_names(data):
    """List the chunk names of a PNG byte string (raises on a bad file)."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "bad signature"
    pos, names = 8, []
    while pos < len(data):
        n, = struct.unpack(">I", data[pos:pos + 4])
        tag = data[pos + 4:pos + 8]
        body = data[pos + 4:pos + 8 + n]
        crc, = struct.unpack(">I", data[pos + 8 + n:pos + 12 + n])
        assert crc == zlib.crc32(body) & 0xFFFFFFFF, "bad crc"
        names.append(tag.decode("ascii"))
        pos += 12 + n
    return names


def rgb8(px, w, h, ctype=2):
    """px: list of tuples per pixel (row-major), 8 bit, ctype 2 (RGB), 6 (RGBA), 4 (LA)."""
    k = len(px[0])
    return png(w, h, ctype, 8, [bytes(c for p in px[y * w:(y + 1) * w] for c in p) for y in range(h)])


def gray8(vals, w, h):
    return png(w, h, 0, 8, [bytes(vals[y * w:(y + 1) * w]) for y in range(h)])


def rgb16(px, w, h):
    return png(w, h, 2, 16, [b"".join(struct.pack(">H", c * 257) for p in px[y * w:(y + 1) * w] for c in p)
                             for y in range(h)])


def gray16(vals, w, h):
    return png(w, h, 0, 16, [b"".join(struct.pack(">H", v * 257) for v in vals[y * w:(y + 1) * w])
                             for y in range(h)])


def sphere_vecs(size, radius):
    """Per pixel (nx, ny, nz) and height z (inside) or 0, row-major."""
    vecs, z_out = [], []
    for row in range(size):
        for col in range(size):
            dx, dy = col - C_S, row - C_S
            r2 = dx * dx + dy * dy
            if r2 < radius * radius:
                z = math.sqrt(radius * radius - r2)
                vecs.append((dx / radius, -dy / radius, z / radius))
                z_out.append(z)
            else:
                vecs.append((0.0, 0.0, 1.0))
                z_out.append(0.0)
    return vecs, z_out


def encode(vecs, scale=1.0):
    return [tuple(enc(c * scale) for c in v) for v in vecs]


def scale_gray(vals):
    """Scale so the max is 255 (min stays at its relative place, 0 stays 0)."""
    m = max(vals)
    return [int(math.floor(v / m * 255 + 0.5)) for v in vals]


def bumps(size, seed):
    rng = random.Random(seed)
    centres = [(rng.uniform(16, 48), rng.uniform(16, 48)) for _ in range(4)]
    sigma = 6.0
    h, gx, gy = [], [], []
    for row in range(size):
        for col in range(size):
            v = sx = sy = 0.0
            for cx, cy in centres:
                ddx, ddy = col - cx, row - cy
                e = math.exp(-(ddx * ddx + ddy * ddy) / (2 * sigma * sigma))
                v += e
                sx += -ddx / (sigma * sigma) * e
                sy += -ddy / (sigma * sigma) * e
            h.append(v)
            gx.append(sx)
            gy.append(sy)
    k = 1.0 / max(math.hypot(a, b) for a, b in zip(gx, gy))
    vecs = []
    for a, b in zip(gx, gy):
        nx, ny, nz = -a * k, b * k, 1.0
        ln = math.sqrt(nx * nx + ny * ny + nz * nz)
        vecs.append((nx / ln, ny / ln, nz / ln))
    lo, hi = min(h), max(h)
    hmap = [int(math.floor((v - lo) / (hi - lo) * 255 + 0.5)) for v in h]
    return vecs, hmap


def build_all():
    """Return dict name -> PNG bytes (names without extension order-independent)."""
    out = {}
    out["F01"] = rgb8([(128, 128, 255)] * 1024, 32, 32)
    out["HF"] = gray8([128] * 1024, 32, 32)  # flat height map, 32x32, for F01 + --height

    vecs, z = sphere_vecs(64, R_S)
    f02 = encode(vecs)
    hs = scale_gray(z)
    out["F02"] = rgb8(f02, 64, 64)
    out["HS"] = gray8(hs, 64, 64)

    bv, bh = bumps(64, SEED_BASE + 3)
    out["F03"] = rgb8(encode(bv), 64, 64)
    out["H3"] = gray8(bh, 64, 64)

    out["F04"] = rgb8([(r, 255 - g, b) for r, g, b in f02], 64, 64)
    out["F05"] = rgb8([(r, g, 255 - b) for r, g, b in f02], 64, 64)
    out["F06a"] = rgb8(encode(vecs, 0.70), 64, 64)
    out["F06b"] = rgb8(encode(vecs, 0.92), 64, 64)

    rng = random.Random(SEED_BASE + 7)
    out["F07"] = rgb8([tuple(rng.randrange(256) for _ in range(3)) for _ in range(4096)], 64, 64)

    out["F08"] = gray8(hs, 64, 64)
    out["F09"] = rgb16(f02, 64, 64)
    out["F09h"] = gray16(hs, 64, 64)

    rng = random.Random(SEED_BASE + 10)
    out["F10"] = rgb8([(r, g, b, rng.randrange(256)) for r, g, b in f02], 64, 64, 6)

    out["F11"] = rgb8([(r, g, 0) for r, g, b in f02], 64, 64)
    # F11l: LA, gray = R of F02, alpha = G of F02 (content is a free choice)
    out["F11l"] = rgb8([(r, g) for r, g, b in f02], 64, 64, 4)

    v12, _ = sphere_vecs(64, 48.0)
    out["F12"] = rgb8(encode(v12), 64, 64)
    return out


def manifest_lines(files):
    return sorted("%s  %s" % (hashlib.sha256(d).hexdigest(), n) for n, d in files.items())


def write_all(outdir):
    files = {n + ".png": d for n, d in build_all().items()}
    for n, d in files.items():
        names = chunk_names(d)
        if names != ["IHDR", "IDAT", "IEND"]:
            raise SystemExit("chunk list for %s is %s" % (n, names))
    os.makedirs(outdir, exist_ok=True)
    clash = [n for n in files if os.path.lexists(os.path.join(outdir, n))]
    if clash:
        raise SystemExit("refusing to overwrite: " + ", ".join(sorted(clash)))
    for n in sorted(files):
        with open(os.path.join(outdir, n), "xb") as f:
            f.write(files[n])
    return manifest_lines(files)


def main(argv):
    if len(argv) != 2:
        sys.stderr.write("usage: make_fixtures.py OUTDIR\n")
        return 2
    print("\n".join(write_all(argv[1])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
