from __future__ import annotations

from enum import Enum
import math
import re
import threading
import time
from pathlib import Path
from typing import Any

from app.core.plotter_config import (
    PlotterConfig,
    load_plotter_config,
    save_plotter_config,
)
from app.services.plotter_hardware import (
    MockPlotterHardware,
    PlotterHardware,
    create_plotter_hardware,
)


_GCODE_CMD_RE = re.compile(r"^([GM]\d+)")
_GCODE_PARAM_RE = re.compile(r"([XYZFPS])\s*([-+]?\d*\.?\d+)")
_PAREN_COMMENT_RE = re.compile(r"\([^)]*\)")


class PlotterState(str, Enum):
    IDLE = "idle"
    PRINTING = "printing"
    PAUSED = "paused"
    STOPPING = "stopping"
    ERROR = "error"


class PlotterBoundsError(ValueError):
    """Sollevata quando una coordinata supera i limiti software del foglio A4."""


class PlotterBusyError(RuntimeError):
    """Sollevata quando si richiede un'azione manuale mentre il plotter sta stampando."""


class PlotterController:
    """
    Controller CNC per Mini-Plotter A4 (2 assi cartesiani X/Y + servo Z SG90).

    Caratteristiche:
    - Tracciamento esatto in passi interi (zero drift cumulativo).
    - Interpolazione lineare 2D con algoritmo di Bresenham.
    - Rampa trapezoidale di accelerazione/decelerazione a velocità euclidea costante.
    - Gestione asse Z flottante (dwell differenziato su/giù + detach PWM anti-jitter).
    - Homing manuale sull'origine (0, 0) in basso a sinistra + soft-limits 210x297 mm.
    - Esecuzione G-Code asincrona in thread dedicato con Pausa, Riprendi e Stop emergenza.
    """

    def __init__(
        self,
        config: PlotterConfig | None = None,
        hardware: PlotterHardware | None = None,
        config_path: Path | str | None = None,
    ) -> None:
        self._config_path = Path(config_path) if config_path else None
        self._config = config if config is not None else load_plotter_config(self._config_path)
        self._config.validate()
        self._hardware = hardware if hardware is not None else create_plotter_hardware(self._config)

        self._lock = threading.RLock()
        self._state: PlotterState = PlotterState.IDLE

        # Posizione corrente espressa in passi interi rispetto all'origine (0, 0)
        self._step_x: int = 0
        self._step_y: int = 0
        self._pen_down: bool = False
        self._motors_enabled: bool = False

        # Controllo job asincrono
        self._worker_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._resume_event = threading.Event()
        self._resume_event.set()

        # Telemetria job corrente / ultimo job
        self._job_name: str | None = None
        self._current_line: int = 0
        self._total_lines: int = 0
        self._job_started_at: float | None = None
        self._job_finished_at: float | None = None
        self._last_job_outcome: str | None = None  # completed | stopped | error
        self._last_error: str | None = None

    # ------------------------------------------------------------------
    # Proprietà e stato
    # ------------------------------------------------------------------
    @property
    def config(self) -> PlotterConfig:
        with self._lock:
            return self._config

    @property
    def hardware(self) -> PlotterHardware:
        return self._hardware

    @property
    def state(self) -> PlotterState:
        with self._lock:
            return self._state

    @property
    def x_mm(self) -> float:
        return self._step_x / self._config.steps_per_mm_x

    @property
    def y_mm(self) -> float:
        return self._step_y / self._config.steps_per_mm_y

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            progress = 0.0
            if self._total_lines > 0:
                progress = round(min(100.0, (self._current_line / self._total_lines) * 100.0), 1)
            elapsed_s = 0.0
            if self._job_started_at is not None:
                end_t = self._job_finished_at if self._job_finished_at is not None else time.time()
                elapsed_s = round(max(0.0, end_t - self._job_started_at), 2)

            status: dict[str, Any] = {
                "state": self._state.value,
                "simulated": self._hardware.is_simulated,
                "hardware_backend": self._hardware.backend_name,
                "position": {
                    "x_mm": round(self.x_mm, 3),
                    "y_mm": round(self.y_mm, 3),
                    "step_x": self._step_x,
                    "step_y": self._step_y,
                },
                "pen_down": self._pen_down,
                "motors_enabled": self._motors_enabled,
                "limits": {
                    "width_mm": self._config.paper_width_mm,
                    "height_mm": self._config.paper_height_mm,
                },
                "job": {
                    "name": self._job_name,
                    "current_line": self._current_line,
                    "total_lines": self._total_lines,
                    "progress_percent": progress,
                    "elapsed_s": elapsed_s,
                    "outcome": self._last_job_outcome,
                },
                "last_error": self._last_error,
            }
            if isinstance(self._hardware, MockPlotterHardware):
                status["mock_telemetry"] = self._hardware.get_summary()
            return status

    # ------------------------------------------------------------------
    # Configurazione dinamica
    # ------------------------------------------------------------------
    def update_config(self, updates: dict[str, Any], persist: bool = True) -> PlotterConfig:
        with self._lock:
            self._require_idle("impossibile modificare la configurazione durante una stampa")
            old_cfg = self._config
            new_cfg = old_cfg.with_updates(updates)

            # Preserva la posizione fisica in mm se cambiano gli steps_per_mm
            curr_x = self.x_mm
            curr_y = self.y_mm

            hardware_keys = {
                "pin_step_x", "pin_dir_x", "pin_ena_x",
                "pin_step_y", "pin_dir_y", "pin_ena_y",
                "enable_x_active_high", "enable_y_active_high",
                "pin_servo_z", "servo_min_pulse_us", "servo_max_pulse_us",
                "use_pigpio", "simulate",
            }
            needs_reinit = any(getattr(old_cfg, k) != getattr(new_cfg, k) for k in hardware_keys)

            if needs_reinit:
                try:
                    self._hardware.close()
                except Exception:
                    pass
                self._hardware = create_plotter_hardware(new_cfg)
                self._motors_enabled = False
            elif isinstance(self._hardware, MockPlotterHardware):
                self._hardware.speed_multiplier = new_cfg.dry_run_speed_multiplier

            self._config = new_cfg
            self._step_x = round(curr_x * new_cfg.steps_per_mm_x)
            self._step_y = round(curr_y * new_cfg.steps_per_mm_y)

            if persist:
                save_plotter_config(new_cfg, self._config_path)

            return new_cfg

    # ------------------------------------------------------------------
    # Controlli manuali (solo quando IDLE o ERROR)
    # ------------------------------------------------------------------
    def clear_error(self) -> None:
        with self._lock:
            if self._state == PlotterState.ERROR:
                self._state = PlotterState.IDLE
                self._last_error = None

    def enable_motors(self) -> None:
        with self._lock:
            self._require_idle("impossibile cambiare lo stato motori durante la stampa")
            self._enable_motors_internal(True)

    def disable_motors(self) -> None:
        with self._lock:
            self._require_idle("impossibile disabilitare i motori durante la stampa")
            self._enable_motors_internal(False)

    def set_origin(self) -> dict[str, Any]:
        """
        Homing manuale: imposta la posizione fisica corrente come origine (0, 0)
        (angolo in basso a sinistra del foglio A4).
        """
        with self._lock:
            self._require_idle("impossibile reimpostare l'origine durante la stampa")
            self._step_x = 0
            self._step_y = 0
            if self._state == PlotterState.ERROR:
                self._state = PlotterState.IDLE
                self._last_error = None
            return self.get_status()

    def set_center(self) -> dict[str, Any]:
        """
        Imposta la posizione fisica corrente come centro geometrico del foglio A4
        (105.0 mm, 148.5 mm), utile per partire dal centro del piano senza finecorsa.
        """
        with self._lock:
            self._require_idle("impossibile impostare il centro durante la stampa")
            center_x_mm = self._config.paper_width_mm / 2.0
            center_y_mm = self._config.paper_height_mm / 2.0
            self._step_x = int(round(center_x_mm * self._config.steps_per_mm_x))
            self._step_y = int(round(center_y_mm * self._config.steps_per_mm_y))
            if self._state == PlotterState.ERROR:
                self._state = PlotterState.IDLE
                self._last_error = None
            return self.get_status()

    def set_pen(self, down: bool, force: bool = False) -> dict[str, Any]:
        with self._lock:
            self._require_idle("impossibile muovere la penna manualmente durante la stampa")
            self._set_pen_internal(down=down, force=force)
            return self.get_status()

    def test_servo_angle(self, angle_deg: float, hold_s: float = 0.35) -> float:
        """
        Posiziona direttamente il servo SG90 a un angolo arbitrario [-90..90]
        per la calibrazione live di Penna Su / Penna Giù prima di serrare la squadretta.
        """
        if not (-90.0 <= angle_deg <= 90.0):
            raise ValueError("L'angolo del servo deve essere compreso tra -90 e +90 gradi")
        with self._lock:
            self._require_idle("impossibile testare il servo durante la stampa")
            self._hardware.set_servo_angle(angle_deg)
            if hold_s > 0:
                self._hardware.sleep(hold_s)
            if self._config.detach_servo_after_move:
                self._hardware.detach_servo()
            return angle_deg

    def jog(
        self,
        dx_mm: float = 0.0,
        dy_mm: float = 0.0,
        feedrate_mm_min: float | None = None,
        enforce_bounds: bool = True,
    ) -> dict[str, Any]:
        """
        Sposta manualmente la testina di (dx_mm, dy_mm) rispetto alla posizione corrente.
        Impostare enforce_bounds=False solo durante il posizionamento iniziale verso l'angolo
        del foglio prima di chiamare set_origin().
        """
        with self._lock:
            self._require_idle("impossibile eseguire jog durante la stampa")
            target_x = self.x_mm + dx_mm
            target_y = self.y_mm + dy_mm
            speed_mm_s = (
                feedrate_mm_min / 60.0
                if feedrate_mm_min is not None and feedrate_mm_min > 0
                else self._config.jog_speed_mm_s
            )
            self._enable_motors_internal(True)
            self._move_linear_internal(
                target_x=target_x,
                target_y=target_y,
                speed_mm_s=speed_mm_s,
                enforce_bounds=enforce_bounds,
                check_job_events=False,
            )
            return self.get_status()

    def move_to(
        self,
        x_mm: float,
        y_mm: float,
        feedrate_mm_min: float | None = None,
        is_travel: bool = True,
    ) -> dict[str, Any]:
        """Spostamento assoluto manuale verso (x_mm, y_mm) rispettando i limiti A4."""
        with self._lock:
            self._require_idle("impossibile eseguire move_to durante la stampa")
            speed_mm_s = (
                feedrate_mm_min / 60.0
                if feedrate_mm_min is not None and feedrate_mm_min > 0
                else (self._config.travel_speed_mm_s if is_travel else self._config.draw_speed_mm_s)
            )
            self._enable_motors_internal(True)
            self._move_linear_internal(
                target_x=x_mm,
                target_y=y_mm,
                speed_mm_s=speed_mm_s,
                enforce_bounds=True,
                check_job_events=False,
            )
            return self.get_status()

    def home(self) -> dict[str, Any]:
        """Alza sempre la penna e torna all'origine software (0, 0)."""
        with self._lock:
            self._require_idle("impossibile eseguire home durante la stampa")
            self._set_pen_internal(False, force=True)
            self._enable_motors_internal(True)
            self._move_linear_internal(
                target_x=0.0,
                target_y=0.0,
                speed_mm_s=self._config.travel_speed_mm_s,
                enforce_bounds=False,
                check_job_events=False,
            )
            if self._config.auto_disable_motors_on_idle:
                self._enable_motors_internal(False)
            return self.get_status()

    # ------------------------------------------------------------------
    # Esecuzione G-Code asincrona (Start / Pause / Resume / Emergency Stop)
    # ------------------------------------------------------------------
    def start_gcode(self, gcode_text: str, job_name: str = "plot.gcode") -> dict[str, Any]:
        if not gcode_text or not gcode_text.strip():
            raise ValueError("Il contenuto G-Code è vuoto")

        lines = [line.strip() for line in gcode_text.splitlines()]
        if not any(self._strip_comments(line) for line in lines):
            raise ValueError("Il G-Code non contiene istruzioni eseguibili")

        with self._lock:
            self._require_idle("una stampa è già in corso")
            self._stop_event.clear()
            self._pause_event.clear()
            self._resume_event.set()

            self._state = PlotterState.PRINTING
            self._job_name = job_name
            self._current_line = 0
            self._total_lines = len(lines)
            self._job_started_at = time.time()
            self._job_finished_at = None
            self._last_job_outcome = None
            self._last_error = None

            self._worker_thread = threading.Thread(
                target=self._run_gcode_job,
                args=(lines,),
                name=f"plotter-job-{job_name}",
                daemon=True,
            )
            self._worker_thread.start()
            return self.get_status()

    def pause(self) -> dict[str, Any]:
        with self._lock:
            if self._state != PlotterState.PRINTING:
                raise PlotterBusyError(f"Impossibile mettere in pausa nello stato '{self._state.value}'")
            self._pause_event.set()
            self._resume_event.clear()
            self._state = PlotterState.PAUSED
            return self.get_status()

    def resume(self) -> dict[str, Any]:
        with self._lock:
            if self._state != PlotterState.PAUSED:
                raise PlotterBusyError(f"Impossibile riprendere nello stato '{self._state.value}'")
            self._pause_event.clear()
            self._state = PlotterState.PRINTING
            self._resume_event.set()
            return self.get_status()

    def stop(self, wait_timeout_s: float = 3.0) -> dict[str, Any]:
        """
        Stop di emergenza: interrompe immediatamente il job, alza la penna
        e disabilita i motori (se configurato). Sicuro da chiamare in qualunque stato.
        """
        worker: threading.Thread | None = None
        with self._lock:
            worker = self._worker_thread
            if self._state in (PlotterState.PRINTING, PlotterState.PAUSED):
                self._state = PlotterState.STOPPING
                self._stop_event.set()
                self._pause_event.clear()
                self._resume_event.set()
            else:
                # Anche in IDLE/ERROR esegue messa in sicurezza immediata
                self._set_pen_internal(False, force=True)
                self._enable_motors_internal(False)
                if self._state == PlotterState.ERROR:
                    self._state = PlotterState.IDLE
                return self.get_status()

        if worker is not None and worker.is_alive() and threading.current_thread() is not worker:
            worker.join(timeout=wait_timeout_s)

        return self.get_status()

    def wait_for_job(self, timeout_s: float | None = None) -> bool:
        """Attende il termine del job corrente (utile nei test e script CLI)."""
        with self._lock:
            worker = self._worker_thread
        if worker is None:
            return True
        worker.join(timeout=timeout_s)
        return not worker.is_alive()

    def close(self) -> None:
        self.stop(wait_timeout_s=2.0)
        self._hardware.close()

    # ------------------------------------------------------------------
    # Worker thread G-Code
    # ------------------------------------------------------------------
    def _run_gcode_job(self, lines: list[str]) -> None:
        unit_scale = 1.0  # G21 = mm (default)
        absolute_mode = True  # G90 = assoluto (default)
        modal_draw_feed_mm_s = self._config.draw_speed_mm_s

        try:
            self._set_pen_internal(False, force=True)
            self._enable_motors_internal(True)

            for idx, raw_line in enumerate(lines, start=1):
                if self._check_pause_and_stop():
                    break

                with self._lock:
                    self._current_line = idx

                code = self._strip_comments(raw_line)
                if not code:
                    continue

                unit_scale, absolute_mode, modal_draw_feed_mm_s, aborted = self._execute_gcode_line(
                    code=code,
                    unit_scale=unit_scale,
                    absolute_mode=absolute_mode,
                    modal_draw_feed_mm_s=modal_draw_feed_mm_s,
                )
                if aborted:
                    break

            # Fine job o stop richiesto: alza sempre la penna in sicurezza
            self._set_pen_internal(False, force=True)
            if self._config.auto_disable_motors_on_idle:
                self._enable_motors_internal(False)

            with self._lock:
                self._job_finished_at = time.time()
                if self._stop_event.is_set():
                    self._last_job_outcome = "stopped"
                else:
                    self._current_line = self._total_lines
                    self._last_job_outcome = "completed"
                self._state = PlotterState.IDLE
                self._worker_thread = None

        except Exception as exc:
            # Errore inatteso o limite sforato: messa in sicurezza immediata
            try:
                self._set_pen_internal(False, force=True)
            except Exception:
                pass
            try:
                self._enable_motors_internal(False)
            except Exception:
                pass
            with self._lock:
                self._job_finished_at = time.time()
                self._last_error = str(exc)
                self._last_job_outcome = "error"
                self._state = PlotterState.ERROR
                self._worker_thread = None

    def _execute_gcode_line(
        self,
        code: str,
        unit_scale: float,
        absolute_mode: bool,
        modal_draw_feed_mm_s: float,
    ) -> tuple[float, bool, float, bool]:
        """Esegue una singola riga G-Code già pulita dai commenti."""
        cmd_match = _GCODE_CMD_RE.match(code)
        if not cmd_match:
            return unit_scale, absolute_mode, modal_draw_feed_mm_s, False

        cmd_raw = cmd_match.group(1)
        letter = cmd_raw[0]
        num = int(cmd_raw[1:])
        cmd = f"{letter}{num}"

        params = {k: float(v) for k, v in _GCODE_PARAM_RE.findall(code[cmd_match.end():])}

        if cmd == "G21":
            return 1.0, absolute_mode, modal_draw_feed_mm_s, False
        if cmd == "G20":
            return 25.4, absolute_mode, modal_draw_feed_mm_s, False
        if cmd == "G90":
            return unit_scale, True, modal_draw_feed_mm_s, False
        if cmd == "G91":
            return unit_scale, False, modal_draw_feed_mm_s, False

        if cmd in ("M18", "M84"):
            self._enable_motors_internal(False)
            return unit_scale, absolute_mode, modal_draw_feed_mm_s, False

        if cmd == "M3":
            self._set_pen_internal(True)
            return unit_scale, absolute_mode, modal_draw_feed_mm_s, False
        if cmd == "M5":
            self._set_pen_internal(False)
            return unit_scale, absolute_mode, modal_draw_feed_mm_s, False

        if cmd == "G4":
            wait_s = 0.0
            if "P" in params:
                wait_s = params["P"] / 1000.0
            elif "S" in params:
                wait_s = params["S"]
            if wait_s > 0:
                self._hardware.sleep(wait_s)
            return unit_scale, absolute_mode, modal_draw_feed_mm_s, self._stop_event.is_set()

        if cmd == "G28":
            # Homing software: alza la penna e rientra a (0, 0) sugli assi richiesti
            self._set_pen_internal(False, force=True)
            has_x = "X" in params
            has_y = "Y" in params
            target_x = 0.0 if (has_x or not has_y) else self.x_mm
            target_y = 0.0 if (has_y or not has_x) else self.y_mm
            ok = self._move_linear_internal(
                target_x=target_x,
                target_y=target_y,
                speed_mm_s=self._config.travel_speed_mm_s,
                enforce_bounds=True,
                check_job_events=True,
            )
            return unit_scale, absolute_mode, modal_draw_feed_mm_s, (not ok)

        if cmd in ("G0", "G1"):
            is_travel = cmd == "G0"

            if "F" in params and params["F"] > 0:
                feed_mm_s = (params["F"] * unit_scale) / 60.0
                if not is_travel:
                    modal_draw_feed_mm_s = feed_mm_s
            else:
                feed_mm_s = self._config.travel_speed_mm_s if is_travel else modal_draw_feed_mm_s

            # Gestione asse Z (convenzione gcode.py: Z <= 0.05 -> Penna Giù, Z > 0.05 -> Penna Su)
            if "Z" in params:
                z_mm = params["Z"] * unit_scale
                want_down = z_mm <= 0.05
                self._set_pen_internal(want_down)

            if "X" in params or "Y" in params:
                if absolute_mode:
                    target_x = (params["X"] * unit_scale) if "X" in params else self.x_mm
                    target_y = (params["Y"] * unit_scale) if "Y" in params else self.y_mm
                else:
                    target_x = self.x_mm + (params.get("X", 0.0) * unit_scale)
                    target_y = self.y_mm + (params.get("Y", 0.0) * unit_scale)

                ok = self._move_linear_internal(
                    target_x=target_x,
                    target_y=target_y,
                    speed_mm_s=feed_mm_s,
                    enforce_bounds=True,
                    check_job_events=True,
                )
                return unit_scale, absolute_mode, modal_draw_feed_mm_s, (not ok)

        return unit_scale, absolute_mode, modal_draw_feed_mm_s, False

    # ------------------------------------------------------------------
    # Motore di movimento: Bresenham 2D + Rampa Trapezoidale
    # ------------------------------------------------------------------
    def _validate_and_clamp_bounds(self, x_mm: float, y_mm: float) -> tuple[float, float]:
        cfg = self._config
        tol = cfg.bounds_tolerance_mm
        if (
            x_mm < -tol
            or x_mm > cfg.paper_width_mm + tol
            or y_mm < -tol
            or y_mm > cfg.paper_height_mm + tol
        ):
            raise PlotterBoundsError(
                f"Coordinata ({x_mm:.2f}, {y_mm:.2f}) mm fuori dai limiti A4 "
                f"[0..{cfg.paper_width_mm:.0f} x 0..{cfg.paper_height_mm:.0f}] mm"
            )
        clamped_x = max(0.0, min(cfg.paper_width_mm, x_mm))
        clamped_y = max(0.0, min(cfg.paper_height_mm, y_mm))
        return clamped_x, clamped_y

    def _move_linear_internal(
        self,
        target_x: float,
        target_y: float,
        speed_mm_s: float,
        enforce_bounds: bool = True,
        check_job_events: bool = False,
    ) -> bool:
        """
        Muove simultaneamente X e Y lungo un segmento rettilineo usando Bresenham 2D
        con profilo di velocità trapezoidale. Restituisce False se interrotto da Stop.
        """
        if enforce_bounds:
            target_x, target_y = self._validate_and_clamp_bounds(target_x, target_y)

        cfg = self._config
        spm_x = cfg.steps_per_mm_x
        spm_y = cfg.steps_per_mm_y

        target_sx = round(target_x * spm_x)
        target_sy = round(target_y * spm_y)

        dx = target_sx - self._step_x
        dy = target_sy - self._step_y
        abs_dx = abs(dx)
        abs_dy = abs(dy)
        major = max(abs_dx, abs_dy)

        if major == 0:
            return True

        step_sign_x = 1 if dx >= 0 else -1
        step_sign_y = 1 if dy >= 0 else -1

        hw_dir_x = (step_sign_x < 0) if cfg.invert_x else (step_sign_x > 0)
        hw_dir_y = (step_sign_y < 0) if cfg.invert_y else (step_sign_y > 0)

        if abs_dx > 0:
            self._hardware.set_direction("x", hw_dir_x)
        if abs_dy > 0:
            self._hardware.set_direction("y", hw_dir_y)

        # Velocità euclidea lungo il segmento (evita accelerazioni √2 sulle diagonali)
        dist_mm = math.hypot(dx / spm_x, dy / spm_y)
        mm_per_major = dist_mm / major

        v_target = min(cfg.max_speed_mm_s, max(cfg.min_speed_mm_s, speed_mm_s))
        v0 = min(v_target, cfg.min_speed_mm_s)
        v0_sq = v0 * v0
        two_a = 2.0 * cfg.accel_mm_s2
        pulse_s = cfg.step_pulse_us / 1_000_000.0

        x_is_major = abs_dx >= abs_dy
        err = (abs_dx // 2) if x_is_major else (abs_dy // 2)

        for i in range(major):
            if check_job_events and self._check_pause_and_stop(
                reassert_dirs=(hw_dir_x if abs_dx > 0 else None, hw_dir_y if abs_dy > 0 else None)
            ):
                return False

            if x_is_major:
                do_x = True
                err -= abs_dy
                if err < 0:
                    do_y = True
                    err += abs_dx
                else:
                    do_y = False
            else:
                do_y = True
                err -= abs_dx
                if err < 0:
                    do_x = True
                    err += abs_dy
                else:
                    do_x = False

            self._hardware.step_axes(do_x, do_y, cfg.step_pulse_us)
            if do_x:
                self._step_x += step_sign_x
            if do_y:
                self._step_y += step_sign_y

            # Rampa trapezoidale (accelerazione -> crociera -> decelerazione)
            s_done = (i + 0.5) * mm_per_major
            s_rem = (major - i - 0.5) * mm_per_major
            v_accel = math.sqrt(v0_sq + two_a * s_done)
            v_decel = math.sqrt(v0_sq + two_a * s_rem)
            v_curr = min(v_target, v_accel, v_decel)

            step_period_s = mm_per_major / v_curr
            wait_s = step_period_s - pulse_s
            if wait_s > 0:
                self._hardware.sleep(wait_s)

        return True

    def _set_pen_internal(self, down: bool, force: bool = False) -> None:
        if not force and self._pen_down == down:
            return
        cfg = self._config
        angle = cfg.pen_down_angle if down else cfg.pen_up_angle
        dwell = cfg.pen_down_dwell_s if down else cfg.pen_up_dwell_s

        self._hardware.set_servo_angle(angle)
        if dwell > 0:
            self._hardware.sleep(dwell)
        if cfg.detach_servo_after_move:
            self._hardware.detach_servo()
        self._pen_down = down

    def _enable_motors_internal(self, enabled: bool) -> None:
        self._hardware.enable_motors(enabled)
        self._motors_enabled = enabled

    def _check_pause_and_stop(
        self,
        reassert_dirs: tuple[bool | None, bool | None] | None = None,
    ) -> bool:
        """
        Controlla Stop e Pausa nel loop di esecuzione.
        Restituisce True se il job deve interrompersi immediatamente.
        """
        if self._stop_event.is_set():
            return True

        if self._pause_event.is_set():
            was_down = self._pen_down
            if was_down:
                self._set_pen_internal(False, force=True)

            self._resume_event.wait()

            if self._stop_event.is_set():
                return True

            self._enable_motors_internal(True)
            if reassert_dirs is not None:
                dir_x, dir_y = reassert_dirs
                if dir_x is not None:
                    self._hardware.set_direction("x", dir_x)
                if dir_y is not None:
                    self._hardware.set_direction("y", dir_y)
            if was_down:
                self._set_pen_internal(True, force=True)

        return self._stop_event.is_set()

    def _require_idle(self, message: str) -> None:
        if self._state not in (PlotterState.IDLE, PlotterState.ERROR):
            raise PlotterBusyError(f"Plotter occupato ({self._state.value}): {message}")

    @staticmethod
    def _strip_comments(line: str) -> str:
        no_semi = line.split(";", 1)[0]
        no_paren = _PAREN_COMMENT_RE.sub("", no_semi)
        return no_paren.strip().upper()


_controller_singleton: PlotterController | None = None
_controller_singleton_lock = threading.Lock()


def get_plotter_controller() -> PlotterController:
    """Restituisce l'istanza singleton del controller (inizializzazione lazy)."""
    global _controller_singleton
    with _controller_singleton_lock:
        if _controller_singleton is None:
            _controller_singleton = PlotterController()
        return _controller_singleton
