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
      docs "dist/${NAME}/"
chmod +x "dist/${NAME}/run_offline.sh"

# Uses Python's zipfile module so the script needs no external zip binary.
rm -f "$OUT"
python3 -m zipfile -c "$OUT" "dist/${NAME}"
rm -rf "dist/${NAME}"

echo "built ${OUT}"
echo "압축을 풀고 run_offline.sh (Windows: run_offline.bat)를 실행하면 됩니다."
