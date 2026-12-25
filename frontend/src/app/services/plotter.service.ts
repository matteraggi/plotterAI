import { Injectable, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, tap, catchError, throwError } from 'rxjs';

export type PlotterState = 'idle' | 'printing' | 'paused' | 'stopping' | 'error';

export interface PlotterStatus {
  state: PlotterState;
  simulated: boolean;
  hardware_backend: string;
  position: {
    x_mm: number;
    y_mm: number;
    step_x: number;
    step_y: number;
  };
  pen_down: boolean;
  motors_enabled: boolean;
  limits: {
    width_mm: number;
    height_mm: number;
  };
  job: {
    name: string | null;
    current_line: number;
    total_lines: number;
    progress_percent: number;
    elapsed_s: number;
    outcome: 'completed' | 'stopped' | 'error' | null;
  };
  last_error: string | null;
}

export interface PlotterConfig {
  pin_step_x: number;
  pin_dir_x: number;
  pin_ena_x: number;
  pin_step_y: number;
  pin_dir_y: number;
  pin_ena_y: number;
  pin_servo_z: number;
  motor_full_steps: number;
  pulley_mm_per_rev: number;
  microstepping: number;
  steps_per_mm_x_override: number | null;
  steps_per_mm_y_override: number | null;
  steps_per_mm_x?: number;
  steps_per_mm_y?: number;
  invert_x: boolean;
  invert_y: boolean;
  paper_width_mm: number;
  paper_height_mm: number;
  bounds_tolerance_mm: number;
  pen_up_angle: number;
  pen_down_angle: number;
  pen_up_dwell_s: number;
  pen_down_dwell_s: number;
  servo_min_pulse_us: number;
  servo_max_pulse_us: number;
  detach_servo_after_move: boolean;
  use_pigpio: boolean;
  draw_speed_mm_s: number;
  travel_speed_mm_s: number;
  jog_speed_mm_s: number;
  min_speed_mm_s: number;
  max_speed_mm_s: number;
  accel_mm_s2: number;
  step_pulse_us: number;
  dir_setup_us: number;
  auto_disable_motors_on_idle: boolean;
  simulate: boolean | null;
  dry_run_speed_multiplier: number;
}

@Injectable({
  providedIn: 'root'
})
export class PlotterService {
  private readonly baseUrl = '/plotter';

  status = signal<PlotterStatus | null>(null);
  config = signal<PlotterConfig | null>(null);
  isConnected = signal(false);
  isBusy = signal(false);
  lastError = signal<string | null>(null);

  private pollTimer: ReturnType<typeof setTimeout> | null = null;
  private isPolling = false;

  constructor(private http: HttpClient) {}

  startPolling(): void {
    if (this.isPolling) return;
    this.isPolling = true;
    this.schedulePoll(0);
  }

  stopPolling(): void {
    this.isPolling = false;
    if (this.pollTimer !== null) {
      clearTimeout(this.pollTimer);
      this.pollTimer = null;
    }
  }

  private schedulePoll(delayMs: number): void {
    if (!this.isPolling) return;
    if (this.pollTimer !== null) {
      clearTimeout(this.pollTimer);
    }
    this.pollTimer = setTimeout(() => {
      if (!this.isPolling) return;
      this.http.get<PlotterStatus>(`${this.baseUrl}/status`).subscribe({
        next: (st) => {
          this.status.set(st);
          this.isConnected.set(true);
          const active = st.state === 'printing' || st.state === 'paused' || st.state === 'stopping';
          this.schedulePoll(active ? 500 : 2500);
        },
        error: () => {
          this.isConnected.set(false);
          this.schedulePoll(4000);
        }
      });
    }, delayMs);
  }

  refreshStatus(): Observable<PlotterStatus> {
    return this.http.get<PlotterStatus>(`${this.baseUrl}/status`).pipe(
      tap((st) => {
        this.status.set(st);
        this.isConnected.set(true);
      }),
      catchError((err) => {
        this.isConnected.set(false);
        return throwError(() => err);
      })
    );
  }

  loadConfig(): Observable<PlotterConfig> {
    return this.http.get<PlotterConfig>(`${this.baseUrl}/config`).pipe(
      tap((cfg) => this.config.set(cfg)),
      catchError((err) => this.handleError(err))
    );
  }

  updateConfig(updates: Partial<PlotterConfig>): Observable<PlotterConfig> {
    this.lastError.set(null);
    return this.http.put<PlotterConfig>(`${this.baseUrl}/config`, updates).pipe(
      tap((cfg) => {
        this.config.set(cfg);
        this.refreshStatus().subscribe();
      }),
      catchError((err) => this.handleError(err))
    );
  }

  startPrint(payload: {
    gcode_filename?: string;
    gcode_content?: string;
    job_name?: string;
    paper_width_mm?: number;
    paper_height_mm?: number;
  }): Observable<PlotterStatus> {
    this.lastError.set(null);
    return this.http.post<PlotterStatus>(`${this.baseUrl}/start`, payload).pipe(
      tap((st) => {
        this.status.set(st);
        this.isConnected.set(true);
        if (this.isPolling) {
          this.schedulePoll(400);
        }
      }),
      catchError((err) => this.handleError(err))
    );
  }

  pause(): Observable<PlotterStatus> {
    return this.postStatus('/pause');
  }

  resume(): Observable<PlotterStatus> {
    return this.postStatus('/resume');
  }

  stop(): Observable<PlotterStatus> {
    return this.postStatus('/stop');
  }

  clearError(): Observable<PlotterStatus> {
    return this.postStatus('/clear-error');
  }

  jog(dx_mm: number, dy_mm: number, enforce_bounds = true): Observable<PlotterStatus> {
    return this.postStatus('/jog', { dx_mm, dy_mm, enforce_bounds });
  }

  home(): Observable<PlotterStatus> {
    return this.postStatus('/home');
  }

  setOrigin(): Observable<PlotterStatus> {
    return this.postStatus('/set-origin');
  }

  setCenter(): Observable<PlotterStatus> {
    return this.postStatus('/set-center');
  }

  setPen(down: boolean): Observable<PlotterStatus> {
    return this.postStatus('/pen', { down, force: true });
  }

  setMotors(enabled: boolean): Observable<PlotterStatus> {
    return this.postStatus('/motors', { enabled });
  }

  testServoAngle(angle_deg: number, hold_s = 0.35): Observable<{ angle_deg: number; status: PlotterStatus }> {
    this.lastError.set(null);
    return this.http.post<{ angle_deg: number; status: PlotterStatus }>(
      `${this.baseUrl}/servo/test`,
      { angle_deg, hold_s }
    ).pipe(
      tap((res) => {
        if (res.status) {
          this.status.set(res.status);
        }
      }),
      catchError((err) => this.handleError(err))
    );
  }

  private postStatus(path: string, body: Record<string, unknown> = {}): Observable<PlotterStatus> {
    this.lastError.set(null);
    this.isBusy.set(true);
    return this.http.post<PlotterStatus>(`${this.baseUrl}${path}`, body).pipe(
      tap((st) => {
        this.isBusy.set(false);
        this.status.set(st);
        this.isConnected.set(true);
      }),
      catchError((err) => {
        this.isBusy.set(false);
        return this.handleError(err);
      })
    );
  }

  private handleError(err: any) {
    const msg = err?.error?.detail || err?.message || 'Errore di comunicazione con il plotter.';
    this.lastError.set(msg);
    return throwError(() => err);
  }
}
