import { Injectable, computed, inject, signal } from '@angular/core';
import { Engine } from './engine';
import { JobView, SkillSummary, UsageSummary } from './models';
import { Notifier } from './notifier';
import { oneAtATime } from './one-at-a-time';

/** The skills in the workspace, kept fresh as jobs change them. */
@Injectable({ providedIn: 'root' })
export class SkillsStore {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  readonly skills = signal<readonly SkillSummary[]>([]);
  readonly loaded = signal(false);
  /** Bumped on every change to any skill, for views that list several. */
  readonly changed = signal(0);
  /** How complete the usage history is; null until the engine has answered. */
  readonly usage = signal<UsageSummary | null>(null);
  /** True while the engine reads Claude Code's session logs for new skill runs. */
  readonly readingUsage = signal(false);
  /** Usage on the cards means something only once the logs have been read at least once. */
  readonly usageRead = computed(() => !!this.usage()?.last_scan);
  /**
   * How often each skill has changed, so a detail view reloads for its own skill. Counted per skill, because
   * events arrive in bursts (an import's "skill changed" is followed at once by "job finished" about its
   * source) and a view that only saw the last event would miss the change.
   */
  private readonly revisions = signal<ReadonlyMap<string, number>>(new Map());
  private timer: ReturnType<typeof setTimeout> | undefined;
  /** Read the skills; the promise ends once what changed before the call is shown. */
  readonly refresh = oneAtATime(() => this.read());

  constructor() {
    this.engine.on((e) => {
      if (
        e.event === 'skill.changed' ||
        e.event === 'job.finished' ||
        e.event === 'check.created'
      ) {
        this.bump(changedSkills(e.data));
        this.refreshSoon();
      }
      if (e.data['kind'] === 'usage-scan') {
        this.readingUsage.set(e.event !== 'job.finished');
        if (e.event === 'job.finished') void this.loadUsage();
      }
    });
    void this.refresh();
    void this.readUsage();
  }

  /** Read the session logs for runs since last time (the first read covers every log, so it takes a while). */
  async readUsage(): Promise<void> {
    try {
      const job = await this.engine.call<JobView>('usage.scan');
      this.readingUsage.set(job.status === 'running');
    } catch (e) {
      this.notify.error('Could not read skill usage', e);
    }
    await this.loadUsage();
  }

  private async loadUsage(): Promise<void> {
    try {
      this.usage.set(await this.engine.call<UsageSummary>('usage.summary'));
    } catch (e) {
      this.notify.error('Could not load skill usage', e);
    }
  }

  /** Read inside a computed or effect to react to one skill's changes only. */
  revisionOf(skillId: string): number {
    return this.revisions().get(skillId) ?? 0;
  }

  private bump(ids: readonly string[]): void {
    this.revisions.update((m) => {
      const next = new Map(m);
      ids.forEach((id) => next.set(id, (next.get(id) ?? 0) + 1));
      return next;
    });
    this.changed.update((n) => n + 1);
  }

  private async read(): Promise<void> {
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
  improve(
    skillId: string,
    versionId: string | undefined,
    model: string,
    again = false,
  ): Promise<JobView> {
    return this.run('improve.start', { skill_id: skillId, version_id: versionId, model, again });
  }

  /** Your version stays, and the new one no longer counts as the newest. */
  keep(skillId: string): Promise<void> {
    return this.decide('skills.keep', skillId);
  }

  /** The version turned down last is offered again. */
  reconsider(skillId: string): Promise<void> {
    return this.decide('skills.reconsider', skillId);
  }

  private async decide(method: string, skillId: string): Promise<void> {
    try {
      await this.engine.call(method, { skill_id: skillId });
    } catch (e) {
      this.notify.error('That was not saved', e);
    }
  }

  /** Check, improve while it needs work, re-check: one skill or many, one after another. */
  runWorkflow(skillIds: readonly string[], policy?: object): Promise<JobView> {
    return this.run('pipeline.start', { skill_ids: skillIds, policy });
  }

  /** A maker writes a new skill from a description; it is checked when done. With learnFirst, Claude Code
   * first tries practice tasks with no skill in the sealed box, and the maker is told what it missed. */
  create(
    name: string,
    description: string,
    model: string,
    maker?: string,
    learnFirst = false,
  ): Promise<JobView> {
    return this.run('make.create', { name, description, maker, model, learn_first: learnFirst });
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

/** The skills an event is about: the skill it names, the job's subject, and the skills the job held. */
function changedSkills(data: Record<string, unknown>): string[] {
  const claims = Array.isArray(data['claims']) ? data['claims'].map(String) : [];
  const named = [data['skill_id'], data['subject']].filter((v) => v != null).map(String);
  return [...new Set([...named, ...claims])].filter((id) => id !== '');
}
