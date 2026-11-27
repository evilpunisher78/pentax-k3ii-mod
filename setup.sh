#!/usr/bin/env bash
# Richtet die Toolchain ein: Node/pfwtool, Python-Pakete (lokal unter build/),
# Ghidra + JDK. Getestet fuer Debian/Ubuntu (WSL2).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"

echo "== 1/5 Python: capstone (System) =="
pip install capstone --break-system-packages -q || pip install capstone -q

echo "== 2/5 Python: lokale Pakete unter build/ =="
# build/pylib   = Assembler (keystone), von apply_patch/build_all/cave-Buildern genutzt
# build/pytools = zig cc (C-Blobs), unicorn (ARM-Gegenprobe), numpy/scipy/pillow (Training, Auswertung),
#                 h5py/pyarrow/gdown (Datasets)
# Nutzung: PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_*.py
mkdir -p "$ROOT/build/pylib" "$ROOT/build/pytools"
[ -d "$ROOT/build/pylib/keystone" ] || \
  pip install -q --target "$ROOT/build/pylib" keystone-engine==0.9.2
[ -d "$ROOT/build/pytools/ziglang" ] || \
  pip install -q --target "$ROOT/build/pytools" \
    ziglang==0.17.1 unicorn==2.1.4 numpy scipy pillow h5py pyarrow gdown

echo "== 3/5 Node + pfwtool =="
if ! command -v node >/dev/null 2>&1; then
  echo "Node.js fehlt. Installiere z. B.: sudo apt-get install -y nodejs npm" >&2
fi
command -v pfwtool >/dev/null 2>&1 || npm install -g pfwtool

echo "== 4/5 JDK (fuer Ghidra) =="
# Ghidra 12.x braucht JDK >= 25; run_headless.sh/inspect.sh erwarten
# /usr/lib/jvm/java-25-openjdk-amd64 (sonst JAVA_HOME setzen).
if ! command -v java >/dev/null 2>&1; then
  echo "Kein Java gefunden. Installiere z. B.: sudo apt-get install -y openjdk-25-jdk" >&2
fi

echo "== 5/5 Ghidra =="
GHIDRA_DIR="${GHIDRA_DIR:-$HOME/ghidra}"
if [ ! -d "$GHIDRA_DIR" ]; then
  echo "Lade neueste Ghidra-Release von GitHub ..."
  API="https://api.github.com/repos/NationalSecurityAgency/ghidra/releases/latest"
  URL="$(curl -fsSL "$API" | grep -oE 'https://[^"]*_PUBLIC_[0-9]{8}\.zip' | head -1)"
  if [ -z "$URL" ]; then
    echo "Konnte Ghidra-URL nicht ermitteln. Manuell von" >&2
    echo "  https://github.com/NationalSecurityAgency/ghidra/releases laden." >&2
  else
    mkdir -p "$GHIDRA_DIR"
    TMPZ="$(mktemp --suffix=.zip)"
    curl -fsSL "$URL" -o "$TMPZ"
    unzip -q "$TMPZ" -d "$GHIDRA_DIR"
    rm -f "$TMPZ"
  fi
fi
GH="$(find "$GHIDRA_DIR" -maxdepth 1 -type d -name 'ghidra_*' | head -1 || true)"
echo ""
echo "Fertig. Fuer Ghidra-Headless setze:"
echo "  export GHIDRA_HOME=\"${GH:-$GHIDRA_DIR/ghidra_XX.Y_PUBLIC}\""
echo "Danach: tools/decrypt.sh firmware/fwdc230b.bin build/fwdc230b_dec.bin"
