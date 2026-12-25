from fastapi import APIRouter, Request, HTTPException, BackgroundTasks
from pydantic import BaseModel
from app.services.image_generation import (
    format_friendly_generation_error,
    image_generation_service,
)
from app.services.processing import processing_service
from app.services.vectorization import vectorization_service
from app.services.gcode import gcode_service
from app.core.ai_models import get_provider_catalog
from app.core.config import settings
from datetime import datetime, timezone
import json
import os
import re
import traceback
from pathlib import Path

router = APIRouter()

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
GALLERY_META_PATH = STATIC_DIR / "gallery_meta.json"
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def _load_gallery_meta() -> dict:
    if not GALLERY_META_PATH.is_file():
        return {}
    try:
        return json.loads(GALLERY_META_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_gallery_meta(meta: dict) -> None:
    try:
        STATIC_DIR.mkdir(parents=True, exist_ok=True)
        tmp = GALLERY_META_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, GALLERY_META_PATH)
    except Exception as exc:
        print(f"[Gallery] Errore salvataggio metadata: {exc}")


def _record_gallery_meta(image_url: str, prompt: str, provider: str, model_used: str) -> None:
    if not image_url or "/static/" not in image_url:
        return
    filename = Path(image_url.split("/static/")[-1].split("?")[0]).name
    item_id = Path(filename).stem
    meta = _load_gallery_meta()
    meta[item_id] = {
        "prompt": prompt,
        "provider": provider,
        "model_used": model_used,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    _save_gallery_meta(meta)

# --- Modelli Pydantic ---
class GenerateRequest(BaseModel):
    prompt: str
    complexity: str | None = None
    style: str | None = None
    provider: str | None = None

    def resolved_complexity(self) -> str:
        if self.complexity in ("simple", "complex"):
            return self.complexity
        if self.style == "illustration":
            return "complex"
        return "simple"

class GenerateResponse(BaseModel):
    image_url: str
    prompt: str
    provider: str
    model_used: str
    requested_model: str | None = None
    used_fallback: bool = False

class PrintRequest(BaseModel):
    imageUrl: str
    x_mm: float
    y_mm: float
    width_mm: float
    height_mm: float
    rotation: float = 0.0
    pen_width_mm: float = 0.5
    fill_mode: str = "hybrid"
    epsilon: float = 1.2
    paper_width_mm: float = 297.0
    paper_height_mm: float = 210.0

# --- Routes ---

@router.get("/health")
def health_check():
    return {"status": "ok"}

@router.get("/models")
def list_models():
    """Restituisce i provider configurati e gli ID modello attivi dal registro centrale."""
    return {
        "default_provider": image_generation_service._determine_provider(),
        "providers": get_provider_catalog(),
    }


@router.get("/gallery")
def list_gallery():
    """
    Restituisce tutti i disegni salvati in backend/app/static/ raggruppati per ID
    (con immagine originale, SVG e G-Code associati), ordinati dal più recente.
    """
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    meta = _load_gallery_meta()
    grouped: dict[str, dict] = {}

    for entry in STATIC_DIR.iterdir():
        if not entry.is_file():
            continue
        name = entry.name
        if name.startswith(".") or name == GALLERY_META_PATH.name or name.endswith(".tmp"):
            continue

        suffix = entry.suffix.lower()
        stem = entry.stem
        is_processed = stem.endswith("_processed")
        item_id = stem[:-len("_processed")] if is_processed else stem

        if not item_id or not _SAFE_ID_RE.match(item_id):
            continue

        stat = entry.stat()
        bucket = grouped.setdefault(
            item_id,
            {
                "id": item_id,
                "image_url": None,
                "processed_url": None,
                "svg_url": None,
                "svg_filename": None,
                "gcode_url": None,
                "gcode_filename": None,
                "has_gcode": False,
                "has_svg": False,
                "updated_ts": 0.0,
            },
        )
        bucket["updated_ts"] = max(bucket["updated_ts"], stat.st_mtime)

        if suffix in _IMAGE_EXTS:
            if is_processed:
                bucket["processed_url"] = f"/static/{name}"
            else:
                bucket["image_url"] = f"/static/{name}"
        elif suffix == ".svg":
            bucket["svg_url"] = f"/static/{name}"
            bucket["svg_filename"] = name
            bucket["has_svg"] = True
        elif suffix == ".gcode":
            bucket["gcode_url"] = f"/static/{name}"
            bucket["gcode_filename"] = name
            bucket["has_gcode"] = True

    items = []
    for item_id, bucket in grouped.items():
        # Mostra solo elementi con almeno un'immagine o un G-Code/SVG valido
        preview_url = bucket["image_url"] or bucket["processed_url"] or bucket["svg_url"]
        if not preview_url:
            continue

        item_meta = meta.get(item_id, {})
        updated_iso = datetime.fromtimestamp(bucket["updated_ts"], tz=timezone.utc).isoformat()
        items.append(
            {
                "id": item_id,
                "prompt": item_meta.get("prompt"),
                "provider": item_meta.get("provider"),
                "model_used": item_meta.get("model_used"),
                "image_url": bucket["image_url"],
                "preview_url": preview_url,
                "svg_url": bucket["svg_url"],
                "svg_filename": bucket["svg_filename"],
                "gcode_url": bucket["gcode_url"],
                "gcode_filename": bucket["gcode_filename"],
                "has_gcode": bucket["has_gcode"],
                "has_svg": bucket["has_svg"],
                "created_at": item_meta.get("created_at") or updated_iso,
                "updated_ts": bucket["updated_ts"],
            }
        )

    items.sort(key=lambda x: x["updated_ts"], reverse=True)
    for item in items:
        item.pop("updated_ts", None)

    return {"items": items, "total": len(items)}


@router.delete("/gallery/{item_id}")
def delete_gallery_item(item_id: str):
    """Elimina un disegno e tutti i suoi file collegati (_processed, .svg, .gcode)."""
    safe_id = Path(item_id).name
    if not safe_id or safe_id != item_id or not _SAFE_ID_RE.match(safe_id):
        raise HTTPException(status_code=400, detail="ID disegno non valido.")

    candidates = [
        f"{safe_id}{ext}" for ext in _IMAGE_EXTS
    ] + [
        f"{safe_id}_processed{ext}" for ext in _IMAGE_EXTS
    ] + [
        f"{safe_id}.svg",
        f"{safe_id}.gcode",
    ]

    deleted: list[str] = []
    for fname in candidates:
        fpath = STATIC_DIR / fname
        if fpath.is_file():
            fpath.unlink()
            deleted.append(fname)

    if not deleted:
        raise HTTPException(status_code=404, detail="Disegno non trovato.")

    meta = _load_gallery_meta()
    if safe_id in meta:
        meta.pop(safe_id, None)
        _save_gallery_meta(meta)

    return {"status": "deleted", "id": safe_id, "deleted_files": deleted}

@router.post("/generate", response_model=GenerateResponse)
async def generate_image(request: GenerateRequest, req: Request):
    try:
        # Passiamo la complexity e il provider al service
        complexity = request.resolved_complexity()
        result = await image_generation_service.generate_image(
            request.prompt,
            complexity,
            request.provider,
        )

        # Salva metadati (prompt e modello) per la Galleria condivisa
        _record_gallery_meta(
            image_url=result.image_url,
            prompt=request.prompt,
            provider=result.provider,
            model_used=result.model_used,
        )

        # Restituiamo path relativo /static/... + metadati esatti sul modello usato (e eventuale fallback)
        return GenerateResponse(
            image_url=result.image_url,
            prompt=request.prompt,
            provider=result.provider,
            model_used=result.model_used,
            requested_model=result.requested_model,
            used_fallback=result.used_fallback,
        )
    except Exception as e:
        print(f"ERROR GENERATION: {e}")
        friendly = format_friendly_generation_error(request.provider, e)
        raise HTTPException(status_code=500, detail=friendly)

# NOTA: Rimosso 'async' perché le operazioni di immagine sono CPU-bound (pesanti)
# Usando 'def' standard, FastAPI le esegue in un threadpool senza bloccare gli altri utenti
@router.post("/print")
def print_image(request: PrintRequest):
    """
    Riceve le coordinate dall'interfaccia Angular e avvia la pipeline:
    Processing -> Vectorization -> GCode -> Plotting
    """
    print(f">>> PRINT REQUEST: {request.imageUrl} at ({request.x_mm}, {request.y_mm}), pen={request.pen_width_mm}mm, mode={request.fill_mode}")
    
    # 1. Identificazione sicura del file locale
    try:
        if "/static/" not in request.imageUrl:
            raise HTTPException(status_code=400, detail="Only local static images are supported for now.")
        
        # Estraiamo il nome file in modo sicuro (evita path traversal)
        raw_filename = request.imageUrl.split("/static/")[-1].split("?")[0]
        filename = Path(raw_filename).name
        
        # Costruiamo il path assoluto rispetto alla cartella app
        base_path = Path(__file__).resolve().parent.parent / "static"
        file_path = base_path / filename

        if not file_path.exists():
            raise HTTPException(status_code=404, detail=f"File not found on disk: {file_path}")

        # 2. Pipeline di elaborazione
        # NOTA: In un prodotto reale qui useresti BackgroundTasks perché il plotter è lento
        
        # A. Binarizzazione e pulizia (OpenCV)
        print("Step 1: Preprocessing...")
        processed_path = processing_service.preprocess_image(str(file_path))
        
        # B. Vettorializzazione con parametri penna e tracciato dinamici
        print(f"Step 2: Vectorizing (pen={request.pen_width_mm}mm, mode={request.fill_mode}, epsilon={request.epsilon})...")
        # Calcolo proporzionale: 0.5mm corrisponde esattamente a hatch_pitch=3.0, spiral_pitch=1.5
        scale_factor = request.pen_width_mm / 0.5
        hatch_pitch = max(1.0, 3.0 * scale_factor)
        spiral_pitch = max(0.8, 1.5 * scale_factor)

        svg_path = vectorization_service.vectorize_image(
            processed_path,
            epsilon=request.epsilon,
            hatch_pitch=hatch_pitch,
            spiral_pitch=spiral_pitch,
            fill_mode=request.fill_mode
        )
        
        # C. Generazione G-Code con trasformazione coordinate
        # Qui passiamo i millimetri e la scala decisi dall'utente in Angular
        print("Step 3: Generating G-Code...")
        gcode_data = gcode_service.generate_gcode(
            svg_path=svg_path,
            target_x=request.x_mm,
            target_y=request.y_mm,
            target_width=request.width_mm,
            target_height=request.height_mm,
            rotation=request.rotation,
            paper_height_mm=request.paper_height_mm
        )
        
        # D. Invio ai motori (su Raspberry Pi)
        # gcode_service.execute_plot(gcode_data) # Questo muoverà i GPIO

        gcode_filename = f"{Path(svg_path).stem}.gcode"
        num_commands = len(gcode_data.splitlines()) if isinstance(gcode_data, str) else len(gcode_data)

        return {
            "status": "success", 
            "message": "Image processed and G-code generated successfully",
            "details": {
                "svg": os.path.basename(svg_path),
                "svg_url": f"/static/{os.path.basename(svg_path)}",
                "gcode": gcode_filename,
                "gcode_url": f"/static/{gcode_filename}",
                "gcode_content": gcode_data,
                "commands": num_commands
            }
        }

    except Exception as e:
        print(f"Error during print processing: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))