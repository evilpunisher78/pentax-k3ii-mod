# K-3 II Mod — custom firmware patches for the Pentax K-3 II

Reverse engineering of the Pentax K-3 II firmware 1.12 and a set of patches that add new features
to the camera. **This repository contains no Ricoh/Pentax firmware.** You bring your own copy of the
official firmware and the tools build the patched image locally. Current version: **3.01**.

> **Warning:** Flashing modified firmware can permanently brick your camera. There is no official
> recovery. Everything here is experimental and comes without any warranty. Use at your own risk.
> Keep the official firmware 1.12 at hand: flashing it returns the camera to stock.

Not affiliated with, endorsed by or supported by Ricoh Imaging. "Pentax" and "K-3 II" are
trademarks of their respective owners and are used here only to describe compatibility.

## Features

**New in 3.01** (bug fix)
- The green face/eye frame and the mod's own eye detection now only run with the Live View AF area mode
  **"Face Detection"**, like the camera's own face frame. In 3.00 they also appeared in the other AF area modes and in
  manual focus with a different AF area.

**New in 3.00 (since 2.76)**
- **Redesigned menu pages C5 and C6**: grouped by topic (C5 lens, exposure, focus; C6 Live View displays, looks),
  numbered rows 27-39 like the camera's own menus, value column with On/Off, texts in German or English following the
  camera language, lens profile on top
- **MENU returns to the last C5/C6 row** like on the other pages (C4 "Save Menu Location"), until the camera is
  switched off
- **Golden / blue hour indicator** in Live View from the built-in GPS ("Gold in 49 min", "Gold 43 min", "Blue 9 min")
- **Monochrome icon** for the B&W lever instead of Reversal Film
- **Eye detection with a fast face/eye frame** on its own display layer, follows the subject much more smoothly;
  one switch "EYE DETECTION" for everything eye-related (frame, magnifier and AF-C to the eye)
- **Review and playback zoom start at the focus point** (eye/face/AF point) instead of the center

**Live View and focus**
- **Magnifier to the eye** in manual focus, **movable MF magnifier**, **half-press zoom** in manual focus
- **AF frame on a rule-of-thirds grid**, **highlight metering** in Live View, **smoother Live View display**

**Manual lenses** (M, K, M42, A lenses off "A")
- **Lens profiles** from `MODCFG.INI` (name, focal length, max aperture -> EXIF, Live View, SR)
- **Aperture on the rear dial** (display, EXIF), **Av with multi-segment metering**, **wait for slow aperture blades**

**Other**
- **B&W mode on the movie switch**, Fx button cycles the looks Satobi and Gold (from the K-1 firmware)
- **Auto-ISO minimum shutter speed** (fixed or k x focal length), **ISO 50 / 64 / 80**, **shutter count** in Firmware Info

**More details:** [FEATURES.md](FEATURES.md) explains every function: what it does, how to switch it on and use it,
what you see on screen and its limits.

## Menus C5 and C6 (after C4)

Two extra tabs **5** and **6** follow C4; the rear dial or the tab row moves between them like between the camera's own
pages. Texts are German when the camera language is German, otherwise English. Switch rows: **right = On, left = Off,
OK = toggle**. Lens row: right or OK starts editing, then left/right or the rear dial selects, OK or MENU ends.

**C5** - lens, exposure, focus:

| Row | Item | Values |
|---|---|---|
| 27 | Lens | lens profile from `MODCFG.INI` or SR focal length ("28mm") for lenses without contacts |
| 28 | M Lens Aperture | aperture on the rear dial, Av with multi-segment metering |
| 29 | Auto ISO Shutter | minimum shutter speed from `MODCFG.INI` ("On, no INI" in grey without the file) |
| 30 | CW Meter | Highlight / Normal: center-weighted becomes highlight metering in Live View |
| 31 | Eye Detection | face/eye frame, magnifier and AF-C to the eye |
| 32 | Half Press Zoom | magnifier on half-press in manual focus |
| 33 | Zoom to AF Point | review and playback zoom start at the focus point |

**C6** - Live View displays, looks:

| Row | Item | Values |
|---|---|---|
| 34 | LV Shutter Warn | warning in Live View when the shutter speed is slower than the Auto ISO minimum |
| 35 | LV Focus Meter | focus value at the AF frame / in the magnifier |
| 36 | LV Lens Name | profile name instead of the focal length in Live View |
| 37 | LV Golden Hour | golden / blue hour indicator (needs GPS on and a fix) |
| 38 | Mono Lever | B&W mode on the movie switch |
| 39 | Fx Looks | Fx button cycles Satobi and Gold |

Defaults, grey values and details of every row: [FEATURES.md](FEATURES.md#menus-c5-and-c6).

Settings from 3.00 and 2.76 are kept (same setting bits). Note for 2.76 users: the old "EYE FRAME: OFF"
now means "Eye Detection: Off"; the old ZOOM TO EYE / CAF TO EYE settings have no effect any more.

**MENU position:** with C4 "Save Menu Location" on, MENU opens the last C5/C6 row again, like on the camera's own
pages. After switching the camera off and on, MENU starts on the first recording tab instead.

## MODCFG.INI

Values (not switches) are read from `MODCFG.INI`. The file must be in the root of the card in **slot 2 (SD2)**,
not in slot 1; a file on the card in slot 1 is ignored. It is read once, about 2 s after power-on, so power off and
on again after changing it. Full example with comments: `sdcard/MODCFG.INI`.

Example lines (one key per line, no comment after a value):

```
# A lens (ring on "A"): the camera sets the aperture itself; the profile adds name and focal length (EXIF, SR)
LENS1 = Pentax-A 50/1.7, 50, 1.7

# M lens (no "A" position): name, focal length, max aperture, wait in ms for slow aperture blades (optional)
LENS2 = Pentax-M 50/1.4, 50, 1.4, 400

# Auto ISO: slowest shutter speed before ISO goes up, for Slow / Standard / Fast
#   FW = firmware default, 1/125 = fixed time, 1.5XF = 1/(1.5 x focal length)
AISO_SLOW = 1XF
AISO_STD  = 1.5XF
AISO_FAST = 1/250

# Highlight metering (C5 row 30 "CW Meter" = Highlight), values in 1/3 EV (0..9)
#   HIGHLIGHT_MAX = max brightening (3 = +1 EV, 0 = darken only)
#   HIGHLIGHT_RES = headroom to clipping (3 = 1 EV; sky blown out -> larger, too dark -> smaller)
HIGHLIGHT_MAX = 3
HIGHLIGHT_RES = 3
```

- **A lens:** power on, select the profile in C5 row 27 "Lens". Leave the ring on "A".
- **M lens:** select the profile in C5 row 27, switch on C5 row 28 "M Lens Aperture", choose Av, set the same aperture
  on the ring and with the rear dial.
- **Auto ISO:** switch on C5 row 29 "Auto ISO Shutter", choose Slow/Standard/Fast in the camera's Auto-ISO menu. With
  a manual lens the focal length comes from the selected profile.
- **Highlight metering:** C5 row 30 "CW Meter" = Highlight, choose center-weighted metering; Live View shows the
  offset ("L-1.3"), tuning with `HIGHLIGHT_MAX` / `HIGHLIGHT_RES`.

## Quick start: installer

The installer builds the current version (**3.01**) from your own firmware files. It needs only Python 3.8
or newer (on Windows from python.org, which includes tkinter), no other tools.

1. Download this repository (Code -> Download ZIP) and unpack it.
2. Download the official **K-3 II firmware 1.12** and **K-1 firmware 2.51** from the Ricoh Imaging
   website and unpack the `fwdc230b.bin` and `fwdc228b.bin` files.
3. Run `python tools/installer.py` (Windows: `py tools\installer.py`), select both files and a target folder,
   confirm the risk and click **Build**. Without a window:
   `python3 tools/installer.py --cli --k3 fwdc230b.bin --k1 fwdc228b.bin --out DIR`
4. The image is written only if it is byte-identical to the pinned image (sha256). Output `K3II-Mod-3.01/`:
   `fwdc230b.bin`, `original_1.12/fwdc230b.bin` (your official firmware, to flash back), `MODCFG.INI`,
   `README.txt`.

The built images contain Ricoh firmware. Do not share them.

## Flash and go back

1. Copy `fwdc230b.bin` to the root of the card in slot 1; MENU -> Setup -> Firmware Update (battery full,
   do not interrupt). Firmware Info then shows "Ver:3.01".
2. Back to stock: flash the official firmware 1.12 the same way (the updater accepts a lower version).
   Settings are kept.

## For developers

C sources of the mod code: `tools/mod/`, `tools/c5/`, `tools/hp/`, `tools/fd3/`, `tools/eye2/`. `./setup.sh`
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

The last line must report `301_release ... == erwartet` (image `build/fwdc230b_s301_enc.bin`). Builder self tests of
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

## License

Noncommercial use only: [PolyForm Noncommercial 1.0.0](LICENSE). Exceptions: `tools/pfw_decrypt.py`
and `tools/k1_decompress.py` are GPL-2.0 (ported from pfwtool). See [NOTICE.md](NOTICE.md) for these
and other third-party material (firmware, training data of the eye model).
