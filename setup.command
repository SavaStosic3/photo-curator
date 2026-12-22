#!/bin/bash
# Photo Curator setup for macOS and Linux.
# Mac: double-click this file. Linux (or if double-clicking is blocked): bash setup.command
cd "$(dirname "$0")" || exit 1
export HF_HUB_DISABLE_SYMLINKS_WARNING=1

say() { printf '  %s\n' "$*"; }
finish() {
  echo
  if [ -t 0 ]; then read -r -p "  Press Return to close this window. " _; fi
  exit "${1:-0}"
}

echo
say "Photo Curator setup"
say "-------------------"
say "Installs everything into the .venv folder here. Nothing else on your computer changes."
echo

OS="$(uname -s)"

# ---- find Python 3.10-3.14 ------------------------------------------------------
ok_python() {
  "$1" -c 'import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 14) else 1)' >/dev/null 2>&1
}
PY=""
VERSIONS="3.13 3.12 3.14 3.11 3.10"
# PyTorch for Intel Macs stopped at Python 3.12.
[ "$OS" = "Darwin" ] && [ "$(uname -m)" = "x86_64" ] && VERSIONS="3.12 3.11 3.10 3.13 3.14"
CANDIDATES=""
for v in $VERSIONS; do
  CANDIDATES="$CANDIDATES python$v /Library/Frameworks/Python.framework/Versions/$v/bin/python3"
  CANDIDATES="$CANDIDATES /opt/homebrew/bin/python$v /usr/local/bin/python$v"
done
for c in $CANDIDATES python3; do
  if command -v "$c" >/dev/null 2>&1 && ok_python "$c"; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  say "Python 3.10 to 3.14 was not found."
  if [ "$OS" = "Darwin" ]; then
    say "Install Python 3.13 (on an Intel Mac: 3.12) from https://www.python.org/downloads/macos/"
    say "(or, with Homebrew: brew install python@3.13), then run setup.command again."
  else
    say "Install Python with your package manager, for example:"
    say "  sudo apt install python3 python3-venv"
    say "then run setup.command again."
  fi
  finish 1
fi
say "Using $PY ($("$PY" -c 'import sys; print(sys.version.split()[0])'))"

# ---- virtual environment -----------------------------------------------------------
if [ ! -x .venv/bin/python ]; then
  "$PY" -m venv .venv
fi
if [ ! -x .venv/bin/python ]; then
  say "Could not create the .venv folder."
  [ "$OS" = "Linux" ] && say "On Debian or Ubuntu, install the venv module first: sudo apt install python3-venv"
  finish 1
fi
VPY=".venv/bin/python"
"$VPY" -m pip install --upgrade pip --quiet

pipfail() {
  say "Installing the packages failed. Check your internet connection and run setup.command again."
  finish 1
}

# ---- PyTorch: Apple GPU on Apple Silicon, CUDA on Linux with NVIDIA, else CPU ------------
MACHINE="$("$VPY" -c 'import platform; print(platform.machine())')"
CONS=""
echo
if [ "$OS" = "Darwin" ] && [ "$MACHINE" = "arm64" ]; then
  say "Apple Silicon Mac: installing PyTorch with Apple GPU support (about 500 MB)..."
  "$VPY" -m pip install --upgrade torch torchvision || pipfail
elif [ "$OS" = "Darwin" ]; then
  if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ]; then
    say "This Python is the Intel version running under Rosetta, so the Apple GPU can't be used."
    say "For much faster analysis, install the macOS installer from python.org (it supports"
    say "Apple Silicon), delete the .venv folder here, and run setup.command again."
  else
    say "Intel Mac: the image model runs on the processor (slower, but it works)."
  fi
  if ! "$VPY" -c 'import sys; sys.exit(0 if sys.version_info[:2] <= (3, 12) else 1)'; then
    say "Intel Macs need Python 3.12 or older (PyTorch stopped making Intel Mac builds)."
    say "Install Python 3.12, delete the .venv folder here, and run setup.command again."
    finish 1
  fi
  # The last PyTorch release for Intel Macs is 2.2, which needs these older companions.
  CONS=".venv/constraints.txt"
  printf '%s\n' "torch==2.2.2" "torchvision==0.17.2" "numpy<2" \
    "opencv-python-headless<4.12" "open_clip_torch<3" > "$CONS"
  "$VPY" -m pip install --upgrade torch torchvision -c "$CONS" || pipfail
elif command -v nvidia-smi >/dev/null 2>&1; then
  say "NVIDIA graphics card found. Installing PyTorch with CUDA (about 3 GB, takes a while)..."
  "$VPY" -m pip install --upgrade torch torchvision || pipfail
else
  say "No NVIDIA graphics card found, so the image model will run on the processor."
  say "That works fine, just slower. Installing PyTorch (about 300 MB)..."
  "$VPY" -m pip install --upgrade torch torchvision --index-url https://download.pytorch.org/whl/cpu || pipfail
fi
"$VPY" tools/check_gpu.py

# ---- the rest ------------------------------------------------------------------------
echo
say "Installing the other parts..."
if [ -n "$CONS" ]; then
  "$VPY" -m pip install -r requirements.txt -c "$CONS" || pipfail
else
  "$VPY" -m pip install -r requirements.txt || pipfail
fi
"$VPY" -m pip install reverse_geocoder --quiet ${CONS:+-c "$CONS"} \
  || say "Could not install reverse_geocoder: place names and travel folders won't work. Run setup.command again later."
"$VPY" -m pip install rawpy --quiet ${CONS:+-c "$CONS"} \
  || say "Could not install rawpy: RAW files without a JPEG copy will be skipped."

echo
say "Downloading the image models (about 1.7 GB, once)..."
"$VPY" -c "import open_clip; open_clip.create_model_and_transforms('ViT-L-14', pretrained='openai', force_quick_gelu=True); from photocurator import ai; ai._aesthetic_weights(); print('  Models ready.')" \
  || say "The download didn't finish. Photo Curator will try again the first time it runs."

chmod +x start.command setup.command 2>/dev/null
echo
if [ "$OS" = "Darwin" ]; then
  say "All set. Double-click start.command to open Photo Curator."
  say "Tip: drag start.command into the right side of your Dock to keep it handy."
else
  say "All set. Run ./start.command (or: bash start.command) to open Photo Curator."
fi
finish 0
