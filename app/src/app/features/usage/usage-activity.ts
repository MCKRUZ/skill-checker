import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import { DayRange, DayTotal, TokenOverview } from '../../core/token-models';
import { GridColumn } from '../../shared/data-grid/grid-model';
import { FilterButton } from '../../shared/filters/filter-button';
import { FilterChips } from '../../shared/filters/filter-chips';
import { FilterState } from '../../shared/filters/filter-state';
import { timeOf } from '../../shared/format';
import { InsightOutcomesPanel } from '../insights/insight-outcomes';
import { Column, ColumnsChart } from './columns-chart';
import {
  COST_FILTER,
  REPLY_FILTER,
  TOKEN_FILTER,
  breakdown,
  busiestHour,
  cacheShare,
  dayLabel,
  dollars,
  everyDay,
  hourLabel,
  modelName,
  percent,
  rangeText,
  tokenCount,
  unpricedNote,
} from './usage-words';

/** The day-by-day table's columns. A day is a local date, so it's read as one. */
const COLUMNS: readonly GridColumn<DayTotal>[] = [
  { id: 'day', header: 'Day', value: (d) => timeOf(`${d.day}T00:00`), filter: 'date' },
  { id: 'cost', header: 'Cost', value: (d) => d.cost, ...COST_FILTER },
  { id: 'tokens', header: 'Tokens', value: (d) => d.tokens, ...TOKEN_FILTER },
  { id: 'replies', header: 'Replies', value: (d) => d.replies, ...REPLY_FILTER },
];

type Measure = 'cost' | 'tokens';

/** How much was used over the window: headline figures, each day, each hour of the day, and each model. */
@Component({
  selector: 'sc-usage-activity',
  imports: [ColumnsChart, InsightOutcomesPanel, FilterButton, FilterChips],
  templateUrl: './usage-activity.html',
  styleUrls: ['./usage-common.scss', './usage-activity.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class UsageActivity {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  readonly days = input.required<DayRange>();
  readonly revision = input(0);

  protected readonly data = signal<TokenOverview | null>(null);
  protected readonly measure = signal<Measure>('cost');
  protected readonly dollars = dollars;
  protected readonly tokenCount = tokenCount;
  protected readonly modelName = modelName;
  protected readonly percent = percent;
  protected readonly dayLabel = dayLabel;
  protected readonly cacheShare = cacheShare;
  protected readonly unpricedNote = unpricedNote;
  protected readonly rangeText = rangeText;

  protected readonly filters = new FilterState(
    () => COLUMNS,
    () => (this.data()?.by_day ?? []).slice().reverse(),
  );
  protected readonly dayRows = computed(() => {
    const d = this.data();
    return d ? everyDay(d.by_day, d.days) : [];
  });
  protected readonly dayColumns = computed<Column[]>(() => {
    const rows = this.dayRows();
    const every = Math.max(1, Math.ceil(rows.length / 6));
    return rows.map((r, i) => ({
      key: r.day,
      value: this.measure() === 'cost' ? r.cost : r.tokens,
      tick: i % every === 0 ? dayLabel(r.day) : '',
      title: dayLabel(r.day),
      lines:
        this.measure() === 'cost'
          ? [
              dollars(r.cost),
              `${tokenCount(r.tokens)} tokens`,
              `${r.replies.toLocaleString('en-US')} replies`,
            ]
          : [
              `${tokenCount(r.tokens)} tokens`,
              dollars(r.cost),
              `${r.replies.toLocaleString('en-US')} replies`,
            ],
    }));
  });
  protected readonly hourColumns = computed<Column[]>(() =>
    (this.data()?.by_hour ?? []).map((h) => ({
      key: String(h.hour),
      value: h.replies,
      tick: h.hour % 6 === 0 ? hourLabel(h.hour) : '',
      title: `${hourLabel(h.hour)} to ${hourLabel((h.hour + 1) % 24)}`,
      lines: [
        `${h.replies.toLocaleString('en-US')} replies`,
        `${tokenCount(h.tokens)} tokens`,
        dollars(h.cost),
      ],
    })),
  );
  protected readonly busiest = computed(() => busiestHour(this.data()?.by_hour ?? []));
  protected readonly kinds = computed(() => {
    const total = this.data()?.total;
    return total ? breakdown(total) : [];
  });
  protected readonly topModelCost = computed(() =>
    Math.max(0, ...(this.data()?.by_model ?? []).map((m) => m.cost)),
  );
  protected readonly hourLabel = hourLabel;
  protected readonly money = (n: number) => dollars(n);
  protected readonly count = (n: number) => tokenCount(n);
  protected readonly replies = (n: number) => Math.round(n).toLocaleString('en-US');

  constructor() {
    effect(() => {
      const days = this.days();
      this.revision();
      void this.load(days);
    });
  }

  private async load(days: DayRange): Promise<void> {
    try {
      this.data.set(await this.engine.call<TokenOverview>('tokens.overview', { days }));
    } catch (e) {
      this.notify.error('Could not total token use', e);
    }
  }

  protected width(value: number, top: number): number {
    return top > 0 ? Math.max(0.5, (value / top) * 100) : 0;
  }
}
