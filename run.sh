#!/usr/bin/env bash
# Script rapido per avviare PlotterAI in locale su Linux / Raspberry Pi.
#
# Uso:
#   ./run.sh            -> Avvio All-in-One (FastAPI serve API + UI su http://localhost:8000)
#   ./run.sh --build    -> Ricompila il frontend Angular e avvia tutto su http://localhost:8000
#   ./run.sh --dev      -> Modalità sviluppo: backend (:8000) + Angular live-reload (:4200)
#   ./run.sh --port=8080

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="${PROJECT_ROOT}/backend"
FRONTEND_DIR="${PROJECT_ROOT}/frontend"
VENV_DIR="${BACKEND_DIR}/.venv"
DIST_INDEX="${FRONTEND_DIR}/dist/frontend/browser/index.html"

MODE="all-in-one"
FORCE_BUILD=false
PORT="8000"

for arg in "$@"; do
  case "$arg" in
    --dev) MODE="dev" ;;
    --build) FORCE_BUILD=true ;;
    --port=*) PORT="${arg#*=}" ;;
    -h|--help)
      sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "Argomento sconosciuto: $arg (usa --help)"
      exit 1
      ;;
  esac
done

ensure_backend() {
  if [ ! -x "${VENV_DIR}/bin/uvicorn" ]; then
    echo "[Backend] Creo virtualenv e installo dipendenze in backend/.venv..."
    python3 -m venv "${VENV_DIR}"
    "${VENV_DIR}/bin/pip" install --upgrade pip
    "${VENV_DIR}/bin/pip" install -r "${BACKEND_DIR}/requirements.txt"
  fi
}

ensure_frontend_deps() {
  if [ ! -d "${FRONTEND_DIR}/node_modules" ]; then
    echo "[Frontend] Installo dipendenze npm..."
    (cd "${FRONTEND_DIR}" && npm install)
  fi
}

ensure_frontend_build() {
  if [ "${FORCE_BUILD}" = true ] || [ ! -f "${DIST_INDEX}" ]; then
    ensure_frontend_deps
    echo "[Frontend] Compilo build Angular di produzione..."
    (cd "${FRONTEND_DIR}" && npm run build)
  fi
}

ensure_backend

if [ "${MODE}" = "dev" ]; then
  ensure_frontend_deps
  echo ""
  echo "=== PlotterAI — Modalità Sviluppo ==="
  echo "  Frontend (live-reload): http://localhost:4200"
  echo "  Backend  (API + docs) : http://localhost:${PORT}/docs"
  echo "  Premi Ctrl+C per fermare entrambi."
  echo ""

  (cd "${BACKEND_DIR}" && "${VENV_DIR}/bin/uvicorn" app.main:app --reload --host 0.0.0.0 --port "${PORT}" --timeout-keep-alive 30) &
  BACK_PID=$!

  cleanup() {
    echo ""
    echo "Arresto backend e frontend..."
    kill "${BACK_PID}" 2>/dev/null || true
    wait "${BACK_PID}" 2>/dev/null || true
  }
  trap cleanup EXIT INT TERM

  cd "${FRONTEND_DIR}"
  npm start
else
  ensure_frontend_build
  echo ""
  echo "=== PlotterAI — All-in-One ==="
  echo "  App Web  : http://localhost:${PORT}"
  echo "  API Docs : http://localhost:${PORT}/docs"
  echo "  Premi Ctrl+C per fermare."
  echo ""

  cd "${BACKEND_DIR}"
  exec "${VENV_DIR}/bin/uvicorn" app.main:app --reload --host 0.0.0.0 --port "${PORT}" --timeout-keep-alive 30
fi
