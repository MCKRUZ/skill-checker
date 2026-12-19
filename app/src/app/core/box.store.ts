import { Injectable, computed, effect, inject, signal, untracked } from '@angular/core';
import { ActivityStore } from './activity.store';
import { Engine } from './engine';
import { JobView } from './models';
import { Notifier } from './notifier';
import { BoxStatus } from './trial-models';

/** The sealed box waza and SkillOpt run in: whether it can be used, and building it when it's missing. */
@Injectable({ providedIn: 'root' })
export class BoxStore {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly activity = inject(ActivityStore);
  readonly status = signal<BoxStatus | null>(null);
  /** The build under way, if any. */
  readonly building = computed(() => this.activity.jobFor('box'));
  private built = false;

  constructor() {
    effect(() => {
      const now = !!this.building();
      if (this.built && !now) untracked(() => void this.refresh());
      this.built = now;
    });
  }

  async refresh(): Promise<void> {
    try {
      this.status.set(await this.engine.call<BoxStatus>('box.status'));
    } catch (e) {
      this.status.set({ ready: false, why: "Couldn't look at the sealed box", can_build: false });
      this.notify.error('Could not look at the sealed box', e);
    }
  }

  async build(): Promise<void> {
    try {
      await this.engine.call<JobView>('box.build');
    } catch (e) {
      this.notify.error('The sealed box did not start building', e);
    }
  }

  cancel(jobId: string): void {
    void this.activity.cancel(jobId);
  }
}
