import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { ActivityStore } from '../../core/activity.store';
import { OPUS, costWords, scaledUsd } from '../../core/claude-model-models';
import { ClaudeModelsStore } from '../../core/claude-models.store';
import { BoxStore } from '../../core/box.store';
import { Engine } from '../../core/engine';
import { JobView, Settings, SkillDetail, Version } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { SkillsStore } from '../../core/skills.store';
import { Trials } from '../../core/trial-models';
import { BoxStatusView } from '../../shared/box-status';
import { ClaudeButton } from '../../shared/claude-button';
import { AgoPipe } from '../../shared/format';
import { dollars } from '../usage/usage-words';
import { TrialRunView } from './trial-run';
import { GROUP_WORDS, cannotTest, cannotWrite } from './trial-words';
import { newestVersion } from './version-pick';

/** Does the skill help (waza, or Claude Code's own test), and can it be made better (SkillOpt)? Every paid step asks
 * first. */
@Component({
  selector: 'sc-trials-tab',
  imports: [BoxStatusView, ClaudeButton, TrialRunView, AgoPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './trials-tab.html',
  styleUrl: './trials-tab.scss',
})
export class TrialsTab {
  readonly skill = input.required<SkillDetail>();
  readonly version = input.required<Version>();
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly store = inject(SkillsStore);
  private readonly activity = inject(ActivityStore);
  private readonly box = inject(BoxStore);
  private readonly models = inject(ClaudeModelsStore);

  protected readonly trials = signal<Trials | null>(null);
  protected readonly limit = signal<number | null>(null);
  protected readonly groups = GROUP_WORDS;
  protected readonly cost = dollars;
  private loads = 0;

  private readonly busy = computed(() => this.activity.busy(this.skill().id));
  protected readonly tasks = computed(() => this.trials()?.tasks ?? null);
  /** Tasks are written from the newest version, so that is the one that must have passed. */
  private readonly newest = computed(
    () => newestVersion(this.skill().versions) ?? this.skill().versions[0],
  );
  protected readonly noWrite = computed(() => cannotWrite(this.newest(), this.busy()));
  protected readonly noTest = computed(() =>
    cannotTest(this.version(), this.tasks(), this.box.status(), this.busy()),
  );
  /** Newest first. A failed run stays above the last score instead of hiding it. */
  protected readonly recent = computed(() => {
    const runs = this.trials()?.runs ?? [];
    const scored = runs.findIndex((r) => r.status === 'done');
    return runs.slice(0, scored < 0 ? 1 : scored + 1);
  });
  protected readonly older = computed(() =>
    (this.trials()?.runs ?? []).slice(this.recent().length),
  );
  protected readonly lessons = computed(() =>
    this.skill().makes.filter((m) => m.maker === 'skillopt'),
  );

  constructor() {
    effect(() => {
      const id = this.skill().id;
      this.store.revisionOf(id);
      untracked(() => void this.load(id));
    });
    void this.engine
      .call<Settings>('settings.get')
      .then((s) => this.limit.set(s.box_limit_usd))
      .catch((e: unknown) => this.notify.error('Could not read the cost limit', e));
  }

  private async load(skillId: string): Promise<void> {
    const n = ++this.loads;
    try {
      const trials = await this.engine.call<Trials>('trials.get', { skill_id: skillId });
      if (n === this.loads) this.trials.set(trials);
    } catch (e) {
      this.notify.error('Could not load the tests', e);
    }
  }

  /** Writing ten tasks usually costs about $1 with Opus 5.5; scaled to another model's price. */
  protected readonly writePrice = (model: string): number | null =>
    scaledUsd(this.models.view()?.models ?? [], 1, OPUS, model);

  protected async write(model: string): Promise<void> {
    const again = this.tasks()
      ? "\n\nThe new tasks replace the current ones, so you can't compare new scores with older ones."
      : '';
    const cost = costWords(this.writePrice(model)) || 'a few dollars at most';
    const ok = window.confirm(
      `Have Claude write 10 test tasks for ${this.skill().name}?\n\n` +
        `This uses paid Claude calls on your API key, ${cost}.${again}`,
    );
    if (ok) await this.start('trials.write_tasks', { skill_id: this.skill().id, model });
  }

  protected async score(model: string): Promise<void> {
    const ok = window.confirm(
      `Test ${this.name()} with waza?\n\nEvery task is done twice, with and without the skill. ` +
        this.price() +
        this.unfair(),
    );
    if (ok) await this.start('trials.score', { version_id: this.version().id, model });
  }

  protected async scoreWithClaude(model: string): Promise<void> {
    const ok = window.confirm(
      `Test ${this.name()} with Claude Code?\n\nClaude Code does every task twice, with the skill ` +
        `installed and without it, and a second Claude model judges each answer. ` +
        this.price() +
        this.unfair(),
    );
    if (ok)
      await this.start('trials.score', { version_id: this.version().id, tool: 'claude', model });
  }

  protected async improve(model: string): Promise<void> {
    const ok = window.confirm(
      `Improve ${this.name()} with SkillOpt?\n\nIt makes a new version only if the answers get ` +
        `clearly better, and that version is then checked as usual. ${this.price()}${this.unfair()}`,
    );
    if (ok) await this.start('trials.improve', { version_id: this.version().id, model });
  }

  protected label(versionId: string | null): string {
    const v = this.skill().versions.find((x) => x.id === versionId);
    return v ? `v${v.number}` : 'a removed version';
  }

  private name(): string {
    return `${this.skill().name} v${this.version().number}`;
  }

  private price(): string {
    const limit = this.limit();
    const stop = limit === null ? 'the limit in Settings' : dollars(limit);
    return `This uses paid Claude calls on your API key and stops at about ${stop}.`;
  }

  private unfair(): string {
    const why = this.tasks()?.unfair;
    return why
      ? `\n\nThe box can't test this skill fairly, so don't rely on the result. ${why}`
      : '';
  }

  private async start(method: string, params: object): Promise<void> {
    try {
      await this.engine.call<JobView>(method, params);
    } catch (e) {
      this.notify.error('That did not start', e);
    }
  }
}
