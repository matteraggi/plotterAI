#!/usr/bin/env python3
"""
Utility interattiva da terminale (SSH su plotterpi.local) per calibrare gli angoli
esatti di Penna Su e Penna Giù sul servo SG90 (GPIO 19) PRIMA di serrare la squadretta.

Uso:
    cd backend
    python3 scripts/calibrate_servo.py
"""

from pathlib import Path
import sys

# Permette l'esecuzione da qualsiasi directory
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.plotter_config import DEFAULT_CONFIG_PATH, load_plotter_config
from app.services.plotter_controller import PlotterController


def main() -> None:
    cfg = load_plotter_config(DEFAULT_CONFIG_PATH)
    controller = PlotterController(config=cfg, config_path=DEFAULT_CONFIG_PATH)

    print("=== Calibrazione Servo Asse Z (SG90 - GPIO BCM", cfg.pin_servo_z, ") ===")
    print(f"Backend attivo: {controller.hardware.backend_name} (simulato={controller.hardware.is_simulated})")
    print(f"Valori attuali -> Penna SU: {cfg.pen_up_angle}° | Penna GIÙ: {cfg.pen_down_angle}°")
    print(
        "\nComandi:\n"
        "  <numero>  -> muove il servo a quell'angolo [-90 .. +90] (es. 0, 30, -20)\n"
        "  up        -> imposta l'ultimo angolo testato come PENNA SU\n"
        "  down      -> imposta l'ultimo angolo testato come PENNA GIÙ\n"
        "  test      -> alterna SU -> GIÙ -> SU con i valori correnti\n"
        "  save      -> salva in backend/plotter_config.json\n"
        "  q         -> esci\n"
    )

    last_angle = cfg.pen_up_angle
    pen_up = cfg.pen_up_angle
    pen_down = cfg.pen_down_angle

    try:
        while True:
            raw = input(f"[last={last_angle:.1f}° | up={pen_up:.1f}° | down={pen_down:.1f}°] > ").strip().lower()
            if not raw:
                continue
            if raw in ("q", "quit", "exit"):
                break
            if raw == "up":
                pen_up = last_angle
                print(f"-> PENNA SU impostata a {pen_up:.1f}° (digita 'save' per salvare)")
                continue
            if raw == "down":
                pen_down = last_angle
                print(f"-> PENNA GIÙ impostata a {pen_down:.1f}° (digita 'save' per salvare)")
                continue
            if raw == "test":
                controller.update_config({"pen_up_angle": pen_up, "pen_down_angle": pen_down}, persist=False)
                print(f"Test SU ({pen_up:.1f}°)...")
                controller.set_pen(False, force=True)
                print(f"Test GIÙ ({pen_down:.1f}°)...")
                controller.set_pen(True, force=True)
                print(f"Test SU ({pen_up:.1f}°)...")
                controller.set_pen(False, force=True)
                continue
            if raw == "save":
                controller.update_config({"pen_up_angle": pen_up, "pen_down_angle": pen_down}, persist=True)
                print(f"Salvato in {DEFAULT_CONFIG_PATH}!")
                continue

            try:
                angle = float(raw)
                last_angle = controller.test_servo_angle(angle)
                print(f"Servo posizionato a {last_angle:.1f}° (PWM staccato dopo dwell).")
            except ValueError as exc:
                print(f"Errore: {exc}")
    finally:
        controller.close()
        print("Servo rilasciato. Uscita.")


if __name__ == "__main__":
    main()
