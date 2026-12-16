import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  inject,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { HookChange, HookInfo, HookList } from '../../core/hook-models';
import { Notifier } from '../../core/notifier';
import { AgoPipe } from '../../shared/format';
import {
  eventWords,
  forText,
  headline,
  matchesSearch,
  offBecause,
  parseTimeout,
  sections,
  stateOf,
  timeoutText,
  typeWords,
  whatText,
  whereText,
} from './hook-words';

const MOVES: Readonly<Record<string, number>> = { ArrowUp: -1, ArrowDown: 1 };

/** The text and timeout being edited. */
interface Draft {
  readonly text: string;
  readonly timeout: string;
}

/** Last change made here, for the Undo bar. */
interface Done {
  readonly text: string;
  readonly changeId: string;
}

/**
 * The Hooks page: every hook Claude Code runs, read live from each settings file and plugin. Yours and your
 * projects' can be edited and turned off (skillcheck keeps a turned-off hook so it can be put back); each change
 * can be undone. A key in a command never reaches this page: the engine masks it.
 */
@Component({
  selector: 'sc-hooks-page',
  imports: [AgoPipe],
  templateUrl: './hooks-page.html',
  styleUrls: ['../parts/parts-page.scss', './hooks-page.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class HooksPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);

  protected readonly list = signal<HookList | null>(null);
  protected readonly text = signal('');
  private readonly chosen = signal<string | null>(null);
  protected readonly draft = signal<Draft | null>(null);
  protected readonly busy = signal(false);
  protected readonly saveError = signal('');
  protected readonly done = signal<Done | null>(null);

  protected readonly eventWords = eventWords;
  protected readonly forText = forText;
  protected readonly whatText = whatText;
  protected readonly whereText = whereText;
  protected readonly typeWords = typeWords;
  protected readonly timeoutText = timeoutText;

  protected readonly sections = computed(() =>
    sections((this.list()?.hooks ?? []).filter((h) => matchesSearch(h, this.text()))),
  );
  private readonly order = computed(() => this.sections().flatMap((s) => s.items));
  protected readonly selected = computed<HookInfo | null>(() => {
    const rows = this.order();
    return rows.find((h) => h.id === this.chosen()) ?? rows[0] ?? null;
  });
  protected readonly headline = computed(() => headline(this.list()?.hooks ?? []));
  protected readonly banners = computed(() => {
    const l = this.list();
    if (!l) return [];
    return [
      ...(l.managed_only ? ['Your organization lets only its own hooks run.'] : []),
      ...l.disabled_by.map((d) =>
        d.scope === 'user'
          ? 'Your settings switch every hook off (disableAllHooks), so none of yours or your plugins’ run.'
          : `${d.project_name}’s settings switch every hook off there (disableAllHooks).`,
      ),
    ];
  });
  protected readonly dirty = computed(() => {
    const d = this.draft();
    const h = this.selected();
    if (!d || !h) return false;
    return d.text !== whatText(h) || d.timeout !== (h.timeout === null ? '' : String(h.timeout));
  });

  constructor() {
    void this.load();
  }

  protected state(h: HookInfo) {
    return stateOf(
      h,
      this.list() ?? { hooks: [], disabled_by: [], managed_only: false, aside: [] },
    );
  }

  protected off(h: HookInfo): string {
    const l = this.list();
    return l ? offBecause(h, l) : '';
  }

  private async load(): Promise<void> {
    try {
      this.list.set(await this.engine.call<HookList>('hooks.list'));
    } catch (e) {
      this.notify.error('Could not read your hooks', e);
    }
  }

  protected choose(id: string): void {
    if (id === this.selected()?.id || !this.leaveDraft()) return;
    this.draft.set(null);
    this.chosen.set(id);
  }

  /** True when there is no unsaved edit, or the person agrees to drop it. */
  private leaveDraft(): boolean {
    return !this.dirty() || window.confirm('Drop your unsaved changes?');
  }

  protected edit(h: HookInfo): void {
    this.saveError.set('');
    this.draft.set({ text: whatText(h), timeout: h.timeout === null ? '' : String(h.timeout) });
  }

  protected setDraft(change: Partial<Draft>): void {
    const d = this.draft();
    if (d) this.draft.set({ ...d, ...change });
  }

  protected cancel(): void {
    if (!this.leaveDraft()) return;
    this.draft.set(null);
    this.saveError.set('');
  }

  protected async save(h: HookInfo): Promise<void> {
    const d = this.draft();
    if (!d || this.busy()) return;
    const timeout = parseTimeout(d.timeout);
    if (timeout === undefined) {
      this.saveError.set(
        'The timeout is a whole number of seconds from 1 to 3600, or empty for the default.',
      );
      return;
    }
    const field = h.type === 'command' ? 'command' : 'prompt';
    const saved = await this.change(
      'hooks.edit',
      { ...this.ref(h), changes: { [field]: d.text, timeout } },
      (e) => this.saveError.set(e instanceof Error ? e.message : String(e)),
    );
    if (saved) this.draft.set(null);
  }

  protected async turnOff(h: HookInfo): Promise<void> {
    if (this.busy() || !this.leaveDraft()) return;
    const ok = window.confirm(
      `Turn off this hook (${eventWords(h.event).toLowerCase()})? It comes out of its settings file, so Claude ` +
        'Code stops running it. skillcheck keeps it, so you can put it back, and Undo works too.',
    );
    if (ok && (await this.change('hooks.turn_off', this.ref(h)))) this.draft.set(null);
  }

  protected async putBack(asideId: string): Promise<void> {
    if (this.busy() || !this.leaveDraft()) return;
    await this.change('hooks.put_back', { aside_id: asideId });
  }

  protected async undo(changeId: string): Promise<void> {
    if (this.busy() || !this.leaveDraft()) return;
    if (await this.change('hooks.undo', { change_id: changeId })) {
      this.done.set(null);
      this.notify.good('Undone');
    }
  }

  private ref(h: HookInfo): Record<string, unknown> {
    return { file: h.file, event: h.event, group: h.group, index: h.index, version: h.version };
  }

  /**
   * Make one change, keep it for the Undo bar, then read the list again. A change that fails leaves everything as
   * it was, an edit in progress included. True when it worked.
   */
  private async change(
    method: string,
    params: Record<string, unknown>,
    failed?: (e: unknown) => void,
  ): Promise<boolean> {
    this.busy.set(true);
    try {
      const got = await this.engine.call<HookChange>(method, params);
      this.done.set({ text: got.text, changeId: got.change_id });
    } catch (e) {
      if (failed) failed(e);
      else this.notify.error('That didn’t work', e);
      return false;
    } finally {
      this.busy.set(false);
    }
    await this.load();
    return true;
  }

  /** Up, down, Home and End move the selection and the focus together. */
  protected step(event: KeyboardEvent): void {
    const ids = this.order().map((h) => h.id);
    const at = ids.indexOf(this.selected()?.id ?? '');
    const target =
      event.key === 'Home'
        ? 0
        : event.key === 'End'
          ? ids.length - 1
          : MOVES[event.key] !== undefined
            ? Math.min(ids.length - 1, Math.max(0, at + MOVES[event.key]))
            : -1;
    if (target < 0 || !ids[target] || !this.leaveDraft()) return;
    event.preventDefault();
    this.draft.set(null);
    this.chosen.set(ids[target]);
    const row = this.host.nativeElement.querySelector<HTMLElement>(
      `[data-ref="${CSS.escape(ids[target])}"]`,
    );
    row?.focus();
    row?.scrollIntoView({ block: 'nearest' });
  }
}
