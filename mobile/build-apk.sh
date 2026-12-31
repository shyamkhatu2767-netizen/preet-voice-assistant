#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d node_modules ]; then
  npm install
fi

if [ ! -d android ]; then
  npx cap add android
fi

npx cap sync android
cd android
chmod +x gradlew
./gradlew assembleDebug

echo ""
echo "[Preet APK Ready]: $(pwd)/app/build/outputs/apk/debug/app-debug.apk"
