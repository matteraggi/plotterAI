from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import time
import unittest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.plotter_config import PlotterConfig, load_plotter_config, save_plotter_config
from app.services.plotter_controller import (
    PlotterBoundsError,
    PlotterBusyError,
    PlotterController,
    PlotterState,
)
from app.services.plotter_hardware import MockPlotterHardware


def make_fast_controller(
    config: PlotterConfig | None = None,
    record_delays: bool = False,
    speed_multiplier: float = 0.0,
) -> tuple[PlotterController, MockPlotterHardware]:
    cfg = config or PlotterConfig(
        microstepping=16,  # 80 step/mm
        simulate=True,
        dry_run_speed_multiplier=speed_multiplier,
    )
    hw = MockPlotterHardware(speed_multiplier=speed_multiplier, record_delays=record_delays)
    ctrl = PlotterController(config=cfg, hardware=hw)
    return ctrl, hw


class TestPlotterConfig(unittest.TestCase):
    def test_default_steps_per_mm_math(self):
        cfg_full = PlotterConfig(microstepping=1)
        self.assertAlmostEqual(cfg_full.steps_per_mm_x, 5.0)
        self.assertAlmostEqual(cfg_full.steps_per_mm_y, 5.0)

        cfg_16 = PlotterConfig(microstepping=16)
        self.assertAlmostEqual(cfg_16.steps_per_mm_x, 80.0)
        self.assertAlmostEqual(cfg_16.steps_per_mm_y, 80.0)

        cfg_override = PlotterConfig(microstepping=16, steps_per_mm_y_override=80.4)
        self.assertAlmostEqual(cfg_override.steps_per_mm_x, 80.0)
        self.assertAlmostEqual(cfg_override.steps_per_mm_y, 80.4)

    def test_persistence_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "plotter_config.json"
            cfg = PlotterConfig(microstepping=8, invert_y=True, pen_up_angle=42.0, pen_down_angle=-12.5)
            save_plotter_config(cfg, cfg_path)
            loaded = load_plotter_config(cfg_path)
            self.assertEqual(loaded.microstepping, 8)
            self.assertTrue(loaded.invert_y)
            self.assertAlmostEqual(loaded.pen_up_angle, 42.0)
            self.assertAlmostEqual(loaded.pen_down_angle, -12.5)
            self.assertAlmostEqual(loaded.steps_per_mm_x, 40.0)

    def test_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            PlotterConfig(microstepping=3).validate()
        with self.assertRaises(ValueError):
            PlotterConfig(pen_up_angle=120.0).validate()
        with self.assertRaises(ValueError):
            PlotterConfig(accel_mm_s2=0.0).validate()


class TestMotionAndBresenham(unittest.TestCase):
    def test_exact_axis_and_diagonal_steps(self):
        ctrl, hw = make_fast_controller()
        # 10 mm in X -> 800 passi; 10 mm in Y -> 800 passi, tutti simultanei (diagonale 45°)
        ctrl.move_to(10.0, 10.0)
        self.assertEqual(hw.telemetry.step_x, 800)
        self.assertEqual(hw.telemetry.step_y, 800)
        self.assertEqual(hw.telemetry.diagonal_steps, 800)
        self.assertAlmostEqual(ctrl.x_mm, 10.0)
        self.assertAlmostEqual(ctrl.y_mm, 10.0)

        # Pendenza arbitraria: da (10, 10) a (35, 22.5) -> dx=25mm (2000), dy=12.5mm (1000)
        ctrl.move_to(35.0, 22.5)
        self.assertEqual(hw.telemetry.step_x, 2800)
        self.assertEqual(hw.telemetry.step_y, 1800)
        self.assertAlmostEqual(ctrl.x_mm, 35.0)
        self.assertAlmostEqual(ctrl.y_mm, 22.5)

        # Ritorno a (0, 0): zero drift cumulativo
        ctrl.home()
        self.assertEqual(hw.telemetry.step_x, 0)
        self.assertEqual(hw.telemetry.step_y, 0)
        self.assertFalse(ctrl.get_status()["pen_down"])
        self.assertFalse(hw.telemetry.motors_enabled)  # auto_disable_motors_on_idle=True

    def test_invert_axis_polarity(self):
        cfg = PlotterConfig(microstepping=1, invert_y=True, simulate=True, dry_run_speed_multiplier=0.0)
        ctrl, hw = make_fast_controller(config=cfg)
        ctrl.move_to(10.0, 10.0)  # 50 passi X, 50 passi Y (invertito su hardware)
        self.assertEqual(hw.telemetry.step_x, 50)
        self.assertEqual(hw.telemetry.step_y, -50)  # polarità fisica invertita
        # Le coordinate logiche restano comunque +10, +10
        self.assertAlmostEqual(ctrl.x_mm, 10.0)
        self.assertAlmostEqual(ctrl.y_mm, 10.0)

    def test_trapezoidal_acceleration_ramp(self):
        cfg = PlotterConfig(
            microstepping=1,  # 5 passi/mm -> 50 mm = 250 passi
            min_speed_mm_s=10.0,
            max_speed_mm_s=60.0,
            travel_speed_mm_s=50.0,
            accel_mm_s2=100.0,
            simulate=True,
            dry_run_speed_multiplier=0.0,
        )
        ctrl, hw = make_fast_controller(config=cfg, record_delays=True)
        ctrl.move_to(50.0, 0.0, is_travel=True)

        delays = hw.telemetry.step_delays_s
        self.assertEqual(len(delays), 250)
        # Il ritardo iniziale (vel bassa) deve essere molto maggiore del ritardo di crociera (al centro)
        self.assertGreater(delays[0], delays[len(delays) // 2] * 2.0)
        # La rampa deve essere simmetrica tra accelerazione e decelerazione
        self.assertAlmostEqual(delays[0], delays[-1], places=6)
        self.assertAlmostEqual(delays[10], delays[-11], places=6)

    def test_soft_limits_enforced(self):
        ctrl, _ = make_fast_controller()
        # Tolleranza di arrotondamento (es. -0.1 mm) viene clampata a 0.0
        ctrl.move_to(-0.1, 297.2)
        self.assertAlmostEqual(ctrl.x_mm, 0.0)
        self.assertAlmostEqual(ctrl.y_mm, 297.0)

        # Oltre tolleranza solleva PlotterBoundsError
        with self.assertRaises(PlotterBoundsError):
            ctrl.move_to(215.0, 10.0)
        with self.assertRaises(PlotterBoundsError):
            ctrl.move_to(10.0, -5.0)

    def test_manual_jog_and_set_origin(self):
        ctrl, hw = make_fast_controller()
        ctrl.jog(dx_mm=15.0, dy_mm=20.0)
        self.assertAlmostEqual(ctrl.x_mm, 15.0)
        self.assertAlmostEqual(ctrl.y_mm, 20.0)

        # Imposta la posizione corrente come nuova origine (0, 0)
        status = ctrl.set_origin()
        self.assertAlmostEqual(status["position"]["x_mm"], 0.0)
        self.assertAlmostEqual(status["position"]["y_mm"], 0.0)
        self.assertEqual(status["position"]["step_x"], 0)
        self.assertEqual(status["position"]["step_y"], 0)

        # Test calibrazione angolo servo
        angle = ctrl.test_servo_angle(22.5, hold_s=0.0)
        self.assertAlmostEqual(angle, 22.5)
        self.assertAlmostEqual(hw.telemetry.last_servo_angle, 22.5)
        self.assertTrue(hw.telemetry.servo_detached)


class TestGCodeExecutionAndStateMachine(unittest.TestCase):
    def test_execute_real_generated_gcode_file(self):
        gcode_path = BACKEND_DIR / "app" / "static" / "generated_1788872692066.gcode"
        self.assertTrue(gcode_path.is_file(), f"File G-Code di test mancante: {gcode_path}")
        gcode_text = gcode_path.read_text(encoding="utf-8")

        ctrl, hw = make_fast_controller()
        ctrl.start_gcode(gcode_text, job_name=gcode_path.name)
        finished = ctrl.wait_for_job(timeout_s=10.0)
        self.assertTrue(finished, "Il job G-Code dry-run non è terminato in tempo")

        status = ctrl.get_status()
        self.assertEqual(status["state"], PlotterState.IDLE.value)
        self.assertEqual(status["job"]["outcome"], "completed")
        self.assertEqual(status["job"]["progress_percent"], 100.0)
        self.assertIsNone(status["last_error"])
        # Alla fine c'è G28 X0 Y0, quindi deve tornare esattamente a (0, 0) con penna alzata
        self.assertAlmostEqual(status["position"]["x_mm"], 0.0)
        self.assertAlmostEqual(status["position"]["y_mm"], 0.0)
        self.assertFalse(status["pen_down"])
        self.assertTrue(hw.telemetry.servo_detached)
        self.assertGreater(hw.telemetry.total_steps_x, 1000)
        self.assertGreater(hw.telemetry.total_steps_y, 1000)
        self.assertGreater(hw.telemetry.simulated_time_s, 1.0)

    def test_pause_resume_and_emergency_stop(self):
        # G-Code lungo a velocità reale (speed_multiplier=5.0) per testare pausa/stop in volo
        lines = [
            "G21",
            "G90",
            "G0 Z5 F3000",
            "G0 X10 Y10 F3000",
            "G1 Z0 F1200",
        ]
        for i in range(40):
            y = 10 + (i % 2) * 150
            lines.append(f"G1 X{10 + i * 2} Y{y} F1200")
        lines.append("G28 X0 Y0")
        gcode = "\n".join(lines)

        cfg = PlotterConfig(
            microstepping=4,
            simulate=True,
            dry_run_speed_multiplier=5.0,
            pen_up_dwell_s=0.01,
            pen_down_dwell_s=0.01,
        )
        ctrl, hw = make_fast_controller(config=cfg, speed_multiplier=5.0)
        ctrl.start_gcode(gcode, job_name="long_test.gcode")

        # Attende che inizi a disegnare
        time.sleep(0.08)
        self.assertEqual(ctrl.state, PlotterState.PRINTING)

        # Jog bloccato durante stampa
        with self.assertRaises(PlotterBusyError):
            ctrl.jog(5.0, 0.0)

        # Pausa -> la penna deve sollevarsi automaticamente
        ctrl.pause()
        time.sleep(0.05)
        self.assertEqual(ctrl.state, PlotterState.PAUSED)
        self.assertFalse(ctrl.get_status()["pen_down"])

        # Riprendi -> torna in PRINTING
        ctrl.resume()
        time.sleep(0.05)
        self.assertEqual(ctrl.state, PlotterState.PRINTING)

        # Stop di emergenza -> interrompe subito, alza penna e torna IDLE con outcome='stopped'
        status = ctrl.stop(wait_timeout_s=3.0)
        self.assertEqual(status["state"], PlotterState.IDLE.value)
        self.assertEqual(status["job"]["outcome"], "stopped")
        self.assertFalse(status["pen_down"])
        self.assertFalse(hw.telemetry.motors_enabled)

    def test_gcode_out_of_bounds_triggers_safe_error_state(self):
        bad_gcode = "\n".join([
            "G21",
            "G90",
            "G0 X10 Y10 F3000",
            "G1 Z0 F1200",
            "G1 X250 Y10 F1200",  # > 210 mm!
        ])
        ctrl, hw = make_fast_controller()
        ctrl.start_gcode(bad_gcode, job_name="oob.gcode")
        ctrl.wait_for_job(timeout_s=5.0)

        status = ctrl.get_status()
        self.assertEqual(status["state"], PlotterState.ERROR.value)
        self.assertEqual(status["job"]["outcome"], "error")
        self.assertIn("fuori dai limiti", status["last_error"])
        # Sicurezza: penna alzata e motori spenti
        self.assertFalse(status["pen_down"])
        self.assertFalse(hw.telemetry.motors_enabled)


if __name__ == "__main__":
    unittest.main()
