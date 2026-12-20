from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import time
from typing import Any

from app.core.plotter_config import PlotterConfig, resolve_simulate_flag


def precise_sleep(seconds: float) -> None:
    """
    Attesa ibrida ad alta precisione per Linux/Raspberry Pi:
    usa time.sleep per la parte grossolana e busy-wait con perf_counter
    per gli ultimi ~1.5 ms, evitando jitter sugli impulsi STEP senza saturare la CPU.
    """
    if seconds <= 0:
        return
    target = time.perf_counter() + seconds
    coarse = seconds - 0.0015
    if coarse > 0:
        time.sleep(coarse)
    while time.perf_counter() < target:
        pass


class PlotterHardware(ABC):
    """Interfaccia astratta (HAL) tra PlotterController e l'hardware GPIO/Mock."""

    is_simulated: bool = False
    backend_name: str = "abstract"

    @abstractmethod
    def enable_motors(self, enabled: bool) -> None:
        """Abilita (True) o disabilita (False) entrambi i driver stepper."""

    @abstractmethod
    def set_direction(self, axis: str, positive: bool) -> None:
        """Imposta il segnale DIR ('x' o 'y') rispettando la polarità fisica."""

    @abstractmethod
    def step_axes(self, step_x: bool, step_y: bool, pulse_us: float) -> None:
        """Genera un impulso STEP sincronizzato su X, Y o entrambi (diagonali)."""

    @abstractmethod
    def set_servo_angle(self, angle_deg: float) -> None:
        """Posiziona il servo SG90 dell'asse Z all'angolo specificato [-90..90]."""

    @abstractmethod
    def detach_servo(self) -> None:
        """Disattiva il segnale PWM sul servo SG90 per eliminare jitter/ronzio."""

    @abstractmethod
    def sleep(self, seconds: float) -> None:
        """Attende l'intervallo indicato (scalabile o saltabile in modalità Dry-Run)."""

    @abstractmethod
    def close(self) -> None:
        """Rilascia in sicurezza tutti i pin GPIO (disabilitando motori e servo)."""


class GpioZeroHardware(PlotterHardware):
    """
    Implementazione reale per Raspberry Pi tramite gpiozero.
    - Stepper X/Y: DigitalOutputDevice (ENA attivo basso: .off() abilita, .on() disabilita)
    - Servo Z (SG90): AngularServo su GPIO 19, con supporto opzionale PiGPIOFactory anti-jitter.
    """

    is_simulated = False
    backend_name = "gpiozero"

    def __init__(self, config: PlotterConfig) -> None:
        from gpiozero import AngularServo, DigitalOutputDevice

        self._config = config
        self._dir_x_state: bool | None = None
        self._dir_y_state: bool | None = None
        self._motors_enabled = False

        # Stepper X
        self._step_x = DigitalOutputDevice(config.pin_step_x, initial_value=False)
        self._dir_x = DigitalOutputDevice(config.pin_dir_x, initial_value=False)
        self._ena_x = DigitalOutputDevice(config.pin_ena_x, initial_value=(not config.enable_x_active_high))

        # Stepper Y
        self._step_y = DigitalOutputDevice(config.pin_step_y, initial_value=False)
        self._dir_y = DigitalOutputDevice(config.pin_dir_y, initial_value=False)
        self._ena_y = DigitalOutputDevice(config.pin_ena_y, initial_value=(not config.enable_y_active_high))

        # Servo Z (SG90 su GPIO 19): tenta PiGPIOFactory se configurato e pigpiod attivo
        servo_factory = None
        if config.use_pigpio:
            try:
                from gpiozero.pins.pigpio import PiGPIOFactory

                servo_factory = PiGPIOFactory()
                self.backend_name = "gpiozero+pigpio"
            except Exception as exc:
                print(
                    f"[PlotterHardware] PiGPIOFactory non disponibile ({exc}), "
                    "uso il PWM standard di gpiozero con detach automatico."
                )

        self._servo_z = AngularServo(
            config.pin_servo_z,
            initial_angle=None,  # evita scatti bruschi all'avvio prima della calibrazione
            min_angle=-90,
            max_angle=90,
            min_pulse_width=config.servo_min_pulse_us / 1_000_000.0,
            max_pulse_width=config.servo_max_pulse_us / 1_000_000.0,
            pin_factory=servo_factory,
        )

    def enable_motors(self, enabled: bool) -> None:
        pin_x_active = enabled if self._config.enable_x_active_high else (not enabled)
        pin_y_active = enabled if self._config.enable_y_active_high else (not enabled)
        if pin_x_active:
            self._ena_x.on()
        else:
            self._ena_x.off()
        if pin_y_active:
            self._ena_y.on()
        else:
            self._ena_y.off()
        self._motors_enabled = enabled

    def set_direction(self, axis: str, positive: bool) -> None:
        axis_l = axis.lower()
        if axis_l == "x":
            if self._dir_x_state is not positive:
                self._dir_x.value = 1 if positive else 0
                self._dir_x_state = positive
                if self._config.dir_setup_us > 0:
                    precise_sleep(self._config.dir_setup_us / 1_000_000.0)
        elif axis_l == "y":
            if self._dir_y_state is not positive:
                self._dir_y.value = 1 if positive else 0
                self._dir_y_state = positive
                if self._config.dir_setup_us > 0:
                    precise_sleep(self._config.dir_setup_us / 1_000_000.0)
        else:
            raise ValueError(f"Asse sconosciuto: {axis}")

    def step_axes(self, step_x: bool, step_y: bool, pulse_us: float) -> None:
        if not step_x and not step_y:
            return
        if step_x:
            self._step_x.on()
        if step_y:
            self._step_y.on()

        precise_sleep(pulse_us / 1_000_000.0)

        if step_x:
            self._step_x.off()
        if step_y:
            self._step_y.off()

    def set_servo_angle(self, angle_deg: float) -> None:
        clamped = max(-90.0, min(90.0, float(angle_deg)))
        self._servo_z.angle = clamped

    def detach_servo(self) -> None:
        self._servo_z.value = None

    def sleep(self, seconds: float) -> None:
        precise_sleep(seconds)

    def close(self) -> None:
        try:
            self.enable_motors(False)
        except Exception:
            pass
        try:
            self.detach_servo()
        except Exception:
            pass
        for dev in (
            self._step_x,
            self._dir_x,
            self._ena_x,
            self._step_y,
            self._dir_y,
            self._ena_y,
            self._servo_z,
        ):
            try:
                dev.close()
            except Exception:
                pass


@dataclass
class MockHardwareTelemetry:
    """Telemetria registrata dal driver simulato per debug e test automatici."""

    step_x: int = 0
    step_y: int = 0
    dir_x_positive: bool = True
    dir_y_positive: bool = True
    motors_enabled: bool = False
    total_steps_x: int = 0
    total_steps_y: int = 0
    diagonal_steps: int = 0
    last_servo_angle: float | None = None
    servo_detached: bool = True
    servo_history: list[float] = field(default_factory=list)
    simulated_time_s: float = 0.0
    step_delays_s: list[float] = field(default_factory=list)


class MockPlotterHardware(PlotterHardware):
    """
    Implementazione Dry-Run per sviluppo e test su PC senza Raspberry Pi.
    Traccia esattamente ogni impulso STEP, direzione e angolo servo.
    """

    is_simulated = True
    backend_name = "mock-dry-run"

    def __init__(
        self,
        speed_multiplier: float = 20.0,
        record_delays: bool = False,
    ) -> None:
        self.speed_multiplier = max(0.0, float(speed_multiplier))
        self.record_delays = record_delays
        self.telemetry = MockHardwareTelemetry()
        self.closed = False

    def enable_motors(self, enabled: bool) -> None:
        self.telemetry.motors_enabled = enabled

    def set_direction(self, axis: str, positive: bool) -> None:
        axis_l = axis.lower()
        if axis_l == "x":
            self.telemetry.dir_x_positive = positive
        elif axis_l == "y":
            self.telemetry.dir_y_positive = positive
        else:
            raise ValueError(f"Asse sconosciuto: {axis}")

    def step_axes(self, step_x: bool, step_y: bool, pulse_us: float) -> None:
        if step_x:
            self.telemetry.step_x += 1 if self.telemetry.dir_x_positive else -1
            self.telemetry.total_steps_x += 1
        if step_y:
            self.telemetry.step_y += 1 if self.telemetry.dir_y_positive else -1
            self.telemetry.total_steps_y += 1
        if step_x and step_y:
            self.telemetry.diagonal_steps += 1
        self.telemetry.simulated_time_s += pulse_us / 1_000_000.0

    def set_servo_angle(self, angle_deg: float) -> None:
        clamped = max(-90.0, min(90.0, float(angle_deg)))
        self.telemetry.last_servo_angle = clamped
        self.telemetry.servo_detached = False
        self.telemetry.servo_history.append(clamped)

    def detach_servo(self) -> None:
        self.telemetry.servo_detached = True

    def sleep(self, seconds: float) -> None:
        if seconds <= 0:
            return
        self.telemetry.simulated_time_s += seconds
        if self.record_delays:
            self.telemetry.step_delays_s.append(seconds)
        if self.speed_multiplier > 0:
            scaled = seconds / self.speed_multiplier
            if scaled >= 0.0005:
                time.sleep(scaled)

    def close(self) -> None:
        self.enable_motors(False)
        self.detach_servo()
        self.closed = True

    def get_summary(self) -> dict[str, Any]:
        return {
            "step_x": self.telemetry.step_x,
            "step_y": self.telemetry.step_y,
            "total_steps_x": self.telemetry.total_steps_x,
            "total_steps_y": self.telemetry.total_steps_y,
            "diagonal_steps": self.telemetry.diagonal_steps,
            "last_servo_angle": self.telemetry.last_servo_angle,
            "servo_detached": self.telemetry.servo_detached,
            "simulated_time_s": round(self.telemetry.simulated_time_s, 3),
        }


def create_plotter_hardware(config: PlotterConfig) -> PlotterHardware:
    """
    Crea il backend hardware appropriato:
    - Se PLOTTER_SIMULATE=true (o config.simulate=True) -> MockPlotterHardware
    - Se PLOTTER_SIMULATE=false (o config.simulate=False) -> GpioZeroHardware (errore se assente)
    - Se None (default auto) -> tenta GpioZeroHardware e ripiega su MockPlotterHardware fuori dal Pi.
    """
    sim_flag = resolve_simulate_flag(config)

    if sim_flag is True:
        print("[PlotterHardware] Modalità Dry-Run (Mock) attiva da configurazione.")
        return MockPlotterHardware(speed_multiplier=config.dry_run_speed_multiplier)

    try:
        hw = GpioZeroHardware(config)
        print(f"[PlotterHardware] Hardware Raspberry Pi inizializzato ({hw.backend_name}).")
        return hw
    except Exception as exc:
        if sim_flag is False:
            raise RuntimeError(
                f"Impossibile inizializzare GPIO reale (simulate=False): {exc}"
            ) from exc
        print(
            f"[PlotterHardware] GPIO Raspberry Pi non disponibile ({exc}). "
            "Fallback automatico a modalità Dry-Run (Mock)."
        )
        return MockPlotterHardware(speed_multiplier=config.dry_run_speed_multiplier)
