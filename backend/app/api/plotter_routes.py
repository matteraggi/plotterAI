from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.plotter_controller import (
    PlotterBoundsError,
    PlotterBusyError,
    get_plotter_controller,
)

plotter_router = APIRouter(prefix="/plotter", tags=["plotter"])

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


# --- Modelli Pydantic ---
class StartPlotRequest(BaseModel):
    gcode_filename: str | None = None
    gcode_content: str | None = None
    job_name: str | None = None
    paper_width_mm: float | None = Field(default=None, gt=0)
    paper_height_mm: float | None = Field(default=None, gt=0)


class JogRequest(BaseModel):
    dx_mm: float = 0.0
    dy_mm: float = 0.0
    feedrate_mm_min: float | None = Field(default=None, gt=0)
    enforce_bounds: bool = True


class MoveToRequest(BaseModel):
    x_mm: float
    y_mm: float
    feedrate_mm_min: float | None = Field(default=None, gt=0)
    is_travel: bool = True


class PenRequest(BaseModel):
    down: bool
    force: bool = True


class ServoTestRequest(BaseModel):
    angle_deg: float = Field(..., ge=-90.0, le=90.0)
    hold_s: float = Field(default=0.35, ge=0.0, le=5.0)


class MotorsRequest(BaseModel):
    enabled: bool


def _handle_plotter_error(exc: Exception) -> None:
    if isinstance(exc, PlotterBusyError):
        raise HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, (PlotterBoundsError, ValueError)):
        raise HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, FileNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc))
    raise HTTPException(status_code=500, detail=str(exc))


# --- Stato & Configurazione ---
@plotter_router.get("/status")
def get_plotter_status() -> dict[str, Any]:
    return get_plotter_controller().get_status()


@plotter_router.get("/config")
def get_plotter_config() -> dict[str, Any]:
    return get_plotter_controller().config.to_dict()


@plotter_router.put("/config")
def update_plotter_config(updates: dict[str, Any]) -> dict[str, Any]:
    try:
        # Ignora campi calcolati in sola lettura se rinviati dal client
        cleaned = {
            k: v for k, v in updates.items()
            if k not in ("steps_per_mm_x", "steps_per_mm_y")
        }
        cfg = get_plotter_controller().update_config(cleaned, persist=True)
        return cfg.to_dict()
    except Exception as exc:
        _handle_plotter_error(exc)


# --- Esecuzione Stampa G-Code ---
@plotter_router.post("/start")
def start_plot(request: StartPlotRequest) -> dict[str, Any]:
    try:
        gcode_text = request.gcode_content
        job_name = request.job_name

        if request.gcode_filename:
            safe_name = Path(request.gcode_filename).name
            gcode_path = STATIC_DIR / safe_name
            if not gcode_path.is_file():
                raise FileNotFoundError(f"File G-Code non trovato: {safe_name}")
            gcode_text = gcode_path.read_text(encoding="utf-8")
            job_name = job_name or safe_name

        if not gcode_text or not gcode_text.strip():
            raise ValueError("Specificare gcode_filename oppure gcode_content")

        ctrl = get_plotter_controller()
        if request.paper_width_mm is not None and request.paper_height_mm is not None:
            ctrl.update_config(
                {
                    "paper_width_mm": request.paper_width_mm,
                    "paper_height_mm": request.paper_height_mm,
                },
                persist=False,
            )

        return ctrl.start_gcode(
            gcode_text=gcode_text,
            job_name=job_name or "plot.gcode",
        )
    except Exception as exc:
        _handle_plotter_error(exc)


@plotter_router.post("/pause")
def pause_plot() -> dict[str, Any]:
    try:
        return get_plotter_controller().pause()
    except Exception as exc:
        _handle_plotter_error(exc)


@plotter_router.post("/resume")
def resume_plot() -> dict[str, Any]:
    try:
        return get_plotter_controller().resume()
    except Exception as exc:
        _handle_plotter_error(exc)


@plotter_router.post("/stop")
def stop_plot() -> dict[str, Any]:
    try:
        return get_plotter_controller().stop()
    except Exception as exc:
        _handle_plotter_error(exc)


@plotter_router.post("/clear-error")
def clear_plotter_error() -> dict[str, Any]:
    ctrl = get_plotter_controller()
    ctrl.clear_error()
    return ctrl.get_status()


# --- Controlli Manuali & Calibrazione (def sincroni -> threadpool FastAPI) ---
@plotter_router.post("/jog")
def jog_plotter(request: JogRequest) -> dict[str, Any]:
    try:
        return get_plotter_controller().jog(
            dx_mm=request.dx_mm,
            dy_mm=request.dy_mm,
            feedrate_mm_min=request.feedrate_mm_min,
            enforce_bounds=request.enforce_bounds,
        )
    except Exception as exc:
        _handle_plotter_error(exc)


@plotter_router.post("/move")
def move_plotter(request: MoveToRequest) -> dict[str, Any]:
    try:
        return get_plotter_controller().move_to(
            x_mm=request.x_mm,
            y_mm=request.y_mm,
            feedrate_mm_min=request.feedrate_mm_min,
            is_travel=request.is_travel,
        )
    except Exception as exc:
        _handle_plotter_error(exc)


@plotter_router.post("/home")
def home_plotter() -> dict[str, Any]:
    try:
        return get_plotter_controller().home()
    except Exception as exc:
        _handle_plotter_error(exc)


@plotter_router.post("/set-origin")
def set_plotter_origin() -> dict[str, Any]:
    try:
        return get_plotter_controller().set_origin()
    except Exception as exc:
        _handle_plotter_error(exc)


@plotter_router.post("/set-center")
def set_plotter_center() -> dict[str, Any]:
    try:
        return get_plotter_controller().set_center()
    except Exception as exc:
        _handle_plotter_error(exc)


@plotter_router.post("/pen")
def set_plotter_pen(request: PenRequest) -> dict[str, Any]:
    try:
        return get_plotter_controller().set_pen(down=request.down, force=request.force)
    except Exception as exc:
        _handle_plotter_error(exc)


@plotter_router.post("/servo/test")
def test_plotter_servo(request: ServoTestRequest) -> dict[str, Any]:
    try:
        ctrl = get_plotter_controller()
        angle = ctrl.test_servo_angle(angle_deg=request.angle_deg, hold_s=request.hold_s)
        return {"angle_deg": angle, "status": ctrl.get_status()}
    except Exception as exc:
        _handle_plotter_error(exc)


@plotter_router.post("/motors")
def set_plotter_motors(request: MotorsRequest) -> dict[str, Any]:
    try:
        ctrl = get_plotter_controller()
        if request.enabled:
            ctrl.enable_motors()
        else:
            ctrl.disable_motors()
        return ctrl.get_status()
    except Exception as exc:
        _handle_plotter_error(exc)
