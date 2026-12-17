from contextlib import asynccontextmanager
from pathlib import Path
import os
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from app.api.routes import router
from app.api.plotter_routes import plotter_router
from app.services.plotter_controller import get_plotter_controller


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    # Rilascia in sicurezza GPIO e servo allo spegnimento del server
    try:
        get_plotter_controller().close()
    except Exception as exc:
        print(f"[Main] Errore durante chiusura PlotterController: {exc}")


app = FastAPI(title="PlotterAI Backend", lifespan=lifespan)

# Percorsi assoluti indipendenti dalla working directory (es. avvio via systemd su Raspberry Pi)
APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
PROJECT_ROOT = APP_DIR.parent.parent
FRONTEND_DIST_DIR = Path(
    os.getenv(
        "FRONTEND_DIST_DIR",
        str(PROJECT_ROOT / "frontend" / "dist" / "frontend" / "browser"),
    )
).resolve()

STATIC_DIR.mkdir(parents=True, exist_ok=True)

# Mount static files (immagini generate, SVG, G-Code)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Configure CORS (utile in sviluppo con Angular su porta 4200 o accesso da LAN)
origins = [
    "http://localhost:4200",
    "http://127.0.0.1:4200",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_origin_regex=r"^http://(localhost|127\.0\.0\.1|.*\.local|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(plotter_router)


@app.get("/{full_path:path}", include_in_schema=False)
def serve_frontend(full_path: str):
    """
    Serve la build di produzione di Angular (SPA) direttamente da FastAPI,
    permettendo di esporre l'intera app su un unico URL (es. http://plotterpi.local:8000).
    """
    if full_path.startswith(("api/", "static/", "plotter/")):
        raise HTTPException(status_code=404, detail="Not found")

    index_file = FRONTEND_DIST_DIR / "index.html"
    if not index_file.is_file():
        if not full_path:
            return {
                "status": "ok",
                "message": "PlotterAI Backend attivo. Esegui 'cd frontend && npm run build' per servire anche la UI.",
            }
        raise HTTPException(status_code=404, detail="Frontend build not found")

    if full_path:
        candidate = (FRONTEND_DIST_DIR / full_path).resolve()
        if candidate.is_relative_to(FRONTEND_DIST_DIR) and candidate.is_file():
            return FileResponse(candidate)

    return FileResponse(index_file)
