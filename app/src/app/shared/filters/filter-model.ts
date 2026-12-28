import { GridColumn, NumberRange, cellText, compareValues } from '../data-grid/grid-model';

/**
 * Filtering rows by their columns, free of Angular: what each kind of filter keeps, how it reads in words, and the
 * values a person can tick. Every table and list in the app filters through these.
 */

/**
 * How long ago, for a date column: in the last so many days, or not (which counts "never", so "not in 90 days" finds
 * everything gone quiet). 'never' is no date at all.
 */
export type When = '7' | '30' | '90' | 'not30' | 'not90' | 'never';

export type ColumnFilter =
  | { readonly kind: 'text'; readonly text: string }
  | { readonly kind: 'choice'; readonly picked: readonly string[] }
  /** From and to, both included. `missing` keeps only the rows that have no number yet. */
  | {
      readonly kind: 'number';
      readonly min: number | null;
      readonly max: number | null;
      readonly missing?: boolean;
    }
  | { readonly kind: 'date'; readonly when: When };

export type Filters = Readonly<Record<string, ColumnFilter>>;

/** A value to tick in a choice filter, and how many of the rows the other filters keep have it. */
export interface Choice {
  readonly value: string;
  readonly count: number;
}

export const WHEN_LABEL: Readonly<Record<When, string>> = {
  '7': 'Last 7 days',
  '30': 'Last 30 days',
  '90': 'Last 90 days',
  not30: 'Not in 30 days',
  not90: 'Not in 90 days',
  never: 'Never',
};

const DAY = 86_400_000;

/** One-click ranges for a number column that sets none of its own. */
export const RANGES: readonly NumberRange[] = [
  { label: 'None', min: 0, max: 0 },
  { label: '1 or more', min: 1, max: null },
  { label: '5 or more', min: 5, max: null },
];

/** What a filter reads in a cell: the column's own words for it, or the words shown. */
export function filterText<T>(column: GridColumn<T>, row: T): string {
  return column.filterOn ? column.filterOn(row) : cellText(column, row);
}

/** True when a filter would keep every row, so it isn't one: nothing typed, ticked or picked. */
export function isBlank(f: ColumnFilter): boolean {
  switch (f.kind) {
    case 'text':
      return !f.text.trim();
    case 'choice':
      return !f.picked.length;
    case 'number':
      return f.min === null && f.max === null && !f.missing;
    case 'date':
      return false;
  }
}

function inWindow(at: string | number | null, when: When, now: number): boolean {
  const days = typeof at === 'number' ? (now - at) / DAY : Infinity;
  switch (when) {
    case 'never':
      return days === Infinity;
    case 'not30':
      return days > 30;
    case 'not90':
      return days > 90;
    default:
      return days <= Number(when);
  }
}

export function keeps<T>(column: GridColumn<T>, f: ColumnFilter, row: T, now: number): boolean {
  switch (f.kind) {
    case 'text':
      return filterText(column, row).toLowerCase().includes(f.text.trim().toLowerCase());
    case 'choice':
      return f.picked.includes(filterText(column, row));
    case 'number': {
      const v = column.value(row);
      if (f.missing || typeof v !== 'number') return !!f.missing && v === null;
      return (f.min === null || v >= f.min) && (f.max === null || v <= f.max);
    }
    case 'date':
      return inWindow(column.value(row), f.when, now);
  }
}

/** The rows every filter keeps. `except` leaves one column's own filter out, to count what else it could show. */
export function keptRows<T>(
  columns: readonly GridColumn<T>[],
  filters: Filters,
  rows: readonly T[],
  except = '',
  now = Date.now(),
): readonly T[] {
  const on = columns.filter((c) => filters[c.id] && c.id !== except);
  return on.length ? rows.filter((r) => on.every((c) => keeps(c, filters[c.id], r, now))) : rows;
}

/**
 * What a choice filter offers: every value some row has, in the order the column sorts. A ticked value stays on the
 * list when a page's search leaves no row with it, so it can still be unticked.
 */
export function choices<T>(
  column: GridColumn<T>,
  filters: Filters,
  rows: readonly T[],
  others: readonly T[],
): Choice[] {
  const seen = rows
    .map((r) => ({ v: column.value(r), t: filterText(column, r) }))
    .sort((a, b) =>
      a.v === null || b.v === null
        ? Number(a.v === null) - Number(b.v === null)
        : compareValues(a.v, b.v),
    );
  const f = filters[column.id];
  const picked = f?.kind === 'choice' ? f.picked : [];
  const counts = new Map<string, number>();
  for (const r of others) {
    const t = filterText(column, r);
    counts.set(t, (counts.get(t) ?? 0) + 1);
  }
  return [...new Set([...seen.map((x) => x.t), ...picked])].map((value) => ({
    value,
    count: counts.get(value) ?? 0,
  }));
}

const figure = (n: number) => n.toLocaleString('en-US');

/** A filter in a few words: "2 picked", "1 or more", "Last 7 days". A one-click range goes by its own name. */
export function filterWords(f: ColumnFilter, ranges = RANGES): string {
  switch (f.kind) {
    case 'text':
      return `“${f.text.trim()}”`;
    case 'choice':
      return f.picked.length === 1 ? f.picked[0] || '(none)' : `${f.picked.length} picked`;
    case 'date':
      return WHEN_LABEL[f.when];
    case 'number': {
      if (f.missing) return 'No number';
      const named = ranges.find((r) => r.min === f.min && r.max === f.max);
      if (named) return named.label;
      if (f.min === null) return `Up to ${figure(f.max ?? 0)}`;
      if (f.max === null) return `${figure(f.min)} or more`;
      if (f.min === f.max) return f.min ? `Exactly ${figure(f.min)}` : 'None';
      return `${figure(f.min)} to ${figure(f.max)}`;
    }
  }
}
