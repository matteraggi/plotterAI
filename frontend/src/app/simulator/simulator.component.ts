import {
  Component,
  Input,
  Output,
  EventEmitter,
  OnInit,
  AfterViewInit,
  OnDestroy,
  OnChanges,
  SimpleChanges,
  ElementRef,
  ViewChild,
  signal
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { PlotterService } from '../services/plotter.service';

export interface GCodeSegment {
  type: 'draw' | 'travel';
  x1: number;
  y1: number;
  z1: number;
  x2: number;
  y2: number;
  z2: number;
  length: number; // in mm
  feedrate: number; // mm/min
  durationSeconds: number;
  lineNumber: number;
}

export interface SimulatorStats {
  totalDrawLengthMm: number;
  totalTravelLengthMm: number;
  totalTimeSeconds: number;
  penLifts: number;
  commandCount: number;
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
}

@Component({
  selector: 'app-simulator',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './simulator.component.html'
})
export class SimulatorComponent implements OnInit, AfterViewInit, OnDestroy, OnChanges {
  @Input() gcodeText: string = '';
  @Input() gcodeUrl: string = '';
  @Input() gcodeFilename: string = '';
  @Input() svgUrl: string = '';
  @Input() svgFilename: string = '';
  @Input() apiBaseUrl: string = '';
  @Input() penWidthMm: number = 0.5;
  @Input() fillMode: string = 'hybrid';
  @Input() epsilon: number = 1.2;
  @Input() paperFormat: string = 'A4';
  @Input() paperWidthMm: number = 297;
  @Input() paperHeightMm: number = 210;

  @Output() close = new EventEmitter<void>();
  @Output() editParameters = new EventEmitter<void>();
  @Output() openPlotterControl = new EventEmitter<void>();

  isStartingPlot = signal(false);
  plotFeedbackError = signal<string | null>(null);

  constructor(public plotter: PlotterService) {}

  @ViewChild('plotterCanvas', { static: false }) canvasRef!: ElementRef<HTMLCanvasElement>;
  @ViewChild('canvasContainer', { static: false }) containerRef!: ElementRef<HTMLDivElement>;

  // Paper dimensions in mm (default A4 landscape: 297x210)
  // Now configured via @Input() paperWidthMm / paperHeightMm

  // Parsed data
  segments: GCodeSegment[] = [];
  stats: SimulatorStats = {
    totalDrawLengthMm: 0,
    totalTravelLengthMm: 0,
    totalTimeSeconds: 0,
    penLifts: 0,
    commandCount: 0,
    minX: 0,
    maxX: 0,
    minY: 0,
    maxY: 0
  };

  // State Signals
  isPlaying = signal(false);
  currentSegmentIndex = signal(0);
  playbackSpeed = signal(5); // 1x, 2x, 5x, 10x, 20x, 50x
  showTravelMoves = signal(true);
  showGrid = signal(true);

  speeds = [1, 2, 5, 10, 20, 50];

  // Sizing & Render caching
  private resizeObserver: ResizeObserver | null = null;
  private currentCssW: number = 0;
  private currentCssH: number = 0;
  private animationFrameId: number | null = null;
  private lastFrameTime: number = 0;

  ngOnInit() {
    this.parseAndInit();
  }

  ngAfterViewInit() {
    const container = this.containerRef?.nativeElement;
    if (container) {
      this.resizeObserver = new ResizeObserver(() => {
        this.handleResize();
      });
      this.resizeObserver.observe(container);
    }
    // Initial size calculation
    setTimeout(() => this.handleResize(), 50);
  }

  ngOnChanges(changes: SimpleChanges) {
    if (changes['gcodeText'] && !changes['gcodeText'].firstChange) {
      this.parseAndInit();
      this.drawCanvas();
    }
  }

  ngOnDestroy() {
    this.stopAnimation();
    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }
  }

  private parseAndInit() {
    if (!this.gcodeText) return;
    this.parseGCode(this.gcodeText);
    this.currentSegmentIndex.set(this.segments.length); // Default: show full finished drawing
  }

  // --- G-CODE PARSER ---
  parseGCode(gcode: string) {
    const lines = gcode.split(/\r?\n/);
    const parsedSegments: GCodeSegment[] = [];

    let currX = 0;
    let currY = 0;
    let currZ = 5.0; // Assume pen starts up
    let currF = 3000;

    let drawMm = 0;
    let travelMm = 0;
    let totalSec = 0;
    let penLifts = 0;

    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;

    for (let i = 0; i < lines.length; i++) {
      const rawLine = lines[i].trim();
      if (!rawLine || rawLine.startsWith(';')) continue;

      // Extract command without inline comment
      const codePart = rawLine.split(';')[0].trim().toUpperCase();
      if (!codePart) continue;

      const isG0 = codePart.startsWith('G0') || codePart.startsWith('G00');
      const isG1 = codePart.startsWith('G1') || codePart.startsWith('G01');

      if (!isG0 && !isG1) continue;

      const xMatch = codePart.match(/X([-\d.]+)/);
      const yMatch = codePart.match(/Y([-\d.]+)/);
      const zMatch = codePart.match(/Z([-\d.]+)/);
      const fMatch = codePart.match(/F([-\d.]+)/);

      if (fMatch) currF = parseFloat(fMatch[1]);

      const prevX = currX;
      const prevY = currY;
      const prevZ = currZ;

      const targetX = xMatch ? parseFloat(xMatch[1]) : currX;
      const targetY = yMatch ? parseFloat(yMatch[1]) : currY;
      const targetZ = zMatch ? parseFloat(zMatch[1]) : currZ;

      const dx = targetX - prevX;
      const dy = targetY - prevY;
      const dz = targetZ - prevZ;
      const dist = Math.sqrt(dx * dx + dy * dy);

      // Detect pen lift (Z moved from <= 0 to > 0)
      if (prevZ <= 0.05 && targetZ > 0.05) {
        penLifts++;
      }

      // Determine segment type:
      // If both start and target Z are <= 0, it's a DRAW move
      const isDraw = prevZ <= 0.05 && targetZ <= 0.05 && dist > 0.001;
      const isTravel = !isDraw && (dist > 0.001 || Math.abs(dz) > 0.01);

      if (isDraw || isTravel) {
        const feedrate = currF > 0 ? currF : (isDraw ? 1200 : 3000);
        const moveSec = (dist / (feedrate / 60)) + (Math.abs(dz) > 0 ? 0.15 : 0);

        if (isDraw) {
          drawMm += dist;
          minX = Math.min(minX, targetX, prevX);
          maxX = Math.max(maxX, targetX, prevX);
          minY = Math.min(minY, targetY, prevY);
          maxY = Math.max(maxY, targetY, prevY);
        } else {
          travelMm += dist;
        }

        totalSec += moveSec;

        parsedSegments.push({
          type: isDraw ? 'draw' : 'travel',
          x1: prevX,
          y1: prevY,
          z1: prevZ,
          x2: targetX,
          y2: targetY,
          z2: targetZ,
          length: dist,
          feedrate: feedrate,
          durationSeconds: moveSec,
          lineNumber: i + 1
        });
      }

      currX = targetX;
      currY = targetY;
      currZ = targetZ;
    }

    this.segments = parsedSegments;
    this.stats = {
      totalDrawLengthMm: drawMm,
      totalTravelLengthMm: travelMm,
      totalTimeSeconds: totalSec,
      penLifts: penLifts,
      commandCount: lines.length,
      minX: minX === Infinity ? 0 : minX,
      maxX: maxX === -Infinity ? 0 : maxX,
      minY: minY === Infinity ? 0 : minY,
      maxY: maxY === -Infinity ? 0 : maxY
    };
  }

  // --- RESIZING & CANVAS RENDERING ---
  handleResize() {
    const container = this.containerRef?.nativeElement;
    const canvas = this.canvasRef?.nativeElement;
    if (!container || !canvas) return;

    const rect = container.getBoundingClientRect();
    const pad = rect.width < 500 ? 8 : 24;
    const availW = Math.max(120, rect.width - pad * 2);
    const availH = Math.max(120, rect.height - pad * 2);

    const a4Aspect = this.paperWidthMm / this.paperHeightMm; // 210 / 297 ≈ 0.707

    let cssW = availW;
    let cssH = availW / a4Aspect;

    if (cssH > availH) {
      cssH = availH;
      cssW = availH * a4Aspect;
    }

    this.currentCssW = Math.floor(cssW);
    this.currentCssH = Math.floor(cssH);

    // Explicitly lock canvas CSS size so it never triggers layout changes
    canvas.style.width = `${this.currentCssW}px`;
    canvas.style.height = `${this.currentCssH}px`;

    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.floor(this.currentCssW * dpr);
    canvas.height = Math.floor(this.currentCssH * dpr);

    this.drawCanvas();
  }

  drawCanvas() {
    const canvas = this.canvasRef?.nativeElement;
    if (!canvas || this.currentCssW === 0 || this.currentCssH === 0) return;

    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;

    ctx.save();
    ctx.scale(dpr, dpr);

    const w = this.currentCssW;
    const h = this.currentCssH;

    // 1. Draw Paper Sheet (A4 pure white)
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, w, h);

    const scale = w / this.paperWidthMm; // Scale factor: pixels per mm

    // 2. Optional 10mm Grid
    if (this.showGrid()) {
      ctx.strokeStyle = '#e2e8f0'; // Slate-200 faint line
      ctx.lineWidth = 0.5;
      // Vertical grid lines every 10mm
      for (let x = 10; x < this.paperWidthMm; x += 10) {
        const gx = x * scale;
        ctx.beginPath();
        ctx.moveTo(gx, 0);
        ctx.lineTo(gx, h);
        ctx.stroke();
      }
      // Horizontal grid lines every 10mm
      for (let y = 10; y < this.paperHeightMm; y += 10) {
        const gy = y * scale;
        ctx.beginPath();
        ctx.moveTo(0, gy);
        ctx.lineTo(w, gy);
        ctx.stroke();
      }
    }

    // Helper coordinate conversion:
    // CNC: Y=0 is bottom of sheet, Y=297 is top. Canvas: Y=0 is top.
    const toCanvasX = (mmX: number) => mmX * scale;
    const toCanvasY = (mmY: number) => (this.paperHeightMm - mmY) * scale;

    // 3. Draw Segments up to currentSegmentIndex
    const maxIdx = Math.min(this.currentSegmentIndex(), this.segments.length);

    // Pass A: Draw Travel moves (G0) in dashed red if enabled
    if (this.showTravelMoves()) {
      ctx.strokeStyle = 'rgba(239, 68, 68, 0.6)'; // Red-500 semi-transparent
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);

      ctx.beginPath();
      for (let i = 0; i < maxIdx; i++) {
        const seg = this.segments[i];
        if (seg.type === 'travel') {
          ctx.moveTo(toCanvasX(seg.x1), toCanvasY(seg.y1));
          ctx.lineTo(toCanvasX(seg.x2), toCanvasY(seg.y2));
        }
      }
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // Pass B: Draw Actual Lines (G1) in solid deep charcoal ink
    ctx.strokeStyle = '#09090b'; // Zinc-950 solid ink
    const simulatedPenWidthPx = Math.max(0.7, (this.penWidthMm || 0.5) * scale);
    ctx.lineWidth = simulatedPenWidthPx;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';

    ctx.beginPath();
    for (let i = 0; i < maxIdx; i++) {
      const seg = this.segments[i];
      if (seg.type === 'draw') {
        ctx.moveTo(toCanvasX(seg.x1), toCanvasY(seg.y1));
        ctx.lineTo(toCanvasX(seg.x2), toCanvasY(seg.y2));
      }
    }
    ctx.stroke();

    // 4. Draw Current Pen Position (Indicator Dot)
    if (maxIdx > 0 && maxIdx <= this.segments.length) {
      const currentSeg = this.segments[maxIdx - 1];
      const penX = toCanvasX(currentSeg.x2);
      const penY = toCanvasY(currentSeg.y2);
      const isPenDown = currentSeg.z2 <= 0.05;

      // Outer glow
      ctx.beginPath();
      ctx.arc(penX, penY, 6, 0, Math.PI * 2);
      ctx.fillStyle = isPenDown ? 'rgba(16, 185, 129, 0.35)' : 'rgba(249, 115, 22, 0.35)';
      ctx.fill();

      // Inner dot
      ctx.beginPath();
      ctx.arc(penX, penY, 3, 0, Math.PI * 2);
      ctx.fillStyle = isPenDown ? '#10b981' : '#f97316';
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1;
      ctx.stroke();
    }

    ctx.restore();
  }

  // --- PLAYBACK CONTROLLER ---
  togglePlay() {
    if (this.isPlaying()) {
      this.pause();
    } else {
      this.play();
    }
  }

  play() {
    if (this.currentSegmentIndex() >= this.segments.length) {
      this.currentSegmentIndex.set(0);
    }
    this.isPlaying.set(true);
    this.lastFrameTime = performance.now();
    this.scheduleNextFrame();
  }

  pause() {
    this.isPlaying.set(false);
    this.stopAnimation();
  }

  restart() {
    this.pause();
    this.currentSegmentIndex.set(0);
    this.drawCanvas();
  }

  private scheduleNextFrame() {
    this.animationFrameId = requestAnimationFrame((timestamp) => {
      if (!this.isPlaying()) return;

      const dt = (timestamp - this.lastFrameTime) / 1000;
      this.lastFrameTime = timestamp;

      const speed = this.playbackSpeed();
      const advanceSegments = Math.max(1, Math.round(speed * dt * 45));

      const nextIdx = this.currentSegmentIndex() + advanceSegments;
      if (nextIdx >= this.segments.length) {
        this.currentSegmentIndex.set(this.segments.length);
        this.isPlaying.set(false);
        this.drawCanvas();
      } else {
        this.currentSegmentIndex.set(nextIdx);
        this.drawCanvas();
        this.scheduleNextFrame();
      }
    });
  }

  private stopAnimation() {
    if (this.animationFrameId !== null) {
      cancelAnimationFrame(this.animationFrameId);
      this.animationFrameId = null;
    }
  }

  onSliderChange(event: Event) {
    const val = parseInt((event.target as HTMLInputElement).value, 10);
    this.currentSegmentIndex.set(val);
    this.drawCanvas();
  }

  setSpeed(speed: number) {
    this.playbackSpeed.set(speed);
  }

  toggleTravelMoves() {
    this.showTravelMoves.update(v => !v);
    this.drawCanvas();
  }

  toggleGrid() {
    this.showGrid.update(v => !v);
    this.drawCanvas();
  }

  // --- HELPERS ---
  get progressPercent(): number {
    if (this.segments.length === 0) return 0;
    return Math.round((this.currentSegmentIndex() / this.segments.length) * 100);
  }

  formatTime(seconds: number): string {
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    if (mins === 0) return `${secs}s`;
    return `${mins}m ${secs.toString().padStart(2, '0')}s`;
  }

  downloadGcode() {
    if (this.gcodeText) {
      const blob = new Blob([this.gcodeText], { type: 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = this.gcodeFilename || 'plot.gcode';
      a.click();
      URL.revokeObjectURL(url);
    } else if (this.gcodeUrl) {
      const fullUrl = this.gcodeUrl.startsWith('http') ? this.gcodeUrl : `${this.apiBaseUrl}${this.gcodeUrl}`;
      window.open(fullUrl, '_blank');
    }
  }

  downloadSvg() {
    if (this.svgUrl) {
      const fullUrl = this.svgUrl.startsWith('http') ? this.svgUrl : `${this.apiBaseUrl}${this.svgUrl}`;
      const a = document.createElement('a');
      a.href = fullUrl;
      a.download = this.svgFilename || 'drawing.svg';
      a.target = '_blank';
      a.click();
    }
  }

  handleClose() {
    this.pause();
    this.close.emit();
  }

  get isPlotterActive(): boolean {
    const st = this.plotter.status()?.state;
    return st === 'printing' || st === 'paused' || st === 'stopping';
  }

  startPhysicalPrint() {
    this.plotFeedbackError.set(null);
    this.isStartingPlot.set(true);
    const payload = this.gcodeFilename
      ? {
          gcode_filename: this.gcodeFilename,
          job_name: this.gcodeFilename,
          paper_width_mm: this.paperWidthMm,
          paper_height_mm: this.paperHeightMm
        }
      : {
          gcode_content: this.gcodeText,
          job_name: this.gcodeFilename || 'plot.gcode',
          paper_width_mm: this.paperWidthMm,
          paper_height_mm: this.paperHeightMm
        };

    this.plotter.startPrint(payload).subscribe({
      next: () => {
        this.isStartingPlot.set(false);
      },
      error: (err) => {
        this.isStartingPlot.set(false);
        this.plotFeedbackError.set(
          err?.error?.detail || 'Impossibile avviare la stampa sul plotter.'
        );
      }
    });
  }

  pausePhysicalPrint() {
    this.plotter.pause().subscribe({ error: () => {} });
  }

  resumePhysicalPrint() {
    this.plotter.resume().subscribe({ error: () => {} });
  }

  stopPhysicalPrint() {
    this.plotter.stop().subscribe({ error: () => {} });
  }
}
