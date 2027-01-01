import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { ActivityStore } from '../../core/activity.store';
import { SkillSummary } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { SkillsStore } from '../../core/skills.store';
import { FilterChips } from '../../shared/filters/filter-chips';
import { FilterState } from '../../shared/filters/filter-state';
import { boardGrid, boardOf, leftAlone } from './board-columns';
import { boardColumns, matchesText } from './board-filter';
import { SkillCard } from './skill-card';

@Component({
  selector: 'sc-workflow-page',
  imports: [SkillCard, RouterLink, DatePipe, FilterChips],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './workflow-page.html',
  styleUrl: './workflow-page.scss',
})
export class WorkflowPage {
  protected readonly store = inject(SkillsStore);
  protected readonly activity = inject(ActivityStore);
  private readonly notify = inject(Notifier);
  protected readonly filter = signal('');
  protected readonly busy = signal(false);

  private readonly found = computed(() =>
    this.store.skills().filter((s) => matchesText(s, this.filter())),
  );
  private readonly filterable = computed(() =>
    boardColumns(this.store.skills(), this.store.usageRead()),
  );
  protected readonly filters = new FilterState(
    () => this.filterable(),
    () => this.found(),
  );
  /** Hover text for the usage note: the runs that could not be credited to one skill. */
  protected readonly usageGaps = computed(() => {
    const u = this.store.usage();
    if (!u) return '';
    const list = (xs: readonly { name: string; uses: number }[]) =>
      xs
        .slice(0, 8)
        .map((x) => `${x.name} (${x.uses})`)
        .join(', ') || 'none';
    return (
      `${u.matched} of ${u.runs} runs credited to a skill, read from ${u.files} logs.\n` +
      `Fit several skills, so not counted: ${list(u.ambiguous)}\n` +
      `Loaded by Claude Code but not on the board: ${list(u.not_imported)}\n` +
      `Built in, or no longer installed: ${list(u.unmatched)}`
    );
  });

  protected readonly visible = this.filters.kept;

  protected readonly columns = computed(() => boardOf(this.visible()));
  /** The columns whose skills with nothing worth changing are unfolded. */
  protected readonly unfolded = signal<ReadonlySet<string>>(new Set());
  protected readonly leftAlone = computed(() => leftAlone(this.visible()));

  /** Empty columns shrink, so they all fit in a normal window and the busy ones get the room. */
  protected readonly gridTemplate = computed(() => boardGrid(this.columns()));

  /** The bulk buttons act on what the board shows, so a filter limits how much they start. */
  protected readonly waiting = computed(() =>
    this.visible().filter((s) => s.stage === 'imported' && !this.activity.busy(s.id)),
  );

  /** Skills the workflow can still move forward: not yet checked, or checked and in need of work. One with nothing
   * worth changing, or a new version waiting for a choice, is left alone. */
  protected readonly unfinished = computed(() =>
    this.visible().filter(
      (s) =>
        (s.stage === 'imported' || s.stage === 'needs_review') &&
        s.improve.state === 'open' &&
        !this.activity.busy(s.id),
    ),
  );

  protected fold(column: string): void {
    this.unfolded.update((open) => {
      const next = new Set(open);
      if (!next.delete(column)) next.add(column);
      return next;
    });
  }

  protected async runWorkflow(): Promise<void> {
    const ids = this.unfinished().map((s) => s.id);
    this.busy.set(true);
    try {
      await this.store.runWorkflow(ids);
      this.notify.info(
        `Running the workflow on ${ids.length} skill${ids.length === 1 ? '' : 's'}`,
        'One at a time: check, improve while it needs work, re-check.',
      );
    } finally {
      this.busy.set(false);
    }
  }

  protected async checkWaiting(): Promise<void> {
    const ids = this.waiting().map((s: SkillSummary) => s.id);
    this.busy.set(true);
    try {
      for (const id of ids) await this.store.check(id);
      this.notify.info(
        `Checking ${ids.length} skill${ids.length === 1 ? '' : 's'}`,
        'Progress shows on each card.',
      );
    } finally {
      this.busy.set(false);
    }
  }

  protected async importLibrary(): Promise<void> {
    await this.store.import('claude-code');
    this.notify.info(
      'Importing every skill Claude Code can load',
      'Your skills folder, enabled plugins and your projects. Each skill is copied into the workspace; the originals are not changed.',
    );
  }
}
