import { Injectable, inject, signal } from '@angular/core';
import { Engine } from './engine';
import { JobView } from './models';
import { Notifier } from './notifier';
import { TokenBadge } from './token-models';

/** The jobs that read token use are about this subject (engine: tokens_scan in skillcheck/service/api.py). */
const SUBJECT = 'tokens';

/**
 * Token use for the sidebar and the Usage page. The first read of Claude Code's logs can be many gigabytes, so it
 * starts only when asked; once it has run, each start of the app reads what is new.
 */
@Injectable({ providedIn: 'root' })
export class TokensStore {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  /** The last 30 days at API prices; null until the engine has answered. */
  readonly badge = signal<TokenBadge | null>(null);
  /** True while the engine reads the logs. */
  readonly reading = signal(false);
  /** What the read is doing now, as the engine says it. */
  readonly progress = signal('');
  /** Bumped each time a read finishes, so the page reloads. */
  readonly changed = signal(0);

  constructor() {
    this.engine.on((e) => {
      if (e.data['subject'] !== SUBJECT) return;
      if (e.event === 'job.finished') {
        this.reading.set(false);
        this.progress.set('');
        if (e.data['status'] === 'error')
          this.notify.error('Could not read token use', e.data['error']);
        this.changed.update((n) => n + 1);
        void this.loadBadge();
      } else {
        this.reading.set(true);
        if (typeof e.data['text'] === 'string') this.progress.set(e.data['text']);
      }
    });
    void this.start();
  }

  private async start(): Promise<void> {
    await this.loadBadge();
    if (this.badge()?.read) await this.read();
  }

  /** Read the logs for replies since last time; a read already under way is joined. */
  async read(): Promise<void> {
    try {
      const job = await this.engine.call<JobView>('tokens.scan');
      this.reading.set(job?.status === 'running');
    } catch (e) {
      this.notify.error('Could not start reading token use', e);
    }
  }

  async loadBadge(): Promise<void> {
    try {
      this.badge.set(await this.engine.call<TokenBadge>('tokens.badge'));
    } catch {
      this.badge.set(null);
    }
  }
}
