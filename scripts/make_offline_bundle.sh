#!/usr/bin/env bash
# Build a distributable offline bundle (zip) that runs with run_offline.sh/.bat.
set -eu
cd "$(dirname "$0")/.."

VERSION="${1:-1.0.0}"
NAME="haxagon-${VERSION}-offline"
OUT="dist/${NAME}.zip"
mkdir -p dist

rm -rf "dist/${NAME}"
mkdir -p "dist/${NAME}"
cp -R backend tests README.md requirements.txt requirements-dev.txt pytest.ini \
      Dockerfile docker-compose.yml .env.example run_offline.sh run_offline.bat \
      "dist/${NAME}/"
chmod +x "dist/${NAME}/run_offline.sh"

( cd dist && zip -qr "${NAME}.zip" "${NAME}" )
rm -rf "dist/${NAME}"

echo "built ${OUT}"
echo "사용자는 압축을 풀고 run_offline.sh (Windows: run_offline.bat)를 실행하면 됩니다."
