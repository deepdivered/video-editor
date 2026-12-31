#!/bin/sh
# A phone-sized Chromium (Playwright) for looking at the editor's pages. Usage: ./run.sh shot.mjs <address> <picture.png>
# Set up once, in a copy outside the repo: npm install && PLAYWRIGHT_BROWSERS_PATH=$PWD/browsers npx playwright install chromium
# System libraries it misses can be unpacked into ./libs. Undo: delete the folder.
D=$(cd "$(dirname "$0")" && pwd)
export PLAYWRIGHT_BROWSERS_PATH="$D/browsers"
[ -d "$D/libs" ] && LD_LIBRARY_PATH=$(find "$D/libs" -name '*.so*' -printf '%h\n' | sort -u | tr '\n' ':') && export LD_LIBRARY_PATH
cd "$D" && exec node "$@"
