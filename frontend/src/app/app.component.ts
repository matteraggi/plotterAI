import { Component, signal, effect, OnInit, OnDestroy, ViewChild, ElementRef } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HeaderComponent } from './header/header.component';
import { ChatInputComponent, ModelProvider } from './chat-input/chat-input.component';
import { ChatMessageComponent, ChatMessage } from './chat-message/chat-message.component';
import { ChatService, GalleryItem, GenerateResponse, PrintPayload, PrintResponse } from './services/chat.service';
import { PlotterService } from './services/plotter.service';
import { ComposerComponent } from './composer/composer.component';
import { SimulatorComponent } from './simulator/simulator.component';
import { PlotterControlComponent } from './plotter-control/plotter-control.component';
import { GalleryDrawerComponent } from './gallery-drawer/gallery-drawer.component';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [
    CommonModule,
    HeaderComponent,
    ChatInputComponent,
    ChatMessageComponent,
    ComposerComponent,
    SimulatorComponent,
    PlotterControlComponent,
    GalleryDrawerComponent
  ],
  templateUrl: './app.component.html'
})
export class AppComponent implements OnInit, OnDestroy {
  @ViewChild('chatScrollContainer') chatScrollContainer?: ElementRef<HTMLElement>;

  messages = signal<ChatMessage[]>([]);
  isLoading = signal(false);
  showDrawModal = signal(false);
  showComposer = signal(false);
  pendingImageUrl = signal<string | null>(null);
  pendingPrintPayload = signal<PrintPayload | null>(null);

  showRegenerateModal = signal(false);
  pendingRegenerateMessage = signal<ChatMessage | null>(null);
  showClearChatModal = signal(false);

  showSuccessModal = signal(false);
  isPrinting = signal(false);
  lastPrintResult = signal<PrintResponse | null>(null);
  lastPrintPayload = signal<PrintPayload | null>(null);

  // G-Code Simulator, Gallery Drawer & Plotter Control Signals
  showSimulator = signal(false);
  simulatorGcode = signal<string>('');
  showPlotterControl = signal(false);
  showGalleryDrawer = signal(false);

  constructor(
    private chatService: ChatService,
    private plotterService: PlotterService
  ) {
    // Restore history
    const saved = localStorage.getItem('plotter_chat_history');
    if (saved) {
      try {
        this.messages.set(JSON.parse(saved));
      } catch (e) {
        console.error('Failed to parse chat history', e);
      }
    }

    // Persist history
    effect(() => {
      localStorage.setItem('plotter_chat_history', JSON.stringify(this.messages()));
    });
  }

  ngOnInit(): void {
    this.plotterService.startPolling();
  }

  ngOnDestroy(): void {
    this.plotterService.stopPolling();
  }

  openPlotterControl(): void {
    this.showPlotterControl.set(true);
  }

  closePlotterControl(): void {
    this.showPlotterControl.set(false);
  }

  openGalleryDrawer(): void {
    this.showGalleryDrawer.set(true);
  }

  closeGalleryDrawer(): void {
    this.showGalleryDrawer.set(false);
  }

  handleGalleryCompose(item: GalleryItem): void {
    if (item.image_url) {
      this.handleDraw(item.image_url);
    }
  }

  handleGallerySimulate(item: GalleryItem): void {
    if (!item.gcode_url || !item.gcode_filename) return;
    this.chatService.fetchGcode(item.gcode_url).subscribe({
      next: (gcode) => {
        const linesCount = gcode.split(/\r?\n/).length;
        this.lastPrintResult.set({
          status: 'success',
          message: 'Loaded from gallery',
          details: {
            svg: item.svg_filename || '',
            svg_url: item.svg_url || '',
            gcode: item.gcode_filename!,
            gcode_url: item.gcode_url!,
            gcode_content: gcode,
            commands: linesCount
          }
        });
        if (item.image_url) {
          this.lastPrintPayload.set({
            imageUrl: item.image_url,
            x_mm: 52.5,
            y_mm: 96,
            width_mm: 105,
            height_mm: 105,
            rotation: 0,
            pen_width_mm: 0.5,
            fill_mode: 'hybrid',
            epsilon: 1.2
          });
        }
        this.simulatorGcode.set(gcode);
        this.showSimulator.set(true);
      },
      error: (err) => {
        console.error('[App] Failed to load gallery gcode:', err);
      }
    });
  }

  requestNewChat(): void {
    if (this.messages().length === 0) return;
    this.showClearChatModal.set(true);
  }

  cancelNewChat(): void {
    this.showClearChatModal.set(false);
  }

  confirmNewChat(): void {
    this.messages.set([]);
    localStorage.removeItem('plotter_chat_history');
    this.showClearChatModal.set(false);
  }

  private scrollChatToBottom(): void {
    setTimeout(() => {
      const el = this.chatScrollContainer?.nativeElement;
      if (el) {
        el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
      }
    }, 50);
  }

  private formatHttpError(err: any): string {
    if (err?.error?.detail) {
      return String(err.error.detail);
    }
    if (err?.status === 0) {
      return 'Connessione al server persa (la richiesta non ha raggiunto il backend). Verifica la rete/Wi-Fi o ricarica la pagina e riprova.';
    }
    if (typeof err?.error === 'string' && err.error.trim()) {
      return err.error.trim().slice(0, 180);
    }
    if (err?.status) {
      return `Errore HTTP ${err.status}${err.statusText ? ' (' + err.statusText + ')' : ''}. Riprova o cambia modello.`;
    }
    return 'Si è verificato un errore durante la generazione del disegno. Riprova o cambia modello.';
  }

  handleSend(payload: { prompt: string, style: 'icon' | 'illustration', provider: ModelProvider }) {
    const { prompt, style, provider } = payload;
    // Add user message
    const userMsg: ChatMessage = {
      id: Date.now().toString(),
      role: 'user',
      content: prompt
    };
    this.messages.update(msgs => [...msgs, userMsg]);

    // Initial scroll
    this.scrollChatToBottom();

    // Call API
    this.isLoading.set(true);
    console.log('[App] Calling ChatService with provider:', provider);
    this.chatService.sendMessage(prompt, style, provider).subscribe({
      next: (response: GenerateResponse) => {
        this.isLoading.set(false);
        console.log('[App] Response in component:', response);
        const aiMsg: ChatMessage = {
          id: (Date.now() + 1).toString(),
          role: 'ai',
          content: 'Ecco il disegno generato:',
          imageUrl: response.image_url,
          originalPrompt: prompt,
          originalStyle: style,
          originalProvider: response.provider || provider,
          modelUsed: response.model_used,
          requestedModel: response.requested_model ?? undefined,
          usedFallback: response.used_fallback ?? false
        };
        console.log('[App] Created AI message with URL:', aiMsg.imageUrl);
        this.messages.update(msgs => [...msgs, aiMsg]);
        this.scrollChatToBottom();
      },
      error: (err: any) => {
        this.isLoading.set(false);
        console.error('[App] Error in subscription:', err);
        const errMsgText = this.formatHttpError(err);
        const errorMsg: ChatMessage = {
          id: (Date.now() + 1).toString(),
          role: 'ai',
          content: errMsgText,
          originalProvider: provider,
          isError: true
        };
        this.messages.update(msgs => [...msgs, errorMsg]);
        this.scrollChatToBottom();
      }
    });
  }

  handleRegenerate(message: ChatMessage) {
    this.pendingRegenerateMessage.set(message);
    this.showRegenerateModal.set(true);
  }

  cancelRegenerate() {
    this.showRegenerateModal.set(false);
    this.pendingRegenerateMessage.set(null);
  }

  confirmRegenerate() {
    const message = this.pendingRegenerateMessage();
    if (!message) return;

    this.closeRegenerateModal();

    let prompt = message.originalPrompt;
    let style = message.originalStyle;
    let provider = message.originalProvider || 'openai';

    // Fallback: look for previous user message
    if (!prompt) {
      const msgs = this.messages();
      const index = msgs.findIndex(m => m.id === message.id);
      if (index > 0) {
        const prevMsg = msgs[index - 1];
        if (prevMsg.role === 'user') {
          prompt = prevMsg.content;
          style = 'icon'; // Default style for legacy messages
        }
      }
    }

    if (!prompt || !style) return;

    // Optimistic update: clear image immediately to show loading state
    const oldImageUrl = message.imageUrl;
    this.messages.update(msgs => msgs.map(m => {
      if (m.id === message.id) {
        return { ...m, imageUrl: undefined };
      }
      return m;
    }));

    this.isLoading.set(true);
    console.log('[App] Regenerating image...', prompt, 'with provider:', provider);

    this.chatService.sendMessage(prompt, style, provider).subscribe({
      next: (response: GenerateResponse) => {
        this.isLoading.set(false);
        console.log('[App] Regenerated response:', response);

        // Update the specific message
        this.messages.update(msgs => msgs.map(m => {
          if (m.id === message.id) {
            return {
              ...m,
              imageUrl: response.image_url,
              originalPrompt: prompt,
              originalStyle: style,
              originalProvider: response.provider || provider,
              modelUsed: response.model_used,
              requestedModel: response.requested_model ?? undefined,
              usedFallback: response.used_fallback ?? false
            };
          }
          return m;
        }));
      },
      error: (err: any) => {
        this.isLoading.set(false);
        console.error('[App] Error regenerating:', err);
        const errMsg = this.formatHttpError(err);

        // Restore old image on error and append a clean error card
        this.messages.update(msgs => [
          ...msgs.map(m => (m.id === message.id ? { ...m, imageUrl: oldImageUrl } : m)),
          {
            id: (Date.now() + 1).toString(),
            role: 'ai' as const,
            content: errMsg,
            originalProvider: provider,
            isError: true
          }
        ]);
        this.scrollChatToBottom();
      }
    });
  }

  closeRegenerateModal() {
    this.showRegenerateModal.set(false);
    this.pendingRegenerateMessage.set(null);
  }

  handleDraw(imageUrl: string) {
    this.pendingImageUrl.set(imageUrl);
    this.showComposer.set(true); // Open Composer first
  }

  handleComposerPrint(payload: PrintPayload) {
    this.pendingPrintPayload.set(payload);
    this.showDrawModal.set(true); // Open Safety Modal
  }

  handleComposerCancel() {
    this.showComposer.set(false);
    this.pendingImageUrl.set(null);
  }

  confirmDraw() {
    const payload = this.pendingPrintPayload();
    if (payload) {
      this.isPrinting.set(true);
      console.log('Sending to backend for processing and G-code:', payload);
      this.chatService.printImage(payload).subscribe({
        next: (res: PrintResponse) => {
          this.isPrinting.set(false);
          this.lastPrintResult.set(res);
          this.lastPrintPayload.set(payload);
          this.closeModal();
          this.showComposer.set(false);
          this.pendingImageUrl.set(null);

          // Se il G-Code è presente nel payload, apriamo direttamente il simulatore
          if (res.details?.gcode_content) {
            this.simulatorGcode.set(res.details.gcode_content);
            this.showSimulator.set(true);
          } else if (res.details?.gcode_url) {
            // Fallback: recuperiamo il file via HTTP
            this.chatService.fetchGcode(res.details.gcode_url).subscribe({
              next: (gcode) => {
                this.simulatorGcode.set(gcode);
                this.showSimulator.set(true);
              },
              error: () => {
                this.showSuccessModal.set(true);
              }
            });
          } else {
            this.showSuccessModal.set(true);
          }
        },
        error: (err: any) => {
          this.isPrinting.set(false);
          console.error('Error printing:', err);
          alert('Errore durante l\'elaborazione del G-Code. Controlla la console.');
          this.closeModal();
        }
      });
    } else {
      this.closeModal();
    }
  }

  handleSimulatorEditParameters() {
    const payload = this.lastPrintPayload();
    if (payload?.imageUrl) {
      this.pendingImageUrl.set(payload.imageUrl);
    }
    this.showSimulator.set(false);
    this.showSuccessModal.set(false);
    this.showComposer.set(true);
  }

  getComposerInitialSettings(): Partial<PrintPayload> | undefined {
    const last = this.lastPrintPayload();
    const img = this.pendingImageUrl();
    if (!last) return undefined;
    if (last.imageUrl === img) {
      return last;
    }
    return {
      pen_width_mm: last.pen_width_mm,
      fill_mode: last.fill_mode,
      epsilon: last.epsilon
    };
  }

  downloadFile(relativeUrl: string, filename: string) {
    const url = `${this.chatService.getApiBaseUrl()}${relativeUrl}`;
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.target = '_blank';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }

  closeSuccessModal() {
    this.showSuccessModal.set(false);
  }

  openSimulatorFromSuccess() {
    const res = this.lastPrintResult();
    if (!res) return;
    this.showSuccessModal.set(false);

    if (res.details?.gcode_content) {
      this.simulatorGcode.set(res.details.gcode_content);
      this.showSimulator.set(true);
    } else if (res.details?.gcode_url) {
      this.chatService.fetchGcode(res.details.gcode_url).subscribe({
        next: (gcode) => {
          this.simulatorGcode.set(gcode);
          this.showSimulator.set(true);
        },
        error: (e) => console.error('Failed to load gcode', e)
      });
    }
  }

  closeSimulator() {
    this.showSimulator.set(false);
  }

  getApiBaseUrl(): string {
    return this.chatService.getApiBaseUrl();
  }

  closeModal() {
    this.showDrawModal.set(false);
    this.pendingPrintPayload.set(null);
  }
}
