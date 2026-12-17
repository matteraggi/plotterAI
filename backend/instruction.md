# Avvio Rapido Consigliato (Linux / Raspberry Pi / macOS)

Dalla **root del repository** (`plotterAI/`) usa lo script `./run.sh`:

- **Avvio All-in-One** (crea `backend/.venv` se manca, esegue `npm run build` del frontend se manca, e avvia tutto su `http://localhost:8000`):
  ```bash
  ./run.sh
  ```
- **Ricompila il frontend + avvia su `:8000`** (da usare dopo modifiche al codice Angular):
  ```bash
  ./run.sh --build
  ```
- **Modalità sviluppo con live-reload** (avvia backend `:8000` + `ng serve` `:4200` insieme; `Ctrl+C` li arresta entrambi):
  ```bash
  ./run.sh --dev
  ```

---

# Quando viene fatta la build del Frontend?

- Con `./run.sh`: in automatico la prima volta (se manca `frontend/dist/frontend/browser/index.html`) oppure on-demand con `./run.sh --build`.
- Con `./run.sh --dev`: non serve build su disco perché `ng serve` compila al volo in memoria su `:4200`.
- Sul Raspberry Pi in produzione: la esegue in automatico `./deploy/setup_pi.sh`.

---

# Avvio Manuale (senza `run.sh`)

### Linux / Raspberry Pi / macOS
```bash
# 1. Build frontend (almeno una volta per servire la UI da FastAPI su :8000)
cd frontend
npm install
npm run build

# 2. Backend
cd ../backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### Windows PowerShell
```powershell
# 1. Build frontend
cd frontend
npm install
npm run build

# 2. Backend
cd ..\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```