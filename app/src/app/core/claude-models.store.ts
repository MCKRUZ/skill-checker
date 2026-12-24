import { Injectable, inject, signal } from '@angular/core';
import { ClaudeFeature, ClaudeModels } from './claude-model-models';
import { Engine } from './engine';
import { Notifier } from './notifier';

/** The models each Claude action may use, read once from the engine and read again after a setting changes. */
@Injectable({ providedIn: 'root' })
export class ClaudeModelsStore {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private loading: Promise<void> | null = null;

  readonly view = signal<ClaudeModels | null>(null);

  /** Read the list unless it has been read already. */
  load(): Promise<void> {
    this.loading ??= this.refresh();
    return this.loading;
  }

  async refresh(): Promise<void> {
    try {
      this.view.set(await this.engine.call<ClaudeModels>('claude.models'));
    } catch (e) {
      this.loading = null;
      this.notify.error('Could not read the Claude model choices', e);
    }
  }

  feature(key: string): ClaudeFeature | null {
    return this.view()?.features.find((f) => f.key === key) ?? null;
  }
}
