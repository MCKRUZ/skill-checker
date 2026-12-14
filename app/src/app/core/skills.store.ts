import { Injectable, inject, signal } from '@angular/core';
import { Engine } from './engine';
import { JobView, SkillSummary } from './models';
import { Notifier } from './notifier';

/** The skills in the workspace, kept fresh as jobs change them. */
@Injectable({ providedIn: 'root' })
export class SkillsStore {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  readonly skills = signal<readonly SkillSummary[]>([]);
  readonly loaded = signal(false);
  /** Bumped whenever a skill changes, so detail views know to reload. */
  readonly changed = signal<{ readonly skillId: string; readonly n: number }>({
    skillId: '',
    n: 0,
  });
  private timer: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    this.engine.on((e) => {
      if (
        e.event === 'skill.changed' ||
        e.event === 'job.finished' ||
        e.event === 'check.created'
      ) {
        const id = String(e.data['skill_id'] ?? e.data['subject'] ?? '');
        this.changed.update((c) => ({ skillId: id, n: c.n + 1 }));
        this.refreshSoon();
      }
    });
    void this.refresh();
  }

  async refresh(): Promise<void> {
    try {
      this.skills.set(await this.engine.call<SkillSummary[]>('skills.list'));
      this.loaded.set(true);
    } catch (e) {
      this.notify.error('Could not load skills', e);
    }
  }

  /** Start a check on a skill's latest version (or a given version). */
  check(skillId: string, versionId?: string, options?: object): Promise<JobView> {
    return this.run('checks.start', { skill_id: skillId, version_id: versionId, options });
  }

  /** Hand a checked version to a maker; the new version is re-checked automatically. */
  improve(skillId: string, versionId?: string, maker?: string): Promise<JobView> {
    return this.run('improve.start', { skill_id: skillId, version_id: versionId, maker });
  }

  /** Check, improve while it needs work, re-check: one skill or many, one after another. */
  runWorkflow(skillIds: readonly string[], policy?: object): Promise<JobView> {
    return this.run('pipeline.start', { skill_ids: skillIds, policy });
  }

  /** A maker writes a new skill from a description; it is checked when done. */
  create(name: string, description: string, maker?: string): Promise<JobView> {
    return this.run('make.create', { name, description, maker });
  }

  import(source: string, refresh = false): Promise<JobView> {
    return this.run('skills.import', { source, refresh });
  }

  async remove(skillId: string): Promise<void> {
    await this.engine.call('skills.remove', { skill_id: skillId });
    await this.refresh();
  }

  private async run(method: string, params: object): Promise<JobView> {
    try {
      return await this.engine.call<JobView>(method, params);
    } catch (e) {
      this.notify.error('That did not start', e);
      throw e;
    }
  }

  private refreshSoon(): void {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.refresh(), 150);
  }
}
