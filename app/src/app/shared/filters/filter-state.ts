import { computed, linkedSignal, untracked } from '@angular/core';
import { GridColumn } from '../data-grid/grid-model';
import {
  Choice,
  ColumnFilter,
  Filters,
  choices,
  filterWords,
  isBlank,
  keptRows,
} from './filter-model';

/** What the filter popover shows: one column's filter, or a list of columns to pick one from. */
export interface Editing {
  readonly id: string | null;
  readonly ids: readonly string[];
  /** The button it opened from, which it sits beside. */
  readonly from: HTMLElement;
}

/**
 * The filters on one table or list, and the rows they keep. Create it in a component field from the columns and the
 * rows; `sc-filter-button`, `sc-filter-chips` and the popover all work on it. Filters last until the page closes: a
 * table that opened with rows silently missing would mislead.
 */
export class FilterState<T> {
  private readonly subject = computed(() => this.about());
  private readonly all = linkedSignal<unknown, Filters>({
    source: () => this.subject(),
    computation: () => untracked(() => this.start()),
  });
  readonly editing = linkedSignal<unknown, Editing | null>({
    source: () => this.subject(),
    computation: () => null,
  });

  /** The columns with a filter on, in the table's order. */
  readonly active = computed(() => this.columns().filter((c) => this.all()[c.id]));
  readonly count = computed(() => this.active().length);
  readonly kept = computed(() => keptRows(this.columns(), this.all(), this.rows()));

  /**
   * `about` is what the rows belong to, when the same table can go on to show another's (one skill's versions, then
   * another's): the filters start over when it changes. `start` is the filters it opens with.
   */
  constructor(
    readonly columns: () => readonly GridColumn<T>[],
    readonly rows: () => readonly T[],
    private readonly about: () => unknown = () => null,
    private readonly start: () => Filters = () => ({}),
  ) {}

  get(id: string): ColumnFilter | null {
    return this.all()[id] ?? null;
  }

  /** Sets a column's filter; a blank one takes it off. */
  set(id: string, filter: ColumnFilter | null): void {
    this.all.update(({ [id]: _, ...rest }) =>
      filter && !isBlank(filter) ? { ...rest, [id]: filter } : rest,
    );
  }

  clear(): void {
    this.all.set({});
    this.editing.set(null);
  }

  words(id: string): string {
    const f = this.get(id);
    return f ? filterWords(f, this.columns().find((c) => c.id === id)?.ranges) : '';
  }

  choices(column: GridColumn<T>): Choice[] {
    const others = keptRows(this.columns(), this.all(), this.rows(), column.id);
    return choices(column, this.all(), this.rows(), others);
  }

  open(id: string, from: HTMLElement): void {
    this.editing.set({ id, ids: [id], from });
  }

  /** Opens a list of columns to pick from, for the ones with no header on screen. */
  openList(ids: readonly string[], from: HTMLElement): void {
    this.editing.set({ id: null, ids, from });
  }

  close(): void {
    this.editing.set(null);
  }
}
