#!/usr/bin/env bash
# Script di setup All-in-One per Raspberry Pi (plotterpi.local)
# Uso:
#   chmod +x deploy/setup_pi.sh
#   ./deploy/setup_pi.sh              # installa venv, dipendenze e build frontend
#   ./deploy/setup_pi.sh --systemd    # installa e abilita anche il servizio al boot

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BACKEND_DIR="${PROJECT_ROOT}/backend"
FRONTEND_DIR="${PROJECT_ROOT}/frontend"
CURRENT_USER="$(whoami)"
INSTALL_SYSTEMD=false
PORT="${PLOTTER_PORT:-8000}"

for arg in "$@"; do
  case "$arg" in
    --systemd) INSTALL_SYSTEMD=true ;;
    --port=*) PORT="${arg#*=}" ;;
    *)
      echo "Argomento sconosciuto: $arg"
      echo "Uso: $0 [--systemd] [--port=8000]"
      exit 1
      ;;
  esac
done

echo "=== PlotterAI Setup Raspberry Pi ==="
echo "Project root : ${PROJECT_ROOT}"
echo "Utente       : ${CURRENT_USER}"
echo "Porta HTTP   : ${PORT}"

# 1. Virtualenv Python & Dipendenze Backend
echo ""
echo "[1/4] Configurazione Python virtualenv..."
if [ ! -d "${BACKEND_DIR}/.venv" ]; then
  # --system-site-packages permette di usare gpiozero/pigpio/lgpio di sistema su Raspberry Pi OS
  python3 -m venv --system-site-packages "${BACKEND_DIR}/.venv"
fi

"${BACKEND_DIR}/.venv/bin/pip" install --upgrade pip
"${BACKEND_DIR}/.venv/bin/pip" install -r "${BACKEND_DIR}/requirements.txt"

# 2. Build Frontend Angular (se npm è presente; altrimenti si può copiare dist/ dal PC)
echo ""
echo "[2/4] Build frontend Angular..."
if command -v npm >/dev/null 2>&1; then
  cd "${FRONTEND_DIR}"
  npm ci
  npm run build
  cd "${PROJECT_ROOT}"
else
  if [ -f "${FRONTEND_DIR}/dist/frontend/browser/index.html" ]; then
    echo "npm non trovato, ma la build frontend/dist/frontend/browser è già presente: OK."
  else
    echo "ATTENZIONE: npm non trovato sul Raspberry Pi."
    echo "Opzione A: installa Node.js sul Pi (es. curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash - && sudo apt install -y nodejs)"
    echo "Opzione B: esegui 'cd frontend && npm ci && npm run build' sul PC e copia frontend/dist/ sul Pi."
  fi
fi

# 3. Generazione QR Code stampabile
echo ""
echo "[3/4] Generazione etichetta QR Code..."
HOST_URL="http://$(hostname).local"
if [ "${PORT}" != "80" ]; then
  HOST_URL="${HOST_URL}:${PORT}"
fi
"${BACKEND_DIR}/.venv/bin/python" "${SCRIPT_DIR}/generate_qr.py" --url "${HOST_URL}" --output "${SCRIPT_DIR}/plotter_qr.html" || true

# 4. Installazione servizio systemd (opzionale)
echo ""
if [ "${INSTALL_SYSTEMD}" = true ]; then
  echo "[4/4] Installazione servizio systemd plotterai.service..."
  TMP_SERVICE="$(mktemp)"
  sed \
    -e "s|User=matteraggi|User=${CURRENT_USER}|g" \
    -e "s|Group=matteraggi|Group=${CURRENT_USER}|g" \
    -e "s|/home/matteraggi/plotterAI|${PROJECT_ROOT}|g" \
    -e "s|--port 8000|--port ${PORT}|g" \
    "${SCRIPT_DIR}/plotterai.service" > "${TMP_SERVICE}"

  if [ "${PORT}" -lt 1024 ]; then
    sed -i "s|# AmbientCapabilities=CAP_NET_BIND_SERVICE|AmbientCapabilities=CAP_NET_BIND_SERVICE|g" "${TMP_SERVICE}"
  fi

  sudo cp "${TMP_SERVICE}" /etc/systemd/system/plotterai.service
  rm -f "${TMP_SERVICE}"
  sudo systemctl daemon-reload
  sudo systemctl enable plotterai.service
  sudo systemctl restart plotterai.service
  echo "Servizio plotterai.service attivo! Stato:"
  sudo systemctl --no-pager status plotterai.service | head -n 12
else
  echo "[4/4] Servizio systemd saltato (riesegui con --systemd per abilitarlo al boot)."
fi

echo ""
echo "=== Setup completato! ==="
echo "Apri dal telefono o PC: ${HOST_URL}"
echo "Per avviare manualmente: cd ${BACKEND_DIR} && .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers 1"
