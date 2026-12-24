import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
} from '@angular/core';
import { OPUS, scaledUsd } from '../../core/claude-model-models';
import { ClaudeModelsStore } from '../../core/claude-models.store';
import { ClaudeButton } from '../../shared/claude-button';
import { Engine } from '../../core/engine';
import {
  HookClaudeFixStatus,
  HookFixDone,
  HookFixOffer,
  HookFixPreview,
  HookInfo,
  HookTrial,
  HookVerdict,
} from '../../core/hook-models';
import { jobResult } from '../../core/job-result';
import { Notifier } from '../../core/notifier';
import {
  applyConfirm,
  askConfirm,
  costText,
  trialText,
  tryConfirm,
} from './hook-fix-words';

type Busy = '' | 'preview' | 'try' | 'apply' | 'ask';

/**
 * Fixing one hook, in its side panel. The free fixes (hook_fixes.py) come first, each with what it changes; the
 * change can be shown before and after, tried once, and applied. Fix with Claude (hook_claude_fix.py) is offered
 * when the hook needs a look and no free fix covers it: one paid question per click, never on its own, and its
 * proposal is shown the same way. Nothing is written until Apply, and every change can be undone from the page's
 * Undo bar. Everything shown is plain text.
 */
@Component({
  selector: 'sc-hook-fix',
  imports: [ClaudeButton],
  templateUrl: './hook-fix.html',
  styleUrl: './hook-fix.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class HookFixPanel {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly models = inject(ClaudeModelsStore);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);

  readonly hook = input.required<HookInfo>();
  /** The codes of what was found on this PC beyond the hook's notes. */
  readonly found = input<readonly string[]>([]);
  /** Claude's verdict, when it has explained the hook. */
  readonly verdict = input<HookVerdict>('');
  /** Scroll here once read: the board's Fix button opened the panel. */
  readonly focus = input(false);
  readonly changed = output<HookFixDone>();

  protected readonly offer = signal<HookFixOffer | null>(null);
  protected readonly claude = signal<HookClaudeFixStatus | null>(null);
  protected readonly failed = signal('');
  protected readonly skipped = signal<ReadonlySet<string>>(new Set());
  protected readonly also = signal(true);
  protected readonly preview = signal<HookFixPreview | null>(null);
  protected readonly trial = signal<{ of: 'free' | 'claude'; result: HookTrial } | null>(null);
  protected readonly busy = signal<Busy>('');

  protected readonly trialText = trialText;
  /** What one question costs with `model`: the usual cost, measured with Opus 5.5, scaled to its price. */
  protected readonly askPrice = (model: string): number | null => {
    const c = this.claude();
    return c ? scaledUsd(this.models.view()?.models ?? [], c.price_usd, OPUS, model) : null;
  };
  protected readonly costText = costText;

  protected readonly codes = computed(() =>
    (this.offer()?.fixes ?? []).map((f) => f.code).filter((c) => !this.skipped().has(c)),
  );
  protected readonly shown = computed(() => {
    const o = this.offer();
    const c = this.claude();
    if (!o || !c) return false;
    return o.fixes.length > 0 || !!c.proposal || !!c.refused || this.askable();
  });
  /**
   * Whether Claude is worth asking: its verdict says to review the hook, or something was found that no free fix
   * covers. A hook Claude thinks isn't needed is turned off, not rewritten.
   */
  protected readonly askable = computed(() => {
    const free = new Set<string>((this.offer()?.fixes ?? []).map((f) => f.code));
    return this.verdict() === 'review' || this.found().some((code) => !free.has(code));
  });

  constructor() {
    effect(() => {
      const h = this.hook();
      untracked(() => void this.load(h.id));
    });
    // Once there's something to show, scroll to it when the board's Fix button asked for this hook.
    effect(() => {
      if (this.focus() && (this.shown() || this.failed()))
        setTimeout(() => this.host.nativeElement.scrollIntoView({ block: 'start' }));
    });
  }

  private async load(id: string): Promise<void> {
    this.preview.set(null);
    this.trial.set(null);
    this.failed.set('');
    try {
      const [offer, claude] = await Promise.all([
        this.engine.call<HookFixOffer>('hooks.fixes', { id }),
        this.engine.call<HookClaudeFixStatus>('hooks.fix_claude', { id }),
      ]);
      if (this.hook().id !== id) return;
      this.offer.set(offer);
      this.claude.set(claude);
      this.skipped.set(new Set());
    } catch (e) {
      if (this.hook().id === id) this.failed.set(e instanceof Error ? e.message : String(e));
    }
  }

  protected toggle(code: string, on: boolean): void {
    const next = new Set(this.skipped());
    if (on) next.delete(code);
    else next.add(code);
    this.skipped.set(next);
    this.preview.set(null);
    this.trial.set(null);
  }

  protected setAlso(on: boolean): void {
    this.also.set(on);
    this.preview.set(null);
    this.trial.set(null);
  }

  private params(): Record<string, unknown> {
    return {
      id: this.hook().id,
      version: this.offer()?.version ?? this.hook().version,
      codes: this.codes(),
      options: { also: this.also() },
    };
  }

  protected async showChange(): Promise<void> {
    await this.run('preview', 'Couldn’t show the change', async () => {
      this.preview.set(await this.engine.call<HookFixPreview>('hooks.fix_preview', this.params()));
    });
  }

  protected async tryIt(of: 'free' | 'claude'): Promise<void> {
    if (!window.confirm(tryConfirm())) return;
    const params = of === 'free' ? this.params() : { ...this.params(), codes: ['claude'] };
    await this.run('try', 'The hook couldn’t be tried', async () => {
      this.trial.set({ of, result: await this.engine.call<HookTrial>('hooks.fix_try', params) });
    });
  }

  protected async apply(): Promise<void> {
    if (!window.confirm(applyConfirm())) return;
    await this.run('apply', 'The fix wasn’t applied', async () => {
      const got = await this.engine.call<{ text: string; change_id: string }>(
        'hooks.fix_apply',
        this.params(),
      );
      this.changed.emit({ ...got, script_change_id: null });
    });
  }

  protected async askClaude(model: string): Promise<void> {
    const c = this.claude();
    if (!c || !window.confirm(askConfirm(this.askPrice(model) ?? c.price_usd))) return;
    const id = this.hook().id;
    await this.run('ask', 'Claude couldn’t propose a fix', async () => {
      const got = await jobResult<unknown>(this.engine, 'hooks.fix_claude_ask', { id, model });
      if (got.status === 'error') this.notify.error('Claude couldn’t propose a fix', got.error);
      if (this.hook().id === id)
        this.claude.set(await this.engine.call<HookClaudeFixStatus>('hooks.fix_claude', { id }));
    });
  }

  protected async applyClaude(): Promise<void> {
    const p = this.claude()?.proposal;
    if (!p || !window.confirm(applyConfirm(!!p.script))) return;
    await this.run('apply', 'Claude’s fix wasn’t applied', async () => {
      this.changed.emit(
        await this.engine.call<HookFixDone>('hooks.fix_claude_apply', {
          id: this.hook().id,
          version: this.hook().version,
        }),
      );
    });
  }

  private async run(kind: Busy, failure: string, work: () => Promise<void>): Promise<void> {
    if (this.busy()) return;
    this.busy.set(kind);
    try {
      await work();
    } catch (e) {
      this.notify.error(failure, e);
    } finally {
      this.busy.set('');
    }
  }
}
