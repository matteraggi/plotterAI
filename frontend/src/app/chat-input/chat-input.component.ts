import { Component, ElementRef, EventEmitter, HostListener, OnInit, Output, ViewChild } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ChatService } from '../services/chat.service';

export type ModelProvider = 'google' | 'flux' | 'openai' | 'novita';

export interface ProviderOption {
  id: ModelProvider;
  label: string;
  badge?: string | null;
  description: string;
  activeModel?: string;
  configured?: boolean;
  dotClass: string;
  activeBtnClass: string;
  badgeClass: string;
}

@Component({
  selector: 'app-chat-input',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './chat-input.component.html',
  styles: []
})
export class ChatInputComponent implements OnInit {
  @Output() send = new EventEmitter<{ prompt: string, style: 'icon' | 'illustration', provider: ModelProvider }>();
  @ViewChild('modelMenuRoot') modelMenuRoot?: ElementRef<HTMLElement>;

  prompt = '';
  style: 'icon' | 'illustration' = 'icon';
  provider: ModelProvider = 'openai';
  showNovitaTip = false;
  isModelMenuOpen = false;

  providers: ProviderOption[] = [
    {
      id: 'openai',
      label: 'OpenAI',
      badge: 'Consigliato',
      description: 'GPT Image (ottima fedeltà al prompt)',
      dotClass: 'bg-indigo-500',
      activeBtnClass: 'bg-indigo-50 text-indigo-700 border-indigo-300',
      badgeClass: 'bg-indigo-200/80 text-indigo-800'
    },
    {
      id: 'flux',
      label: 'FLUX.1 Schnell',
      badge: 'Economico',
      description: 'Veloce ed economico via FAL.ai',
      dotClass: 'bg-purple-500',
      activeBtnClass: 'bg-purple-50 text-purple-700 border-purple-300',
      badgeClass: 'bg-purple-200/80 text-purple-800'
    },
    {
      id: 'google',
      label: 'Google AI',
      badge: 'Gemini',
      description: 'Generazione 2D pulita via Google AI Studio',
      dotClass: 'bg-emerald-500',
      activeBtnClass: 'bg-emerald-50 text-emerald-700 border-emerald-300',
      badgeClass: 'bg-emerald-200/80 text-emerald-800'
    },
    {
      id: 'novita',
      label: 'Novita AI',
      badge: 'Uncensored',
      description: 'Modelli community (consigliato in inglese)',
      dotClass: 'bg-rose-500',
      activeBtnClass: 'bg-rose-50 text-rose-700 border-rose-300',
      badgeClass: 'bg-rose-200/80 text-rose-800'
    }
  ];

  constructor(private chatService: ChatService) {}

  ngOnInit() {
    // Legge i modelli reali attivi e quali provider hanno una API key configurata in backend/.env
    this.chatService.getModelsCatalog().subscribe({
      next: (catalog) => {
        const styleMap = new Map(this.providers.map(p => [p.id, p]));
        this.providers = catalog.providers.map((remote) => {
          const base = styleMap.get(remote.id);
          return {
            id: remote.id,
            label: remote.label,
            badge: remote.badge,
            description: remote.description,
            activeModel: remote.active_model,
            configured: remote.configured,
            dotClass: base?.dotClass ?? 'bg-zinc-500',
            activeBtnClass: base?.activeBtnClass ?? 'bg-zinc-100 text-zinc-800 border-zinc-300',
            badgeClass: base?.badgeClass ?? 'bg-zinc-200 text-zinc-700'
          };
        });

        // Usa il default del backend se configurato (es. FLUX), altrimenti il primo provider con chiave attiva
        const backendDefault = this.providers.find(p => p.id === catalog.default_provider);
        if (backendDefault && backendDefault.configured !== false) {
          this.provider = backendDefault.id;
        } else {
          const firstReady = this.providers.find(p => p.configured);
          if (firstReady) {
            this.provider = firstReady.id;
          }
        }
      },
      error: () => {
        // Mantiene i default locali se il backend non è ancora raggiungibile
      }
    });
  }

  get selectedProvider(): ProviderOption {
    return this.providers.find(p => p.id === this.provider) ?? this.providers[0];
  }

  toggleModelMenu(event: Event) {
    event.stopPropagation();
    this.isModelMenuOpen = !this.isModelMenuOpen;
  }

  setProvider(p: ModelProvider) {
    this.provider = p;
    this.showNovitaTip = (p === 'novita');
    this.isModelMenuOpen = false;
  }

  @HostListener('document:click', ['$event'])
  onDocumentClick(event: Event) {
    if (!this.isModelMenuOpen) return;
    const target = event.target as Node | null;
    if (target && this.modelMenuRoot?.nativeElement.contains(target)) {
      return;
    }
    this.isModelMenuOpen = false;
  }

  @HostListener('document:keydown.escape')
  onEscape() {
    this.isModelMenuOpen = false;
  }

  dismissNovitaTip() {
    this.showNovitaTip = false;
  }

  toggleStyle() {
    this.style = this.style === 'icon' ? 'illustration' : 'icon';
  }

  sendPrompt() {
    if (this.prompt.trim()) {
      this.send.emit({ prompt: this.prompt.trim(), style: this.style, provider: this.provider });
      this.prompt = '';
    }
  }

  onEnter(event: Event) {
    const kEvent = event as KeyboardEvent;
    if (kEvent.key === 'Enter' && !kEvent.shiftKey) {
      kEvent.preventDefault();
      this.sendPrompt();
    }
  }
}
