#!/usr/bin/env bash
# Script rapido per avviare PlotterAI in locale (Linux / Raspberry Pi / Windows Git Bash).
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

IS_WINDOWS=false
case "$(uname -s 2>/dev/null || echo "")" in
  MINGW*|MSYS*|CYGWIN*) IS_WINDOWS=true ;;
esac

if [ "${IS_WINDOWS}" = true ]; then
  VENV_BIN="${VENV_DIR}/Scripts"
  PYTHON_BIN="${VENV_BIN}/python.exe"
  PIP_BIN="${VENV_BIN}/pip.exe"
  UVICORN_BIN="${VENV_BIN}/uvicorn.exe"
else
  VENV_BIN="${VENV_DIR}/bin"
  PYTHON_BIN="${VENV_BIN}/python"
  PIP_BIN="${VENV_BIN}/pip"
  UVICORN_BIN="${VENV_BIN}/uvicorn"
fi

find_system_python() {
  if command -v python3 >/dev/null 2>&1 && python3 -c "import sys" >/dev/null 2>&1; then
    echo "python3"
  elif command -v python >/dev/null 2>&1 && python -c "import sys" >/dev/null 2>&1; then
    echo "python"
  else
    echo "Errore: Python 3 non trovato nel PATH." >&2
    exit 1
  fi
}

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
  if [ ! -f "${UVICORN_BIN}" ]; then
    echo "[Backend] Creo virtualenv e installo dipendenze in backend/.venv..."
    SYS_PYTHON="$(find_system_python)"
    "${SYS_PYTHON}" -m venv "${VENV_DIR}"
    "${PYTHON_BIN}" -m pip install --upgrade pip
    "${PIP_BIN}" install -r "${BACKEND_DIR}/requirements.txt"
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

  (cd "${BACKEND_DIR}" && "${UVICORN_BIN}" app.main:app --reload --host 0.0.0.0 --port "${PORT}" --timeout-keep-alive 30) &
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
  exec "${UVICORN_BIN}" app.main:app --reload --host 0.0.0.0 --port "${PORT}" --timeout-keep-alive 30
fi
