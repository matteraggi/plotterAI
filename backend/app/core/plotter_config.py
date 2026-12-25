from __future__ import annotations

from dataclasses import asdict, dataclass, fields
import json
import os
from pathlib import Path
from typing import Any


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "plotter_config.json"


@dataclass
class PlotterConfig:
    """
    Configurazione hardware e cinematica del Mini-Plotter Penna CNC A4 (Raspberry Pi).
    Tutti i parametri sono persistenti su JSON e aggiornabili anche via UI/API.
    """

    # --- Pin GPIO (numerazione BCM / gpiozero) ---
    pin_step_x: int = 23
    pin_dir_x: int = 24
    pin_ena_x: int = 25

    pin_step_y: int = 17
    pin_dir_y: int = 27
    pin_ena_y: int = 22

    # Polarità segnale ENA per singolo asse: True = attivo alto (HIGH abilita), False = attivo basso (LOW abilita)
    enable_x_active_high: bool = False
    enable_y_active_high: bool = True

    pin_servo_z: int = 19  # Pin fisico 35 (SG90 PWM)

    # --- Cinematica Assi X e Y ---
    # NEMA 17 standard = 200 passi/giro, puleggia GT2 20 denti = 40.0 mm/giro
    motor_full_steps: int = 200
    pulley_mm_per_rev: float = 40.0
    microstepping: int = 16  # 1, 2, 4, 8, 16, 32 (es. 16 -> 80 passi/mm)
    steps_per_mm_x_override: float | None = None
    steps_per_mm_y_override: float | None = None

    # Polarità direzione (utile es. per configurazione Y "Belt on Gantry" a omega)
    invert_x: bool = False
    invert_y: bool = False

    # --- Area di Stampa / Soft Limits (foglio in lunghezza su asse X, origine in basso a sinistra) ---
    paper_width_mm: float = 297.0   # A4 orizzontale = 297 mm (A3 = 420 mm)
    paper_height_mm: float = 210.0  # A4 orizzontale = 210 mm (A3 = 297 mm)
    bounds_tolerance_mm: float = 0.5  # tollera piccoli arrotondamenti G-Code clampandoli ai bordi

    # --- Asse Z (SG90 flottante: il servo solleva, il carrello scende per gravità) ---
    pen_up_angle: float = 35.0      # gradi [-90..90] — da calibrare prima di serrare la squadretta
    pen_down_angle: float = -15.0   # gradi [-90..90] — lascia scendere il carrello per gravità
    pen_up_dwell_s: float = 0.20    # attesa dopo sollevamento prima di muovere X/Y
    pen_down_dwell_s: float = 0.28  # attesa leggermente maggiore per discesa a gravità
    servo_min_pulse_us: int = 500   # 0.5 ms tipico SG90
    servo_max_pulse_us: int = 2400  # 2.4 ms tipico SG90
    detach_servo_after_move: bool = True  # stacca PWM dopo il dwell per eliminare jitter/ronzio
    use_pigpio: bool = True         # usa pigpiod se attivo sul Raspberry Pi (PWM hardware stabile)

    # --- Velocità, Rampe e Temporizzazione Stepper ---
    draw_speed_mm_s: float = 20.0    # ~1200 mm/min (match default gcode.py)
    travel_speed_mm_s: float = 50.0  # ~3000 mm/min (match default gcode.py)
    jog_speed_mm_s: float = 35.0
    min_speed_mm_s: float = 8.0      # velocità iniziale/finale della rampa trapezoidale
    max_speed_mm_s: float = 80.0     # tetto massimo di sicurezza
    accel_mm_s2: float = 150.0       # accelerazione lineare (riduce vibrazioni sul braccio Y)
    step_pulse_us: float = 5.0       # durata impulso STEP (>= 2 us per A4988/DRV8825/TMC)
    dir_setup_us: float = 5.0        # attesa dopo cambio DIR prima del primo STEP
    auto_disable_motors_on_idle: bool = True

    # --- Simulazione / Dry-Run ---
    # Se None, legge PLOTTER_SIMULATE da env o fa fallback automatico a Mock fuori dal Raspberry Pi
    simulate: bool | None = None
    dry_run_speed_multiplier: float = 20.0  # >1 accelera i tempi in dry-run; 0 = istantaneo (test)

    @property
    def steps_per_mm_x(self) -> float:
        if self.steps_per_mm_x_override is not None:
            return float(self.steps_per_mm_x_override)
        return (self.motor_full_steps * self.microstepping) / self.pulley_mm_per_rev

    @property
    def steps_per_mm_y(self) -> float:
        if self.steps_per_mm_y_override is not None:
            return float(self.steps_per_mm_y_override)
        return (self.motor_full_steps * self.microstepping) / self.pulley_mm_per_rev

    def validate(self) -> None:
        if self.motor_full_steps <= 0:
            raise ValueError("motor_full_steps deve essere > 0")
        if self.pulley_mm_per_rev <= 0:
            raise ValueError("pulley_mm_per_rev deve essere > 0")
        if self.microstepping not in (1, 2, 4, 8, 16, 32, 64, 128, 256):
            raise ValueError("microstepping deve essere una potenza di 2 (es. 1, 2, 4, 8, 16, 32)")
        if self.steps_per_mm_x <= 0 or self.steps_per_mm_y <= 0:
            raise ValueError("steps_per_mm deve essere > 0")
        if self.paper_width_mm <= 0 or self.paper_height_mm <= 0:
            raise ValueError("Le dimensioni del foglio devono essere > 0")
        if not (-90.0 <= self.pen_up_angle <= 90.0) or not (-90.0 <= self.pen_down_angle <= 90.0):
            raise ValueError("Gli angoli del servo devono essere compresi tra -90 e +90 gradi")
        if self.servo_min_pulse_us <= 0 or self.servo_max_pulse_us <= self.servo_min_pulse_us:
            raise ValueError("Intervallo impulsi servo non valido")
        if self.pen_up_dwell_s < 0 or self.pen_down_dwell_s < 0:
            raise ValueError("I tempi di dwell del servo non possono essere negativi")
        if self.min_speed_mm_s <= 0 or self.max_speed_mm_s < self.min_speed_mm_s:
            raise ValueError("Velocità min/max non valide")
        if self.draw_speed_mm_s <= 0 or self.travel_speed_mm_s <= 0 or self.jog_speed_mm_s <= 0:
            raise ValueError("Le velocità di movimento devono essere > 0")
        if self.accel_mm_s2 <= 0:
            raise ValueError("accel_mm_s2 deve essere > 0")
        if self.step_pulse_us <= 0 or self.dir_setup_us < 0:
            raise ValueError("step_pulse_us deve essere > 0 e dir_setup_us >= 0")
        if self.dry_run_speed_multiplier < 0:
            raise ValueError("dry_run_speed_multiplier deve essere >= 0")

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["steps_per_mm_x"] = round(self.steps_per_mm_x, 4)
        data["steps_per_mm_y"] = round(self.steps_per_mm_y, 4)
        return data

    def to_persisted_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlotterConfig:
        valid_fields = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        cfg = cls(**filtered)
        cfg.validate()
        return cfg

    def with_updates(self, updates: dict[str, Any]) -> PlotterConfig:
        merged = self.to_persisted_dict()
        valid_fields = {f.name for f in fields(self)}
        unknown = [k for k in updates.keys() if k not in valid_fields]
        if unknown:
            raise ValueError(f"Parametri di configurazione sconosciuti: {', '.join(unknown)}")
        merged.update(updates)
        return PlotterConfig.from_dict(merged)


def resolve_simulate_flag(config: PlotterConfig) -> bool | None:
    """Restituisce True/False se forzato da config o env PLOTTER_SIMULATE, altrimenti None (auto)."""
    if config.simulate is not None:
        return config.simulate
    env_val = os.getenv("PLOTTER_SIMULATE")
    if env_val is None or env_val.strip() == "":
        return None
    return env_val.strip().lower() in ("1", "true", "yes", "on")


def load_plotter_config(config_path: Path | str | None = None) -> PlotterConfig:
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    if path.is_file():
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return PlotterConfig.from_dict(raw)

    cfg = PlotterConfig()
    cfg.validate()
    return cfg


def save_plotter_config(config: PlotterConfig, config_path: Path | str | None = None) -> Path:
    config.validate()
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(config.to_persisted_dict(), f, indent=2)
    os.replace(tmp_path, path)
    return path
