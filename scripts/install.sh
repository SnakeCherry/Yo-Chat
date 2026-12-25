#!/bin/sh
# From a fresh clone to a working YoChat.app in one command.
#
#   scripts/install.sh            standalone Yo Chat with local speech and routing (Apple silicon)
#   scripts/install.sh --debug    faster debug build of the app
#   scripts/install.sh --brain    only the Python brain (no Swift build)
#   scripts/install.sh --open     open YoChat.app when done
#
# Needs macOS 14+, Apple silicon, Swift 6 Command Line Tools and uv.
# Downloads the models into local/ and installs Python dependencies in
# .venv inside this folder. Writes one small file that tells the app where
# its brain lives: ~/Library/Application Support/Freefall/brain.json.
# Nothing is installed system-wide and no key is asked for here.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

APP_BUILD=1
STANDALONE=1
OPEN=0
for arg in "$@"; do
  case "$arg" in
    --debug) STANDALONE=0; FREEFALL_CONFIG=debug; export FREEFALL_CONFIG ;;
    --brain) APP_BUILD=0; STANDALONE=0 ;;
    --open) OPEN=1 ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg (see --help)"; exit 2 ;;
  esac
done

step() { printf '\n==> %s\n' "$1"; }
fail() { printf '\nerror: %s\n' "$1" >&2; exit 1; }
START=$(date +%s)

[ "$(uname -s)" = Darwin ] || fail "Freefall runs on macOS only."
MACOS_MAJOR=$(sw_vers -productVersion | cut -d. -f1)
[ "$MACOS_MAJOR" -ge 14 ] || fail "Freefall needs macOS 14 or newer (this Mac has $(sw_vers -productVersion))."

# ---------------------------------------------------------------- Python brain
step "Python brain (.venv)"
VENV="$ROOT/.venv"
UV="$(command -v uv || true)"
if [ "$STANDALONE" = 1 ]; then
  [ "$(uname -m)" = arm64 ] || fail "Yo Chat requires Apple silicon."
  [ -n "$UV" ] || UV="$HOME/.local/bin/uv"
  [ -x "$UV" ] || fail "Install uv from https://docs.astral.sh/uv/ and retry."
  if [ ! -x "$VENV/bin/python" ]; then
    "$UV" venv --python 3.13 "$VENV"
  fi
  "$VENV/bin/python" -c 'import sys; sys.exit(sys.version_info[:2] not in ((3,12), (3,13)))' || fail "Use Python 3.12 or 3.13 in .venv."
fi
pick_python() {
  for name in python3.13 python3.12 python3.11 python3; do
    p="$(command -v "$name" || true)"
    [ -n "$p" ] || continue
    if "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      echo "$p"; return 0
    fi
  done
  return 1
}
if [ ! -x "$VENV/bin/python" ] || ! "$VENV/bin/python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
  rm -rf "$VENV"
  if [ -n "$UV" ]; then
    # On-device speech has no wheels for 3.14 yet: prefer 3.12 or 3.13 if one is here.
    "$UV" venv --quiet --no-python-downloads --python ">=3.12,<3.14" "$VENV" 2>/dev/null \
      || "$UV" venv --quiet --python ">=3.11" "$VENV"
  else
    PY="$(pick_python)" || fail "Python 3.11 or newer is missing. Install uv (https://docs.astral.sh/uv/) or Python from python.org or Homebrew (brew install python)."
    "$PY" -m venv "$VENV"
  fi
fi
echo "    $("$VENV/bin/python" --version) at $VENV"
# On-device speech (the local-stt extra, pinned in pyproject.toml) is installed
# here when this Python has its wheels (3.12 or 3.13). Nothing installs Python
# packages later: Settings > Voice only downloads the model files.
TARGET="$ROOT"
if "$VENV/bin/python" -c 'import sys; sys.exit(0 if (3, 12) <= sys.version_info[:2] < (3, 14) else 1)' 2>/dev/null; then
  TARGET="$ROOT[local-stt]"
fi
if [ -n "$UV" ]; then
  "$UV" pip install --quiet --python "$VENV/bin/python" -e "$TARGET"
else
  "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check -e "$TARGET"
fi
"$VENV/bin/python" -m freefall.cli --version >/dev/null || fail "the brain did not import; see the pip output above"
echo "    brain installed (pinned dependencies)"

# ---------------------------------------------------------------- Swift app
if [ "$APP_BUILD" = 1 ]; then
  step "YoChat.app (Swift)"
  command -v swift >/dev/null 2>&1 || fail "Swift is missing. Install the Command Line Tools: xcode-select --install"
  SWIFT_VERSION=$(swift --version 2>/dev/null | sed -n 's/.*Swift version \([0-9]*\)\..*/\1/p' | head -1)
  [ "${SWIFT_VERSION:-0}" -ge 6 ] || fail "Swift 6 or newer is needed (found: $(swift --version 2>&1 | head -1)). Update the Command Line Tools."
  if [ "$STANDALONE" = 1 ]; then
    if [ ! -e "$ROOT/local/config/settings.json" ]; then
      mkdir -p "$ROOT/local"
      touch "$ROOT/local/spark-disabled"
    fi
    "$ROOT/scripts/assistant" setup
    "$ROOT/scripts/assistant-build"
  else
    "$ROOT/app/scripts/bundle.sh"
  fi
fi

# Tell the app where its brain is. Paths only, never keys.
SUPPORT="$HOME/Library/Application Support/Freefall"
mkdir -p "$SUPPORT"
"$VENV/bin/python" -c 'import json, sys; json.dump({"python": sys.argv[1], "root": sys.argv[2]}, open(sys.argv[3], "w"), indent=2)' \
  "$VENV/bin/python" "$ROOT" "$SUPPORT/brain.json"
echo "    recorded in $SUPPORT/brain.json"

# ---------------------------------------------------------------- done
END=$(date +%s)
step "Ready in $((END - START)) s"
if [ "$APP_BUILD" = 1 ]; then
  APP="$ROOT/app/build/YoChat.app"
  if [ "$STANDALONE" = 1 ]; then APP="$ROOT/local/YoChat.app"; fi
  printf '    open "%s"\n' "$APP"
fi
echo "    make doctor                     check permissions and keys, with fixes in plain words"
echo "    make brain                      run the brain by hand (for the CLI or another client)"
if [ "$OPEN" = 1 ] && [ "$APP_BUILD" = 1 ]; then
  open "$APP"
fi
