#!/bin/sh
# Build a pure Python wheel from an sdist in a fresh output directory.
set -eu
out=${1:?provide a new output directory}
mkdir "$out"
export SOURCE_DATE_EPOCH=1704067200 TZ=UTC PYTHONHASHSEED=0
umask 022
py=$(command -v python)
uv build --python "$py" --build-constraints ci/build-constraints.txt --sdist --out-dir "$out" .
uv build --python "$py" --build-constraints ci/build-constraints.txt --wheel --out-dir "$out" "$out"/*.tar.gz
