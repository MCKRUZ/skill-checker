import { effect, signal, untracked } from '@angular/core';
import { ColumnSizingState, SortingState } from '@tanstack/angular-table';
import { GridSort, loadLayout, moved, saveLayout } from './grid-model';

const NUDGE = 16;

/**
 * What a person did to a table's columns: its sort, widths, order, hidden columns and grouping. Read once
 * from storage, then every change is written back, so the table opens the same way next time.
 * Create it in an injection context (a component field).
 */
export class GridLayoutState {
  readonly sorting = signal<SortingState>([]);
  readonly sizing = signal<ColumnSizingState>({});
  readonly order = signal<string[]>([]);
  readonly hidden = signal<readonly string[]>([]);
  /** A grouper or column id, 'none', or null for the page's own grouping. */
  readonly groupBy = signal<string | null>(null);
  private readonly ready = signal(false);

  constructor(
    private readonly storage: Storage | null,
    private readonly tableId: () => string,
  ) {
    effect(() => {
      const layout = {
        sizing: this.sizing(),
        order: this.order(),
        hidden: this.hidden(),
        groupBy: this.groupBy(),
        sort: this.sorting()[0] ?? null,
      };
      if (untracked(this.ready)) saveLayout(this.storage, this.tableId(), layout);
    });
  }

  /** Reads the remembered layout, keeping what still fits; a grouping that no longer exists falls back. */
  load(
    columnIds: readonly string[],
    defaultSort: GridSort | null,
    canGroupBy: (id: string) => boolean,
  ): void {
    const layout = loadLayout(this.storage, this.tableId(), columnIds);
    this.sizing.set({ ...layout.sizing });
    this.order.set([...layout.order]);
    this.hidden.set(layout.hidden);
    const by = layout.groupBy;
    this.groupBy.set(by === null || by === 'none' || canGroupBy(by) ? by : null);
    this.sortTo(layout.sort ?? defaultSort);
    this.ready.set(true);
  }

  /** Puts the table back as the page set it. */
  reset(columnIds: readonly string[], defaultSort: GridSort | null): void {
    this.sizing.set({});
    this.order.set([...columnIds]);
    this.hidden.set([]);
    this.groupBy.set(null);
    this.sortTo(defaultSort);
  }

  private sortTo(sort: GridSort | null): void {
    this.sorting.set(sort ? [{ id: sort.id, desc: sort.desc }] : []);
  }

  /** Clicking the sorted column flips it; another column starts in its most useful direction. */
  sortBy(id: string, firstDesc: boolean): void {
    const now = this.sorting()[0];
    this.sorting.set([{ id, desc: now?.id === id ? !now.desc : firstDesc }]);
  }

  ariaSort(id: string): 'ascending' | 'descending' | 'none' {
    const now = this.sorting()[0];
    if (now?.id !== id) return 'none';
    return now.desc ? 'descending' : 'ascending';
  }

  toggleHidden(id: string): void {
    this.hidden.update((h) => (h.includes(id) ? h.filter((x) => x !== id) : [...h, id]));
  }

  /** Moves a column one place left (-1) or right (1). */
  move(id: string, by: number): void {
    const order = this.order();
    const target = order[order.indexOf(id) + by];
    if (target !== undefined) this.moveTo(id, target);
  }

  /** Moves a column to where another is, as when it is dragged onto it. */
  moveTo(id: string, target: string): void {
    this.order.update((order) => moved(order, id, target));
  }

  resetSize(id: string): void {
    this.sizing.update(({ [id]: _, ...rest }) => rest);
  }

  /** Left and Right arrows on a column's edge make it narrower or wider; true when the key was one of them. */
  nudge(id: string, size: number, min: number, key: string): boolean {
    const by = key === 'ArrowLeft' ? -NUDGE : key === 'ArrowRight' ? NUDGE : 0;
    if (by) this.sizing.update((s) => ({ ...s, [id]: Math.max(min, size + by) }));
    return by !== 0;
  }
}
