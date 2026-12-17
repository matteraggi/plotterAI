import { Component, EventEmitter, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { PlotterService } from '../services/plotter.service';

@Component({
  selector: 'app-header',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './header.component.html',
  styles: []
})
export class HeaderComponent {
  @Output() openDrawer = new EventEmitter<void>();
  @Output() openPlotterControl = new EventEmitter<void>();

  constructor(public plotter: PlotterService) {}
}
