#!/usr/bin/env python3
"""
installer.py - builds a ready-to-flash K-3 II Mod image from your own official firmware files.

  python3 tools/installer.py                      window (tkinter)
  python3 tools/installer.py --cli --k3 fwdc230b.bin --k1 fwdc228b.bin --out DIR [--release 2.46]

Needs only Python 3.8+ (standard library). Steps:
  1. check both firmware files by sha256 (K-3 II 1.12, K-1 2.51)
  2. decrypt the K-3 II image (tools/pfw_decrypt.py) and unpack the K-1 image (tools/k1_decompress.py),
     both GPL-2.0 programs, run as separate processes
  3. apply the patches of the chosen release (tools/apply_patch.py)
  4. write the images only if their sha256 equals the pinned value of the image tested on a real body
Output: <out>/K3II-Mod-<ver>/fwdc230b.bin, original_1.12/fwdc230b.bin (your official file, unchanged, to flash
        back), MODCFG.INI, README.txt
"""
import argparse
import hashlib
import shutil
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

K3_ENC_SHA = "a33485f351019960192891ef69ddc5d4904ef9e298671d9d9955679e4c901a9a"   # fwdc230b.bin, K-3 II 1.12
K3_DEC_SHA = "1b87bf35b290e4b4e8910beb4055c34f97504b65e249ad65e5ccc0402bd14cfc"
K1_ENC_SHA = "a681fbff2ebe3d96b13b6e04a982b4bd93e043a7329d3ab607a5f62d3530674a"   # fwdc228b.bin, K-1 2.51
K1_DEC_SHA = "24fdfd147fda7a85ebb8b10d4d78326ca092ee3e233cfd7b72354f0d95fa8763"
K3_DEC = ROOT / "build/fwdc230b_dec.bin"      # fixed paths, apply_patch.py reads the Ricoh data from here
K1_DEC = ROOT / "build/k1/k1_dec.bin"

# shown version -> stage id in tools/build_all.py
RELEASES = {"2.46": "246"}                 # 2.46 = 2.30 with English menus
DEFAULT_RELEASE = "2.46"

WARNING = ("Flashing modified firmware can permanently brick your camera. There is no official recovery.\n"
           "This is an unofficial, experimental modification without any warranty. Use at your own risk.\n"
           "Battery fully charged, never interrupt the update, keep the official firmware 1.12 at hand to flash back.")


class BuildError(Exception):
    pass


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, log):
    r = subprocess.run([sys.executable, "-I"] + [str(c) for c in cmd], capture_output=True, text=True, cwd=ROOT)
    if r.returncode != 0:
        raise BuildError(f"{Path(cmd[0]).name} failed (rc={r.returncode}):\n{(r.stderr or r.stdout).strip()}")
    return r.stdout


def stage_table():
    import build_all          # stage table (patch lists + pinned sha256); main() is not run on import
    return build_all.STAGES


def prepare_inputs(k3, k1, log):
    for p in (k3, k1):
        if not p.is_file():
            raise BuildError(f"File not found: {p}")
    log("Checking K-3 II firmware ...")
    if sha256_file(k3) != K3_ENC_SHA:
        raise BuildError(f"{k3} is not the official K-3 II firmware 1.12 (fwdc230b.bin), sha256 does not match.")
    log("Checking K-1 firmware ...")
    if sha256_file(k1) != K1_ENC_SHA:
        raise BuildError(f"{k1} is not the official K-1 firmware 2.51 (fwdc228b.bin), sha256 does not match.")
    K1_DEC.parent.mkdir(parents=True, exist_ok=True)
    if not (K3_DEC.exists() and sha256_file(K3_DEC) == K3_DEC_SHA):
        log("Decrypting K-3 II firmware ...")
        run([ROOT / "tools/pfw_decrypt.py", k3, K3_DEC], log)
        if sha256_file(K3_DEC) != K3_DEC_SHA:
            raise BuildError("Decrypted K-3 II image has an unexpected sha256.")
    if not (K1_DEC.exists() and sha256_file(K1_DEC) == K1_DEC_SHA):
        log("Unpacking K-1 firmware ...")
        run([ROOT / "tools/k1_decompress.py", k1, K1_DEC, "6000"], log)
        if sha256_file(K1_DEC) != K1_DEC_SHA:
            raise BuildError("Unpacked K-1 image has an unexpected sha256.")


def build_stage(sid, k3, log):
    folder, _, plist, exp = stage_table()[sid]
    tag = f"inst{sid}"
    enc = ROOT / f"build/fwdc230b_{tag}_enc.bin"
    dec = ROOT / f"build/fwdc230b_dec_{tag}.bin"
    log(f"Building {folder} ...")
    try:
        run([ROOT / "tools/apply_patch.py", "--enc", k3, "--dec", K3_DEC, "--patches", plist, "--tag", tag], log)
        h = sha256_file(enc)
        if h != exp:
            raise BuildError(f"{folder}: sha256 {h[:16]}... differs from the tested image {exp[:16]}... - not written.")
        log(f"  sha256 {h[:16]}... matches the image tested on a real body")
        return enc.read_bytes()
    finally:
        dec.unlink(missing_ok=True)
        enc.unlink(missing_ok=True)


def readme_text(ver):
    return f"""K-3 II Mod {ver}
=================

{WARNING}

Install
  1. Copy fwdc230b.bin from this folder to the root of the SD card in slot 1.
  2. Optional: copy MODCFG.INI to the root of the SD card in slot 2 (values for Auto ISO, lens profiles, metering).
  3. Camera: MENU -> Setup -> Firmware Update. Do not switch off or open the battery door.
  4. MENU -> Firmware Info must show "Ver:{ver}". The mod switches are on menu page C5.

Roll back
  Flash original_1.12/fwdc230b.bin (the official firmware 1.12) the same way. The updater also accepts a
  lower version number, so this returns the camera to stock. Your settings are kept.

Do not share these images: they contain Ricoh firmware.
"""


def install(k3, k1, out, ver, log):
    if ver not in RELEASES:
        raise BuildError(f"unknown release {ver}, available: {', '.join(RELEASES)}")
    sid = RELEASES[ver]
    k3, k1, out = (Path(p).expanduser().resolve() for p in (k3, k1, out))   # subprocesses run in ROOT
    prepare_inputs(k3, k1, log)
    img = build_stage(sid, k3, log)
    dst = out / f"K3II-Mod-{ver}"
    (dst / "original_1.12").mkdir(parents=True, exist_ok=True)
    (dst / "fwdc230b.bin").write_bytes(img)
    shutil.copyfile(k3, dst / "original_1.12" / "fwdc230b.bin")   # sha256-checked official file = way back
    ini = dst / "MODCFG.INI"
    if ini.exists():
        log("MODCFG.INI already there, kept.")
    else:
        shutil.copyfile(ROOT / "sdcard/MODCFG.INI", ini)
    (dst / "README.txt").write_text(readme_text(ver), encoding="utf-8")
    log(f"Done: {dst}")
    return dst


def cli(a):
    if not a.k3 or not a.k1 or not a.out:
        sys.exit("--cli needs --k3, --k1 and --out")
    print(WARNING + "\n")
    try:
        install(a.k3, a.k1, a.out, a.release, print)
    except BuildError as e:
        sys.exit(f"ERROR: {e}")


def gui():
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError:
        sys.exit("tkinter is not available. Install it (e.g. 'sudo apt install python3-tk') or use --cli.")

    root = tk.Tk()
    root.title("K-3 II Mod Installer")
    root.minsize(640, 460)
    frm = ttk.Frame(root, padding=12)
    frm.pack(fill="both", expand=True)
    frm.columnconfigure(1, weight=1)

    k3v, k1v, outv = tk.StringVar(), tk.StringVar(), tk.StringVar()
    relv, okv = tk.StringVar(value=DEFAULT_RELEASE), tk.BooleanVar()

    def pick_file(var, title):
        p = filedialog.askopenfilename(title=title, filetypes=[("Firmware", "*.bin"), ("All files", "*")])
        if p:
            var.set(p)

    def pick_dir():
        p = filedialog.askdirectory(title="Save the built firmware to")
        if p:
            outv.set(p)

    rows = [("K-3 II firmware 1.12 (fwdc230b.bin)", k3v, lambda: pick_file(k3v, "K-3 II firmware 1.12")),
            ("K-1 firmware 2.51 (fwdc228b.bin)", k1v, lambda: pick_file(k1v, "K-1 firmware 2.51")),
            ("Save to folder", outv, pick_dir)]
    for r, (label, var, cmd) in enumerate(rows):
        ttk.Label(frm, text=label).grid(row=r, column=0, sticky="w", pady=3)
        ttk.Entry(frm, textvariable=var).grid(row=r, column=1, sticky="ew", padx=6)
        ttk.Button(frm, text="Browse ...", command=cmd).grid(row=r, column=2)
    ttk.Label(frm, text="Version").grid(row=3, column=0, sticky="w", pady=3)
    ttk.Combobox(frm, textvariable=relv, values=list(RELEASES), state="readonly", width=8).grid(
        row=3, column=1, sticky="w", padx=6)
    ttk.Label(frm, text=WARNING, foreground="#a00000", wraplength=600, justify="left").grid(
        row=4, column=0, columnspan=3, sticky="w", pady=(10, 4))
    ttk.Checkbutton(frm, text="I understand the risk", variable=okv).grid(row=5, column=0, columnspan=3, sticky="w")
    btn = ttk.Button(frm, text="Build")
    btn.grid(row=6, column=0, columnspan=3, pady=8)
    logw = tk.Text(frm, height=12, state="disabled")
    logw.grid(row=7, column=0, columnspan=3, sticky="nsew")
    frm.rowconfigure(7, weight=1)

    def log(msg):
        def add():
            logw.configure(state="normal")
            logw.insert("end", msg + "\n")
            logw.see("end")
            logw.configure(state="disabled")
        root.after(0, add)

    def done(dst, err):
        btn.configure(state="normal")
        if err:
            messagebox.showerror("Build failed", err)
        else:
            messagebox.showinfo("Done", f"Firmware written to\n{dst}\n\nSee README.txt there before flashing.")

    def work(k3, k1, out, ver):
        try:
            dst = install(k3, k1, out, ver, log)
            root.after(0, done, dst, None)
        except BuildError as e:
            log(f"ERROR: {e}")
            root.after(0, done, None, str(e))
        except Exception as e:      # unexpected: show it instead of dying silently in the thread
            log(f"ERROR: {e!r}")
            root.after(0, done, None, repr(e))

    def start():
        if not okv.get():
            messagebox.showwarning("Risk", "Please confirm that you understand the risk.")
            return
        k3, k1, out = k3v.get().strip(), k1v.get().strip(), outv.get().strip()
        if not (k3 and k1 and out):
            messagebox.showwarning("Missing input", "Select both firmware files and the target folder.")
            return
        btn.configure(state="disabled")
        threading.Thread(target=work, args=(k3, k1, out, relv.get()), daemon=True).start()

    btn.configure(command=start)
    root.mainloop()


def main():
    ap = argparse.ArgumentParser(description="Build a K-3 II Mod firmware image from your own official firmware.")
    ap.add_argument("--cli", action="store_true", help="no window")
    ap.add_argument("--k3", help="K-3 II firmware 1.12 (fwdc230b.bin)")
    ap.add_argument("--k1", help="K-1 firmware 2.51 (fwdc228b.bin)")
    ap.add_argument("--out", help="target folder")
    ap.add_argument("--release", default=DEFAULT_RELEASE, choices=list(RELEASES))
    a = ap.parse_args()
    cli(a) if a.cli else gui()


if __name__ == "__main__":
    main()
