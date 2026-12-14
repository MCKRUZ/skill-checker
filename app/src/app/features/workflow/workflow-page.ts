import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ActivityStore } from '../../core/activity.store';
import { SkillSummary, Stage } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { SkillsStore } from '../../core/skills.store';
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
  imports: [SkillCard, RouterLink],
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

  protected readonly visible = computed(() => {
    const q = this.filter().trim().toLowerCase();
    const all = this.store.skills();
    return q
      ? all.filter((s) => `${s.name} ${s.description} ${s.origin_ref}`.toLowerCase().includes(q))
      : all;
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

  protected readonly waiting = computed(() =>
    this.store.skills().filter((s) => s.stage === 'imported' && !this.activity.busy(s.id)),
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
    await this.store.import('library');
    this.notify.info(
      'Importing your skills library',
      'Each skill is copied into the workspace; the originals are not changed.',
    );
  }
}
