# Developing

Building from source needs Linux (or WSL on Windows) with Python 3; the installer described in
[README.md](README.md) needs neither.

C sources of the mod code: `tools/mod/`, `tools/c5/`, `tools/hp/`, `tools/fd3/`, `tools/eye2/`; tables of the golden hour
indicator: `tools/golden/`. `./setup.sh`
installs the toolchain (zig, keystone, unicorn, numpy). Data from Ricoh firmware (tone curves, K-1 looks) is
not stored here; it is read from your firmware files at build time.

```
./setup.sh                                            # once
cp fwdc230b.bin firmware/                             # official K-3 II 1.12 (re-encryption needs it)
mkdir -p build/k1
python3 tools/pfw_decrypt.py fwdc230b.bin build/fwdc230b_dec.bin           # official K-3 II 1.12
python3 tools/k1_decompress.py fwdc228b.bin build/k1/k1_dec.bin 6000       # official K-1 2.51
PYTHONPATH=build/pytools:build/pylib python3 tools/build_all.py --only 301 --no-check
```

The last line must report `301_release ... == erwartet` ("erwartet" = expected; image `build/fwdc230b_s301_enc.bin`). Builder self tests of
the newest parts: `tools/cave/build_stage_c5ui.py`, `build_stage_c5ui2.py`, `build_stage_c5ui3.py` (menus C5/C6),
`build_stage_gold3.py` (golden hour box), `build_stage_release300.py` (3.00 = previous stage with version 3.00),
`build_stage_afmode.py` (eye detection only in AF area mode Face Detection), `build_stage_release301.py` (3.01); they
compare against the images of the previous stages, so build those first
(`build_all.py --only 292,292.1,292.2,292.3,292.4,300,300.1,301`).

```
tools/installer.py     one-step build of the current version (window or --cli)
tools/apply_patch.py   named patches and code-cave blobs, checksum compensation, re-encryption
tools/build_all.py     stage table (patch lists + sha256), rebuild and verify
tools/cave/            stage builders with self tests (build_stage_*.py), ARM emulator
```
