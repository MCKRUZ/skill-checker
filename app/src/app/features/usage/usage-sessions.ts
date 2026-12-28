import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
  output,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import {
  counted,
  outcomeRank,
  outcomeText,
  outcomeTone,
  plainLabel,
} from '../insights/insight-words';
import { DayRange, SessionDetail, SessionList, SessionRow } from '../../core/token-models';
import { GridColumn } from '../../shared/data-grid/grid-model';
import { FilterChips } from '../../shared/filters/filter-chips';
import { FilterState } from '../../shared/filters/filter-state';
import { timeOf } from '../../shared/format';
import {
  COST_FILTER,
  TOKEN_FILTER,
  breakdown,
  cacheShare,
  dayLabel,
  dollars,
  lasted,
  modelName,
  percent,
  projectName,
  rangeText,
  sessionName,
  tokenCount,
  whenText,
} from './usage-words';

/** How many sessions the list shows before "Show more", and how many more each press adds. */
const STEP = 50;

const COLUMNS: readonly GridColumn<SessionRow>[] = [
  { id: 'project', header: 'Project', value: projectName, filter: 'choice' },
  {
    id: 'outcome',
    header: 'How it went',
    value: (s) => outcomeRank(s.outcome),
    text: (s) => (s.outcome ? outcomeText(s.outcome) : 'Not judged'),
    filter: 'choice',
  },
  { id: 'cost', header: 'Cost', value: (s) => s.cost, ...COST_FILTER },
  { id: 'tokens', header: 'Tokens', value: (s) => s.tokens, ...TOKEN_FILTER },
  { id: 'last', header: 'Last active', value: (s) => timeOf(s.last), filter: 'date' },
];

/** Every session with a reply in the window, newest first, and what one of them used. */
@Component({
  selector: 'sc-usage-sessions',
  imports: [FilterChips],
  templateUrl: './usage-sessions.html',
  styleUrls: ['./usage-common.scss', './usage-sessions.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class UsageSessions {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  readonly days = input.required<DayRange>();
  readonly revision = input(0);
  /** Only this project's sessions, when set. */
  readonly project = input<string | null>(null);
  readonly clearProject = output<void>();

  protected readonly query = signal('');
  protected readonly rows = signal<readonly SessionRow[] | null>(null);
  private readonly found = computed(() => {
    const words = this.query().trim().toLowerCase();
    return (this.rows() ?? []).filter((r) =>
      `${sessionName(r)} ${r.name} ${r.project} ${r.session}`.toLowerCase().includes(words),
    );
  });
  protected readonly filters = new FilterState(
    () => COLUMNS,
    () => this.found(),
  );
  private readonly limit = linkedSignal({
    source: () => this.filters.kept(),
    computation: () => STEP,
  });
  protected readonly listed = computed(() => this.filters.kept().slice(0, this.limit()));
  protected readonly more = computed(() => this.filters.kept().length - this.listed().length);
  protected readonly step = STEP;
  private readonly chosen = signal<string | null>(null);
  protected readonly detail = signal<SessionDetail | null>(null);
  private asked = 0;

  protected readonly selected = computed(() => {
    const rows = this.filters.kept();
    return rows.find((r) => r.session === this.chosen()) ?? rows[0] ?? null;
  });
  protected readonly projectLabel = computed(() => {
    const p = this.project();
    return p === null ? '' : projectName({ project: p, name: this.rows()?.[0]?.name ?? '' });
  });

  protected readonly sessionName = sessionName;
  protected readonly projectName = projectName;
  protected readonly dollars = dollars;
  protected readonly tokenCount = tokenCount;
  protected readonly whenText = whenText;
  protected readonly lasted = lasted;
  protected readonly modelName = modelName;
  protected readonly percent = percent;
  protected readonly dayLabel = dayLabel;
  protected readonly breakdown = breakdown;
  protected readonly cacheShare = cacheShare;
  protected readonly rangeText = rangeText;
  protected readonly outcomeText = outcomeText;
  protected readonly outcomeTone = outcomeTone;
  protected readonly plainLabel = plainLabel;
  protected readonly counted = counted;

  constructor() {
    effect(() => {
      const params = { days: this.days(), project: this.project() };
      this.revision();
      void this.load(params);
    });
    effect(() => {
      const s = this.selected()?.session;
      this.revision();
      void this.loadDetail(s ?? null);
    });
  }

  private async load(params: Record<string, unknown>): Promise<void> {
    const ask = ++this.asked;
    try {
      const list = await this.engine.call<SessionList>('tokens.sessions', params);
      if (ask === this.asked) this.rows.set(list.sessions);
    } catch (e) {
      this.notify.error('Could not list the sessions', e);
    }
  }

  protected showMore(): void {
    this.limit.update((n) => n + STEP);
  }

  private async loadDetail(session: string | null): Promise<void> {
    if (!session) {
      this.detail.set(null);
      return;
    }
    try {
      const d = await this.engine.call<SessionDetail>('tokens.session', { session });
      if (this.selected()?.session === session) this.detail.set(d);
    } catch (e) {
      this.notify.error('Could not read the session', e);
    }
  }

  protected choose(session: string): void {
    this.chosen.set(session);
  }

  protected width(value: number, top: number): number {
    return top > 0 ? Math.max(0.5, (value / top) * 100) : 0;
  }
}
