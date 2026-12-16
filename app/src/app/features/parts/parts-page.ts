import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import { FileChange, PartFile, PartInfo, PartKind, PartList } from '../../core/part-models';
import { AgoPipe } from '../../shared/format';
import {
  KIND_WORDS,
  fieldRows,
  fileName,
  headline,
  matchesSearch,
  replacedText,
  sections,
  stateOf,
  title,
  whereText,
} from './part-words';

const MOVES: Readonly<Record<string, number>> = { ArrowUp: -1, ArrowDown: 1 };

/** Last change made here, for the Undo bar. */
interface Done {
  readonly text: string;
  readonly changeId: string;
}

/**
 * The Agents and Commands pages: every file Claude Code can load, read live. Yours and your projects' can be
 * edited (through the engine's guarded writer) and set aside; each change can be undone.
 */
@Component({
  selector: 'sc-parts-page',
  imports: [AgoPipe],
  templateUrl: './parts-page.html',
  styleUrl: './parts-page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PartsPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  protected readonly kind = inject(ActivatedRoute).snapshot.data['kind'] as PartKind;
  protected readonly words = KIND_WORDS[this.kind];

  protected readonly list = signal<PartList | null>(null);
  protected readonly text = signal('');
  private readonly chosen = signal<string | null>(null);
  /** The selected file's text and history, read when it is chosen. */
  protected readonly opened = signal<PartFile | null>(null);
  /** The text being edited; null when not editing. */
  protected readonly draft = signal<string | null>(null);
  protected readonly busy = signal(false);
  protected readonly saveError = signal('');
  protected readonly done = signal<Done | null>(null);

  protected readonly title = title;
  protected readonly whereText = whereText;
  protected readonly stateOf = stateOf;
  protected readonly replacedText = replacedText;
  protected readonly fieldRows = fieldRows;
  protected readonly fileName = fileName;

  protected readonly sections = computed(() =>
    sections((this.list()?.items ?? []).filter((p) => matchesSearch(p, this.text()))),
  );
  private readonly order = computed(() => this.sections().flatMap((s) => s.items));
  protected readonly selected = computed<PartInfo | null>(() => {
    const rows = this.order();
    return rows.find((p) => p.file === this.chosen()) ?? rows[0] ?? null;
  });
  protected readonly headline = computed(() => headline(this.list()?.items ?? [], this.words));
  protected readonly dirty = computed(() => {
    const d = this.draft();
    return d !== null && d !== this.opened()?.text;
  });
  /** The newest change to the selected file that can still be undone. */
  protected readonly undoable = computed<FileChange | null>(
    () => this.opened()?.history.find((c) => !c.undone_at) ?? null,
  );

  constructor() {
    void this.load();
    effect(() => {
      const p = this.selected();
      void this.open(p && p.editable ? p.file : null);
    });
  }

  private async load(): Promise<void> {
    try {
      this.list.set(await this.engine.call<PartList>('parts.list', { kind: this.kind }));
    } catch (e) {
      this.notify.error(`Could not read your ${this.words.many}`, e);
    }
  }

  private async open(file: string | null): Promise<void> {
    this.opened.set(null);
    this.draft.set(null);
    this.saveError.set('');
    if (!file) return;
    try {
      const got = await this.engine.call<PartFile>('parts.get', { kind: this.kind, file });
      if (this.selected()?.file === file) this.opened.set(got);
    } catch (e) {
      this.notify.error(`Could not open ${fileName(file)}`, e);
    }
  }

  protected choose(file: string): void {
    if (file === this.selected()?.file || !this.leaveDraft()) return;
    this.chosen.set(file);
  }

  /** True when there is no unsaved text, or the person agrees to drop it. */
  private leaveDraft(): boolean {
    return !this.dirty() || window.confirm('Drop your unsaved changes?');
  }

  protected edit(): void {
    this.saveError.set('');
    this.draft.set(this.opened()?.text ?? null);
  }

  protected cancel(): void {
    if (this.leaveDraft()) {
      this.draft.set(null);
      this.saveError.set('');
    }
  }

  protected async save(p: PartInfo): Promise<void> {
    const file = this.opened();
    const text = this.draft();
    if (!file || text === null || this.busy()) return;
    await this.change(
      'parts.save',
      { kind: this.kind, file: p.file, text, version: file.version },
      `Saved ${title(p)}`,
      (e) => this.saveError.set(e instanceof Error ? e.message : String(e)),
    );
  }

  protected async setAside(p: PartInfo): Promise<void> {
    const file = this.opened();
    if (!file || this.busy() || !this.leaveDraft()) return;
    const ok = window.confirm(
      `Set ${title(p)} aside? It moves into skillcheck’s own folder, so Claude Code stops loading it. ` +
        'Nothing is deleted, and Undo puts it back.',
    );
    if (!ok) return;
    await this.change(
      'parts.aside',
      { kind: this.kind, file: p.file, version: file.version },
      `Set ${title(p)} aside`,
    );
  }

  protected async undo(changeId: string): Promise<void> {
    if (this.busy() || !this.leaveDraft()) return;
    await this.change('parts.undo', { change_id: changeId }, '');
  }

  /**
   * Make one change and keep it for the Undo bar, then read the list again (which reopens the selected file).
   * A change that fails leaves everything as it was, unsaved text included.
   */
  private async change(
    method: string,
    params: Record<string, unknown>,
    text: string,
    failed?: (e: unknown) => void,
  ): Promise<void> {
    this.busy.set(true);
    try {
      const row = await this.engine.call<FileChange>(method, params);
      this.done.set(text ? { text, changeId: row.id } : null);
      if (!text) this.notify.good('Undone');
    } catch (e) {
      if (failed) failed(e);
      else this.notify.error('That didn’t work', e);
      return;
    } finally {
      this.busy.set(false);
    }
    await this.load();
  }

  /** Up, down, Home and End move the selection and the focus together. */
  protected step(event: KeyboardEvent): void {
    const files = this.order().map((p) => p.file);
    const at = files.indexOf(this.selected()?.file ?? '');
    const target =
      event.key === 'Home'
        ? 0
        : event.key === 'End'
          ? files.length - 1
          : MOVES[event.key] !== undefined
            ? Math.min(files.length - 1, Math.max(0, at + MOVES[event.key]))
            : -1;
    if (target < 0 || !files[target] || !this.leaveDraft()) return;
    event.preventDefault();
    this.chosen.set(files[target]);
    const row = this.host.nativeElement.querySelector<HTMLElement>(
      `[data-ref="${CSS.escape(files[target])}"]`,
    );
    row?.focus();
    row?.scrollIntoView({ block: 'nearest' });
  }
}
