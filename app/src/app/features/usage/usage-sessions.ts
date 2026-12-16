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
import { Notifier } from '../../core/notifier';
import { counted, outcomeText, outcomeTone, plainLabel } from '../insights/insight-words';
import { DayRange, SessionDetail, SessionPage, SessionRow } from '../../core/token-models';
import {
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

/** Every session with a reply in the window, newest first, and what one of them used. */
@Component({
  selector: 'sc-usage-sessions',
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
  protected readonly rows = signal<readonly SessionRow[]>([]);
  protected readonly total = signal<number | null>(null);
  protected readonly loadingMore = signal(false);
  private readonly chosen = signal<string | null>(null);
  protected readonly detail = signal<SessionDetail | null>(null);
  private asked = 0;

  protected readonly selected = computed(() => {
    const rows = this.rows();
    return rows.find((r) => r.session === this.chosen()) ?? rows[0] ?? null;
  });
  protected readonly more = computed(() => (this.total() ?? 0) - this.rows().length);
  protected readonly projectLabel = computed(() => {
    const p = this.project();
    return p === null ? '' : projectName({ project: p, name: this.rows()[0]?.name ?? '' });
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
      const params = { days: this.days(), project: this.project(), query: this.query() };
      this.revision();
      void this.load(params, 0);
    });
    effect(() => {
      const s = this.selected()?.session;
      this.revision();
      void this.loadDetail(s ?? null);
    });
  }

  private async load(params: Record<string, unknown>, offset: number): Promise<void> {
    const ask = ++this.asked;
    try {
      const page = await this.engine.call<SessionPage>('tokens.sessions', { ...params, offset });
      if (ask !== this.asked) return;
      this.rows.set(offset ? [...this.rows(), ...page.sessions] : page.sessions);
      this.total.set(page.total);
    } catch (e) {
      this.notify.error('Could not list the sessions', e);
    }
  }

  protected async showMore(): Promise<void> {
    this.loadingMore.set(true);
    const params = { days: this.days(), project: this.project(), query: this.query() };
    await this.load(params, this.rows().length);
    this.loadingMore.set(false);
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
