#!/bin/bash
# Build the GUI into socrtl/apps/api/static (committed, so `socbuilder serve` needs no Node).
# npm/cmd cannot run from a UNC path, so the sources are built from a local copy.
#
#   NODE_HOME=/path/to/node  WORK=/local/dir  bash gui/build.sh
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="${WORK:-${TMPDIR:-/tmp}/socbuilder-gui-build}"
NODE_HOME="${NODE_HOME:-}"
[ -n "$NODE_HOME" ] && export PATH="$NODE_HOME:$PATH"

mkdir -p "$WORK"
# sync sources, keep node_modules between builds
for f in package.json tsconfig.json vite.config.ts index.html; do cp "$HERE/$f" "$WORK/$f"; done
rm -rf "$WORK/src" && cp -r "$HERE/src" "$WORK/src"
cd "$WORK"
[ -d node_modules ] || npm install --no-audit --no-fund
export GUI_OUT_DIR="$WORK/dist"
npm run build
rm -rf "$HERE/../socrtl/apps/api/static"
cp -r "$WORK/dist" "$HERE/../socrtl/apps/api/static"
echo "built -> socrtl/apps/api/static"
