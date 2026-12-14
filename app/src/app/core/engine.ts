import { Injectable, InjectionToken, inject, signal } from '@angular/core';
import { EngineTransport, createTransport } from './engine-transport';
import { EngineEvent } from './models';

export const ENGINE_TRANSPORT = new InjectionToken<EngineTransport>('ENGINE_TRANSPORT', {
  providedIn: 'root',
  factory: createTransport,
});

export type EngineState = 'connecting' | 'up' | 'down';

/** The one way the UI talks to the engine: request/reply calls plus a stream of live events. */
@Injectable({ providedIn: 'root' })
export class Engine {
  private readonly transport = inject(ENGINE_TRANSPORT);
  private readonly handlers = new Set<(e: EngineEvent) => void>();
  readonly state = signal<EngineState>('connecting');
  readonly mode = this.transport.kind;

  constructor() {
    this.transport.subscribe(
      (e) => {
        this.state.set('up');
        this.handlers.forEach((h) => h(e));
      },
      () => this.state.set('down'),
    );
    void this.ping();
  }

  async call<T>(method: string, params: object = {}): Promise<T> {
    try {
      const result = (await this.transport.call(method, params)) as T;
      this.state.set('up');
      return result;
    } catch (e) {
      throw new Error(e instanceof Error ? e.message : String(e));
    }
  }

  /** Listen to engine events. Returns an unsubscribe function. */
  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers.add(handler);
    return () => this.handlers.delete(handler);
  }

  async restart(): Promise<void> {
    this.state.set('connecting');
    await this.transport.restart();
    await this.ping();
  }

  private async ping(): Promise<void> {
    try {
      await this.transport.call('app.info', {});
      this.state.set('up');
    } catch {
      this.state.set('down');
    }
  }
}
