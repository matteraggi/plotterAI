import { Component, Input, Output, EventEmitter, signal, ElementRef, ViewChild, OnInit, AfterViewInit, HostListener } from '@angular/core';
import { CommonModule } from '@angular/common';
import { PrintPayload } from '../services/chat.service';

@Component({
  selector: 'app-composer',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './composer.component.html',
  styles: []
})
export class ComposerComponent implements OnInit, AfterViewInit {
  @Input({ required: true }) imageUrl!: string;
  @Input() initialSettings?: Partial<PrintPayload>;
  @Output() cancel = new EventEmitter<void>();
  @Output() print = new EventEmitter<PrintPayload>();

  @ViewChild('workspace') workspaceRef!: ElementRef<HTMLElement>;
  @ViewChild('stage') stageRef?: ElementRef<HTMLElement>;

  // Workspace dimensions as reactive signals
  workspaceWidth = signal(0);
  workspaceHeight = signal(0);

  // Image State as reactive signals
  imgX = signal(0);
  imgY = signal(0);
  imgWidth = signal(200);
  imgHeight = signal(200);
  rotation = signal(0);
  private hasRestoredLayout = false;

  // Paper Format (in lunghezza su asse X: A4 = 297x210 mm, A3 = 420x297 mm)
  paperFormat = signal<'A4' | 'A3'>('A4');
  get paperWidthMm(): number {
    return this.paperFormat() === 'A3' ? 420 : 297;
  }
  get paperHeightMm(): number {
    return this.paperFormat() === 'A3' ? 297 : 210;
  }

  // Pen & Path Calibration State (Defaults equal to current backend hardcodes)
  penWidth = signal<number>(0.5); // Default: 0.5 mm (Media / Standard Bic)
  fillMode = signal<'hybrid' | 'outline' | 'centerline'>('hybrid'); // Default: Hybrid
  curveFidelity = signal<number>(1.2); // Default: 1.2 (Douglas-Peucker epsilon)
  // Aperto di default solo su desktop larghi; su mobile parte chiuso per lasciare visibile il foglio A4
  isSettingsOpen = signal<boolean>(typeof window !== 'undefined' ? window.innerWidth >= 1024 : true);

  // Unified Pointer Dragging & Resizing (Mouse + Touch + Pen)
  isDragging = false;
  isResizing = false;
  private activePointerId: number | null = null;
  dragStartX = 0;
  dragStartY = 0;
  initialImgX = 0;
  initialImgY = 0;

  resizeStartX = 0;
  resizeStartY = 0;
  initialImgWidth = 0;
  initialImgHeight = 0;

  ngOnInit() {
    if (this.initialSettings) {
      if (this.initialSettings.paper_format) this.paperFormat.set(this.initialSettings.paper_format);
      if (this.initialSettings.pen_width_mm !== undefined) this.penWidth.set(this.initialSettings.pen_width_mm);
      if (this.initialSettings.fill_mode !== undefined) this.fillMode.set(this.initialSettings.fill_mode);
      if (this.initialSettings.epsilon !== undefined) this.curveFidelity.set(this.initialSettings.epsilon);
      if (this.initialSettings.rotation !== undefined) this.rotation.set(this.initialSettings.rotation);
    }
    this.calculateWorkspaceSize();
  }

  setPaperFormat(format: 'A4' | 'A3') {
    if (this.paperFormat() === format) return;
    const oldW = this.workspaceWidth();
    const oldMmPerPx = oldW > 0 ? this.paperWidthMm / oldW : 0;
    const savedX = this.imgX() * oldMmPerPx;
    const savedY = this.imgY() * oldMmPerPx;
    const savedW = this.imgWidth() * oldMmPerPx;
    const savedH = this.imgHeight() * oldMmPerPx;

    this.paperFormat.set(format);
    this.calculateWorkspaceSize();

    if (oldMmPerPx > 0 && this.workspaceWidth() > 0) {
      const newPxPerMm = this.workspaceWidth() / this.paperWidthMm;
      this.imgX.set(Math.min(this.workspaceWidth() - 40, Math.round(savedX * newPxPerMm)));
      this.imgY.set(Math.min(this.workspaceHeight() - 40, Math.round(savedY * newPxPerMm)));
      this.imgWidth.set(Math.max(40, Math.round(savedW * newPxPerMm)));
      this.imgHeight.set(Math.max(40, Math.round(savedH * newPxPerMm)));
    }
  }

  ngAfterViewInit() {
    setTimeout(() => this.calculateWorkspaceSize(), 0);
  }

  @HostListener('window:resize')
  onResize() {
    this.calculateWorkspaceSize();
  }

  setPenPreset(width: number) {
    this.penWidth.set(width);
  }

  onPenWidthInput(event: Event) {
    const val = parseFloat((event.target as HTMLInputElement).value);
    if (!isNaN(val)) {
      this.penWidth.set(Math.round(val * 100) / 100);
    }
  }

  setFillMode(mode: 'hybrid' | 'outline' | 'centerline') {
    this.fillMode.set(mode);
  }

  onCurveFidelityInput(event: Event) {
    const val = parseFloat((event.target as HTMLInputElement).value);
    if (!isNaN(val)) {
      this.curveFidelity.set(Math.round(val * 10) / 10);
    }
  }

  resetParameters() {
    this.penWidth.set(0.5);
    this.fillMode.set('hybrid');
    this.curveFidelity.set(1.2);
  }

  toggleSettings() {
    this.isSettingsOpen.update(v => !v);
  }

  calculateWorkspaceSize() {
    const stageEl = this.stageRef?.nativeElement;
    const prevW = this.workspaceWidth();

    let availableWidth: number;
    let availableHeight: number;

    if (stageEl && stageEl.clientWidth > 100 && stageEl.clientHeight > 100) {
      availableWidth = Math.max(stageEl.clientWidth - 24, 180);
      availableHeight = Math.max(stageEl.clientHeight - 24, 220);
    } else {
      const paddingY = window.innerWidth < 640 ? 185 : 140;
      availableHeight = Math.max(window.innerHeight - paddingY, 220);
      availableWidth = Math.max(window.innerWidth - 28, 180);
    }

    const paperRatio = this.paperWidthMm / this.paperHeightMm;

    let w = 0;
    let h = 0;
    if (availableHeight * paperRatio <= availableWidth) {
      h = availableHeight;
      w = availableHeight * paperRatio;
    } else {
      w = availableWidth;
      h = availableWidth / paperRatio;
    }

    const roundedW = Math.round(w);
    const roundedH = Math.round(h);

    // Se lo schermo viene ridimensionato dopo il primo render, riscala proporzionalmente posizione e dimensioni
    if (prevW > 0 && prevW !== roundedW && this.hasRestoredLayout) {
      const ratio = roundedW / prevW;
      this.imgX.set(Math.round(this.imgX() * ratio));
      this.imgY.set(Math.round(this.imgY() * ratio));
      this.imgWidth.set(Math.max(40, Math.round(this.imgWidth() * ratio)));
      this.imgHeight.set(Math.max(40, Math.round(this.imgHeight() * ratio)));
    }

    this.workspaceWidth.set(roundedW);
    this.workspaceHeight.set(roundedH);

    // Restore saved mm layout when returning from Simulator
    if (
      !this.hasRestoredLayout &&
      roundedW > 0 &&
      this.initialSettings?.x_mm !== undefined &&
      this.initialSettings?.y_mm !== undefined &&
      this.initialSettings?.width_mm !== undefined &&
      this.initialSettings?.height_mm !== undefined
    ) {
      const pxPerMm = roundedW / this.paperWidthMm;
      this.imgX.set(Math.round(this.initialSettings.x_mm * pxPerMm));
      this.imgY.set(Math.round(this.initialSettings.y_mm * pxPerMm));
      this.imgWidth.set(Math.max(40, Math.round(this.initialSettings.width_mm * pxPerMm)));
      this.imgHeight.set(Math.max(40, Math.round(this.initialSettings.height_mm * pxPerMm)));
      this.hasRestoredLayout = true;
    } else if (!this.hasRestoredLayout && this.imgWidth() === 200 && this.imgX() === 0 && this.imgY() === 0) {
      this.centerImage(roundedW, roundedH);
      this.hasRestoredLayout = true;
    }
  }

  centerImage(w?: number, h?: number) {
    const width = w ?? this.workspaceWidth();
    const height = h ?? this.workspaceHeight();
    if (width > 0 && height > 0) {
      const defaultSize = Math.round(Math.min(width, height) * 0.65);
      this.imgWidth.set(defaultSize);
      this.imgHeight.set(defaultSize);
      this.imgX.set(Math.round((width - defaultSize) / 2));
      this.imgY.set(Math.round((height - defaultSize) / 2));
    }
  }

  onImageLoad() {
    if (!this.hasRestoredLayout) {
      this.centerImage();
      this.hasRestoredLayout = true;
    }
  }

  onPrint() {
    const w = this.workspaceWidth();
    const mmPerPixel = this.paperWidthMm / (w || 1);

    const payload: PrintPayload = {
      imageUrl: this.imageUrl,
      x_mm: this.imgX() * mmPerPixel,
      y_mm: this.imgY() * mmPerPixel,
      width_mm: this.imgWidth() * mmPerPixel,
      height_mm: this.imgHeight() * mmPerPixel,
      rotation: this.rotation(),
      pen_width_mm: this.penWidth(),
      fill_mode: this.fillMode(),
      epsilon: this.curveFidelity(),
      paper_format: this.paperFormat(),
      paper_width_mm: this.paperWidthMm,
      paper_height_mm: this.paperHeightMm
    };

    console.log('[Composer] Print Payload (mm & settings):', payload);
    this.print.emit(payload);
  }

  rotate(deg: number) {
    let r = (this.rotation() + deg) % 360;
    if (r < 0) r += 360;
    this.rotation.set(r);
  }

  resetTransform() {
    this.rotation.set(0);
    this.centerImage();
  }

  // --- Unified Pointer Drag & Resize (Touch + Mouse) ---
  onPointerDownDrag(event: PointerEvent) {
    if (this.isResizing) return;
    event.preventDefault();
    this.isDragging = true;
    this.activePointerId = event.pointerId;
    this.dragStartX = event.clientX;
    this.dragStartY = event.clientY;
    this.initialImgX = this.imgX();
    this.initialImgY = this.imgY();
    try {
      (event.currentTarget as HTMLElement)?.setPointerCapture?.(event.pointerId);
    } catch {
      // Ignore if pointer capture isn't supported
    }
  }

  onPointerDownResize(event: PointerEvent) {
    event.stopPropagation();
    event.preventDefault();
    this.isResizing = true;
    this.activePointerId = event.pointerId;
    this.resizeStartX = event.clientX;
    this.resizeStartY = event.clientY;
    this.initialImgWidth = this.imgWidth();
    this.initialImgHeight = this.imgHeight();
    try {
      (event.currentTarget as HTMLElement)?.setPointerCapture?.(event.pointerId);
    } catch {
      // Ignore if pointer capture isn't supported
    }
  }

  @HostListener('window:pointermove', ['$event'])
  onPointerMove(event: PointerEvent) {
    if (this.activePointerId !== null && event.pointerId !== this.activePointerId) {
      return;
    }

    if (this.isDragging) {
      const dx = event.clientX - this.dragStartX;
      const dy = event.clientY - this.dragStartY;
      this.imgX.set(Math.round(this.initialImgX + dx));
      this.imgY.set(Math.round(this.initialImgY + dy));
    } else if (this.isResizing) {
      const dx = event.clientX - this.resizeStartX;
      const dy = event.clientY - this.resizeStartY;
      // Proiezione media lungo la diagonale per un resize naturale sia col mouse che col dito
      const delta = (dx + dy) / 2;
      const scaleFactor = (this.initialImgWidth + delta) / (this.initialImgWidth || 1);

      const maxSize = Math.max(200, Math.round(this.workspaceWidth() * 1.4));
      const newWidth = Math.min(maxSize, Math.max(40, Math.round(this.initialImgWidth * scaleFactor)));
      const newHeight = Math.min(maxSize, Math.max(40, Math.round(this.initialImgHeight * scaleFactor)));

      this.imgWidth.set(newWidth);
      this.imgHeight.set(newHeight);
    }
  }

  @HostListener('window:pointerup', ['$event'])
  @HostListener('window:pointercancel', ['$event'])
  onPointerUp(event: PointerEvent) {
    if (this.activePointerId !== null && event.pointerId !== this.activePointerId) {
      return;
    }
    this.isDragging = false;
    this.isResizing = false;
    this.activePointerId = null;
  }
}
