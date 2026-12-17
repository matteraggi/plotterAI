import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, tap } from 'rxjs';

export interface GenerateResponse {
    image_url: string;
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
