# ------------------------------------------------------------------
# HAXAGON Control Tower — one-command offline run (macOS / Linux)
# No cloud account, no Node.js, no build step.
# ------------------------------------------------------------------
set -eu

cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3}"
PORT="${PORT:-8000}"
HOST="${HOST:-127.0.0.1}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Python 3.10+가 필요합니다. https://www.python.org/downloads/ 에서 설치해 주세요." >&2
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "→ 가상환경을 만듭니다 (.venv)"
  "$PYTHON_BIN" -m venv .venv
fi

# shellcheck disable=SC1091
. .venv/bin/activate
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt

export HAXAGON_DB_PATH="${HAXAGON_DB_PATH:-$PWD/data/haxagon.db}"
mkdir -p "$(dirname "$HAXAGON_DB_PATH")"

URL="http://${HOST}:${PORT}"
echo ""
echo "  HAXAGON Control Tower"
echo "  ─────────────────────────────────────────────"
echo "  주소   : ${URL}"
echo "  데이터 : ${HAXAGON_DB_PATH}"
echo "  엔진   : 오프라인 (외부 API 없음)"
echo "  종료   : Ctrl+C"
echo ""

( sleep 2; (command -v open >/dev/null 2>&1 && open "$URL") || (command -v xdg-open >/dev/null 2>&1 && xdg-open "$URL") || true ) &

exec python -m uvicorn backend.main:app --host "$HOST" --port "$PORT"
