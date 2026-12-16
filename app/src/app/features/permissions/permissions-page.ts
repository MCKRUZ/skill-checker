import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  inject,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import {
  PermissionChange,
  PermissionFile,
  PermissionFileSummary,
  PermissionList,
  RuleInfo,
  RuleList,
} from '../../core/permission-models';
import { Notifier } from '../../core/notifier';
import { AgoPipe } from '../../shared/format';
import {
  LISTS,
  LIST_WORDS,
  SHOWN,
  count,
  fileName,
  filterRules,
  headline,
  matchesSearch,
  modeText,
  ruleProblem,
  sections,
  stateOf,
} from './permission-words';

const MOVES: Readonly<Record<string, number>> = { ArrowUp: -1, ArrowDown: 1 };

/** Last change made here, for the Undo bar. */
interface Done {
  readonly text: string;
  readonly changeId: string;
}

/**
 * The Permissions page: every settings file's allow, ask and deny rules, read live. The list carries counts and the
 * rules worth a look; the chosen file's rules come one file at a time, since a file can hold thousands. Rules in
 * your settings or a project's can be added and removed, and each change undone. A key in a rule never reaches this
 * page: the engine masks it.
 */
@Component({
  selector: 'sc-permissions-page',
  imports: [AgoPipe],
  templateUrl: './permissions-page.html',
  styleUrls: ['../parts/parts-page.scss', './permissions-page.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PermissionsPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);

  protected readonly list = signal<PermissionList | null>(null);
  protected readonly text = signal('');
  private readonly chosen = signal<string | null>(null);
  protected readonly detail = signal<PermissionFile | null>(null);
  protected readonly filter = signal('');
  protected readonly showAll = signal<ReadonlySet<RuleList>>(new Set());
  protected readonly newList = signal<RuleList>('allow');
  protected readonly newRule = signal('');
  protected readonly addError = signal('');
  protected readonly busy = signal(false);
  protected readonly done = signal<Done | null>(null);

  protected readonly LISTS = LISTS;
  protected readonly LIST_WORDS = LIST_WORDS;
  protected readonly SHOWN = SHOWN;
  protected readonly fileName = fileName;
  protected readonly modeText = modeText;
  protected readonly stateOf = stateOf;
  protected readonly count = count;

  protected readonly sections = computed(() =>
    sections((this.list()?.files ?? []).filter((f) => matchesSearch(f, this.text()))),
  );
  private readonly order = computed(() => this.sections().flatMap((s) => s.items));
  protected readonly selected = computed<PermissionFileSummary | null>(() => {
    const rows = this.order();
    return rows.find((f) => f.file === this.chosen()) ?? rows[0] ?? null;
  });
  protected readonly headline = computed(() => headline(this.list()?.files ?? []));
  /** The detail shown: only once it belongs to the selected file. */
  protected readonly shown = computed(() => {
    const d = this.detail();
    return d && d.file === this.selected()?.file ? d : null;
  });

  constructor() {
    void this.load();
  }

  protected rules(d: PermissionFile, list: RuleList): readonly RuleInfo[] {
    const all = filterRules(d.rules[list], this.filter());
    return this.showAll().has(list) ? all : all.slice(0, SHOWN);
  }

  protected matching(d: PermissionFile, list: RuleList): number {
    return filterRules(d.rules[list], this.filter()).length;
  }

  protected expand(list: RuleList): void {
    this.showAll.set(new Set([...this.showAll(), list]));
  }

  private async load(): Promise<void> {
    try {
      this.list.set(await this.engine.call<PermissionList>('permissions.list'));
    } catch (e) {
      this.notify.error('Could not read your permission rules', e);
      return;
    }
    await this.open();
  }

  /** Read the selected file's rules. */
  private async open(): Promise<void> {
    const f = this.selected();
    if (!f) return;
    try {
      const got = await this.engine.call<PermissionFile>('permissions.get', { file: f.file });
      if (got.file === this.selected()?.file) this.detail.set(got);
    } catch (e) {
      this.notify.error('Could not read that file’s rules', e);
    }
  }

  protected choose(file: string): void {
    if (file === this.selected()?.file) return;
    this.chosen.set(file);
    this.filter.set('');
    this.showAll.set(new Set());
    this.addError.set('');
    void this.open();
  }

  protected async add(d: PermissionFile): Promise<void> {
    if (this.busy()) return;
    const problem = ruleProblem(this.newRule());
    if (problem) {
      this.addError.set(problem);
      return;
    }
    const added = await this.change(
      'permissions.add',
      { file: d.file, list: this.newList(), rule: this.newRule().trim() },
      (e) => this.addError.set(e instanceof Error ? e.message : String(e)),
    );
    if (added) {
      this.newRule.set('');
      this.addError.set('');
    }
  }

  protected async remove(d: PermissionFile, list: RuleList, r: RuleInfo): Promise<void> {
    if (this.busy()) return;
    const ok = window.confirm(
      `Remove ${r.rule} from “${LIST_WORDS[list].title}” in ${fileName(d)}? Undo puts it back.`,
    );
    if (ok) {
      await this.change('permissions.remove', {
        file: d.file,
        list,
        index: r.index,
        version: r.version,
      });
    }
  }

  protected async undo(changeId: string): Promise<void> {
    if (this.busy()) return;
    if (await this.change('permissions.undo', { change_id: changeId })) {
      this.done.set(null);
      this.notify.good('Undone');
    }
  }

  /** Make one change, keep it for the Undo bar, then read everything again. True when it worked. */
  private async change(
    method: string,
    params: Record<string, unknown>,
    failed?: (e: unknown) => void,
  ): Promise<boolean> {
    this.busy.set(true);
    try {
      const got = await this.engine.call<PermissionChange>(method, params);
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
    const files = this.order().map((f) => f.file);
    const at = files.indexOf(this.selected()?.file ?? '');
    const target =
      event.key === 'Home'
        ? 0
        : event.key === 'End'
          ? files.length - 1
          : MOVES[event.key] !== undefined
            ? Math.min(files.length - 1, Math.max(0, at + MOVES[event.key]))
            : -1;
    if (target < 0 || !files[target]) return;
    event.preventDefault();
    this.choose(files[target]);
    const row = this.host.nativeElement.querySelector<HTMLElement>(
      `[data-ref="${CSS.escape(files[target])}"]`,
    );
    row?.focus();
  }
}
