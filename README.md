# normcheck

A small command-line check for tangent-space normal maps. Python 3 standard library plus Pillow.
It gives you numbers and a best guess. It is heuristics, not a proof.

Install: `pip install Pillow` (nothing else is needed). Tested with Python 3.14.4 and Pillow 12.1.1 only;
other versions were not tried.

Try it without a map of your own (the fixtures are synthetic 64x64 PNGs, `OUTDIR` must be a new directory):

    python3 tools/make_fixtures.py fx
    python3 normcheck.py fx/F02.png --tiling      # clean: exit 0
    python3 normcheck.py fx/F12.png --tiling      # wrap-edge seam: exit 1
    python3 normcheck.py fx/F09.png               # 16-bit PNG: refused, exit 2

| fixture | what it is | result |
|---|---|---|
| F02 | clean map | plausible normal map, exit 0 |
| F12 | map with a wrap-edge seam (use `--tiling`) | verdict still "plausible", problem line, exit 1 |
| F09 | 16-bit RGB PNG | refused, exit 2 |

`tools/fixtures_expected.json` lists all 18 fixtures with their expected results. Run these from the repository directory.

Quick start:

    python3 normcheck.py MAP.png
    python3 normcheck.py MAP.png --height HEIGHT.png --tiling --json
    python3 normcheck.py MAP.png --flip-g MAP_flipped.png

Heuristics only; read "Status, read first" (below the example) before trusting any verdict.

**Input must be an 8-bit RGB (or RGBA) PNG.** Some downloaded PBR normal maps are 16-bit PNGs (4 of 6 sampled from one site), and those
are refused with exit 2. Export the map as an 8-bit RGB PNG first; normcheck does not convert.

Example, text mode with `--tiling` (a 64x64 synthetic fixture from `tools/make_fixtures.py`, no `--height`;
the `file:` path is shortened here):

    file: F02.png (64x64)
    verdict: plausible normal map
    unit-length error: mean 0.0012, 0.0% of pixels off by more than 5%
    z < 0 (blue below 128): 0.00% of pixels
    mean x +0.0016, mean y +0.0016
    green convention: unknown (no --height given)
    wrap edge: left/right 0.00 (inner 4.18), top/bottom 0.00 (inner 4.18) grey levels -> ok

On a map with a seam (fixture F12) the last line reads
`wrap edge: left/right 55.67 (inner 1.26), top/bottom 55.67 (inner 1.26) grey levels -> MISMATCH`,
followed by `problem: wrap-edge mismatch (tiling would show a seam)`, and the exit code is 1.

**Status, read first:**

- The unit-length thresholds were fitted on 6 real maps (after one of them failed the first rule). They are
  not validated on other maps.
- The green-convention guess (OpenGL or DirectX) has only synthetic evidence plus 24 generated maps. No real
  DirectX map has been tested.
- Held-out run (one run, nothing retuned afterwards): 24 generated normal maps (12 from one weave generator,
  12 from a noise generator, 128 to 256 px, clean vectors) were all called plausible, and the green guess
  matched the generator's known convention on all 24 (12 OpenGL, 12 DirectX). Of 30 non-normal images
  (12 photos, 6 random noise, 6 height maps as RGB, 6 colour weaves) 29 were rejected; one photo (terry
  cloth) passed. `--tiling` flagged 2 of the 24 as a wrap mismatch although the generator's own
  check says their height maps wrap exactly (probably a sharp line on the tile edge of a mostly flat map;
  cause not tested): a false positive. The generators and the test
  maps come from the same author and share the OpenGL definition used here, so this is not an independent check of
  the convention, and it says nothing about noisy, JPEG or 16-bit maps from other tools.

What it reports for an 8-bit RGB (or RGBA, alpha ignored) PNG/other Pillow-readable file:

- Unit-length error: decodes each pixel as (r, g, b) / 127.5 - 1 and reports the mean of |length - 1|
  and the share of pixels whose length is off by more than 5%.
- Share of pixels with z < 0 (blue below 128). A tangent-space map should have almost none.
- Mean x and mean y (a tilt, or a flat map not centred on 128).
- A verdict: "plausible normal map" or "not a normal map" (for example most photos or noise). "Plausible"
  means the statistics do not rule it out, not that the file is a normal map: smooth blue gradients
  such as skies can pass. A mildly elevated length error (mean 0.05 to 0.15) is a note, not a verdict. But if
  more than 80% of pixels are more than 5% off unit length, the verdict is "not a normal map" whatever the mean
  is: a uniformly scaled map (for example every vector 0.92 long, mean error 0.08, all pixels off by more than
  5%) is rejected that way, as is one with a mean error above 0.15.
  The z < 0 share is a problem (exit 1) above 5%, but it only turns the verdict into "not a normal map"
  above 50%: between 5% and 50% the verdict line still reads "plausible normal map" and the problem line says why.
- Green convention (OpenGL +Y up, or DirectX): only when you pass `--height` with a height map
  **registered pixel-for-pixel** with the normal map (same size, crop and orientation); otherwise
  `unknown`. A height map of a different size does not stop the run: the green line says `unknown` with
  the size mismatch (for example `height map size 32x32 differs from normal map 64x64`) and the exit code
  is not affected. It correlates the map's x and y with the height slopes. The x correlation tells whether
  the height map is "dark = high" or inverted, and the y sign then gives the convention. If either
  correlation is below |r| 0.3 it prints `unknown`, with the reason in the same line. A height map with NaN or infinite values (a float TIFF) also prints `unknown`, never a guess, and the JSON stays valid. The 0.3 threshold
  was chosen from a synthetic stress test of an earlier version, not re-fitted on the 6 real maps.
  The answer is what the two files you gave it imply, not a property of the normal map alone.
- `--tiling`: compares the step across the wrap edge (left to right, top to bottom) with the typical
  step between neighbours; more than twice as large (and above 1 grey level) is reported as a mismatch. The steps are the mean absolute
  difference averaged over the three channels, so a step of 167 levels in one channel reads as 55.7
  (167 / 3).
- `--flip-g OUT`: writes a copy with green inverted (255 - g) as PNG, via a temporary file and an
  atomic rename. It never overwrites the input or an existing file.
- `--json` for machine-readable output. A refused file (exit 2) still prints its message as plain text on
  stderr and prints nothing on stdout, so check the exit code first.

Exit codes:

- 0: plausible and nothing found.
- 1: a problem was found; the verdict line can still read "plausible normal map" (text mode then ends with an `exit 1` line pointing at the problem lines) (not a normal map, z < 0 share above 5%, elevated length error, wrap mismatch).
- 2: cannot run, with a message on stderr: missing or unreadable file, bad options, 16-bit input
  (single-channel, or a 16-bit RGB/RGBA PNG, found from the PNG header), grayscale, palette or other
  non-RGB input, or a path that is not a regular file (a pipe or device), or an image Pillow flags as a possible decompression bomb (over about 89 million pixels; one-line message, no path). A failed `--flip-g` (including an output name too long for the file system) also exits 2, after the report is printed; if a problem and a failed
  `--flip-g` both occur, the exit code is 2.

File names and unknown arguments are shown escaped in messages (an ESC byte appears as `\x1b`), so a
hostile name cannot drive the terminal.

## Limits

- Everything is a heuristic. The unit-length thresholds (0.05 elevated, 0.15 hard fail, 80% of pixels
  off) were fitted on 6 real maps after one of them failed the first rule and the thresholds were loosened
  on the same files. They are fitted, not validated. A held-out test needs: maps from other sources
  (Blender bake, Substance, photogrammetry, a real DirectX one, JPEG-saved, 16-bit or BC5-decoded),
  thresholds written down before looking, false-positive and false-negative counts on that set, and
  look-alike negatives (bluish photos, lightmaps, AO). None of that has been done; the generated held-out set above covers none of those sources.
- Look-alikes pass: smooth blue gradients (sky) were called plausible in 4 of 26 non-flat negatives
  in a synthetic test, and a uniform blue-ish image (for example all 128,128,255, or a solid pale
  blue) is plausible, since a flat map is a valid map. No statistic here can tell those from a gentle
  normal map.
- A JPEG-damaged map and a sky both only get the "elevated length error" note. Treat it as a note.
- 16-bit and non-RGB files are refused with a message, not converted. The 16-bit RGB/RGBA check reads the
  bit depth in the PNG header, so it only covers PNG; other containers (for example TIFF) are not checked
  and Pillow may read them as 8-bit. A 16-bit height map is fine
  for `--height`.
- PNG data-chunk checksums are not verified: an image data chunk (IDAT) whose stored checksum is wrong can
  pass as a plausible map (checked: a file whose IDAT checksum bytes were altered gave "plausible", exit 0).
  Damage inside the compressed data itself was refused as a broken data stream (exit 2) in the one case tried,
  and header chunk errors are rejected as unreadable, exit 2.
- Files over 1024 rows are checked on 1024 evenly spaced rows. The tool is pure Python. On the
  author's machine a 1000x1000 map took about 0.4 s and 2000x2000 about 0.7 s (single runs, not a benchmark;
  machine-dependent).
- The green guess needs a height map registered pixel-for-pixel. In synthetic runs at the current 0.3 threshold
  (96x96 maps, 24 seeds x 2 conventions per case, synthetic only): with a matching height map, 480 cases gave
  400 correct, 80 unknown, 0 wrong (the unknowns come from added height noise; the earlier, lower threshold gave
  2 unknown); with a mismatched one (unrelated, shifted 5/10/20 px, flipped), 288 cases gave 108 correct, 174
  unknown, 6 wrong. So a confident answer on a shifted or flipped height map is still possible, and it carries
  no weak flag. An earlier run at the old lower threshold had 50 wrong of 836 (different maps) and is superseded.
  No real DirectX map or real mismatched pair was seen.
- Does not check that the normals describe the right surface, only that they look like normals.
- `--tiling` can flag a map whose height map wraps exactly (2 of 24 in the held-out run; the cause is probably a sharp feature on a mostly flat map, not tested).
- Real maps: see "Tests and what was run" below. Mostly synthetic.

## Tests and what was run

    python3 -m unittest discover -s tests   # run from inside the repository directory

68 tests (including the fixture tests described below). Every map in them is generated by the tests (simulated): flat, sphere, bumps, flipped green,
flipped z, random-noise "photo", a gradient "photo", 16-bit, grayscale, RGBA, palette, 1x1 and a
tiling seam. They show that the code does what it says on constructed input, not that it works on
files from real tools.

### Fixtures

    python3 tools/make_fixtures.py OUTDIR

prints the SHA-256 of each file and writes 18 small synthetic PNGs (flat, sphere, bumps, flipped green or z, scaled, noise, grayscale, 16-bit,
RGBA, two-channel, a tiling seam) into a new directory, byte-identical on every run on one machine, and
refuses to overwrite existing files (it exits 1 when it refuses). `tools/fixtures_expected.json` holds the expected result for each
(exit code, verdict, green guess); the first version of the expected verdicts was written before running the tool, from the
README alone; three entries were corrected afterwards (the F06b verdict, and notes for F09a and F12) once the run
showed a prediction or the README was wrong, and exit codes were not changed. `tests/test_fixtures.py` checks them. The exit codes are hard requirements; where a verdict was
only a prediction the manifest says so. The fixtures are synthetic and share the OpenGL definition used here;
they test that the code does what this README says, not that it works on real maps.

Run by hand on real files (not part of the suite, files not included): 6 downloaded PBR normal maps
(1023 px crops, with their height maps) were all called plausible and all guessed OpenGL; one with
noisy vectors (mean length error 0.10) gets an "elevated" warning. 12 diffuse photos (JPEG) were run without a height map: 11 were called "not a normal map" and
one (terry cloth) was called "plausible normal map", so a photo can pass. Each real map was a crop, so wrap-edge results on them mean little. No
real DirectX map was available, so the DirectX guess is only tested on simulated maps.
