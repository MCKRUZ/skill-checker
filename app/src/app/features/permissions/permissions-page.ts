import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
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
import { DataGrid } from '../../shared/data-grid/data-grid';
import { GridCell } from '../../shared/data-grid/grid-templates';
import { AgoPipe } from '../../shared/format';
import {
  GROUPS,
  LISTS,
  LIST_WORDS,
  PERMISSION_GROUPERS,
  PERMISSION_SORT,
  SHOWN,
  count,
  fileName,
  filterRules,
  headline,
  inNameOrder,
  matchesSearch,
  modeText,
  permissionColumns,
  ruleProblem,
  stateOf,
} from './permission-words';
import { selectedKey } from '../../shared/data-grid/grid-model';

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
  imports: [AgoPipe, DataGrid, GridCell],
  templateUrl: './permissions-page.html',
  styleUrls: ['../parts/parts-page.scss', './permissions-page.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PermissionsPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);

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
  /** The rows' files in the order the table shows them, so the first can be opened. */
  protected readonly order = signal<readonly string[]>([]);

  protected readonly LISTS = LISTS;
  protected readonly LIST_WORDS = LIST_WORDS;
  protected readonly SHOWN = SHOWN;
  protected readonly fileName = fileName;
  protected readonly modeText = modeText;
  protected readonly stateOf = stateOf;
  protected readonly count = count;
  protected readonly GROUPS = GROUPS;
  protected readonly fileOf = (f: PermissionFileSummary) => f.file;
  protected readonly columns = permissionColumns();
  protected readonly groupers = PERMISSION_GROUPERS;
  protected readonly defaultSort = PERMISSION_SORT;

  protected readonly rows = computed(() =>
    inNameOrder((this.list()?.files ?? []).filter((f) => matchesSearch(f, this.text()))),
  );
  /** The chosen file while the table shows it, or while a rule is half typed; otherwise the first one shown. */
  protected readonly selected = computed<PermissionFileSummary | null>(() => {
    const file = selectedKey(this.order(), this.chosen(), this.newRule().trim() !== '');
    return (this.list()?.files ?? []).find((f) => f.file === file) ?? null;
  });

  /** Typing a rule pins its file, so a sort, search or filter can't send it to another file. */
  protected typeRule(text: string): void {
    this.chosen.set(this.selected()?.file ?? null);
    this.newRule.set(text);
  }
  protected readonly emptyText = computed(() =>
    this.text().trim()
      ? `No settings file matches “${this.text().trim()}”.`
      : 'No settings file matches.',
  );
  protected readonly headline = computed(() => headline(this.list()?.files ?? []));
  /** The detail shown: only once it belongs to the selected file. */
  protected readonly shown = computed(() => {
    const d = this.detail();
    return d && d.file === this.selected()?.file ? d : null;
  });

  constructor() {
    void this.load();
    effect(() => {
      const f = this.selected();
      if (f) void this.open(f.file);
    });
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
    }
  }

  /** Read a file's rules: whenever the selection changes, and again after the list is read anew. */
  private async open(file: string): Promise<void> {
    try {
      const got = await this.engine.call<PermissionFile>('permissions.get', { file });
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
}
