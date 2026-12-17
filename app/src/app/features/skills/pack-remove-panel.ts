import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { jobResult } from '../../core/job-result';
import { Notifier } from '../../core/notifier';
import { PackList, PackRemoved } from '../../core/pack-models';
import { joined, leftLine, loadNote, runsLabel, skillsCount } from './pack-words';

/**
 * Remove skills of one pack from this computer through the installer that put them there: the whole pack is
 * listed, with the skill it was opened from ticked. A backup is made first and the removal can be put back.
 */
@Component({
  selector: 'sc-pack-remove-panel',
  templateUrl: './pack-remove-panel.html',
  styleUrl: './pack-remove-panel.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PackRemovePanel {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  readonly repo = input.required<string>();
  /** The skill it was opened from, ticked at first; '' to tick the whole pack. */
  readonly name = input.required<string>();
  /** Emitted once a removal has finished, whatever its outcome, so the page can read the skills again. */
  readonly finished = output<void>();

  protected readonly list = signal<PackList | null>(null);
  protected readonly ticked = signal<ReadonlySet<string>>(new Set());
  protected readonly running = signal(false);
  protected readonly done = signal<PackRemoved | null>(null);
  protected readonly failed = signal('');

  protected readonly runsLabel = runsLabel;
  protected readonly loadNote = loadNote;
  protected readonly leftLine = leftLine;
  protected readonly skills = computed(
    () => this.list()?.packs.find((p) => p.repo === this.repo())?.skills ?? [],
  );
  /** Set aside (Claude Code only) is worth pointing to only when Claude Code loads one of them. */
  protected readonly anyLoaded = computed(() => this.skills().some((s) => s.in_claude));
  protected readonly action = computed(() => `Remove ${skillsCount(this.ticked().size)}`);
  protected readonly removedLine = computed(() => {
    const names = this.done()?.removed ?? [];
    return names.length ? `Removed ${joined(names)}.` : '';
  });

  constructor() {
    effect(() => {
      const repo = this.repo();
      this.ticked.set(new Set(this.name() ? [this.name()] : []));
      this.done.set(null);
      this.failed.set('');
      void this.load(repo);
    });
  }

  private async load(repo: string): Promise<void> {
    try {
      const list = await this.engine.call<PackList>('packs.list');
      if (repo !== this.repo()) return;
      this.list.set(list);
      // opened for a whole pack rather than one skill: start with every skill ticked
      if (!this.name()) this.ticked.set(new Set(this.skills().map((s) => s.name)));
    } catch (e) {
      this.failed.set(`Could not read the skill packs: ${String(e)}`);
    }
  }

  protected toggle(name: string): void {
    const next = new Set(this.ticked());
    if (!next.delete(name)) next.add(name);
    this.ticked.set(next);
  }

  /** Shown here and as a notice, since a removed skill's row leaves the table and closes this panel. */
  private report(r: PackRemoved): void {
    this.done.set(r);
    if (r.removed.length)
      this.notify.good(
        this.removedLine(),
        `A copy is kept in ${r.backup}. Put back is above the Skills table.`,
      );
    const problems = [...r.left.map((x) => leftLine(x.name, x.parts)), r.error].filter(Boolean);
    if (problems.length) this.notify.error('Not everything was removed', problems.join(' '));
  }

  private fail(message: string): void {
    this.failed.set(message);
    this.notify.error('The skills were not removed', message);
  }

  protected async remove(): Promise<void> {
    if (this.running() || !this.ticked().size) return;
    const names = this.skills()
      .map((s) => s.name)
      .filter((n) => this.ticked().has(n));
    this.running.set(true);
    this.failed.set('');
    try {
      const job = await jobResult<PackRemoved>(this.engine, 'packs.remove', {
        repo: this.repo(),
        names,
      });
      if (job.status === 'done') this.report(job.result);
      else this.fail(job.error || 'The removal did not finish.');
    } catch (e) {
      this.fail(e instanceof Error ? e.message : String(e));
    } finally {
      this.running.set(false);
      this.finished.emit();
    }
  }
}
