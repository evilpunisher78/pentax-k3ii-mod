# K-3 II Mod — custom firmware patches for the Pentax K-3 II

Reverse engineering of the Pentax K-3 II firmware 1.12 and a set of patches that add new features
to the camera. **This repository contains no Ricoh/Pentax firmware.** You bring your own copy of the
official firmware and the tools build the patched image locally.

> **Warning:** Flashing modified firmware can permanently brick your camera. There is no official
> recovery. Everything here is experimental and comes without any warranty. Use at your own risk.
> Keep the official firmware 1.12 at hand: flashing it returns the camera to stock.

Not affiliated with, endorsed by or supported by Ricoh Imaging. "Pentax" and "K-3 II" are
trademarks of their respective owners and are used here only to describe compatibility.

## Features

- **Highlight metering in Live View**: replaces center-weighted metering and exposes for the brightest
  areas, so skies don't blow out and snow comes out white
- **Movable MF magnifier in Live View**: the loupe follows the 4-way pad instead of staying centered
- **Half-press zoom**: magnify the Live View image with a half-press of the shutter button
- **Face/eye detection also in manual focus**: the magnifier jumps to the detected eye (vintage lenses);
  in AF mode continuous AF targets the eye as well
- **Custom eye detection and tracking** (work in progress)
- **B&W mode on the movie switch**: the stills/movie lever toggles black & white; Fx button cycles the
  looks Satobi and Gold (ported from the K-1 firmware)
- **Shutter count** in the Firmware Info menu
- **Custom menu page "C5 EXTRAS"** with on/off switches for the mods (English menu texts from 2.46)
- **SR focal length for manual lenses**, set in the menu and shown in Live View
- **Lens profiles for vintage glass**: lens name, focal length and aperture written to EXIF and shown in Live View
- **Auto-ISO minimum shutter speed** (e.g. 1/500 s or a multiple of the focal length), shown in the Auto-ISO
  dialog, with a Live View warning when the shutter speed drops below it
- **ISO 50 / 64 / 80**
- **AF frame snaps to a rule-of-thirds grid** in Live View

## Quick start: installer

The installer builds the recommended version (currently **2.46**) from your own firmware files. It needs only Python 3.8 or
newer (on Windows from python.org, which includes tkinter), no other tools.

1. Download this repository (Code -> Download ZIP) and unpack it.
2. Download the official **K-3 II firmware 1.12** and **K-1 firmware 2.51** from the Ricoh Imaging
   website and unpack the `fwdc230b.bin` and `fwdc228b.bin` files.
3. Run `python tools/installer.py` (Windows: `py tools\installer.py`). Select both firmware files and a
   target folder, confirm the risk and click **Build**.
   Without a window: `python3 tools/installer.py --cli --k3 fwdc230b.bin --k1 fwdc228b.bin --out DIR`
4. The installer checks both input files, builds the image and writes it only if it is byte-identical
   to the image tested on a real camera (sha256). The target folder then contains `K3II-Mod-2.46/` with
   `fwdc230b.bin`, `original_1.12/fwdc230b.bin` (your official firmware, unchanged, to flash back),
   an example `MODCFG.INI` and a `README.txt` with the flashing steps.

The built images contain Ricoh firmware. Do not share them.

## Build from source (developers)

### What you need

- Python 3.8+ (standard library only) for building the images
- **K-3 II firmware 1.12** (`fwdc230b.bin`) and **K-1 firmware 2.51** (`fwdc228b.bin`) from Ricoh
- Only for changing the patches: Linux (tested on Debian/Ubuntu under WSL2) and `./setup.sh`
  (keystone, zig, unicorn, numpy; optionally pfwtool)

### Build the images

```bash
cp /path/to/fwdc230b.bin firmware/
mkdir -p build/k1 && cp /path/to/fwdc228b.bin build/k1/
python3 tools/pfw_decrypt.py firmware/fwdc230b.bin build/fwdc230b_dec.bin
python3 tools/k1_decompress.py build/k1/fwdc228b.bin build/k1/k1_dec.bin 6000

# build one stage, compare with the pinned sha256, copy to flash/<folder>/fwdc230b.bin
python3 tools/build_all.py --no-check --no-roundtrip --only 246 --install 246
# or all stages (about 4 minutes)
python3 tools/build_all.py --no-check --no-roundtrip
```

### Develop

```bash
./setup.sh
# builder self tests (--check) plus all stages; the hppoll/hpdiag self tests need the intermediate
# images of a previous full run, so run the plain build above once first
PYTHONPATH=build/pytools:build/pylib python3 tools/build_all.py --no-roundtrip
```

The patch data that originates from Ricoh firmware (tone curves, K-1 look matrices) is not stored
in this repository; it is read from your firmware files at build time and verified by sha256.
If your build matches the pinned hash, you get exactly the image that was tested on a real body.

## Flash

1. Copy `fwdc230b.bin` (from the installer output or `flash/<stage>/`) to the root of the card in slot 1.
2. Camera: MENU -> Setup -> Firmware Update (battery full!). Do not interrupt.
3. To go back to stock, flash the official firmware 1.12 (`fwdc230b.bin`) the same way. The updater
   also accepts a lower version number, so no special rollback image is needed.
4. Some features read their settings from `MODCFG.INI` in the root of the card in **slot 2**
   (example: `sdcard/MODCFG.INI`).

## Repository layout

```
tools/installer.py     one-step build of the recommended version (window or --cli)
tools/apply_patch.py   named patches and code-cave blobs, checksum compensation, re-encryption
tools/build_all.py     stage table (patch lists + sha256), rebuild and verify
tools/cave/            stage builders with self tests (build_stage_*.py), ARM emulator
tools/mod/, tools/c5/, tools/hp/  C sources of the mod blobs (built with zig cc)
tools/eye2/, tools/fd3/ eye detection: C sources and the reference scripts of the builder self tests
setup.sh               toolchain for rebuilding the blobs (keystone, zig, unicorn, numpy)
sdcard/MODCFG.INI      example configuration
```

## License

Noncommercial use only: [PolyForm Noncommercial 1.0.0](LICENSE). Exceptions: `tools/pfw_decrypt.py`
and `tools/k1_decompress.py` are GPL-2.0 (ported from pfwtool). See [NOTICE.md](NOTICE.md) for these
and other third-party material (firmware, training data of the eye model).
