import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import { EngineEvent } from './models';

/** How the UI reaches the engine: through the desktop shell, or (development and tests) the HTTP bridge. */
export interface EngineTransport {
  readonly kind: 'desktop' | 'http';
  call(method: string, params: object): Promise<unknown>;
  /** Subscribe to engine events; `onDown` fires if the engine stops. Returns an unsubscribe function. */
  subscribe(onEvent: (e: EngineEvent) => void, onDown: () => void): () => void;
  restart(): Promise<void>;
}

class DesktopTransport implements EngineTransport {
  readonly kind = 'desktop';

  call(method: string, params: object): Promise<unknown> {
    return invoke('engine_call', { method, params });
  }

  subscribe(onEvent: (e: EngineEvent) => void, onDown: () => void): () => void {
    const offs: Array<() => void> = [];
    let closed = false;
    void listen<EngineEvent>('engine-event', (e) => onEvent(e.payload)).then((off) =>
      closed ? off() : offs.push(off),
    );
    void listen('engine-exit', () => onDown()).then((off) => (closed ? off() : offs.push(off)));
    return () => {
      closed = true;
      offs.forEach((off) => off());
    };
  }

  async restart(): Promise<void> {
    await invoke('engine_restart');
  }
}

class HttpTransport implements EngineTransport {
  readonly kind = 'http';

  constructor(
    private readonly base: string,
    private readonly token: string,
  ) {}

  async call(method: string, params: object): Promise<unknown> {
    const res = await fetch(`${this.base}/rpc`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Skillcheck-Token': this.token },
      body: JSON.stringify({ id: 0, method, params }),
    });
    const body = (await res.json()) as { result?: unknown; error?: { message: string } };
    if (body.error) throw new Error(body.error.message);
    return body.result;
  }

  subscribe(onEvent: (e: EngineEvent) => void, onDown: () => void): () => void {
    const source = new EventSource(`${this.base}/events?token=${encodeURIComponent(this.token)}`);
    source.onmessage = (m) => onEvent(JSON.parse(m.data as string) as EngineEvent);
    source.onerror = () => onDown();
    return () => source.close();
  }

  async restart(): Promise<void> {
    // The developer bridge is started by hand; nothing to restart from the UI.
  }
}

export function isDesktop(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;
}

/** Desktop shell when running inside Tauri; otherwise the developer bridge named by `?engine=` / `?token=`
 * (remembered for the session), defaulting to http://127.0.0.1:8765 with token "dev". */
export function createTransport(): EngineTransport {
  if (isDesktop()) return new DesktopTransport();
  const q = new URLSearchParams(window.location.search);
  const base = q.get('engine') ?? sessionStorage.getItem('engine') ?? 'http://127.0.0.1:8765';
  const token = q.get('token') ?? sessionStorage.getItem('token') ?? 'dev';
  sessionStorage.setItem('engine', base);
  sessionStorage.setItem('token', token);
  return new HttpTransport(base, token);
}
