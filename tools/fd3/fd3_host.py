#!/usr/bin/env python3
"""
fd3_host.py — Host-Bindung (gcc + ctypes) fuer tools/fd3/eye_locate.c und eye_track.c.

Parameter-Strukturen werden aus dem C-Quelltext gelesen (alle Felder int32_t, Reihenfolge wie im typedef,
Defaults aus dem *_DEFAULTS-Makro) -> keine doppelt gepflegte Feldliste.
"""
import ctypes, re, subprocess, tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
_cache = {}


def c_struct(src, name, defaults_macro, defs=None):
    body = re.search(r"typedef struct \{([^{}]*)\}\s*" + name + ";", src).group(1)
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    fields = []
    for decl in body.split(";"):
        decl = decl.strip()
        if not decl:
            continue
        assert decl.startswith("int32_t"), decl
        fields += [f.strip() for f in decl[len("int32_t"):].split(",")]
    d = re.search(r"#define " + defaults_macro + r"\s*\{([^}]*)\}", src).group(1)
    def ev(v):
        v = re.sub(r"[A-Za-z_]\w*", lambda m: str((defs or {})[m.group(0)]), v.strip())
        assert re.fullmatch(r"[-+*() 0-9]+", v), v
        return int(eval(v))
    vals = [ev(v) for v in d.replace("\\", " ").split(",")]
    assert len(vals) == len(fields), (name, fields, vals)
    return fields, dict(zip(fields, vals))


class Lib:
    def __init__(self, model=None, extra_cflags=(), locate_src="eye_locate.c"):
        td = Path(tempfile.mkdtemp())
        so = td / "fd3.so"
        fl = list(extra_cflags)
        if model:
            fl.append(f'-DEM_MODEL="{Path(model).resolve()}"')
        if (HERE / "eye_track.c").exists():
            fl.append("-DFD3_TRACK")
        subprocess.check_call(["gcc", "-O2", "-std=c99", "-Wall", "-Wextra", "-shared", "-fPIC", *fl,
                               "-o", str(so), str(HERE / ("fd3_all.c" if locate_src == "eye_locate.c" else "fd3_all2.c"))])
        self.lib = ctypes.CDLL(str(so))
        src_l = (HERE / locate_src).read_text()
        self.el_fields, el_def = c_struct(src_l, "el_params", "EL_DEFAULTS", self._model_defs(model))
        self.el_default = el_def
        self.ELP = type("ELP", (ctypes.Structure,), {"_fields_": [(f, ctypes.c_int32) for f in self.el_fields]})
        src_f = (HERE / "eye_flank.c").read_text()
        self.ef_fields, self.ef_default = c_struct(src_f, "ef_params", "EF_DEFAULTS")
        self.EFP = type("EFP", (ctypes.Structure,), {"_fields_": [(f, ctypes.c_int32) for f in self.ef_fields]})
        self.has_track = hasattr(self.lib, "eye_track_step")
        if self.has_track:
            src_t = (HERE / "eye_track.c").read_text()
            self.et_fields, self.et_default = c_struct(src_t, "et_params", "ET_DEFAULTS", self._model_defs(model))
            self.ETP = type("ETP", (ctypes.Structure,), {"_fields_": [(f, ctypes.c_int32) for f in self.et_fields]})
            self.et_state_bytes = int(re.search(r"#define ET_STATE_BYTES\s+(\d+)", src_t).group(1))
        self.work = ctypes.create_string_buffer(4096)

    @staticmethod
    def _model_defs(model):
        src = Path(model or HERE / "eye_model.h").read_text()
        return {k: int(v) for k, v in re.findall(r"#define (EM_\w+) (-?\d+)", src)}

    def locate(self, img, box, params=None):
        """-> (status, [(x, y, r, conf)]*2) in kontinuierlichen Pixeln"""
        p = dict(self.el_default, **(params or {}))
        P = self.ELP(*[p[f] for f in self.el_fields])
        H, W = img.shape
        img = np.ascontiguousarray(img, np.uint8)
        fb = (ctypes.c_int32 * 4)(*[int(v) for v in box])
        out = (ctypes.c_int32 * 8)()
        st = self.lib.eye_locate(img.ctypes.data_as(ctypes.c_void_p), W, W, H, fb, out, ctypes.byref(P))
        return st, [(out[4 * k] / 16, out[4 * k + 1] / 16, out[4 * k + 2] / 16, out[4 * k + 3]) for k in range(2)]

    def locate_seed(self, img, box, seed, params=None):
        """eye_locate2.c: Start am Saat-Augenpaar seed ((x,y),(x,y)) in Pixeln (None -> wie locate)."""
        p = dict(self.el_default, **(params or {}))
        P = self.ELP(*[p[f] for f in self.el_fields])
        H, W = img.shape
        img = np.ascontiguousarray(img, np.uint8)
        fb = (ctypes.c_int32 * 4)(*[int(v) for v in box])
        out = (ctypes.c_int32 * 8)()
        sd = None
        if seed is not None:
            sd = (ctypes.c_int32 * 8)(*[v for e in seed for v in (int(round(e[0] * 16)), int(round(e[1] * 16)), 0, 255)])
        st = self.lib.eye_locate_seed(img.ctypes.data_as(ctypes.c_void_p), W, W, H, fb, sd, out, ctypes.byref(P))
        return st, [(out[4 * k] / 16, out[4 * k + 1] / 16, out[4 * k + 2] / 16, out[4 * k + 3]) for k in range(2)]

    def flank(self, img, box, params=None, dbg=False):
        p = dict(self.ef_default, **(params or {}))
        P = self.EFP(*[p[f] for f in self.ef_fields])
        H, W = img.shape
        img = np.ascontiguousarray(img, np.uint8)
        fb = (ctypes.c_int32 * 4)(*[int(v) for v in box])
        out = (ctypes.c_int32 * 8)()
        dbgb = (ctypes.c_int32 * 48)()
        st = self.lib.eye_flank(img.ctypes.data_as(ctypes.c_void_p), W, W, H, fb, out, self.work,
                                ctypes.byref(P), dbgb)
        return st, [(out[4 * k] / 16, out[4 * k + 1] / 16, out[4 * k + 2] / 16, out[4 * k + 3]) for k in range(2)]
