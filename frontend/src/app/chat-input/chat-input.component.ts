import { Component, EventEmitter, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

export type ModelProvider = 'google' | 'flux' | 'openai' | 'novita';

@Component({
  selector: 'app-chat-input',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './chat-input.component.html',
  styles: []
})
export class ChatInputComponent {
  @Output() send = new EventEmitter<{ prompt: string, style: 'icon' | 'illustration', provider: ModelProvider }>();
  prompt = '';
  style: 'icon' | 'illustration' = 'icon';
  provider: ModelProvider = 'google';
  showNovitaTip = false;

  setProvider(p: ModelProvider) {
    this.provider = p;
    this.showNovitaTip = (p === 'novita');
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
