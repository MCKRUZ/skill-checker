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
import { Router, RouterLink } from '@angular/router';
import { ActivityStore } from '../../core/activity.store';
import { Engine } from '../../core/engine';
import { Check, Report, SkillDetail, Version } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { SkillsStore } from '../../core/skills.store';
import { AgoPipe, StagePipe, originLabel } from '../../shared/format';
import { VerdictBadge } from '../../shared/verdict-badge';
import { CheckProgressView } from './check-progress';
import { FilesView } from './files-view';
import { ReportView } from './report-view';

type Tab = 'report' | 'files' | 'versions';

@Component({
  selector: 'sc-skill-page',
  imports: [RouterLink, VerdictBadge, ReportView, CheckProgressView, FilesView, AgoPipe, StagePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './skill-page.html',
  styleUrl: './skill-page.scss',
})
export class SkillPage {
  /** Route parameter (component input binding). */
  readonly id = input.required<string>();
  private readonly engine = inject(Engine);
  private readonly store = inject(SkillsStore);
  private readonly notify = inject(Notifier);
  private readonly router = inject(Router);
  protected readonly activity = inject(ActivityStore);

  protected readonly skill = signal<SkillDetail | null>(null);
  protected readonly versionId = signal<string>('');
  protected readonly tab = signal<Tab>('report');
  protected readonly report = signal<{ check: Check; report: Report } | null>(null);
  protected readonly missing = signal(false);

  protected readonly version = computed<Version | undefined>(() => {
    const s = this.skill();
    return s?.versions.find((v) => v.id === this.versionId()) ?? s?.versions[0];
  });
  protected readonly lastCheck = computed(() =>
    this.version()?.checks?.find((c) => c.status === 'done'),
  );
  protected readonly progress = computed(() => this.activity.checkFor(this.id()));
  protected readonly job = computed(() => this.activity.jobFor(this.id()));
  protected readonly origin = computed(() => originLabel(this.skill()?.origin ?? {}));

  constructor() {
    effect(() => void this.load(this.id()));
    effect(() => {
      const changed = this.store.changed();
      if (changed.skillId === untracked(this.id)) void this.load(changed.skillId);
    });
    effect(() => {
      const check = this.lastCheck();
      if (check) void this.loadReport(check.id);
      else this.report.set(null);
    });
  }

  protected async load(id: string): Promise<void> {
    try {
      const s = await this.engine.call<SkillDetail>('skills.get', { skill_id: id });
      this.skill.set(s);
      this.missing.set(false);
      if (!s.versions.some((v) => v.id === this.versionId()))
        this.versionId.set(s.versions[0]?.id ?? '');
    } catch {
      this.missing.set(true);
    }
  }

  private async loadReport(checkId: string): Promise<void> {
    if (this.report()?.check.id === checkId) return;
    try {
      this.report.set(await this.engine.call('checks.report', { check_id: checkId }));
    } catch (e) {
      this.notify.error('Could not open the report', e);
    }
  }

  protected async checkNow(): Promise<void> {
    await this.store.check(this.id(), this.version()?.id);
    this.tab.set('report');
  }

  protected async remove(): Promise<void> {
    const s = this.skill();
    if (
      !s ||
      !confirm(
        `Remove ${s.name} from the workspace? Its versions and reports are deleted. The original source is not touched.`,
      )
    )
      return;
    await this.store.remove(s.id);
    void this.router.navigate(['/workflow']);
  }
}
