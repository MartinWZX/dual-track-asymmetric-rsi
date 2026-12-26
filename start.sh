#!/usr/bin/env bash
# One-click launcher for Dual-Track Asymmetric RSI (FastAPI Control Plane + React Web Console).
# Supports local dev mode (default), Docker CPU mode (--docker), and Docker GPU mode (--docker-gpu).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

MODE="single"
OPEN_BROWSER="true"
SKIP_INIT="false"
REBUILD_UI="false"
API_HOST="${RSI_API_HOST:-localhost}"
API_PORT="${RSI_API_PORT:-8000}"
WEB_HOST="localhost"
WEB_PORT="5173"

usage() {
  cat <<'EOF'
Usage: ./start.sh [OPTIONS]

One-click launcher for Dual-Track Asymmetric RSI.

Modes:
  (default)           Start single-process bundled WebUI (FastAPI serves frontend/dist directly)
  --dev               Start dual-process dev mode (FastAPI + Vite HMR dev server)
  --single            Alias for default single-process bundled WebUI mode
  --docker            Start via Docker Compose (CPU, Nginx same-origin gateway) and open browser
  --docker-gpu        Start via Docker Compose with NVIDIA GPU overlay and open browser

Options:
  --api-port <PORT>   Backend API port in default/dev mode (default: 8000)
  --web-port <PORT>   Frontend port in --dev mode (default: 5173)
  --rebuild           Rebuild frontend/dist before launching in default mode
  --no-open           Do not automatically open the browser
  --skip-init         Deprecated no-op (all operations are performed in the WebUI)
  -h, --help          Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dev)
      MODE="local"
      shift
      ;;
    --single)
      MODE="single"
      shift
      ;;
    --rebuild)
      REBUILD_UI="true"
      shift
      ;;
    --docker)
      MODE="docker"
      shift
      ;;
    --docker-gpu)
      MODE="docker-gpu"
      shift
      ;;
    --no-open)
      OPEN_BROWSER="false"
      shift
      ;;
    --skip-init)
      SKIP_INIT="true"
      shift
      ;;
    --api-port)
      API_PORT="${2:?Missing value for --api-port}"
      shift 2
      ;;
    --web-port)
      WEB_PORT="${2:?Missing value for --web-port}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

# Load local .env if present (without overriding already-exported shell env vars)
load_dotenv() {
  local env_file="$1"
  [[ -f "$env_file" ]] || return 0
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
    if [[ "$line" =~ ^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
      local key="${BASH_REMATCH[1]}"
      local val="${BASH_REMATCH[2]}"
      # Strip matching surrounding quotes
      if [[ "$val" =~ ^\"(.*)\"$ ]]; then
        val="${BASH_REMATCH[1]}"
      elif [[ "$val" =~ ^\'(.*)\'$ ]]; then
        val="${BASH_REMATCH[1]}"
      fi
      if [[ -z "${!key+x}" || -z "${!key}" ]]; then
        export "$key=$val"
      fi
    fi
  done < "$env_file"
}

load_dotenv "$SCRIPT_DIR/.env"

# Re-apply defaults if still empty after .env load
API_HOST="${RSI_API_HOST:-$API_HOST}"
API_PORT="${RSI_API_PORT:-$API_PORT}"

generate_token() {
  if command -v python3 >/dev/null 2>&1; then
    python3 -c "import secrets; print(secrets.token_urlsafe(24))"
  elif command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 24
  else
    date +%s%N | sha256sum | cut -c1-32
  fi
}

if [[ "$MODE" == "docker" || "$MODE" == "docker-gpu" ]]; then
  if [[ -z "${RSI_API_TOKEN:-}" ]]; then
    RSI_API_TOKEN="$(generate_token)"
    export RSI_API_TOKEN
    TOKEN_SOURCE="auto-generated for this session"
  else
    export RSI_API_TOKEN
    TOKEN_SOURCE="from environment / .env"
  fi
fi

open_url() {
  local url="$1"
  if [[ "$OPEN_BROWSER" != "true" ]]; then
    return 0
  fi
  if command -v wslview >/dev/null 2>&1; then
    wslview "$url" >/dev/null 2>&1 &
  elif command -v xdg-open >/dev/null 2>&1 && [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    xdg-open "$url" >/dev/null 2>&1 &
  elif command -v open >/dev/null 2>&1; then
    open "$url" >/dev/null 2>&1 &
  else
    echo "[INFO] No GUI browser opener detected; please open manually: $url"
  fi
}

wait_for_http() {
  local url="$1"
  local label="$2"
  local max_wait="${3:-45}"
  local elapsed=0

  while (( elapsed < max_wait )); do
    if command -v curl >/dev/null 2>&1; then
      if curl -fsS --max-time 2 "$url" >/dev/null 2>&1; then
        return 0
      fi
    elif command -v python3 >/dev/null 2>&1; then
      if python3 -c "import urllib.request, sys; urllib.request.urlopen(sys.argv[1], timeout=2)" "$url" >/dev/null 2>&1; then
        return 0
      fi
    fi
    sleep 1
    elapsed=$((elapsed + 1))
  done

  echo "[ERROR] Timed out waiting for $label at $url (${max_wait}s)." >&2
  return 1
}

if [[ "$MODE" == "docker" || "$MODE" == "docker-gpu" ]]; then
  if ! command -v docker >/dev/null 2>&1; then
    echo "[ERROR] 'docker' is required for --$MODE mode." >&2
    exit 1
  fi

  DOCKER_WEB_PORT="${RSI_WEB_PORT:-8080}"
  WEB_URL="http://localhost:${DOCKER_WEB_PORT}"

  echo "============================================================"
  echo " Dual-Track Asymmetric RSI — Docker Compose Startup ($MODE)"
  echo "============================================================"

  if [[ "$MODE" == "docker-gpu" ]]; then
    docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
  else
    docker compose -f docker-compose.yml up -d --build
  fi

  echo "[INFO] Waiting for Web Console at $WEB_URL ..."
  wait_for_http "${WEB_URL}/api/v1/health" "Docker API gateway" 90
  wait_for_http "${WEB_URL}/" "Docker Web Console" 30

  echo ""
  echo "============================================================"
  echo " RSI Stack is Ready!"
  echo "   Web Console : $WEB_URL"
  echo "   API Token   : $RSI_API_TOKEN ($TOKEN_SOURCE)"
  echo "   Logs        : docker compose logs -f"
  echo "   Stop        : docker compose down"
  echo "============================================================"

  open_url "$WEB_URL"
  exit 0
fi

# ---------------------------------------------------------------------------
# Local Dev Mode (FastAPI Control Plane + Vite Web Console)
# ---------------------------------------------------------------------------
for bin in uv npm; do
  if ! command -v "$bin" >/dev/null 2>&1; then
    echo "[ERROR] '$bin' not found on PATH. Please install it first." >&2
    exit 1
  fi
done

if [[ ! -d "$SCRIPT_DIR/.venv" ]]; then
  echo "[INFO] .venv not found; installing Python dependencies via uv..."
  uv sync --frozen --no-extra gpu
fi

if [[ ! -d "$SCRIPT_DIR/frontend/node_modules" ]]; then
  echo "[INFO] frontend/node_modules not found; installing frontend dependencies via npm ci..."
  (cd "$SCRIPT_DIR/frontend" && npm ci)
fi

if [[ "$SKIP_INIT" != "true" ]]; then
  echo "[INFO] Web-Only mode active: verify manifests, ingest lineages, and run tracks inside the WebUI."
fi

if [[ "$MODE" == "single" ]]; then
  if [[ "$REBUILD_UI" == "true" || ! -f "$SCRIPT_DIR/frontend/dist/index.html" ]]; then
    echo "[INFO] Building React Web Console into frontend/dist ..."
    (cd "$SCRIPT_DIR/frontend" && npm run build)
  fi

  API_URL="http://${API_HOST}:${API_PORT}"
  echo "============================================================"
  echo " Dual-Track Asymmetric RSI — Single-Process Local WebUI"
  echo "   Web Console : $API_URL"
  echo "   API Health  : ${API_URL}/api/v1/health"
  echo "   Auth Mode   : Direct local access (no login required)"
  echo "   Press Ctrl+C to stop cleanly."
  echo "============================================================"

  if [[ "$OPEN_BROWSER" == "true" ]]; then
    exec uv run --frozen rsi serve --open-browser --host "$API_HOST" --port "$API_PORT"
  else
    exec uv run --frozen rsi serve --host "$API_HOST" --port "$API_PORT"
  fi
fi

API_PID=""
WEB_PID=""

cleanup() {
  local exit_code=$?
  trap - INT TERM EXIT
  echo ""
  echo "[INFO] Shutting down RSI services..."
  if [[ -n "$WEB_PID" ]] && kill -0 "$WEB_PID" 2>/dev/null; then
    kill -TERM -- "-$WEB_PID" 2>/dev/null || kill -TERM "$WEB_PID" 2>/dev/null || true
  fi
  if [[ -n "$API_PID" ]] && kill -0 "$API_PID" 2>/dev/null; then
    kill -TERM -- "-$API_PID" 2>/dev/null || kill -TERM "$API_PID" 2>/dev/null || true
  fi
  wait 2>/dev/null || true
  echo "[INFO] All services stopped."
  exit "$exit_code"
}
trap cleanup INT TERM EXIT

API_URL="http://${API_HOST}:${API_PORT}"
WEB_URL="http://${WEB_HOST}:${WEB_PORT}"

echo "============================================================"
echo " Dual-Track Asymmetric RSI — Local Full-Stack Startup"
echo "============================================================"
echo "[INFO] Starting FastAPI Control Plane on $API_URL ..."

export RSI_API_CORS_ORIGINS="${RSI_API_CORS_ORIGINS:-$WEB_URL}"
setsid uv run --frozen rsi serve --host "$API_HOST" --port "$API_PORT" &
API_PID=$!

wait_for_http "${API_URL}/api/v1/health" "FastAPI Control Plane" 45

echo "[INFO] Starting React Web Console on $WEB_URL ..."
(
  cd "$SCRIPT_DIR/frontend"
  VITE_DEV_PROXY_TARGET="$API_URL" exec setsid npm run dev -- --host "$WEB_HOST" --port "$WEB_PORT" --strictPort
) &
WEB_PID=$!

wait_for_http "${WEB_URL}/" "React Web Console" 45

echo ""
echo "============================================================"
echo " RSI Full-Stack is Running!"
echo "   Web Console : $WEB_URL"
echo "   API Health  : ${API_URL}/api/v1/health"
echo "   Auth Mode   : Direct local access (no login required)"
echo "   Press Ctrl+C to stop both services cleanly."
echo "============================================================"

open_url "$WEB_URL"

# Keep running until either child exits or user presses Ctrl+C
wait -n "$API_PID" "$WEB_PID"
