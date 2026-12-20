import { Component, EventEmitter, OnInit, Output, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { PlotterConfig, PlotterService } from '../services/plotter.service';

@Component({
  selector: 'app-plotter-control',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './plotter-control.component.html'
})
export class PlotterControlComponent implements OnInit {
  @Output() close = new EventEmitter<void>();

  activeTab = signal<'control' | 'calibration'>('control');
  jogStepMm = signal<number>(1);
  allowFreeJog = signal<boolean>(true);

  // Calibrazione locale (editabile prima di salvare)
  testAngle = signal<number>(0);
  draftPenUp = signal<number>(35);
  draftPenDown = signal<number>(-15);
  draftPenUpDwell = signal<number>(0.2);
  draftPenDownDwell = signal<number>(0.28);
  draftDetachServo = signal<boolean>(true);

  draftMicrostepping = signal<number>(16);
  draftInvertX = signal<boolean>(false);
  draftInvertY = signal<boolean>(false);
  draftDrawSpeed = signal<number>(20);
  draftTravelSpeed = signal<number>(50);
  draftAccel = signal<number>(150);

  feedbackMsg = signal<string | null>(null);
  isSaving = signal<boolean>(false);

  readonly stepOptions = [0.5, 1, 5, 10];
  readonly microstepOptions = [1, 2, 4, 8, 16, 32];

  constructor(public plotter: PlotterService) {}

  ngOnInit(): void {
    this.plotter.refreshStatus().subscribe({ error: () => {} });
    this.loadDraftFromBackend();
  }

  private loadDraftFromBackend(): void {
    this.plotter.loadConfig().subscribe({
      next: (cfg) => this.applyConfigToDraft(cfg),
      error: () => {}
    });
  }

  private applyConfigToDraft(cfg: PlotterConfig): void {
    this.draftPenUp.set(cfg.pen_up_angle);
    this.draftPenDown.set(cfg.pen_down_angle);
    this.testAngle.set(cfg.pen_up_angle);
    this.draftPenUpDwell.set(cfg.pen_up_dwell_s);
    this.draftPenDownDwell.set(cfg.pen_down_dwell_s);
    this.draftDetachServo.set(cfg.detach_servo_after_move);

    this.draftMicrostepping.set(cfg.microstepping);
    this.draftInvertX.set(cfg.invert_x);
    this.draftInvertY.set(cfg.invert_y);
    this.draftDrawSpeed.set(cfg.draw_speed_mm_s);
    this.draftTravelSpeed.set(cfg.travel_speed_mm_s);
    this.draftAccel.set(cfg.accel_mm_s2);
  }

  get calculatedStepsPerMm(): number {
    return (200 * this.draftMicrostepping()) / 40;
  }

  get isJobActive(): boolean {
    const st = this.plotter.status()?.state;
    return st === 'printing' || st === 'paused' || st === 'stopping';
  }

  private showFeedback(msg: string): void {
    this.feedbackMsg.set(msg);
    setTimeout(() => {
      if (this.feedbackMsg() === msg) {
        this.feedbackMsg.set(null);
      }
    }, 3000);
  }

  // --- Controlli Jog & Origine ---
  jog(dxDir: number, dyDir: number): void {
    const step = this.jogStepMm();
    this.plotter.jog(dxDir * step, dyDir * step, !this.allowFreeJog()).subscribe({
      error: () => {}
    });
  }

  home(): void {
    this.plotter.home().subscribe({
      next: () => this.showFeedback('Testina rientrata all\'origine (0, 0).'),
      error: () => {}
    });
  }

  setOrigin(): void {
    this.plotter.setOrigin().subscribe({
      next: () => this.showFeedback('Origine (0, 0) impostata sulla posizione attuale!'),
      error: () => {}
    });
  }

  setCenter(): void {
    this.plotter.setCenter().subscribe({
      next: () => this.showFeedback('Centro A4 (105, 148.5 mm) impostato sulla posizione attuale!'),
      error: () => {}
    });
  }

  setPen(down: boolean): void {
    this.plotter.setPen(down).subscribe({
      next: () => this.showFeedback(down ? 'Penna abbassata.' : 'Penna sollevata.'),
      error: () => {}
    });
  }

  toggleMotors(): void {
    const enabled = !(this.plotter.status()?.motors_enabled ?? false);
    this.plotter.setMotors(enabled).subscribe({
      next: () =>
        this.showFeedback(
          enabled
            ? 'Motori bloccati (ON).'
            : 'Motori sbloccati (OFF): puoi muovere il carrello a mano.'
        ),
      error: () => {}
    });
  }

  pauseJob(): void {
    this.plotter.pause().subscribe({ error: () => {} });
  }

  resumeJob(): void {
    this.plotter.resume().subscribe({ error: () => {} });
  }

  emergencyStop(): void {
    this.plotter.stop().subscribe({
      next: () => this.showFeedback('STOP eseguito: penna alzata e motori rilasciati.'),
      error: () => {}
    });
  }

  clearError(): void {
    this.plotter.clearError().subscribe({ error: () => {} });
  }

  // --- Calibrazione Servo & Cinematica ---
  onTestAngleInput(event: Event): void {
    const val = parseFloat((event.target as HTMLInputElement).value);
    if (!isNaN(val)) {
      this.testAngle.set(val);
    }
  }

  runServoTest(): void {
    this.plotter.testServoAngle(this.testAngle()).subscribe({
      next: (res) => this.showFeedback(`Servo testato a ${res.angle_deg.toFixed(1)}°.`),
      error: () => {}
    });
  }

  applyTestAsPenUp(): void {
    this.draftPenUp.set(this.testAngle());
    this.showFeedback(`Penna SU impostata a ${this.testAngle().toFixed(1)}° (ricorda di salvare).`);
  }

  applyTestAsPenDown(): void {
    this.draftPenDown.set(this.testAngle());
    this.showFeedback(`Penna GIÙ impostata a ${this.testAngle().toFixed(1)}° (ricorda di salvare).`);
  }

  saveCalibration(): void {
    this.isSaving.set(true);
    this.plotter
      .updateConfig({
        pen_up_angle: Number(this.draftPenUp()),
        pen_down_angle: Number(this.draftPenDown()),
        pen_up_dwell_s: Number(this.draftPenUpDwell()),
        pen_down_dwell_s: Number(this.draftPenDownDwell()),
        detach_servo_after_move: this.draftDetachServo(),
        microstepping: Number(this.draftMicrostepping()),
        invert_x: this.draftInvertX(),
        invert_y: this.draftInvertY(),
        draw_speed_mm_s: Number(this.draftDrawSpeed()),
        travel_speed_mm_s: Number(this.draftTravelSpeed()),
        accel_mm_s2: Number(this.draftAccel())
      })
      .subscribe({
        next: (cfg) => {
          this.isSaving.set(false);
          this.applyConfigToDraft(cfg);
          this.showFeedback('Configurazione salvata in plotter_config.json!');
        },
        error: () => {
          this.isSaving.set(false);
        }
      });
  }
}
