# K-3 II Mod — custom firmware patches for the Pentax K-3 II

**Eye detection, a golden hour indicator, better support for manual lenses and two new menu pages for the Pentax K-3 II.**

<p align="center"><img src="img/hero.png" width="720" alt="Four screenshots: face and eye frame in Live View, the box Gold 43 min at sunset, a manual lens with name and aperture in Live View, playback zoom on the focus point"></p>

K-3 II Mod adds new functions to the Pentax K-3 II by patching the official firmware 1.12.
**This repository contains no Ricoh/Pentax firmware.** You bring your own copy of the official firmware and the tools
build the patched image on your computer. Current version: **3.01** ([changelog](CHANGELOG.md)).

**Compatibility:** Pentax K-3 II only, on top of firmware 1.12. Not for the K-3, K-3 Mark III, KP, K-1 or any other
camera. Developed and tested on a single K-3 II body.

> **Warning:** Flashing modified firmware can permanently brick your camera. Everything here is experimental and comes
> without any warranty. Use at your own risk. As long as the camera still starts and reaches the firmware update,
> flashing the official firmware 1.12 returns it to stock, so keep that file at hand. If a flash fails or the camera
> no longer starts, there is no known recovery.

Not affiliated with, endorsed by or supported by Ricoh Imaging. "Pentax" and "K-3 II" are
trademarks of their respective owners and are used here only to describe compatibility.

## Good to know before flashing

The mod changes a few things right after flashing, without any switch being touched:

- **The movie switch gives B&W photos, not video.** "Mono Lever" is on by default. For video, switch it off in the
  Custom Setting menu, page C6, row 38.
- **Three Custom Image looks are replaced, also with the switches off:** Reversal Film becomes the B&W look Deep Tone,
  Radiant becomes Satobi, Landscape becomes Gold. The menu names stay the same.
- **Every image file gets a lens model tag** (empty without a lens profile).

Details and all limits: [FEATURES.md](FEATURES.md).

## Highlights

Screenshots of the patched firmware with test subjects, version 3.01, camera language English. Where the new element
is small, a pink outline marks it; the outline is not part of the display.

The switches are on two extra pages, C5 and C6, of the Custom Setting menu. **Several functions are off after
flashing**; each highlight says where to switch it on.

### Focus on the eye

The camera's face detection only knows faces. The mod finds the eye, draws a face and eye frame on its own display
layer, and uses the eye as the target: for the magnifier in manual focus and for continuous AF.

| ![Yellow face frame of the stock firmware](img/eye-off.png) | ![Green face frame with eye frame](img/eye-on.png) | ![Magnifier x10 showing the eye](img/eye-magnifier.png) |
|:---:|:---:|:---:|
| Eye Detection off: the stock face frame | Eye Detection on: face and eye frame | OK or half-press: magnifier on the eye |

On after flashing (C5 row 31). Works in Live View with the AF area mode "Face Detection".

### Golden and blue hour at a glance

A small box in the Live View icon row counts down to the golden and the blue hour and shows how long they last,
calculated in the camera from the built-in GPS.

| ![Live View at sunset with the box "Gold 43 min" in the icon row](img/golden-gold.png) | ![The box enlarged: "Gold in 49 min" in white, "Gold 43 min" in gold, "Blue 9 min" in blue, each with a time bar](img/golden-strip.png) |
|:---:|:---:|
| The box sits left of the GPS icon | Enlarged: before the golden hour, golden hour, blue hour |

Switch on: C6 row 37, and the camera's GPS. The box only appears from one hour before the golden or blue hour until
they are over.

### Better support for manual lenses

Give an old M, K or M42 lens a profile with name, focal length and max aperture. Set the aperture with the rear dial:
the camera shows it and writes it to EXIF. In Av it exposes for that aperture when ring and dial are set to the same
value, also with multi-segment metering.

| ![Status screen in Av showing F16 with a manual lens](img/mlens-status.png) | ![Live View showing the lens name PENTAX-M 50-1.4](img/mlens-lv.png) |
|:---:|:---:|
| "F16" instead of "F--" on the status screen | Lens name and aperture in Live View |

Switch on: profile in C5 row 27 (from `MODCFG.INI`), aperture on the dial in C5 row 28, lens name in C6 row 36.

### Expose for the highlights

In Live View, center-weighted metering can become highlight metering: the brightest areas are placed just below
white, so a bright sky keeps its clouds.

| ![Live View with center-weighted metering: the sky is blown out](img/highlight-off.png) | ![Live View with highlight metering: the sky shows clouds, offset L-1.3](img/highlight.png) |
|:---:|:---:|
| CW Meter = Normal: the sky blows out | CW Meter = Highlight: 1.3 EV darker, the clouds are back |

Switch on: C5 row 30 "CW Meter" = Highlight (needs `MODCFG.INI`), then choose center-weighted metering.

### Zoom where you focused

The first zoom step in instant review and playback goes to the focus point (eye, face or AF point), not to the center.

| ![Playback of a photo of a phone case, focus on the clasp right of the center](img/zoom-full.png) | ![Playback zoom x4 showing the blurred image center](img/zoom-center.png) | ![Playback zoom x4 showing the sharp clasp at the focus point](img/zoom-focus.png) |
|:---:|:---:|:---:|
| The photo: focus on the clasp | Stock: zoom shows the image center | Mod: zoom shows the focus point |

Switch on: C5 row 33.

### Everything in the camera's own menus

Two extra pages C5 and C6 hold every switch, in German or English following the camera language.

| ![Menu page C5 with the rows 27 to 33: lens, exposure, focus](img/menu-c5.png) | ![Menu page C6 with the rows 34 to 39: Live View displays, looks](img/menu-c6.png) |
|:---:|:---:|
| C5: lens, exposure, focus | C6: Live View displays, looks |

## All functions

**Eye detection, zoom, displays**
- **Eye detection** with face/eye frame, magnifier and AF-C to the eye (Live View, AF area mode "Face Detection")
- **Review and playback zoom start at the focus point**
- **Golden / blue hour indicator**, **shutter speed warning**, **focus meter** and **lens name** in Live View

**Live View and focus**
- **Magnifier to the eye** in manual focus, **movable MF magnifier**, **half-press zoom** in manual focus
- **AF frame on a rule-of-thirds grid**, **highlight metering** in Live View, **smoother Live View display**

**Manual lenses** (M, K, M42, A lenses off "A")
- **Lens profiles** from `MODCFG.INI` (name, focal length, max aperture -> EXIF, Live View, SR)
- **Aperture on the rear dial** (display, EXIF), **Av with multi-segment metering**, **wait for slow aperture blades**

**Exposure, looks, other**
- **B&W mode on the movie switch**, Fx button cycles the looks Satobi and Gold (from the K-1 firmware)
- **Auto-ISO minimum shutter speed** (fixed or k x focal length), **ISO 50 / 64 / 80**, **shutter count** in Firmware Info

[FEATURES.md](FEATURES.md) explains every function: what it does, how to switch it on and use it, what you see on
screen and its limits.

## Quick start: installer

The installer builds the current version (**3.01**) from your own firmware files. It needs only Python 3.8
or newer (on Windows from python.org, which includes tkinter), no other tools.

1. Download this repository (Code -> Download ZIP) and unpack it.
2. Download the official **K-3 II firmware 1.12** and **K-1 firmware 2.51** from the Ricoh Imaging
   website and unpack the `fwdc230b.bin` and `fwdc228b.bin` files. You do not need a K-1: its firmware file is
   only the source of the looks Satobi and Gold.
3. Run `python tools/installer.py` (Windows: `py tools\installer.py`), select both files and a target folder,
   confirm the risk and click **Build**. Without a window:
   `python3 tools/installer.py --cli --k3 fwdc230b.bin --k1 fwdc228b.bin --out DIR`
4. The installer checks the result against a known checksum (sha256) and writes nothing if it differs. Output `K3II-Mod-3.01/`:
   `fwdc230b.bin`, `original_1.12/fwdc230b.bin` (your official firmware, to flash back), `MODCFG.INI`,
   `README.txt`.

The built images contain Ricoh firmware. Do not share them.

## Flash and go back

1. Copy `fwdc230b.bin` to the root of the card in slot 1; MENU -> Setup -> Firmware Update (fully charged
   battery, do not interrupt). Firmware Info then shows "Ver:3.01".
2. Back to stock: flash the official firmware 1.12 the same way (the updater accepts a lower version).
   Settings are kept.

## Menus and MODCFG.INI

- **Switches** are on the menu pages **C5** and **C6** after C4: right = On, left = Off, OK = toggle.
  All rows, defaults and gray values: [FEATURES.md, Menus C5 and C6](FEATURES.md#menus-c5-and-c6).
- **Values** (lens profiles, Auto-ISO times, highlight metering tuning) are in the file `MODCFG.INI` in the root of
  the card in **slot 2 (SD2)**. It is read once, about 2 s after power-on. A commented example is `sdcard/MODCFG.INI`
  and comes with the installer output: [FEATURES.md, MODCFG.INI reference](FEATURES.md#modcfgini-reference).
- Settings from earlier versions of the mod are kept: [upgrading from 2.76](FEATURES.md#upgrading-from-276).

## Support

This is a hobby project without guaranteed support. Problems and questions: please open an issue on GitHub and
include the version shown in Firmware Info, the lens, the exposure and AF mode, and the steps that lead to the problem.
First check the [FAQ](FEATURES.md#faq-and-troubleshooting).

## For developers

C sources of the mod code, the build from source and the builder self tests: [DEVELOPING.md](DEVELOPING.md).

## Credits

Every patch is tested in an emulated K-3 II before it goes on the camera. The emulator builds on
[pentax-rom](https://github.com/hcarvalhoalves/pentax-rom) by Henrique C. A. Thanks for sharing it.

## License

Noncommercial use only: [PolyForm Noncommercial 1.0.0](LICENSE). Exceptions: `tools/pfw_decrypt.py`
and `tools/k1_decompress.py` are GPL-2.0 (ported from pfwtool). See [NOTICE.md](NOTICE.md) for these
and other third-party material (firmware, training data of the eye model).
