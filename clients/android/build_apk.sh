#!/bin/sh
# Build the FCP Android APK with buildozer.
#
#   pip install buildozer
#   ./build_apk.sh            # buildozer android debug deploy run
#
# The core fcp library is copied next to the app so the APK is self-contained
# (fcp_android.py also finds it via the repo root when run from a checkout).
set -e
cd "$(dirname "$0")"
rm -rf fcp
cp -r ../../fcp ./fcp
find fcp -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
buildozer "$@" android debug deploy run
