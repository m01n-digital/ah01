#!/bin/sh
# Installs ah01 from this checkout as an isolated command line tool.
#
#   ./install.sh              install with uv tool, else pipx, else a private venv
#   ./install.sh --editable   editable install (changes in this checkout take effect at once)
#   ./install.sh --force      install although a different command called ah01 already exists, or
#                             although the launcher of an earlier installation was changed
#
# The venv fallback uses $AH01_VENV (default ~/.local/share/ah01-venv) and links the command into
# $AH01_BIN (default ~/.local/bin).
# Afterwards: ah01 --init   and   ah01 --doctor
set -eu

here=$(cd "$(dirname "$0")" && pwd)
editable=""
force=""
for arg in "$@"; do
  case "$arg" in
    --editable) editable=1 ;;
    --force) force=1 ;;
    *) echo "install.sh: unknown option $arg" >&2; exit 2 ;;
  esac
done

# The real file behind a path, with every symlink followed. Fails on a dangling or looping link.
resolve() {
  path=$1
  hops=0
  while [ -L "$path" ]; do
    hops=$((hops + 1))
    [ "$hops" -le 40 ] || return 1
    link=$(readlink "$path") || return 1
    case "$link" in
      /*) path=$link ;;
      *) path=$(dirname "$path")/$link ;;
    esac
  done
  [ -e "$path" ] || return 1
  dir=$(cd -P "$(dirname "$path")" 2>/dev/null && pwd -P) || return 1
  printf '%s/%s\n' "$dir" "$(basename "$path")"
}

# SHA-256 of a file as hex digits, with whichever tool this system has. Prints nothing if none works.
sha256_hex() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" 2>/dev/null | sed 's/[[:space:]].*//'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" 2>/dev/null | sed 's/[[:space:]].*//'
  elif command -v openssl >/dev/null 2>&1; then
    openssl dgst -sha256 -r "$1" 2>/dev/null | sed 's/[[:space:]].*//'
  fi
}

# The hex digits of a SHA-256 that a RECORD file states in URL-safe base64 without padding.
record_hex() {
  padded=$(printf '%s=' "$1" | tr '_-' '/+')
  for decode in "base64 -d" "base64 -D" "openssl base64 -d -A"; do
    hex=$(printf '%s\n' "$padded" | $decode 2>/dev/null | od -An -tx1 | tr -d ' \n') || hex=""
    if [ "${#hex}" -eq 64 ]; then
      printf '%s\n' "$hex"
      return 0
    fi
  done
  return 1
}

# Sets $origin for the command $1:
#   ours     the unchanged ah01 command of an earlier installation of this package
#   changed  the launcher of such an installation, but the file was edited or exchanged afterwards
#   foreign  anything else
# "Ours" needs all of this: a launcher bin/ah01 inside a Python environment (uv tool, pipx or venv),
# package metadata there that names the distribution ah01 with the console script ah01 = ah01.cli:main,
# and a launcher file whose content still has the SHA-256 that the installer wrote into the RECORD of
# that package. Only files are read. The command is never run, and what it prints (for example a
# version line that starts with "ah01") proves nothing.
classify() {
  origin=foreign
  real=$(resolve "$1") || return 0
  [ -f "$real" ] || return 0
  [ "$(basename "$real")" = ah01 ] || return 0
  bindir=$(dirname "$real")
  [ "$(basename "$bindir")" = bin ] || return 0
  envdir=$(dirname "$bindir")
  [ -f "$envdir/pyvenv.cfg" ] || return 0
  for meta in "$envdir"/lib/python*/site-packages/ah01-*.dist-info; do
    [ -f "$meta/METADATA" ] && [ -f "$meta/entry_points.txt" ] || continue
    grep -q '^Name: ah01[[:space:]]*$' "$meta/METADATA" || continue
    grep -q '^ah01[[:space:]]*=[[:space:]]*ah01\.cli:main[[:space:]]*$' "$meta/entry_points.txt" || continue
    # From here on the environment is one of this package. Whether the launcher is still the file
    # that installation wrote is a separate question.
    origin=changed
    [ -f "$meta/RECORD" ] || continue
    stated=$(sed -n 's|^\.\./\.\./\.\./bin/ah01,sha256=\([A-Za-z0-9_-]\{43\}\),[0-9]*[[:space:]]*$|\1|p' "$meta/RECORD" | head -n 1)
    [ -n "$stated" ] || continue
    expected=$(record_hex "$stated") || continue
    actual=$(sha256_hex "$real")
    if [ -n "$actual" ] && [ "$actual" = "$expected" ]; then
      origin=ours
      return 0
    fi
  done
  return 0
}

# Where this installation puts the command.
if command -v uv >/dev/null 2>&1; then
  method=uv
  bin=$(uv tool dir --bin 2>/dev/null || true)
  [ -n "$bin" ] || bin="${UV_TOOL_BIN_DIR:-${XDG_BIN_HOME:-$HOME/.local/bin}}"
elif command -v pipx >/dev/null 2>&1; then
  method=pipx
  bin=$(pipx environment --value PIPX_BIN_DIR 2>/dev/null || true)
  [ -n "$bin" ] || bin="${PIPX_BIN_DIR:-$HOME/.local/bin}"
else
  method=venv
  bin="${AH01_BIN:-$HOME/.local/bin}"
fi
target="$bin/ah01"

# Never replace or shadow somebody else's `ah01`. Checked are the command found on PATH and the file
# at the place this installation writes to, which need not be on PATH.
on_path=$(command -v ah01 2>/dev/null || true)
ours=""
for candidate in "$on_path" "$target"; do
  [ -n "$candidate" ] || continue
  [ -e "$candidate" ] || [ -L "$candidate" ] || continue
  classify "$candidate"
  if [ "$origin" = ours ]; then
    ours=1
  elif [ -z "$force" ]; then
    if [ "$origin" = changed ]; then
      echo "install.sh: $candidate belongs to an earlier installation of this package, but its launcher file" >&2
      echo "$real is not the one that installation wrote (changed, exchanged, or not verifiable)." >&2
    else
      echo "install.sh: $candidate already exists and is not an earlier installation of this package." >&2
    fi
    echo "It was left untouched. Run ./install.sh --force to install anyway and replace $target." >&2
    exit 1
  fi
done
if [ -d "$target" ] && [ ! -L "$target" ]; then
  echo "install.sh: $target is a directory. Remove it or choose another place with AH01_BIN." >&2
  exit 1
fi
replace=""
[ -n "$ours$force" ] && replace="--force"

case "$method" in
  uv) uv tool install $replace ${editable:+--editable} "$here" ;;
  pipx) pipx install $replace ${editable:+--editable} "$here" ;;
  venv)
    python=""
    for candidate in python3 python3.15 python3.14 python3.13 python3.12 python3.11 python3.10; do
      if command -v "$candidate" >/dev/null 2>&1 &&
         "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
        python=$(command -v "$candidate")
        break
      fi
    done
    if [ -z "$python" ]; then
      echo "install.sh: no Python 3.10 or newer found (tried python3 and python3.10 to python3.15)." >&2
      exit 1
    fi
    venv="${AH01_VENV:-$HOME/.local/share/ah01-venv}"
    "$python" -m venv "$venv"
    "$venv/bin/python" -m pip install --quiet --upgrade ${editable:+--editable} "$here"
    mkdir -p "$bin"
    ln -sfn "$venv/bin/ah01" "$target"
    echo "ah01 installed in $venv, linked as $target"
    case ":$PATH:" in
      *":$bin:"*) ;;
      *) echo "Note: $bin is not on your PATH." ;;
    esac
    ;;
esac

echo "Next: ah01 --init   then   ah01 --doctor"
