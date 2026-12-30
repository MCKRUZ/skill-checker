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
import { ClaudeButton } from '../../shared/claude-button';
import { Router, RouterLink } from '@angular/router';
import { ActivityStore } from '../../core/activity.store';
import { Engine } from '../../core/engine';
import { CheckReport, Install, InstallPreview, SkillDetail, Version } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { SkillsStore } from '../../core/skills.store';
import { GridColumn } from '../../shared/data-grid/grid-model';
import { FilterButton } from '../../shared/filters/filter-button';
import { FilterChips } from '../../shared/filters/filter-chips';
import { FilterState } from '../../shared/filters/filter-state';
import { AgoPipe, OutcomePipe, StagePipe, originLabel, timeOf } from '../../shared/format';
import { originTags } from '../../shared/origin-tags';
import { VerdictBadge, verdictWord } from '../../shared/verdict-badge';
import { CheckProgressView } from './check-progress';
import { FilesView } from './files-view';
import { DiffView } from './diff-view';
import { HistoryView } from './history-view';
import { InstallPanel } from './install-panel';
import { ReportView } from './report-view';
import { UsagePanel } from './usage-panel';
import { ReorgPanel } from './reorg-panel';
import { SameName } from './same-name';
import { SwitchPanel } from './switch-panel';
import { TrialsTab } from './trials-tab';
import { offeredPlan, pickVersion } from './version-pick';

type Tab = 'report' | 'test' | 'files' | 'versions' | 'history';

const verdictOf = (v: Version) => v.checks?.[0]?.verdict;

/** The Versions tab's columns. */
const VERSION_COLUMNS: readonly GridColumn<Version>[] = [
  { id: 'version', header: 'Version', value: (v) => v.number, filter: 'number' },
  { id: 'by', header: 'Made by', value: (v) => v.created_by, filter: 'choice' },
  {
    id: 'verdict',
    header: 'Verdict',
    value: (v) => {
      const said = verdictOf(v);
      return said ? verdictWord(said) : 'Not checked';
    },
    filter: 'choice',
  },
  { id: 'note', header: 'Note', value: (v) => v.note, filter: 'text' },
  { id: 'created', header: 'Created', value: (v) => timeOf(v.created_at), filter: 'date' },
];

@Component({
  selector: 'sc-skill-page',
  imports: [
    ClaudeButton,
    RouterLink,
    VerdictBadge,
    ReportView,
    CheckProgressView,
    FilesView,
    DiffView,
    HistoryView,
    InstallPanel,
    UsagePanel,
    ReorgPanel,
    SwitchPanel,
    SameName,
    TrialsTab,
    AgoPipe,
    StagePipe,
    OutcomePipe,
    FilterButton,
    FilterChips,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './skill-page.html',
  styleUrl: './skill-page.scss',
})
export class SkillPage {
  /** Route parameter (component input binding). */
  readonly id = input.required<string>();
  private readonly engine = inject(Engine);
  protected readonly store = inject(SkillsStore);
  private readonly notify = inject(Notifier);
  private readonly router = inject(Router);
  protected readonly activity = inject(ActivityStore);

  protected readonly skill = signal<SkillDetail | null>(null);
  protected readonly versionId = signal<string>('');
  protected readonly tab = signal<Tab>('report');
  /** The version whose changes (against its parent) are open in the Versions tab. */
  protected readonly compareId = signal<string>('');
  protected readonly versionFilters = new FilterState(
    () => VERSION_COLUMNS,
    () => this.skill()?.versions ?? [],
    () => this.id(),
  );
  protected readonly report = signal<CheckReport | null>(null);
  protected readonly missing = signal(false);
  /** The install offer the user opened; shown only while its version is the one on screen. */
  protected readonly openedPlan = signal<InstallPreview | null>(null);
  private loads = 0;

  protected readonly version = computed<Version | undefined>(() => {
    const s = this.skill();
    return s?.versions.find((v) => v.id === this.versionId()) ?? s?.versions[0];
  });
  protected readonly lastCheck = computed(() =>
    this.version()?.checks?.find((c) => c.status === 'done'),
  );
  protected readonly progress = computed(() => this.activity.checkFor(this.id()));
  /** The job working on this skill, or a workflow run that has it queued. */
  protected readonly job = computed(
    () => this.activity.jobFor(this.id()) ?? this.activity.queuedIn(this.id()),
  );
  protected readonly origin = computed(() => originLabel(this.skill()?.origin ?? {}));
  /** "Global · Plugin: deep-plan · " before the path, so the page says where Claude Code applies the skill. */
  protected readonly placeLine = computed(() => {
    const t = originTags(this.skill()?.origin ?? {});
    return [t.where, t.from].filter(Boolean).join(' · ') + ' · ';
  });
  /** Why "Improve" is unavailable for the selected version, or '' when a maker can work on it. */
  protected readonly cannotImprove = computed(() => {
    const check = this.lastCheck();
    if (!check) return 'Check this version first: the maker works from its findings';
    if (check.verdict === 'BLOCK') return 'Blocked skills are never handed to a maker';
    return '';
  });
  /** Changes whenever the engine reports a change to this skill. */
  private readonly revision = computed(() => this.store.revisionOf(this.id()));
  protected readonly installPlan = computed(() =>
    offeredPlan(this.openedPlan(), this.version()?.id ?? ''),
  );
  protected readonly activeInstall = computed(() =>
    this.skill()?.installs.find((i) => !i.removed_at),
  );
  protected readonly installedNumber = computed(
    () =>
      this.skill()?.versions.find((v) => v.id === this.activeInstall()?.version_id)?.number ?? '?',
  );

  constructor() {
    effect(() => {
      const id = this.id();
      this.revision();
      untracked(() => void this.load(id));
    });
    effect(() => {
      const check = this.lastCheck();
      if (check) void this.loadReport(check.id);
      else this.report.set(null);
    });
  }

  protected async load(id: string): Promise<void> {
    // Replies can arrive out of order; only the newest load, for the skill still on screen, counts.
    const n = ++this.loads;
    const current = () => n === this.loads && id === untracked(this.id);
    try {
      const s = await this.engine.call<SkillDetail>('skills.get', { skill_id: id });
      if (!current()) return;
      const before = untracked(this.skill);
      const shown = pickVersion(
        before?.id === s.id ? before.versions : undefined,
        untracked(this.versionId),
        s.versions,
      );
      this.versionId.set(shown);
      this.skill.set(s);
      this.missing.set(false);
    } catch {
      if (current()) this.missing.set(true);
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

  protected async improve(model: string): Promise<void> {
    await this.store.improve(this.id(), this.version()?.id, model);
    this.tab.set('report');
  }

  protected async runWorkflow(): Promise<void> {
    await this.store.runWorkflow([this.id()]);
    this.tab.set('history');
  }

  protected async openInstall(): Promise<void> {
    try {
      this.openedPlan.set(
        await this.engine.call<InstallPreview>('installs.preview', {
          version_id: this.version()?.id,
        }),
      );
    } catch (e) {
      this.notify.error('Could not prepare the install', e);
    }
  }

  protected async uninstall(inst: Install): Promise<void> {
    const after = inst.backup_path
      ? 'The folder archived before it is put back.'
      : 'Nothing was archived before it, so the skill will no longer be installed.';
    if (!confirm(`Uninstall? The installed folder is archived. ${after}`)) return;
    try {
      await this.engine.call('installs.uninstall', { install_id: inst.id });
      this.notify.info('Uninstalled', 'The installed copy was archived.');
      void this.load(this.id());
    } catch (e) {
      this.notify.error('Uninstall failed', e);
    }
  }

  protected installed(): void {
    this.openedPlan.set(null);
    void this.load(this.id());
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
