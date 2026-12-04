# K-3 II Mod 3.01 — feature guide

This guide explains what each function of the K-3 II Mod does, how to switch it on, how to use it and where its
limits are. The mod is a set of patches for the official Pentax K-3 II firmware 1.12. You build the image yourself
from your own firmware files and flash it with the camera's normal firmware update.

Installation, flashing and going back to stock are described in [README.md](README.md); changes between versions are
in [CHANGELOG.md](CHANGELOG.md). Flashing modified firmware can
permanently brick your camera; keep the official firmware 1.12 at hand, flashing it returns the camera to stock.

The screenshots show the patched firmware, version 3.01, with test subjects and the camera language English. Where the described
element is small, a pink outline marks it; the outline is not part of the display.

## Contents

- [Menus C5 and C6](#menus-c5-and-c6)
- [Live View and focus](#live-view-and-focus)
- [Eye detection](#eye-detection)
- [Review and playback zoom](#review-and-playback-zoom)
- [Manual lenses](#manual-lenses)
- [Exposure and ISO](#exposure-and-iso)
- [Looks and B&W](#looks-and-bw)
- [Other](#other)
- [MODCFG.INI reference](#modcfgini-reference)
- [Upgrading from 2.76](#upgrading-from-276)
- [FAQ and troubleshooting](#faq-and-troubleshooting)

## Menus C5 and C6

All switches of the mod are in two extra pages of the Custom Setting menu. Values that you type (lens profiles,
Auto-ISO times, highlight metering tuning) are in the file `MODCFG.INI`, see [below](#modcfgini-reference).

**Finding the pages.** Two tabs **5** and **6** follow C4. Move to them like between the camera's own pages: the rear
dial or left/right on the tab row. From C4 the rear dial goes forward to C5; from Rec. Mode 1 it goes backward to C6.
The front dial jumps between menu categories as on C4. The LV button opens Live View from C5/C6.

**Language.** The texts are German when the camera language is German, otherwise English.

**Operation.**
- Switch rows: **right = On, left = Off, OK = toggle.** Pressing right on a row that is already On changes nothing.
- Lens row (27): right or OK starts editing (arrows left and right appear), then left/right or the rear dial selects,
  OK or MENU ends editing. The menu stays open. Moving to another row also ends editing.

| ![Menu page C5, row 27 in edit mode with arrows left and right of the profile name](img/menu-lens-edit.png) |
|:---:|
| Row 27 in edit mode: arrows left and right of the value |

**C5 — lens, exposure, focus**

| Row | Item | Values | Default | Details |
|---|---|---|---|---|
| 27 | Lens | profile name or focal length ("28mm") | — | [Lens profiles](#lens-profiles-and-focal-length) |
| 28 | M Lens Aperture | On / Off | Off | [Aperture on the rear dial](#aperture-on-the-rear-dial) |
| 29 | Auto ISO Shutter | On / Off / "On, no INI" | On | [Auto-ISO minimum shutter speed](#auto-iso-minimum-shutter-speed) |
| 30 | CW Meter | Highlight / Normal / "No INI" | Normal | [Highlight metering](#highlight-metering-in-live-view) |
| 31 | Eye Detection | On / Off | On | [Eye detection](#eye-detection) |
| 32 | Half Press Zoom | On / Off | On | [Half-press zoom](#half-press-zoom-manual-focus) |
| 33 | Zoom to AF Point | On / Off | Off | [Review and playback zoom](#review-and-playback-zoom) |

![Menu page C5 with a lens profile in row 27](img/menu-c5.png)

**C6 — Live View displays, looks**

| Row | Item | Values | Default | Details |
|---|---|---|---|---|
| 34 | LV Shutter Warn | On / Off / "On, no INI" | Off | [Shutter warning](#live-view-shutter-warning) |
| 35 | LV Focus Meter | On / Off / "On, no INI" | Off | [Focus meter](#focus-meter) |
| 36 | LV Lens Name | On / Off / "On, no INI" | Off | [Lens name in Live View](#lens-name-in-live-view) |
| 37 | LV Golden Hour | On / Off | Off | [Golden / blue hour](#golden--blue-hour-indicator) |
| 38 | Mono Lever | On / Off | On | [B&W mode on the movie switch](#bw-mode-on-the-movie-switch) |
| 39 | Fx Looks | On / Off | On | [Fx button cycles the looks](#fx-button-cycles-satobi-and-gold) |

![Menu page C6, row 37 LV Golden Hour selected and On](img/menu-c6.png)

The defaults apply to a camera that never ran an earlier version of the mod; settings from earlier versions are kept.

**Gray values.** Rows 29, 30 and 34-36 only work when a `MODCFG.INI` was read from the card in slot 2. If they are
switched on and no file was read, the row shows **"On, no INI"** (row 30: **"No INI"**) in gray. Row 30 also shows
"Highlight" in gray when the current metering mode cannot be center-weighted (spot, or multi-segment with a lens that
has aperture contacts).

| ![Menu page C5 without MODCFG.INI: "On, no INI" and "No INI" in gray](img/menu-no-ini.png) |
|:---:|
| Without `MODCFG.INI`: row 27 shows the focal length, rows 29 and 30 are gray |

**MENU position.** With C4 "Save Menu Location" on, MENU opens the last C5/C6 row again, like on the camera's own
pages. This lasts until the camera is switched off; after power-on, MENU starts on the first Rec. Mode tab.

**Reset.** The camera's "Reset Custom Functions" does not reset the C5/C6 settings.

## Live View and focus

### AF frame on a rule-of-thirds grid

Always on, no switch. In Live View with AF area "Select", every press of the 4-way pad moves the AF frame to the next
grid position in that direction instead of moving it in small steps. Diagonal presses move one step in both axes.

- Horizontal positions (frame center): 1/6, 1/3, 1/2, 2/3, 5/6 of the image width.
- Vertical positions: top limit, 1/3, 1/2, 2/3, bottom limit. The camera's movement range does not reach 1/6 and 5/6
  of the height; the range is not extended.
- A frame position that is not on the grid snaps to the grid with the first press in each direction.
- Resetting the frame to the center works as before.

| ![AF frame at half the width and two thirds of the height while moving it](img/af-grid.png) |
|:---:|
| AF frame on the grid position 1/2 of the width, 2/3 of the height |

### Half-press zoom (manual focus)

C5 row 32 **Half Press Zoom** (default On). In Live View with manual focus, half-pressing the shutter button opens the
magnifier; releasing the button closes it. This also works with very short taps and repeated half-presses.

- While the magnifier is open, the 4-way pad moves the magnified area (half-press magnifier and OK magnifier).
- The magnifier opened with OK stays open until you press OK again, as in the stock firmware.
- With an AF lens in AF mode, half-press focuses as usual and opens no magnifier.
- With Eye Detection on and a face found, the magnifier opens on the eye, see [Eye detection](#eye-detection).

### Smoother Live View display

Always on, no switch. In Live View the camera redraws only the parts of the on-screen display that changed (the result
is pixel-identical). This leaves more processing time for face detection, so face frames follow the subject more
smoothly. Outside Live View the camera uses its original code.

### Focus meter

C6 row 35 **LV Focus Meter** (default Off, needs `MODCFG.INI` on SD2). A text line at the lower left of the Live View
shows a sharpness value for the area of the AF frame, or of the magnifier when it is open, updated about 11 times per
second:

```
F 1234 #######--- 1750
```

- First number: current sharpness. Bar: current value relative to the maximum. Last number: highest value seen so far.
- Use: turn the focus ring until the bar is full, i.e. the current value reaches the maximum.
- The maximum starts over when the magnifier opens or closes, when the AF frame moves, or when the value stays far
  below the maximum for about 2 s (new subject).
- The normal view and the magnifier use different scales; compare values only within one view.
- "F -" means no value yet; "F ?" means the measurement failed several times in a row.

| ![Live View with the focus meter line "F 50 ########## 50"](img/focus-meter.png) |
|:---:|
| Focus meter line at the lower left: current value, bar, maximum |

### Golden / blue hour indicator

C6 row 37 **LV Golden Hour** (default Off). A small box in the top icon row of the Live View, left of the GPS icon,
shows the time until or the time left of the golden and the blue hour, calculated from the built-in GPS.

**The box only appears around sunrise and sunset:** from one hour before the phases start until they are over.
In the evening that is from one hour before the golden hour until the end of the blue hour, in the morning from one
hour before the blue hour until the end of the golden hour. The rest of the day nothing is shown.

| Text | Meaning |
|---|---|
| "Gold in 49 min" (white) | evening: golden hour starts in 49 minutes |
| "Gold 43 min" (gold) | golden hour, 43 minutes left |
| "Blue 9 min" (blue) | blue hour, 9 minutes left |
| "Blue in 60 min" (white) | morning: blue hour starts in 60 minutes |

| ![Live View at sunset with the box "Gold 43 min" in the icon row](img/golden-gold.png) | ![The box enlarged: "Gold in 49 min" in white, "Gold 43 min" in gold, "Blue 9 min" in blue, each with a time bar](img/golden-strip.png) |
|:---:|:---:|
| The box in the icon row, left of the GPS icon | Enlarged: before the golden hour, golden hour, blue hour |

Below the text a time bar shows day, golden hour, blue hour and night, with a white line for now and a mark at sunrise
or sunset. Golden hour means the sun is between 6 degrees above and 4 degrees below the horizon; blue hour means it is
4 to 6 degrees below the horizon. The text is always English.

Use: switch row 37 on, switch on the camera's GPS and wait outdoors for a GPS fix. The box is hidden

- without GPS fix, or when the GPS data has not been updated for 10 seconds,
- in movie Live View,
- outside the time window described above.

## Eye detection

C5 row 31 **Eye Detection** (default On). One switch for everything eye-related. It works in Live View with the AF area
mode "Face Detection" only (in manual focus too, if the AF area mode is set to "Face Detection"). In the other AF area
modes the mod's eye detection and the green frame stay off, like the camera's own face frame.

**On:**
- The mod's own eye detection runs on top of the camera's face detection.
- A green face/eye frame is drawn on its own display layer each time a face is detected, so it follows the subject much
  more smoothly than the camera's yellow face frame. While the green frame is shown, the yellow frame is hidden.
- **Magnifier to the eye** in manual focus (also with manual lenses): half-press (with
  [Half Press Zoom](#half-press-zoom-manual-focus) on) or OK opens the magnifier on the detected eye. Without detected
  eyes it opens slightly above the face center.
- **AF-C to the eye:** with AF, continuous AF targets the eye instead of the whole face.

**Off:** the camera's original face detection without eyes: yellow face frame, no eye frame, the magnifier and AF use
the camera's normal face target.

Switching takes effect with the next detected face.

| ![Yellow face frame](img/eye-off.png) | ![Green face frame and eye frame](img/eye-on.png) | ![Magnifier x10 on the eye](img/eye-magnifier.png) |
|:---:|:---:|:---:|
| Off: the camera's yellow face frame | On: green face frame and eye frame | On: the magnifier opens on the eye |

## Review and playback zoom

C5 row 33 **Zoom to AF Point** (default Off). The first zoom into an image (rear dial or quick zoom) starts at the focus
point instead of the image center.

**Instant review** after a Live View shot. The zoom starts, in this order of preference, at
1. the detected eye (with Eye Detection on), if it was inside the main face when the shot was taken,
2. the main face,
3. the first in-focus area (multi-segment AF, or face detection without a face),
4. the center of the AF frame (Select, Spot, Tracking, or the frame in manual focus).

**Playback (PLAY).** The zoom starts at the focus point stored in the maker notes of the displayed image. This also
works with older images and with images taken with the stock firmware, as long as they were taken in Live View. When
you browse to the next image while zoomed in, the view jumps to that image's focus point.

- With the mod, Live View shots in face detection mode store the eye or face position as the AF area in the file.
  Face detection shots taken with the stock firmware only contain the search area, so playback zoom starts in the center.
- Viewfinder shots, movies and images without a usable focus point: zoom starts as in the stock firmware.
- After zooming in, everything works as usual: the 4-way pad moves, the rear dial changes the zoom level, the green
  button goes to the center.

| ![Playback, whole image](img/zoom-full.png) | ![Zoom x4 showing the blurred image center](img/zoom-center.png) | ![Zoom x4 showing the sharp clasp, the focus point right of the center](img/zoom-focus.png) |
|:---:|:---:|:---:|
| Playback, focus on the clasp of the case | Off: zoomed in to x4, the view is the image center | On: zoomed in to x4, the view is the focus point |

## Manual lenses

For lenses without aperture contacts (M, K, M42) and A lenses with the ring off "A". Most of these functions use a
lens profile from `MODCFG.INI`.

### Lens profiles and focal length

C5 row 27 **Lens**. Profiles are lines `LENS1` to `LENS9` in `MODCFG.INI` on the card in slot 2:

```
LENS1 = Pentax-A 50/1.7, 50, 1.7
LENS2 = Pentax-M 50/1.4, 50, 1.4, 400
```

Fields: name, focal length in mm, max aperture (optional), wait in ms for slow aperture blades (optional, needs the
max aperture, see [below](#wait-for-slow-aperture-blades)). No comma in the name; the whole value after `=` may have at
most 31 characters.

**Selecting:** open row 27 for editing; left/right or the rear dial steps through the valid profiles and then through
the camera's focal length list (8 to 2000 mm). The row shows the profile name in capitals, or the focal length
("28mm"). The menu and Live View show "/" in a name as "-" ("PENTAX-M 50-1.4"). Selecting a profile also sets the Shake Reduction focal length to the nearest value of the camera's list
(this is the same setting as the camera's own "Input Focal Length").

**Effect of a profile** (only for lenses that do not report a focal length to the camera):
- EXIF: lens model = profile name, focal length = profile focal length (exact), focal length in 35 mm = 1.5 x.
- Shake Reduction uses the focal length.
- Live View: "50mm" at the lower left, or the profile name with [LV Lens Name](#lens-name-in-live-view).
- Auto ISO with a focal length rule uses it, see [Auto-ISO minimum shutter speed](#auto-iso-minimum-shutter-speed).
- The max aperture is the start and lower limit for [the aperture on the rear dial](#aperture-on-the-rear-dial).

**A lens on "A":** select the profile and leave the ring on "A". The camera sets the aperture itself; the profile adds
name and focal length.

**Limits:**
- A profile is only used while its focal length matches the Shake Reduction focal length. If you change the focal length
  in the camera's own "Input Focal Length" dialog (it may appear at power-on with a manual lens), row 27 falls back to
  the focal length. If the focal length later matches again, the old profile applies again.
- The file is read about 2 s after power-on. During this time no profile is known; a key press in row 27 during these
  2 s clears the selection.
- With the mod, every JPEG, PEF and DNG file contains a lens model tag; without a profile it is empty.
- Names of more than about 15 characters may be cut off in the menu row.

### Lens name in Live View

C6 row 36 **LV Lens Name** (default Off, needs `MODCFG.INI` on SD2). The Live View shows the profile name instead of the
focal length ("50mm") at the lower left. Only with a lens without contacts and a profile that matches the Shake
Reduction focal length; otherwise the focal length is shown. Long names are shortened when other information shares
the line.

| ![Live View with the profile name "PENTAX-M 50-1.4" at the lower left](img/mlens-lv.png) |
|:---:|
| Profile name at the lower left, next to it the highlight metering offset; aperture F16 from the rear dial |

### Aperture on the rear dial

C5 row 28 **M Lens Aperture** (default Off). Active only with a lens without aperture contacts (or an A lens off "A") in
exposure modes without the "A" position; otherwise the camera works as stock.

- **Rear dial sets the aperture** in Av and M, in 1/3 or 1/2 EV steps as set in the camera. Range: max aperture of
  the selected profile (F1.0 without profile) to F32. Rear dial functions you have programmed in the camera (for
  example exposure compensation or ISO in Av, or shutter speed on the rear dial in M) keep priority.
- **Display:** the status screen and Live View show the aperture ("F1.4") instead of "F--". The viewfinder and the top
  LCD still show "F--".
- **EXIF:** FNumber and the maker note get the value set with the dial at the moment of the shot. The camera cannot
  measure the aperture; the value is only as good as your setting.
- **Multi-segment metering** becomes selectable (metering button + dial, menu, control panel). Normally such lenses
  only allow center-weighted and spot metering.
- With a profile that has a max aperture, the dial starts there. Without one the display stays "F--" until the first
  dial click, which sets F2.8.

| ![Status screen in Av with a manual lens showing F16](img/mlens-status.png) |
|:---:|
| Status screen in Av with a lens without contacts: the dial aperture instead of "F--" |

### Av with a manual lens

With the stock firmware, Av with such a lens always shoots wide open, wherever the ring is. With row 28 on and a
profile with a max aperture (F1.0 or larger number), Av exposes correctly stopped down:

1. Select the profile in C5 row 27 and switch on C5 row 28.
2. Choose Av (multi-segment metering is possible).
3. Set **the same aperture on the lens ring and with the rear dial.**

The camera meters wide open, lengthens the shutter time by the difference between the dial aperture and the max
aperture (f/1.4 to f/8 = 5 EV, e.g. 1/1000 s becomes 1/30 s) and stops the lens down for the shot. This works in the
viewfinder and in Live View; the viewfinder image and the Live View image stay bright at full aperture. In M you set
the time yourself.

Limits:
- If ring and dial differ, the image is off by the difference, without warning.
- Dial at max aperture: stock behavior (shot wide open).
- With flash, in movie mode and right after depth-of-field preview the camera works as stock.
- If the camera does not fire at all with the lens, set "Using Aperture Ring" to Permitted in the custom menu
  (stock behavior).

### Wait for slow aperture blades

Old lenses with sticky blades may close too slowly, so stopped-down shots come out too bright. The optional 4th profile
field waits after stopping down before the shutter opens:

```
LENS2 = Pentax-M 50/1.4, 50, 1.4, 400
```

- Value 0 to 1500 ms. Start with 200 to 400 and raise it if stopped-down shots are still too bright.
- Only with C5 row 28 on, and only when the dial aperture is smaller than the max aperture. Wide open there is no wait.
- Applies in Av and M, in the viewfinder and in Live View, and to every frame of a burst (the burst gets slower).
- The shutter lag grows by this time. In Bulb, hold the shutter button longer than the wait.

## Exposure and ISO

### Auto-ISO minimum shutter speed

C5 row 29 **Auto ISO Shutter** (default On, needs `MODCFG.INI` on SD2). Sets the slowest shutter speed before Auto ISO
raises the ISO, for each of the camera's Auto-ISO parameters Slow, Standard and Fast:

```
AISO_SLOW = 1XF
AISO_STD  = 1.5XF
AISO_FAST = 1/250
```

- `FW` = firmware default, `1/500` = fixed time (1/1 to 1/8000), `1.5XF` = 1/(1.5 x focal length), factor 0.1 to 10.
  The focal length is the real one in mm, without crop factor; `1.5XF` corresponds to 1/focal length in 35 mm terms.
- Use: switch on row 29, then choose Slow/Standard/Fast in the camera's Auto-ISO setting as usual. The rule applies
  where the camera's own Auto ISO uses these parameters (Av, and P with Av shift).
- The camera's ISO AUTO dialog (control panel) shows the effective time ("1/75s") in the line below the title
  "AUTO ISO Parameters" for a parameter with its own rule. `FW` shows the original label.
- Lenses with contacts give the focal length; with a manual lens it comes from C5 row 27 (profile or Shake Reduction
  focal length).
- The displayed time is a nominal value; with AF lenses the camera may end up slightly slower.

| ![ISO AUTO dialog, Standard selected, label "1/42s"](img/aiso-standard.png) | ![ISO AUTO dialog, Fast selected, label "1/56s"](img/aiso-fast.png) |
|:---:|:---:|
| Standard, here set to `AISO_STD = 1.5XF`, at 28 mm: "1/42s" | Fast, here set to `AISO_FAST = 2XF`, at 28 mm: "1/56s" |

### Live View shutter warning

C6 row 34 **LV Shutter Warn** (default Off, needs `MODCFG.INI` on SD2). When the Live View shutter time is slower than
the minimum time of the current Auto-ISO parameter, the text line at the lower left shows both, for example
`1/20<1/75` (seconds are written with "S", e.g. `2.5S`). The warning goes away when the time is at the minimum again.

- It uses the rule of the current Slow/Standard/Fast parameter, also with a fixed ISO (as a hand-holding limit).
- No warning for a parameter set to `FW`, or without a known focal length.

| ![Live View with the warning "1/13<1/75"](img/shutter-warning.png) |
|:---:|
| 1/13 s is slower than the minimum 1/75 s (`1.5XF` with a 50 mm lens), ISO already at its upper limit |

### Highlight metering in Live View

C5 row 30 **CW Meter = Highlight** (default Normal, needs `MODCFG.INI` on SD2). In Live View, center-weighted metering
becomes highlight metering: the brightest areas of the scene (the top 2 % of the metering grid, so small specular
highlights do not count) are placed just below white. Too bright: darker, so skies do not blow out. Too dark: brighter,
so snow becomes white, but limited, so dark scenes without white do not turn gray.

Use: set row 30 to Highlight and choose center-weighted metering. While it is active, the text line at the lower left
shows the offset in EV, e.g. `L-1.3` or `L+0.7`.

Tuning in `MODCFG.INI`, values in 1/3 EV (0 to 9):
- `HIGHLIGHT_MAX` = maximum brightening (3 = +1 EV, 0 = darken only). Default 3.
- `HIGHLIGHT_RES` = headroom to clipping (3 = 1 EV). Sky blown out: larger; images too dark: smaller. Default 3.

Limits:
- Only in Live View; the viewfinder metering is unchanged. Darkening is limited to -4 EV.
- In M the shot uses your settings.
- The metering uses brightness; a single color channel (red flowers, blue sky) can clip earlier. Then raise
  `HIGHLIGHT_RES`.
- The offset changes slowly and is not frozen at half-press. It starts at 0 each time Live View is entered.

| ![Live View with center-weighted metering: the sky is blown out, 1/400 s](img/highlight-off.png) | ![Live View with highlight metering: the sky shows clouds, 1/1000 s, offset "L-1.3"](img/highlight.png) |
|:---:|:---:|
| Row 30 = Normal: center-weighted metering, the sky blows out | Row 30 = Highlight: offset "L-1.3", the sky keeps its clouds |

### ISO 50, 64 and 80

Always available, no switch. ISO settings below 100 become available, also as the lower limit of Auto ISO.

- These ISO values are made by lowering the signal digitally (a pull); JPEGs at ISO 50 with twice the exposure time are
  as bright as at ISO 100.
- With Highlight Correction on, the lowest ISO is 200 (stock behavior).

![Status screen with ISO 50 selected](img/iso50.png)

## Looks and B&W

### B&W mode on the movie switch

C6 row 38 **Mono Lever** (default On). The still/movie switch becomes a black & white switch:

- Switch set to **movie:** the camera stays in still mode (viewfinder, no video) and takes pictures with the B&W look
  **Deep Tone**. Your Custom Image setting is not changed; switch back to **still** and the previous look is active again.
- The status screen and the Live View show the Monochrome icon for this look.
- Deep Tone is a fixed look with deep shadows; the gray mix weights red a little more and blue less (sky slightly darker,
  skin slightly lighter). Contrast, key, highlight and shadow settings and the Monochrome filter effects do not apply;
  sharpness does.

| ![Status screen with the colored Custom Image icon](img/mono-off.png) | ![Status screen with the Monochrome icon "BW"](img/mono-on.png) |
|:---:|:---:|
| Switch set to still: your own Custom Image | Switch set to movie: Monochrome icon |

Limits:
- With Mono Lever on, video is not available. Switch it off for normal video.
- Deep Tone takes the place of the Custom Image **Reversal Film**, also with the switch off. Reversal Film in the menu
  therefore gives Deep Tone and shows the Monochrome icon. EXIF names the look "Reversal Film".
- RAW files stay in color (as with any in-camera monochrome setting); external converters show a color image.
- Do not combine the switch with Cross Processing: the image comes out toned instead of gray.
- AUTO and scene modes: no B&W.
- Opening the Custom Image menu while the switch is on movie places the cursor on Reversal Film; confirming saves it
  as your look.

### Fx button cycles Satobi and Gold

C6 row 39 **Fx Looks** (default On). The looks **Satobi** and **Gold** come from the official K-1 firmware; the build
reads them from your own K-1 firmware file, they are not stored in this repository.

Use: assign the RAW/Fx button to **Shake Reduction** in the camera's button customization. Each press cycles the
Custom Image **Natural -> Satobi -> Gold -> Natural**; from any other look the first press goes to Natural.

- Satobi: faded reds, blue towards cyan, muted yellow. Gold: warm, yellowish highlights and bluish shadows (neutral
  tones are deliberately no longer neutral).
- In the Custom Image menu, Satobi takes the place of **Radiant** and Gold the place of **Landscape** (also with the
  switch off). Menu names, icons and EXIF still say Radiant and Landscape; external RAW converters show the original
  looks.
- With the Fx button set to Shake Reduction, the button no longer toggles SR. SR can still be switched in the menu
  and the control panel. Other Fx functions work as usual.

## Other

### Shutter count

Always on. MENU -> Setup -> Firmware Info shows the shutter count after the version, e.g. `Ver:3.01 14006`.

![Firmware Info showing "Ver:3.01 14006"](img/firmware-info.png)

## MODCFG.INI reference

`MODCFG.INI` holds values, never switches. A commented example comes with the mod (`sdcard/MODCFG.INI`, also in the
installer output).

- Put it in the root of the card in **slot 2 (SD2)**. A file on the card in slot 1 is ignored.
- It is read **once, about 2 s after power-on.** Power off and on again after changing it or after inserting the card.
- Without the file all mod values use their defaults, and rows 29, 30 and 34-36 show "On, no INI" / "No INI".

Format:
- One `KEY = value` per line. Keys use A-Z, 0-9 and `_`, at most 19 characters; a value at most 31 characters.
- Comments start with `#` or `;` at the beginning of a line. **No comment after a value.**
- At most 32 keys, file at most 2047 bytes.

| Key | Value | Used by |
|---|---|---|
| `LENS1` .. `LENS9` | name, focal length mm[, max aperture[, ms]] | [Lens profiles](#lens-profiles-and-focal-length) |
| `AISO_SLOW`, `AISO_STD`, `AISO_FAST` | `FW`, `1/N` or `kXF` | [Auto ISO](#auto-iso-minimum-shutter-speed), [shutter warning](#live-view-shutter-warning) |
| `HIGHLIGHT_MAX`, `HIGHLIGHT_RES` | 0 .. 9 (1/3 EV) | [Highlight metering](#highlight-metering-in-live-view) |

## Upgrading from 2.76

- From 3.00 to 3.01 there is nothing to do.
- Settings from 2.76 are kept.
- The old "EYE FRAME: OFF" now means "Eye Detection: Off". The old ZOOM TO EYE and CAF TO EYE settings have no effect
  any more; their function follows the Eye Detection switch.
- The rows moved: the C5 and C6 tables above show the new numbering.

## FAQ and troubleshooting

**Rows show "On, no INI" or "No INI" in gray.** No `MODCFG.INI` was read. Check that the file is in the root of the
card in slot 2 (not slot 1), then switch the camera off and on and wait about 2 s.

**I changed MODCFG.INI but nothing changed.** The file is only read once after power-on. Switch the camera off and on.
Also check that no line has a comment after the value and that the value after `=` has at most 31 characters.

**My lens profile does not appear or disappeared.** Wait about 2 s after power-on before using row 27. If you changed
the focal length in the camera's "Input Focal Length" dialog, row 27 shows the focal length again; select the profile
again.

**Stopped-down shots in Av with a manual lens are too bright.** Check that ring and rear dial show the same aperture.
If they do, the blades may close too slowly: add a wait in ms as 4th profile field.

**The viewfinder shows "F--" with a manual lens.** Expected: only the status screen and Live View show the dial
aperture.

**"Highlight" in row 30 is gray.** The current metering mode is not center-weighted. Highlight metering only replaces
center-weighted metering, and only in Live View.

**No golden hour box.** Normal most of the day: it only appears from one hour before the golden (evening) or blue
(morning) hour until the end of the phases. Also needed: row 37 on, camera GPS on, GPS fix outdoors, still-photo
Live View.

**No green eye frame.** Eye Detection must be on, Live View must run with AF area "Face Detection", and a face must be
detected.

**The movie switch gives B&W instead of video.** Switch off C6 row 38 Mono Lever.

**The Fx button does not change the look.** Assign the RAW/Fx button to Shake Reduction and check C6 row 39.

**MENU no longer opens C5/C6 after power-on.** Expected: the menu position on C5/C6 is only kept until the camera is
switched off.

**How do I return to stock?** Flash the official firmware 1.12 the same way as the mod (see README.md). Settings are
kept.
