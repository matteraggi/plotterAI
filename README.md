# PlotterAI

Web app all-in-one per **generare disegni tramite AI, vettorializzarli per un pen plotter A4 (210 × 297 mm), simulare il G-Code e pilotare direttamente i motori da Raspberry Pi** — accessibile da PC o smartphone (anche tramite QR code incollato sul plotter).

---

## Architettura

- **Backend (`backend/`)**: Python + FastAPI.
  - Generazione immagini AI multi-provider (Google Imagen 3, FAL.ai FLUX.1 Schnell, OpenAI, Novita AI).
  - Pipeline immagine → SVG → G-Code (OpenCV, `scikit-image`, `networkx`, vettorializzazione ibrida centerline + spirali + tratteggio a serpentina 45°, ottimizzazione Nearest Neighbor).
  - Motore CNC (`PlotterController`): Bresenham 2D, rampe trapezoidali, gestione asse Z flottante (SG90), soft-limits A4, homing manuale `(0, 0)`, Pausa/Riprendi/Stop di emergenza e fallback automatico in **modalità Dry-Run** quando non gira su Raspberry Pi.
  - Serve direttamente anche la build di produzione Angular sulla stessa porta.
- **Frontend (`frontend/`)**: Angular 21 (Signals + Tailwind CSS v4).
  - Chat generativa, Composer A4 con calibrazione penna/tracciato, Simulatore visivo G-Code con avvio stampa live, e pannello mobile-friendly **Controllo & Calibrazione Plotter** (Jog D-Pad, Imposta Origine, test angoli servo SG90, microstepping e inversione assi).

---

## Mappatura Pin GPIO (Raspberry Pi — BCM / `gpiozero`)

| Funzione | Pin BCM | Note |
| :--- | :---: | :--- |
| `STEP_X` | 17 | Stepper NEMA 17 asse X (GT2 20T) |
| `DIR_X` | 27 | Direzione asse X |
| `ENA_X` | 22 | Attivo basso (`.off()` abilita, `.on()` disabilita) |
| `STEP_Y` | 23 | Stepper NEMA 17 asse Y (belt on gantry a Ω) |
| `DIR_Y` | 24 | Direzione asse Y |
| `ENA_Y` | 25 | Attivo basso (`.off()` abilita, `.on()` disabilita) |
| `SERVO_Z` | 19 | Segnale PWM SG90 (Pin fisico 35) — discesa a gravità |

Tutti i pin, il microstepping (`steps_per_mm = 200 × microstepping / 40`), l'inversione degli assi e gli angoli del servo sono modificabili sia dalla UI sia in `backend/plotter_config.json`.

---

## Configurazione chiavi AI (`backend/.env`)

Crea `backend/.env` con almeno una chiave API:

```env
IMAGE_PROVIDER=google
GEMINI_API_KEY=...
OPENAI_API_KEY=...
FAL_KEY=...
NOVITA_API_KEY=...
```

*(Opzionale: `PLOTTER_SIMULATE=true` forza la modalità Dry-Run anche sul Raspberry Pi).*

---

## Sviluppo locale su PC (Dry-Run automatico)

1. **Backend**:
   ```bash
   cd backend
   python3 -m venv .venv
   source .venv/bin/activate   # su Windows: .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   uvicorn app.main:app --reload --port 8000
   ```
2. **Frontend** (con proxy automatico verso `:8000`):
   ```bash
   cd frontend
   npm install
   npm start
   ```
   Apri `http://localhost:4200`. Fuori dal Raspberry Pi il controller attiva automaticamente il driver simulato (`Dry-Run`).

3. **Test automatici del motore plotter**:
   ```bash
   python3 -m unittest discover -s backend/tests -v
   ```

---

## Deploy All-in-One su Raspberry Pi (`plotterpi.local`)

1. Clona il repo sul Raspberry Pi e prepara `backend/.env`.
2. Esegui lo script di setup (installa `.venv`, dipendenze, build Angular, genera il QR code e opzionalmente abilita `systemd` all'avvio):
   ```bash
   chmod +x deploy/setup_pi.sh
   ./deploy/setup_pi.sh --systemd
   ```
   *(Vuoi l'URL pulito `http://plotterpi.local` senza `:8000`? Lancia `./deploy/setup_pi.sh --systemd --port=80`.)*

   *(Consigliato su Pi 3/4/Zero 2W per PWM servo privo di jitter: `sudo apt install -y pigpio && sudo systemctl enable --now pigpiod`.)*

3. **Calibrazione iniziale Servo Asse Z (SG90)** — prima di serrare la vite della squadretta:
   - **Dalla Web UI** (anche da smartphone): clicca il badge **Plotter** in alto a destra → tab **Calibrazione Z & Assi**.
   - **Oppure via SSH**:
     ```bash
     cd backend
     .venv/bin/python scripts/calibrate_servo.py
     ```

4. **Etichetta QR Code da attaccare sul plotter**:
   ```bash
   backend/.venv/bin/python deploy/generate_qr.py --url http://plotterpi.local:8000
   ```
   Apri `deploy/plotter_qr.html` dal browser e clicca **Stampa Etichetta** (viene generato anche il vettoriale `deploy/plotter_qr.svg`).
