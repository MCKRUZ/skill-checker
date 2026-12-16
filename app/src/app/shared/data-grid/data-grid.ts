import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  InjectionToken,
  Injector,
  OnInit,
  afterNextRender,
  computed,
  contentChildren,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { ColumnFiltersState, RowData, Updater, injectTable } from '@tanstack/angular-table';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import { InfoTip } from '../info-tip';
import { GridColumnsMenu } from './grid-columns-menu';
import { saveCsv } from './grid-export';
import {
  GridColumn,
  GridGrouper,
  GridItem,
  GridSort,
  cellText,
  columnGrouper,
  csvText,
  displayed,
} from './grid-model';
import { GridLayoutState } from './grid-layout';
import { GRID_FEATURES, GridFeatures, MIN_SIZE, columnDefs } from './grid-table';
import { GridCell, GridTip } from './grid-templates';

/** Where tables remember their columns: this window's local storage, like the sidebar. */
export const GRID_STORAGE = new InjectionToken<Storage | null>('grid storage', {
  factory: () => (typeof localStorage === 'undefined' ? null : localStorage),
});

/** Under these widths the table leaves out its 'wide', then its 'roomy' columns. */
const FOLD_WIDE = 720;
const FOLD_ROOMY = 420;
const MOVES: Readonly<Record<string, number>> = { ArrowUp: -1, ArrowDown: 1 };

const apply = <S>(u: Updater<S>, old: S): S =>
  typeof u === 'function' ? (u as (o: S) => S)(old) : u;

/**
 * The app's list table: sort by any column either way, a filter per column, columns that resize, move and
 * hide (remembered per table), grouping (the page's own, by any column, or none), CSV export, a sticky
 * header, and keyboard row selection. The table engine sorts and filters; grouping is done here so the
 * page's own groups keep their set order.
 */
@Component({
  selector: 'sc-data-grid',
  imports: [GridColumnsMenu, InfoTip, NgTemplateOutlet],
  templateUrl: './data-grid.html',
  styleUrl: './data-grid.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class DataGrid<T extends RowData> implements OnInit {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly storage = inject(GRID_STORAGE);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  private readonly injector = inject(Injector);

  /** Names the remembered layout; one per table. */
  readonly tableId = input.required<string>();
  /** What the table lists, for screen readers: "Skills". */
  readonly label = input.required<string>();
  /** The rows, already sorted A to Z: a tie in any sort keeps this order. */
  readonly rows = input<readonly T[]>([]);
  readonly columns = input<readonly GridColumn<T>[]>([]);
  /** The column whose words are the row's button: it can't be hidden and takes the room left over. */
  readonly lead = input('');
  readonly rowKey = input<(row: T) => string>(() => '');
  /** The page's own grouping, shown until the person picks another. */
  readonly groupers = input<readonly GridGrouper<T>[]>([]);
  readonly groupLabel = input('Default');
  readonly defaultSort = input<GridSort | null>(null);
  readonly selected = input<string | null>(null);
  /** Rows shown stepped back, such as a skill that is off everywhere. */
  readonly muted = input<(row: T) => boolean>(() => false);
  readonly emptyText = input('No row matches.');
  readonly exportName = input('table');

  /** A row was chosen by click or arrow key. */
  readonly pick = output<string>();
  /** The keys of the rows the filters keep, in the order shown with every group open. */
  readonly order = output<readonly string[]>();

  private readonly cells = contentChildren(GridCell);
  private readonly tips = contentChildren(GridTip);
  private readonly scroll = viewChild<ElementRef<HTMLElement>>('scroll');

  protected readonly layout = new GridLayoutState(this.storage, () => this.tableId());
  protected readonly filters = signal<ColumnFiltersState>([]);
  protected readonly closed = signal<ReadonlySet<string>>(new Set());
  protected readonly filtersOpen = signal(false);
  protected readonly dragging = signal<string | null>(null);
  protected readonly dropAt = signal<string | null>(null);
  private readonly width = signal(Number.POSITIVE_INFINITY);

  protected readonly folded = computed(() => this.width() < FOLD_WIDE);
  private readonly byId = computed(() => new Map(this.columns().map((c) => [c.id, c])));
  private readonly defs = computed(() =>
    columnDefs(this.columns()).map((d) =>
      d.id === this.lead() ? { ...d, enableResizing: false } : d,
    ),
  );
  private readonly visibility = computed(() => {
    const w = this.width();
    return Object.fromEntries(
      this.columns().map((c) => [
        c.id,
        !this.layout.hidden().includes(c.id) &&
          !(c.fold === 'wide' && w < FOLD_WIDE) &&
          !(c.fold === 'roomy' && w < FOLD_ROOMY),
      ]),
    );
  });

  protected readonly table = injectTable<GridFeatures, T>(() => ({
    features: GRID_FEATURES,
    columns: this.defs(),
    data: this.rows(),
    columnResizeMode: 'onChange',
    state: {
      sorting: this.layout.sorting(),
      columnFilters: this.filters(),
      columnSizing: this.layout.sizing(),
      columnOrder: this.layout.order(),
      columnVisibility: this.visibility(),
    },
    onSortingChange: (u) => this.layout.sorting.update((o) => apply(u, o)),
    onColumnFiltersChange: (u) => this.filters.update((o) => apply(u, o)),
    onColumnSizingChange: (u) => this.layout.sizing.update((o) => apply(u, o)),
    onColumnOrderChange: (u) => this.layout.order.update((o) => apply(u, o)),
  }));

  /** The visible columns in order, each with what its header needs. */
  protected readonly heads = computed(() =>
    (this.table.getHeaderGroups()[0]?.headers ?? []).flatMap((h) => {
      const col = this.byId().get(h.column.id);
      return col
        ? [
            {
              id: col.id,
              col,
              size: h.getSize(),
              canResize: h.column.getCanResize(),
              resize: h.getResizeHandler(),
            },
          ]
        : [];
    }),
  );
  /** The narrowest the table gets before it scrolls sideways: the row's own column counts only its smallest. */
  protected readonly minWidth = computed(() =>
    this.heads().reduce(
      (n, h) => n + (h.id === this.lead() ? (h.col.minSize ?? MIN_SIZE) : h.size),
      0,
    ),
  );
  /** Every column in the person's order, shown or not, for the Columns menu. */
  protected readonly ordered = computed(() => {
    const order = this.layout.order();
    return [...this.columns()].sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
  });
  protected readonly groupable = computed(() =>
    this.columns().filter((c) => c.groupable !== false),
  );
  protected readonly choices = computed<Readonly<Record<string, readonly string[]>>>(() =>
    Object.fromEntries(
      this.columns()
        .filter((c) => c.filter === 'choice')
        .map((c) => [c.id, columnGrouper(c, this.rows()).order ?? []]),
    ),
  );
  /** The rows the filters keep, in the sorted order. */
  protected readonly kept = computed(() => this.table.getRowModel().rows.map((r) => r.original));
  private readonly active = computed<readonly GridGrouper<T>[]>(() => {
    const by = this.layout.groupBy();
    if (by === null) return this.groupers();
    const col = by === 'none' ? undefined : this.byId().get(by);
    return col ? [columnGrouper(col, this.rows())] : [];
  });
  protected readonly items = computed(() =>
    displayed(this.kept(), this.active(), this.closed(), this.rowKey()),
  );
  /** The items cut into one row group per top-level group; rows before the first group make their own. */
  protected readonly sections = computed(() =>
    this.items().reduce<{ key: string; tone: string; items: GridItem<T>[] }[]>((all, item) => {
      if (item.kind === 'group' && item.depth === 0)
        return [...all, { key: item.path, tone: item.tone, items: [item] }];
      const last = all.at(-1);
      return last
        ? [...all.slice(0, -1), { ...last, items: [...last.items, item] }]
        : [{ key: '', tone: '', items: [item] }];
    }, []),
  );
  /** Every row the filters keep, in group order, folded groups included. */
  private readonly unfolded = computed(() =>
    displayed(this.kept(), this.active(), new Set(), this.rowKey()).flatMap((i) =>
      i.kind === 'row' ? [i] : [],
    ),
  );
  private readonly keys = computed(() =>
    this.items().flatMap((i) => (i.kind === 'row' ? [i.key] : [])),
  );
  /** The row that takes Tab: the selected one, or the first shown. */
  protected readonly focusKey = computed(() => {
    const sel = this.selected();
    const keys = this.keys();
    return sel !== null && keys.includes(sel) ? sel : (keys[0] ?? null);
  });
  protected readonly filterCount = computed(() => this.filters().length);
  protected readonly filtersShown = computed(() => this.filtersOpen() || this.filterCount() > 0);

  constructor() {
    effect(() => {
      const keys = this.unfolded().map((i) => i.key);
      untracked(() => this.order.emit(keys));
    });
    const destroy = inject(DestroyRef);
    afterNextRender(() => {
      const el = this.scroll()?.nativeElement;
      if (!el || typeof ResizeObserver === 'undefined') return;
      const watch = new ResizeObserver(([e]) => this.width.set(e.contentRect.width));
      watch.observe(el);
      destroy.onDestroy(() => watch.disconnect());
    });
  }

  ngOnInit(): void {
    this.layout.load(
      this.columns().map((c) => c.id),
      this.defaultSort(),
      (id) => this.groupable().some((c) => c.id === id),
    );
  }

  protected text(col: GridColumn<T>, row: T): string {
    return cellText(col, row);
  }

  protected cellFor(id: string) {
    return this.cells().find((c) => c.column() === id)?.template ?? null;
  }

  protected tipFor(id: string) {
    return this.tips().find((t) => t.column() === id)?.template ?? null;
  }

  protected sortBy(id: string): void {
    this.layout.sortBy(id, this.byId().get(id)?.firstDir === 'desc');
  }

  protected filterValue(id: string): string {
    return String(this.filters().find((f) => f.id === id)?.value ?? '');
  }

  protected setFilter(id: string, value: string): void {
    this.filters.update((fs) => [
      ...fs.filter((f) => f.id !== id),
      ...(value.trim() ? [{ id, value }] : []),
    ]);
  }

  protected clearFilters(): void {
    this.filters.set([]);
  }

  protected setGroupBy(value: string): void {
    this.layout.groupBy.set(value === '' ? null : value);
    this.closed.set(new Set());
  }

  protected toggleGroup(path: string): void {
    this.closed.update((c) => {
      const n = new Set(c);
      if (!n.delete(path)) n.add(path);
      return n;
    });
  }

  protected resetLayout(): void {
    this.layout.reset(
      this.columns().map((c) => c.id),
      this.defaultSort(),
    );
    this.closed.set(new Set());
  }

  protected nudge(id: string, size: number, event: KeyboardEvent): void {
    const min = this.byId().get(id)?.minSize ?? MIN_SIZE;
    if (this.layout.nudge(id, size, min, event.key)) event.preventDefault();
  }

  protected dragStart(id: string, event: DragEvent): void {
    this.dragging.set(id);
    event.dataTransfer?.setData('text/plain', id);
    if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move';
  }

  protected dragOver(id: string, event: DragEvent): void {
    if (!this.dragging()) return;
    event.preventDefault();
    this.dropAt.set(id);
  }

  protected drop(id: string, event: DragEvent): void {
    event.preventDefault();
    const from = this.dragging();
    if (from) this.layout.moveTo(from, id);
    this.dragEnd();
  }

  protected dragEnd(): void {
    this.dragging.set(null);
    this.dropAt.set(null);
  }

  /** Up, Down, Home and End ask the page to move the selection; the focus follows what the page chose. */
  protected step(event: KeyboardEvent): void {
    if (!(event.target as HTMLElement).closest('button.row')) return;
    const keys = this.keys();
    const at = keys.indexOf(this.focusKey() ?? '');
    const target =
      event.key === 'Home'
        ? 0
        : event.key === 'End'
          ? keys.length - 1
          : MOVES[event.key] !== undefined
            ? Math.min(keys.length - 1, Math.max(0, at + MOVES[event.key]))
            : -1;
    if (target < 0 || !keys[target]) return;
    event.preventDefault();
    this.pick.emit(keys[target]);
    afterNextRender(
      () => {
        const row = this.host.nativeElement.querySelector<HTMLElement>(
          `[data-ref="${CSS.escape(this.focusKey() ?? '')}"]`,
        );
        row?.focus();
        row?.scrollIntoView({ block: 'nearest' });
      },
      { injector: this.injector },
    );
  }

  /** Saves what is shown (the filters' rows, the visible columns, in their groups, folded ones too) as CSV. */
  protected async exportCsv(): Promise<void> {
    const columns = this.heads().map((h) => h.col);
    const groupers = this.active();
    const rows = this.unfolded().map((i) => i.row);
    try {
      const where = await saveCsv(this.engine, this.exportName(), csvText(columns, rows, groupers));
      if (where)
        this.notify.info(`Exported ${rows.length} ${rows.length === 1 ? 'row' : 'rows'}`, where);
    } catch (e) {
      this.notify.error('Could not export the table', e);
    }
  }
}
