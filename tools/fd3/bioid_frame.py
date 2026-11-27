"""BioID-Bild -> 320x178-FD-Rahmen (Y8), Gesicht skaliert/verschoben eingebettet. Liest nur PGM/EYE."""
import os
import numpy as np
from PIL import Image

DS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "build", "datasets", "bioid", "img")


def load(idx):
    base = os.path.join(DS, "BioID_%04d" % idx)
    im = np.array(Image.open(base + ".pgm").convert("L"))
    with open(base + ".eye") as f:
        lines = [l for l in f if not l.startswith("#")]
    lx, ly, rx, ry = map(float, lines[0].split())
    # LX = linkes Auge der Person (Bild rechts)
    return im, (rx, ry), (lx, ly)


def embed(im, e_img_left, e_img_right, iod_fd, cx_fd, cy_fd, W=320, H=178, noise=0.0, rng=None):
    """Skaliert so, dass Augenabstand = iod_fd FD-px; Augenmitte bei (cx_fd, cy_fd).
    Liefert Y (H,W) und Augenpositionen (bildlinks, bildrechts) im FD-Rahmen."""
    ex = (e_img_left[0] + e_img_right[0]) / 2
    ey = (e_img_left[1] + e_img_right[1]) / 2
    iod = np.hypot(e_img_right[0] - e_img_left[0], e_img_right[1] - e_img_left[1])
    s = iod_fd / iod
    # inverse Abbildung FD -> Bild (bilinear via PIL affine)
    a, b, c = 1 / s, 0, ex - cx_fd / s
    d, e, f = 0, 1 / s, ey - cy_fd / s
    fill = int(np.median(im))
    src = Image.fromarray(im)
    out = src.transform((W, H), Image.AFFINE, (a, b, c, d, e, f), resample=Image.BILINEAR, fillcolor=fill)
    y = np.array(out, dtype=np.float32)
    if s < 1:   # Vorfilter gegen Aliasing: zuerst verkleinern mit Box/Lanczos
        sw, sh = max(1, int(round(im.shape[1] * s))), max(1, int(round(im.shape[0] * s)))
        small = src.resize((sw, sh), Image.LANCZOS)
        sx, sy = sw / im.shape[1], sh / im.shape[0]
        a2, c2 = 1 / 1.0, ex * sx - cx_fd
        out = small.transform((W, H), Image.AFFINE, (1, 0, ex * sx - cx_fd, 0, 1, ey * sy - cy_fd),
                              resample=Image.BILINEAR, fillcolor=fill)
        y = np.array(out, dtype=np.float32)
    if noise > 0:
        rng = rng or np.random.default_rng()
        y = y + rng.normal(0, noise, y.shape)
    y = np.clip(np.round(y), 0, 255).astype(np.uint8)
    f = lambda p: ((p[0] - ex) * s + cx_fd, (p[1] - ey) * s + cy_fd)
    return y, f(e_img_left), f(e_img_right)
