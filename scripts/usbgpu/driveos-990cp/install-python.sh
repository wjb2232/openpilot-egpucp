#!/usr/bin/env bash
# Rebuild the DriveOS AArch64 Python environment from the verified offline wheel set.
set -euo pipefail

if (( $# < 1 || $# > 3 )); then
  printf 'Usage: %s DEPS_DIR [INSTALL_PREFIX [OPENPILOT_DIR]]\n' "$0" >&2
  exit 2
fi

if [[ $(uname -m) != aarch64 ]]; then
  printf '%s\n' 'Run this installer on the AArch64 DriveOS target.' >&2
  exit 1
fi

deps=$(realpath -e -- "$1")
prefix=$(realpath -m -- "${2:-/applog/op_deps}")
repo=$(realpath -e -- "${3:-$(dirname -- "$0")/../../..}")
manifest="$deps/990cp-deps-v1.txt"
manifest_sha=7550d3161abd654165f2c4a2eafbdb58a4ae9242587de9635c2a9a7bad225608

printf '%s  %s\n' "$manifest_sha" "$manifest" | sha256sum --check --quiet
test -d "$repo/pydeps"
wheels=()
while read -r digest name _; do
  if [[ $name == py312.tgz ]]; then
    file="$deps/$name"
  else
    file="$deps/wheelhouse/$name"
    wheels+=("$file")
  fi
  printf '%s  %s\n' "$digest" "$file" | sha256sum --check --quiet
done < "$manifest"

mkdir -p -- "$prefix"
exec 9>"$prefix/.python-install.lock"
flock -n 9
for path in "$prefix/python" "$prefix/venv"; do
  if [[ -e $path || -L $path ]]; then
    printf 'Installation path already exists: %s\n' "$path" >&2
    exit 1
  fi
done

cleanup() {
  rm -rf -- "$prefix/python" "$prefix/venv"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

tar --extract --gzip --file "$deps/py312.tgz" --directory "$prefix" --no-same-owner
env -u PYTHONPATH -u PYTHONHOME "$prefix/python/bin/python3" -m venv "$prefix/venv"
python="$prefix/venv/bin/python3"
env -u PYTHONPATH -u PYTHONHOME PIP_CONFIG_FILE=/dev/null "$python" -m pip --isolated install \
  --disable-pip-version-check --no-index --no-compile "${wheels[@]}"
env -u PYTHONHOME PYTHONPATH="$repo/pydeps:$repo" "$python" -B - <<'PY'
import sys

import aiohttp, aiortc, av, capnp, casadi, cffi, msgpack, numpy, psutil, pylibsrtp, serial, usb1, zmq, zstandard
from acados.acados_template import AcadosOcpSolver

assert sys.version_info[:3] == (3, 12, 16), sys.version
print(f"Python {sys.version.split()[0]}, aiohttp {aiohttp.__version__}, aiortc {aiortc.__version__}, PyAV {av.__version__}")
PY

trap - EXIT
printf 'Verified offline Python environment: %s\n' "$prefix/venv"
