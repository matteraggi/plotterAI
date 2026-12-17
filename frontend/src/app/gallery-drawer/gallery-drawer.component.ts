import { Component, EventEmitter, Input, OnInit, Output, computed, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ChatService, GalleryItem } from '../services/chat.service';

@Component({
  selector: 'app-gallery-drawer',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './gallery-drawer.component.html'
})
export class GalleryDrawerComponent implements OnInit {
  @Input() hasMessages = false;
  @Output() close = new EventEmitter<void>();
  @Output() newChat = new EventEmitter<void>();
  @Output() composeItem = new EventEmitter<GalleryItem>();
  @Output() simulateItem = new EventEmitter<GalleryItem>();

  items = signal<GalleryItem[]>([]);
  isLoading = signal<boolean>(true);
  errorMsg = signal<string | null>(null);
  filterMode = signal<'all' | 'gcode'>('all');
  confirmDeleteId = signal<string | null>(null);
  deletingId = signal<string | null>(null);

  filteredItems = computed(() => {
    const list = this.items();
    if (this.filterMode() === 'gcode') {
      return list.filter(i => i.has_gcode);
    }
    return list;
  });

  gcodeCount = computed(() => this.items().filter(i => i.has_gcode).length);

  constructor(private chatService: ChatService) {}

  ngOnInit(): void {
    this.loadGallery();
  }

  loadGallery(): void {
    this.isLoading.set(true);
    this.errorMsg.set(null);
    this.chatService.getGallery().subscribe({
      next: (res) => {
        this.items.set(res.items || []);
        this.isLoading.set(false);
      },
      error: () => {
        this.errorMsg.set('Impossibile caricare la galleria dal server.');
        this.isLoading.set(false);
      }
    });
  }

  onNewChatClick(): void {
    this.close.emit();
    this.newChat.emit();
  }

  onCompose(item: GalleryItem): void {
    this.close.emit();
    this.composeItem.emit(item);
  }

  onSimulate(item: GalleryItem): void {
    this.close.emit();
    this.simulateItem.emit(item);
  }

  requestDelete(id: string): void {
    if (this.confirmDeleteId() === id) {
      this.performDelete(id);
    } else {
      this.confirmDeleteId.set(id);
    }
  }

  cancelDelete(): void {
    this.confirmDeleteId.set(null);
  }

  private performDelete(id: string): void {
    this.deletingId.set(id);
    this.chatService.deleteGalleryItem(id).subscribe({
      next: () => {
        this.items.update(list => list.filter(item => item.id !== id));
        this.deletingId.set(null);
        this.confirmDeleteId.set(null);
      },
      error: () => {
        this.deletingId.set(null);
        this.confirmDeleteId.set(null);
        this.errorMsg.set('Errore durante l\'eliminazione del disegno.');
      }
    });
  }

  formatDate(iso: string): string {
    try {
      const d = new Date(iso);
      return d.toLocaleString('it-IT', {
        day: '2-digit',
        month: 'short',
        hour: '2-digit',
        minute: '2-digit'
      });
    } catch {
      return '';
    }
  }
}
