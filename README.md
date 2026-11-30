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

New in **2.76** (= 2.46 plus the following):

- **Faster face/eye frames in Live View**: the on-screen display is redrawn only where it changed (pixel-identical
  result), which leaves more CPU time for face detection; outside Live View the camera uses the original code
- **Half-press zoom fix**: the magnifier also closes after a very short half-press
- **Manual lenses without aperture contacts (M, K, M42, A lenses off "A")**, switch C5 page 2 "M LENS APERTURE":
  - set the aperture you use with the rear dial (like an A lens); it is shown in Live View and on the status
    screen (viewfinder and top LCD still show "F--") and written to EXIF (FNumber)
  - **Av mode with multi-segment metering**: normally a lens without contacts only allows center-weighted
    metering and stop-down metering; with the switch on, multi-segment metering is selectable and Av works
    with it like with an A lens
  - **Av mode exposes correctly when stopped down**: the shutter time is lengthened by the difference between the
    dial aperture and the profile's max aperture and the lens is stopped down for the shot, also in Live View
    (needs a lens profile with max aperture, `LENSn = name, mm, f`)
  - **slow aperture blades**: optional 4th profile field `ms` (0..1500) waits after stopping down before the
    shutter opens, e.g. `LENS3 = M 50/1.4, 50, 1.4, 400`; only when the dial aperture is smaller than the max
    aperture, no wait when shooting wide open

### Using a manual lens (2.76)

1. Add a profile with the max aperture to `MODCFG.INI` on the card in slot 2, e.g. `LENS3 = M 50/1.4, 50, 1.4`.
   If the aperture closes slowly after the shot (blades sticky with old grease), add a wait in ms as 4th field:
   `LENS3 = M 50/1.4, 50, 1.4, 400`. Start with 200..400 and raise it if stopped-down shots come out too bright.
2. Power on the camera, wait about 2 s (the file is read once after start), then select the lens in menu
   C5 row 8 ("LENS M 50/1.4") and switch on C5 page 2 "M LENS APERTURE".
3. Choose Av and multi-segment metering. Set the same aperture on the lens ring and with the rear dial.
   The camera meters wide open and lengthens the shutter time by the difference, in the viewfinder and in
   Live View; in M you set the time yourself. Wide open there is no wait.

## Quick start: installer

The installer builds the current version (**2.76**) from your own firmware files. It needs only Python 3.8
or newer (on Windows from python.org, which includes tkinter), no other tools.

1. Download this repository (Code -> Download ZIP) and unpack it.
2. Download the official **K-3 II firmware 1.12** and **K-1 firmware 2.51** from the Ricoh Imaging
   website and unpack the `fwdc230b.bin` and `fwdc228b.bin` files.
3. Run `python tools/installer.py` (Windows: `py tools\installer.py`). Select both firmware files and a
   target folder, confirm the risk and click **Build**.
   Without a window: `python3 tools/installer.py --cli --k3 fwdc230b.bin --k1 fwdc228b.bin --out DIR`
4. The installer checks both input files, builds the image and writes it only if it is byte-identical
   to the image tested on a real camera (sha256). The target folder then contains `K3II-Mod-2.76/` with
   `fwdc230b.bin`, `original_1.12/fwdc230b.bin` (your official firmware, unchanged, to flash back),
   an example `MODCFG.INI` and a `README.txt` with the flashing steps.

The built images contain Ricoh firmware. Do not share them.

## For developers

The C sources of the mod code are in `tools/mod/`, `tools/c5/`, `tools/hp/`, `tools/fd3/` and `tools/eye2/`;
`./setup.sh` installs the toolchain (zig, keystone, unicorn, numpy) to rebuild them. `tools/build_all.py`
builds the stages and compares each image with its pinned sha256. The patch data that originates from
Ricoh firmware (tone curves, K-1 look matrices) is not stored here; it is read from your firmware files
at build time.

To rebuild a stage from source without the installer (Linux or WSL2):

```
./setup.sh                                            # once: keystone, zig, unicorn (and the RE tools)
mkdir -p build/k1
python3 tools/pfw_decrypt.py fwdc230b.bin build/fwdc230b_dec.bin           # official K-3 II 1.12
python3 tools/k1_decompress.py fwdc228b.bin build/k1/k1_dec.bin 6000       # official K-1 2.51
PYTHONPATH=build/pytools:build/pylib python3 tools/build_all.py --only 276 --no-check
```

The last line must report `276_public ... == erwartet` (image `build/fwdc230b_s276_enc.bin`). `--no-check` skips
the builder self tests, which need the intermediate stages of a full `tools/build_all.py` run.

## Flash

1. Copy `fwdc230b.bin` (from the installer output) to the root of the card in slot 1.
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
