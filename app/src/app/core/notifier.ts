import { Injectable, signal } from '@angular/core';

export interface Toast {
  readonly id: number;
  readonly tone: 'info' | 'good' | 'bad';
  readonly title: string;
  readonly detail: string;
}

/** Short messages for the user (errors from the engine, confirmations). */
@Injectable({ providedIn: 'root' })
export class Notifier {
  readonly toasts = signal<readonly Toast[]>([]);
  private next = 1;

  info(title: string, detail = ''): void {
    this.push('info', title, detail);
  }

  good(title: string, detail = ''): void {
    this.push('good', title, detail);
  }

  error(title: string, err: unknown): void {
    this.push('bad', title, err instanceof Error ? err.message : String(err ?? ''));
  }

  dismiss(id: number): void {
    this.toasts.update((all) => all.filter((t) => t.id !== id));
  }

  private push(tone: Toast['tone'], title: string, detail: string): void {
    const id = this.next++;
    this.toasts.update((all) => [...all, { id, tone, title, detail }].slice(-4));
    setTimeout(() => this.dismiss(id), tone === 'bad' ? 9000 : 4000);
  }
}
