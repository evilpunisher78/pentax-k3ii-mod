# Notices

## Firmware

This repository does not contain Ricoh/Pentax firmware, neither original nor modified. Patches refer
to addresses in the official K-3 II firmware 1.12; data taken from Ricoh firmware (tone curves of the
K-3 II, Satobi/Gold matrices and curves of the K-1 firmware 2.51) is read from the user's own copy at
build time. Built images (`flash/`, `build/`) must not be redistributed.

Ricoh, Pentax, K-3 II and K-1 are trademarks of Ricoh Imaging Company, Ltd. This project is not
affiliated with or endorsed by Ricoh Imaging.

## GPL-2.0 components

`tools/pfw_decrypt.py` (firmware deobfuscation) and `tools/k1_decompress.py` (K-1 firmware decompression)
are Python ports of parts of [pfwtool](https://github.com/twang2218/pentax-firmware-tool) by Tao Wang,
which builds on work by MooseV2, svenpeter42 and bootcoder. These two files are licensed under the
GNU General Public License version 2 (see their headers and
<https://www.gnu.org/licenses/old-licenses/gpl-2.0.html>), not under the license of this repository.
They are separate programs; the other tools only run them as subprocesses.

## Eye detection model

The eye model (`tools/fd3/eye_model*.h` and the `FD3M` blob in `tools/apply_patch.py`) was trained on
the MUCT, WFLW, COFW and CelebA datasets. Some of these datasets are licensed for non-commercial
research only. The model is provided for non-commercial use only, in line with the license of this
repository. No dataset images are included.

## Disclaimer

Use at your own risk. Flashing modified firmware may permanently damage your camera and void any
remaining warranty. The authors accept no liability, as far as the law allows.
