import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { ActivityStore } from '../../core/activity.store';
import { SkillSummary, Stage } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { SkillsStore } from '../../core/skills.store';
import {
  fromOptions,
  matches,
  sharedNames,
  stateOptions,
  usedOptions,
  whereOptions,
} from './board-filter';
import { SkillCard } from './skill-card';

interface Column {
  readonly id: string;
  readonly title: string;
  readonly hint: string;
  readonly stages: readonly Stage[];
}

/** Left to right is the workflow: find & import → check → improve → approve → install. */
const COLUMNS: readonly Column[] = [
  { id: 'imported', title: 'Imported', hint: 'Waiting for a first check', stages: ['imported'] },
  {
    id: 'working',
    title: 'Checking & improving',
    hint: 'Checkers or a maker are working on these',
    stages: ['checking', 'improving'],
  },
  {
    id: 'review',
    title: 'Needs review',
    hint: 'Issues found, or too few checkers ran',
    stages: ['needs_review'],
  },
  { id: 'approved', title: 'Approved', hint: 'Passed; ready to install', stages: ['approved'] },
  {
    id: 'installed',
    title: 'Installed',
    hint: 'Copied into your skills folder',
    stages: ['installed'],
  },
  {
    id: 'blocked',
    title: 'Blocked',
    hint: 'Confirmed security problems; never installed',
    stages: ['blocked'],
  },
];

@Component({
  selector: 'sc-workflow-page',
  imports: [SkillCard, RouterLink, DatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './workflow-page.html',
  styleUrl: './workflow-page.scss',
})
export class WorkflowPage {
  protected readonly store = inject(SkillsStore);
  protected readonly activity = inject(ActivityStore);
  private readonly notify = inject(Notifier);
  protected readonly filter = signal('');
  protected readonly where = signal('');
  protected readonly from = signal('');
  protected readonly used = signal('');
  protected readonly state = signal('');
  protected readonly busy = signal(false);

  protected readonly whereChoices = computed(() => whereOptions(this.store.skills()));
  protected readonly fromChoices = computed(() => fromOptions(this.store.skills()));
  protected readonly usedChoices = computed(() => usedOptions(this.store.skills()));
  protected readonly stateChoices = computed(() => stateOptions(this.store.skills()));
  protected readonly filtered = computed(
    () => !!(this.filter().trim() || this.where() || this.from() || this.used() || this.state()),
  );
  /** Hover text for the usage note: the runs that could not be credited to one skill. */
  protected readonly usageGaps = computed(() => {
    const u = this.store.usage();
    if (!u) return '';
    const list = (xs: readonly { name: string; uses: number }[]) =>
      xs.slice(0, 8).map((x) => `${x.name} (${x.uses})`).join(', ') || 'none';
    return (
      `${u.matched} of ${u.runs} runs credited to a skill, read from ${u.files} logs.\n` +
      `Fit several skills, so not counted: ${list(u.ambiguous)}\n` +
      `Loaded by Claude Code but not on the board: ${list(u.not_imported)}\n` +
      `Built in, or no longer installed: ${list(u.unmatched)}`
    );
  });

  protected readonly visible = computed(() => {
    const f = {
      text: this.filter(),
      where: this.where(),
      from: this.from(),
      used: this.used(),
      state: this.state(),
    };
    const all = this.store.skills();
    const shared = sharedNames(all);
    const now = Date.now();
    return all.filter((s) => matches(s, f, now, shared));
  });

  protected readonly columns = computed(() =>
    COLUMNS.map((c) => ({
      ...c,
      skills: this.visible().filter((s) => c.stages.includes(s.stage)),
    })),
  );

  /** Empty columns shrink, so all six fit in a normal window and the busy ones get the room. */
  protected readonly gridTemplate = computed(() =>
    this.columns()
      .map((c) => (c.skills.length ? 'minmax(210px, 1fr)' : 'minmax(128px, 0.55fr)'))
      .join(' '),
  );

  /** The bulk buttons act on what the board shows, so a filter limits how much they start. */
  protected readonly waiting = computed(() =>
    this.visible().filter((s) => s.stage === 'imported' && !this.activity.busy(s.id)),
  );

  /** Skills the workflow can still move forward: not yet checked, or checked and in need of work. */
  protected readonly unfinished = computed(() =>
    this.visible().filter(
      (s) => (s.stage === 'imported' || s.stage === 'needs_review') && !this.activity.busy(s.id),
    ),
  );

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
