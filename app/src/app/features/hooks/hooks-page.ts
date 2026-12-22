import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { Engine } from '../../core/engine';
import { HookCard, HookChange, HookFixDone, HookInfo, HookList } from '../../core/hook-models';
import { Notifier } from '../../core/notifier';
import { DataGrid } from '../../shared/data-grid/data-grid';
import { GridCell } from '../../shared/data-grid/grid-templates';
import { AgoPipe } from '../../shared/format';
import { HookBoardPanel } from './hook-board';
import { HookDetailPanel } from './hook-detail';
import {
  HOOK_GROUPERS,
  HOOK_SORT,
  eventWords,
  familyText,
  foldedText,
  forText,
  headline,
  hookColumns,
  inMomentOrder,
  matchesSearch,
  offBecause,
  runState,
  parseTimeout,
  runsText,
  stateOf,
  timeoutText,
  typeWords,
  whatText,
  whereText,
} from './hook-words';
import { selectedKey } from '../../shared/data-grid/grid-model';

const NO_HOOKS: HookList = { hooks: [], disabled_by: [], managed_only: false, aside: [] };

/** The text and timeout being edited. */
interface Draft {
  readonly text: string;
  readonly timeout: string;
}

/** Last change made here, for the Undo bar. */
interface Done {
  readonly text: string;
  readonly changeId: string;
  /** Claude's fix also changed the hook's script: Undo puts that back first. */
  readonly scriptChangeId: string | null;
}

/**
 * The Hooks page: every hook Claude Code runs, read live from each settings file and plugin. Yours and your
 * projects' can be edited and turned off (skillcheck keeps a turned-off hook so it can be put back); each change
 * can be undone. A key in a command never reaches this page: the engine masks it.
 */
@Component({
  selector: 'sc-hooks-page',
  imports: [AgoPipe, DataGrid, GridCell, HookBoardPanel, HookDetailPanel],
  templateUrl: './hooks-page.html',
  styleUrls: ['../parts/parts-page.scss', './hooks-page.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class HooksPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);

  protected readonly list = signal<HookList | null>(null);
  protected readonly text = signal('');
  /** The table, or the review board that sorts every hook by whether it needs a look. */
  protected readonly view = signal<'list' | 'review'>('list');
  private readonly chosen = signal<string | null>(null);
  protected readonly draft = signal<Draft | null>(null);
  protected readonly busy = signal(false);
  protected readonly saveError = signal('');
  protected readonly done = signal<Done | null>(null);
  /** The hook the board's Fix button opened, so its panel scrolls to the Fix section. */
  protected readonly fixFocus = signal<string | null>(null);
  /** The rows' ids in the order the table shows them, so the first can be opened. */
  protected readonly order = signal<readonly string[]>([]);

  protected readonly eventWords = eventWords;
  protected readonly forText = forText;
  protected readonly whatText = whatText;
  protected readonly whereText = whereText;
  protected readonly typeWords = typeWords;
  protected readonly timeoutText = timeoutText;
  protected readonly runsText = runsText;
  protected readonly familyText = familyText;
  protected readonly foldedText = foldedText;
  protected readonly idOf = (h: HookInfo) => h.id;
  protected readonly groupers = HOOK_GROUPERS;
  protected readonly defaultSort = HOOK_SORT;

  protected readonly columns = computed(() => hookColumns(this.list() ?? NO_HOOKS));
  protected readonly shown = computed(() =>
    inMomentOrder((this.list()?.hooks ?? []).filter((h) => matchesSearch(h, this.text()))),
  );
  /** The chosen hook while the table shows it, or while it is being edited; otherwise the first one shown. */
  protected readonly selected = computed<HookInfo | null>(() => {
    const id =
      this.view() === 'review'
        ? this.chosen()
        : selectedKey(this.order(), this.chosen(), this.draft() !== null);
    return (this.list()?.hooks ?? []).find((h) => h.id === id) ?? null;
  });
  protected readonly emptyText = computed(() => {
    const t = this.text().trim();
    if (t) return `No hook matches “${t}”.`;
    return this.list()?.hooks.length
      ? 'No hook matches.'
      : 'No hook runs now. The ones you turned off are below.';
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

  /** The tools it is limited to, each but the last keeping its bar, so a long list wraps after a bar. */
  protected forParts(h: HookInfo): string[] {
    const tools = (forText(h) || 'Every time').split('|');
    return tools.map((t, i) => (i < tools.length - 1 ? `${t}|` : t));
  }

  protected state(h: HookInfo) {
    return stateOf(h, this.list() ?? NO_HOOKS);
  }

  protected runs(h: HookInfo) {
    return runState(h, this.list() ?? NO_HOOKS);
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
    this.fixFocus.set(null);
    this.chosen.set(id);
  }

  /** Open a hook from its board card, at its Fix section. */
  protected openFix(id: string): void {
    this.choose(id);
    if (this.selected()?.id === id) this.fixFocus.set(id);
  }

  /** A fix was applied from the side panel: keep it for the Undo bar and read the list again. */
  protected async fixed(f: HookFixDone): Promise<void> {
    this.done.set({ text: f.text, changeId: f.change_id, scriptChangeId: f.script_change_id });
    await this.load();
  }

  /** True when there is no unsaved edit, or the person agrees to drop it. */
  private leaveDraft(): boolean {
    return !this.dirty() || window.confirm('Drop your unsaved changes?');
  }

  protected edit(h: HookInfo): void {
    // Pin the hook, so a sort or search that shows another one first can't drop the draft.
    this.chosen.set(h.id);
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

  protected setView(v: 'list' | 'review'): void {
    if (v === this.view() || !this.leaveDraft()) return;
    this.draft.set(null);
    this.view.set(v);
  }

  /** Turn off a hook from its board card, with the same confirm and Undo as the table. */
  protected async turnOffCard(c: HookCard): Promise<void> {
    const h = this.list()?.hooks.find((x) => x.id === c.id);
    if (h) await this.turnOff(h);
  }

  protected async putBack(asideId: string): Promise<void> {
    if (this.busy() || !this.leaveDraft()) return;
    await this.change('hooks.put_back', { aside_id: asideId });
  }

  protected async undo(d: Done): Promise<void> {
    if (this.busy() || !this.leaveDraft()) return;
    if (d.scriptChangeId) {
      try {
        await this.engine.call('hooks.script_undo', { change_id: d.scriptChangeId });
      } catch (e) {
        this.notify.error('Its script wasn’t put back', e);
        return;
      }
      this.done.set({ ...d, scriptChangeId: null });
    }
    if (await this.change('hooks.undo', { change_id: d.changeId })) {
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
      this.done.set({ text: got.text, changeId: got.change_id, scriptChangeId: null });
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
}
