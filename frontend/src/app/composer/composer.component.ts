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

  @ViewChild('workspace') workspaceRef!: ElementRef;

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

  // Pen & Path Calibration State (Defaults equal to current backend hardcodes)
  penWidth = signal<number>(0.5); // Default: 0.5 mm (Media / Standard Bic)
  fillMode = signal<'hybrid' | 'outline' | 'centerline'>('hybrid'); // Default: Hybrid
  curveFidelity = signal<number>(1.2); // Default: 1.2 (Douglas-Peucker epsilon)
  isSettingsOpen = signal<boolean>(true); // Settings Drawer state

  // Dragging Implementation
  isDragging = false;
  dragStartX = 0;
  dragStartY = 0;
  initialImgX = 0;
  initialImgY = 0;

  // Resizing Implementation
  isResizing = false;
  resizeStartX = 0;
  resizeStartY = 0;
  initialImgWidth = 0;
  initialImgHeight = 0;

  ngOnInit() {
    if (this.initialSettings) {
      if (this.initialSettings.pen_width_mm !== undefined) this.penWidth.set(this.initialSettings.pen_width_mm);
      if (this.initialSettings.fill_mode !== undefined) this.fillMode.set(this.initialSettings.fill_mode);
      if (this.initialSettings.epsilon !== undefined) this.curveFidelity.set(this.initialSettings.epsilon);
      if (this.initialSettings.rotation !== undefined) this.rotation.set(this.initialSettings.rotation);
    }
    this.calculateWorkspaceSize();
  }

  ngAfterViewInit() {
    // Re-verify dimensions once DOM is rendered
    this.calculateWorkspaceSize();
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
    // Fit A4 into available screen space with some padding
    const padding = 120; // top/bottom padding
    const availableHeight = Math.max(window.innerHeight - padding, 200);
    const availableWidth = Math.max(window.innerWidth - 40, 200);

    // A4 Ratio is 1 / 1.414 (approx 0.707)
    const a4Ratio = 210 / 297;

    let w = 0;
    let h = 0;
    if (availableHeight * a4Ratio <= availableWidth) {
      h = availableHeight;
      w = availableHeight * a4Ratio;
    } else {
      w = availableWidth;
      h = availableWidth / a4Ratio;
    }

    const roundedW = Math.round(w);
    const roundedH = Math.round(h);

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
      const pxPerMm = roundedW / 210;
      this.imgX.set(Math.round(this.initialSettings.x_mm * pxPerMm));
      this.imgY.set(Math.round(this.initialSettings.y_mm * pxPerMm));
      this.imgWidth.set(Math.max(50, Math.round(this.initialSettings.width_mm * pxPerMm)));
      this.imgHeight.set(Math.max(50, Math.round(this.initialSettings.height_mm * pxPerMm)));
      this.hasRestoredLayout = true;
    } else if (!this.hasRestoredLayout && this.imgWidth() === 200 && this.imgX() === 0 && this.imgY() === 0) {
      // If image is not yet centered or sized
      this.centerImage(roundedW, roundedH);
    }
  }

  centerImage(w?: number, h?: number) {
    const width = w ?? this.workspaceWidth();
    const height = h ?? this.workspaceHeight();
    if (width > 0 && height > 0) {
      const defaultSize = Math.round(width * 0.5);
      this.imgWidth.set(defaultSize);
      this.imgHeight.set(defaultSize);
      this.imgX.set(Math.round((width - defaultSize) / 2));
      this.imgY.set(Math.round((height - defaultSize) / 2));
    }
  }

  onImageLoad() {
    if (!this.hasRestoredLayout) {
      this.centerImage();
    }
  }

  onPrint() {
    const w = this.workspaceWidth();
    const mmPerPixel = 210 / (w || 1);

    const payload: PrintPayload = {
      imageUrl: this.imageUrl,
      x_mm: this.imgX() * mmPerPixel,
      y_mm: this.imgY() * mmPerPixel,
      width_mm: this.imgWidth() * mmPerPixel,
      height_mm: this.imgHeight() * mmPerPixel,
      rotation: this.rotation(),
      pen_width_mm: this.penWidth(),
      fill_mode: this.fillMode(),
      epsilon: this.curveFidelity()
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

  // --- Dragging Logic ---
  onMouseDown(event: MouseEvent) {
    if (this.isResizing) return;
    event.preventDefault(); // Prevent text selection
    this.isDragging = true;
    this.dragStartX = event.clientX;
    this.dragStartY = event.clientY;
    this.initialImgX = this.imgX();
    this.initialImgY = this.imgY();
  }

  onMouseMove(event: MouseEvent) {
    if (this.isDragging) {
      const dx = event.clientX - this.dragStartX;
      const dy = event.clientY - this.dragStartY;
      this.imgX.set(this.initialImgX + dx);
      this.imgY.set(this.initialImgY + dy);
    } else if (this.isResizing) {
      const dx = event.clientX - this.resizeStartX;
      const scaleFactor = (this.initialImgWidth + dx) / this.initialImgWidth;

      const newWidth = Math.max(50, Math.round(this.initialImgWidth * scaleFactor));
      const newHeight = Math.max(50, Math.round(this.initialImgHeight * scaleFactor));

      this.imgWidth.set(newWidth);
      this.imgHeight.set(newHeight);
    }
  }

  onMouseUp() {
    this.isDragging = false;
    this.isResizing = false;
  }

  // --- Resizing Logic ---
  onResizeStart(event: MouseEvent) {
    event.stopPropagation(); // Don't trigger drag
    event.preventDefault();
    this.isResizing = true;
    this.resizeStartX = event.clientX;
    this.resizeStartY = event.clientY;
    this.initialImgWidth = this.imgWidth();
    this.initialImgHeight = this.imgHeight();
  }
}
