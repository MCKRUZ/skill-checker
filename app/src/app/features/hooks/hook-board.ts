import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { HookBoard, HookCard, HookExplainStatus } from '../../core/hook-models';
import { Notifier } from '../../core/notifier';
import {
  BOARD_COLUMNS,
  ExplainProgress,
  canExplain,
  cardTitle,
  cardsIn,
  explainText,
  progressOf,
  verdictText,
  verdictTone,
  whenText,
  whoseText,
} from './hook-board-words';

/**
 * The review board: every hook in one of four columns (worth a look, not reviewed, kept, off), each with why it
 * sits there. Above it, the automatic Explain run's progress and spend. Turning off and putting back go through
 * the page, which keeps its confirm and Undo; opening a card shows it in the page's side panel.
 */
@Component({
  selector: 'sc-hook-board',
  templateUrl: './hook-board.html',
  styleUrl: './hook-board.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class HookBoardPanel {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);

  /** Anything that changes when the page reads its hooks again, so the board follows. */
  readonly stamp = input<unknown>(null);
  /** The card shown in the side panel. */
  readonly chosen = input<string | null>(null);
  readonly open = output<string>();
  /** Open the hook at its Fix section. */
  readonly fix = output<string>();
  readonly turnOff = output<HookCard>();
  readonly putBack = output<string>();

  protected readonly board = signal<HookBoard | null>(null);
  protected readonly status = signal<HookExplainStatus | null>(null);
  private readonly progress = signal<ExplainProgress | null>(null);
  protected readonly busy = signal(false);

  protected readonly columns = BOARD_COLUMNS;
  protected readonly cardsIn = cardsIn;
  protected readonly cardTitle = cardTitle;
  protected readonly whenText = whenText;
  protected readonly whoseText = whoseText;
  protected readonly verdictText = verdictText;
  protected readonly verdictTone = verdictTone;
  protected readonly canExplain = canExplain;

  protected readonly line = computed(() =>
    explainText(this.status(), this.progress(), this.board()?.logs_read ?? false),
  );

  constructor() {
    effect(() => {
      this.stamp();
      void this.load();
    });
    const stop = this.engine.on((e) => {
      if (e.data['subject'] !== 'hooks') return;
      if (e.event === 'job.progress') this.progress.set(progressOf(e.data));
      if (e.event === 'job.started') void this.loadStatus();
      if (e.event === 'job.finished') {
        this.progress.set(null);
        void this.load();
      }
    });
    inject(DestroyRef).onDestroy(stop);
  }

  private async load(): Promise<void> {
    try {
      const [board] = await Promise.all([
        this.engine.call<HookBoard>('hooks.review'),
        this.loadStatus(),
      ]);
      this.board.set(board);
    } catch (e) {
      this.notify.error('Could not sort your hooks', e);
    }
  }

  private async loadStatus(): Promise<void> {
    const s = await this.engine.call<HookExplainStatus>('hooks.explain_status');
    this.status.set(s);
    if (s.job && !this.progress()) this.progress.set(progressOf(s.job.progress));
  }

  protected async keep(c: HookCard): Promise<void> {
    const reason = window.prompt(
      'Keep this hook? Add why, if you like. The mark clears by itself when the hook or its script changes.',
      '',
    );
    if (reason === null) return;
    await this.act('hooks.keep', { id: c.id, reason });
  }

  protected async unkeep(c: HookCard): Promise<void> {
    await this.act('hooks.unkeep', { id: c.id });
  }

  protected async explainNow(): Promise<void> {
    const s = this.status();
    if (!s || !canExplain(s)) return;
    const ok = window.confirm(
      `Send the ${s.waiting} waiting hooks to Claude to explain? Each answer costs a few cents, and the run ` +
        `stops before today’s total passes $${s.limit_usd.toFixed(2)}.`,
    );
    if (ok) await this.act('hooks.explain_all', {});
  }

  protected async stop(): Promise<void> {
    await this.act('hooks.explain_stop', {});
  }

  private async act(method: string, params: Record<string, unknown>): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    try {
      await this.engine.call(method, params);
    } catch (e) {
      this.notify.error('That didn’t work', e);
    } finally {
      this.busy.set(false);
    }
    await this.load();
  }
}
