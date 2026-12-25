import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, tap } from 'rxjs';

export interface GenerateResponse {
    image_url: string;
    prompt?: string;
    provider?: 'google' | 'flux' | 'openai' | 'novita';
    model_used?: string;
    requested_model?: string | null;
    used_fallback?: boolean;
}

export interface ProviderModelInfo {
    id: 'google' | 'flux' | 'openai' | 'novita';
    label: string;
    badge?: string | null;
    description: string;
    active_model: string;
    model_env_var: string;
    configured: boolean;
}

export interface ModelsCatalogResponse {
    default_provider: 'google' | 'flux' | 'openai' | 'novita';
    providers: ProviderModelInfo[];
}

export interface GalleryItem {
    id: string;
    prompt: string | null;
    provider: string | null;
    model_used: string | null;
    image_url: string | null;
    preview_url: string;
    svg_url: string | null;
    svg_filename: string | null;
    gcode_url: string | null;
    gcode_filename: string | null;
    has_gcode: boolean;
    has_svg: boolean;
    created_at: string;
}

export interface GalleryResponse {
    items: GalleryItem[];
    total: number;
}

export interface PrintPayload {
    imageUrl: string;
    x_mm: number;
    y_mm: number;
    width_mm: number;
    height_mm: number;
    rotation: number;
    pen_width_mm?: number;
    fill_mode?: 'hybrid' | 'outline' | 'centerline';
    epsilon?: number;
    paper_format?: 'A4' | 'A3';
    paper_width_mm?: number;
    paper_height_mm?: number;
}

export interface PrintResponse {
    status: string;
    message: string;
    details: {
        svg: string;
        svg_url: string;
        gcode: string;
        gcode_url: string;
        gcode_content?: string;
        commands: number;
    };
}

@Injectable({
    providedIn: 'root'
})
export class ChatService {
    // Empty base URL uses same-origin relative paths (works via FastAPI on Raspberry Pi and via Angular dev proxy)
    private apiUrl = '';

    constructor(private http: HttpClient) { }

    getApiBaseUrl(): string {
        return this.apiUrl;
    }

    getModelsCatalog(): Observable<ModelsCatalogResponse> {
        return this.http.get<ModelsCatalogResponse>(`${this.apiUrl}/models`);
    }

    getGallery(): Observable<GalleryResponse> {
        return this.http.get<GalleryResponse>(`${this.apiUrl}/gallery`);
    }

    deleteGalleryItem(id: string): Observable<{ status: string; id: string; deleted_files: string[] }> {
        return this.http.delete<{ status: string; id: string; deleted_files: string[] }>(
            `${this.apiUrl}/gallery/${encodeURIComponent(id)}`
        );
    }

    fetchGcode(relativeOrAbsoluteUrl: string): Observable<string> {
        const url = relativeOrAbsoluteUrl.startsWith('http') 
            ? relativeOrAbsoluteUrl 
            : `${this.apiUrl}${relativeOrAbsoluteUrl}`;
        return this.http.get(url, { responseType: 'text' });
    }

    sendMessage(prompt: string, style: 'icon' | 'illustration', provider: 'google' | 'flux' | 'openai' | 'novita' = 'google'): Observable<GenerateResponse> {
        console.log('[ChatService] Sending message to backend:', prompt, style, provider);
        const complexity = style === 'icon' ? 'simple' : 'complex';
        return this.http.post<GenerateResponse>(`${this.apiUrl}/generate`, { prompt, style, complexity, provider }).pipe(
            tap({
                next: (response) => console.log('[ChatService] Received response:', response),
                error: (error) => console.error('[ChatService] Error receiving response:', error)
            })
        );
    }

    printImage(payload: PrintPayload): Observable<PrintResponse> {
        console.log('[ChatService] Sending print request:', payload);
        return this.http.post<PrintResponse>(`${this.apiUrl}/print`, payload).pipe(
            tap({
                next: (res) => console.log('[ChatService] Print request successful:', res),
                error: (error) => console.error('[ChatService] Print request failed:', error)
            })
        );
    }
}
