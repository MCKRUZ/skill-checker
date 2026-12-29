/**
 * The shared table's own logic, free of Angular: its columns and groupings, the rows it shows, the layout it
 * remembers, and what it exports. The table component (data-grid.ts) draws these.
 */

export type FilterKind = 'text' | 'choice' | 'number' | 'date';

/** A range of numbers a person can pick in one click, both ends included; null leaves an end open. */
export interface NumberRange {
  readonly label: string;
  readonly min: number | null;
  readonly max: number | null;
}

/**
 * One column. `value` sorts it, and a number or date filter reads it (a date as milliseconds); null is "no value",
 * always sorted last.
 */
export interface GridColumn<T> {
  readonly id: string;
  readonly header: string;
  readonly value: (row: T) => string | number | null;
  /** The words shown, filtered and exported; the value as text when not given. */
  readonly text?: (row: T) => string;
  readonly align?: 'start' | 'end';
  /** Width in pixels before the person changes it. */
  readonly size?: number;
  readonly minSize?: number;
  /** The direction of a first click: names A to Z, most of something first. */
  readonly firstDir?: 'asc' | 'desc';
  /** How its filter asks: words it contains, values to tick, a range of numbers, or how long ago. */
  readonly filter: FilterKind;
  /** What the filter reads when that isn't the words shown: the value to tick, or more words to look in. */
  readonly filterOn?: (row: T) => string;
  /** One-click ranges for a number filter, when "1 or more" and "5 or more" don't suit it. */
  readonly ranges?: readonly NumberRange[];
  /** What a number filter counts in, when the column doesn't show it: "US dollars", "milliseconds". */
  readonly unit?: string;
  /** False keeps the column on screen; true by default. */
  readonly hideable?: boolean;
  /** False leaves it out of "Group by"; true by default. */
  readonly groupable?: boolean;
  /** Drops out first when the table is narrow: 'wide' under 720px, 'roomy' under 420px. */
  readonly fold?: 'wide' | 'roomy';
}

/** One way to group rows: a key per row, and how a group is named and ordered. */
export interface GridGrouper<T> {
  readonly id: string;
  readonly label: string;
  /** Null puts the row in no group at this level: it is listed before this level's groups, with no heading. */
  readonly key: (row: T) => string | null;
  /** Keys in this order first; any other key after them, A to Z. */
  readonly order?: readonly string[];
  readonly title?: (key: string) => string;
  readonly text?: (key: string) => string;
  /** The group's colour: 'blue', 'green', 'violet' or 'orange'. It runs down every row in the group. */
  readonly tone?: (key: string) => string;
}

export interface GridSort {
  readonly id: string;
  readonly desc: boolean;
}

export interface GridLayout {
  readonly sizing: Readonly<Record<string, number>>;
  readonly order: readonly string[];
  readonly hidden: readonly string[];
  /** A grouper id, 'none', or null for the page's own grouping. */
  readonly groupBy: string | null;
  readonly sort: GridSort | null;
}

export type GridItem<T> =
  | {
      readonly kind: 'group';
      /** Unique across the table: every grouper above it and its own key. */
      readonly path: string;
      readonly depth: number;
      /** How many headings it sits under, which is how far it indents. */
      readonly level: number;
      readonly value: string;
      readonly title: string;
      readonly text: string;
      readonly tone: string;
      readonly count: number;
      readonly open: boolean;
    }
  | { readonly kind: 'row'; readonly key: string; readonly row: T; readonly level: number };

function ordered(keys: Iterable<string>, order: readonly string[] = []): string[] {
  const rank = (k: string) => (order.includes(k) ? order.indexOf(k) : order.length);
  return [...keys].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
}

/** The rows as shown, in the rows' own order inside each group, with a heading before each group. */
export function displayed<T>(
  rows: readonly T[],
  groupers: readonly GridGrouper<T>[],
  closed: ReadonlySet<string>,
  rowKey: (row: T) => string,
): GridItem<T>[] {
  const walk = (
    here: readonly T[],
    depth: number,
    parent: string,
    level: number,
  ): GridItem<T>[] => {
    const g = groupers[depth];
    if (!g) return here.map((row) => ({ kind: 'row', key: rowKey(row), row, level }));
    const loose = here.filter((r) => g.key(r) === null);
    const keyed = here.flatMap((r) => g.key(r) ?? []);
    const keys = ordered(new Set(keyed), g.order);
    const before = loose.length ? walk(loose, depth + 1, parent, level) : [];
    return before.concat(
      keys.flatMap((value) => {
        const inside = here.filter((r) => g.key(r) === value);
        const path = `${parent}${parent ? '/' : ''}${g.id}=${value}`;
        const open = !closed.has(path);
        const head: GridItem<T> = {
          kind: 'group',
          path,
          depth,
          level,
          value,
          title: g.title?.(value) ?? (value || '(none)'),
          text: g.text?.(value) ?? '',
          tone: g.tone?.(value) ?? '',
          count: inside.length,
          open,
        };
        return open ? [head, ...walk(inside, depth + 1, path, level + 1)] : [head];
      }),
    );
  };
  return walk(rows, 0, '', 0);
}

const KEY = (id: string) => `skillcheck.grid.${id}`;

/** The remembered layout, keeping only what still fits the table's columns. */
export function loadLayout(
  storage: Pick<Storage, 'getItem'> | null,
  id: string,
  columnIds: readonly string[],
): GridLayout {
  const none: GridLayout = {
    sizing: {},
    order: [...columnIds],
    hidden: [],
    groupBy: null,
    sort: null,
  };
  try {
    const raw = storage?.getItem(KEY(id));
    if (!raw) return none;
    const data = JSON.parse(raw) as Record<string, unknown>;
    const known = (c: unknown): c is string => typeof c === 'string' && columnIds.includes(c);
    const sizing = Object.fromEntries(
      Object.entries((data['sizing'] as Record<string, unknown>) ?? {}).filter(
        (e): e is [string, number] => known(e[0]) && typeof e[1] === 'number' && e[1] > 0,
      ),
    );
    const saved = Array.isArray(data['order']) ? data['order'].filter(known) : [];
    const order = columnIds.reduce<string[]>((out, c, i) => {
      if (out.includes(c)) return out;
      // A column added since: just after the nearest column the page puts before it, or first.
      const before = columnIds
        .slice(0, i)
        .reverse()
        .find((p) => out.includes(p));
      const at = before === undefined ? 0 : out.indexOf(before) + 1;
      return [...out.slice(0, at), c, ...out.slice(at)];
    }, saved);
    const hidden = Array.isArray(data['hidden']) ? data['hidden'].filter(known) : [];
    const groupBy = typeof data['groupBy'] === 'string' ? data['groupBy'] : null;
    const s = data['sort'] as Partial<GridSort> | null | undefined;
    const sort =
      s && known(s.id) && typeof s.desc === 'boolean' ? { id: s.id, desc: s.desc } : null;
    return { sizing, order, hidden, groupBy, sort };
  } catch {
    return none;
  }
}

export function saveLayout(
  storage: Pick<Storage, 'setItem'> | null,
  id: string,
  layout: GridLayout,
): void {
  try {
    storage?.setItem(KEY(id), JSON.stringify(layout));
  } catch {
    // Storage full or blocked: the table still works, it just won't remember.
  }
}

export function cellText<T>(column: GridColumn<T>, row: T): string {
  if (column.text) return column.text(row);
  const v = column.value(row);
  return v === null ? '' : String(v);
}

/** The order with `id` moved to where `target` is: before it when moving left, after it when moving right. */
export function moved(order: readonly string[], id: string, target: string): string[] {
  const from = order.indexOf(id);
  const to = order.indexOf(target);
  if (from < 0 || to < 0 || from === to) return [...order];
  const rest = order.filter((c) => c !== id);
  const at = rest.indexOf(target) + (from < to ? 1 : 0);
  return [...rest.slice(0, at), id, ...rest.slice(at)];
}

/**
 * The key of the row a page's detail pane shows: the chosen row while the table shows it, otherwise the
 * first row shown. While `hold` is set, because the pane has unsaved input, the chosen row stays even when
 * a sort, search or filter hides it, so the input can't drop or land on another row.
 */
export function selectedKey(
  order: readonly string[],
  chosen: string | null,
  hold: boolean,
): string | null {
  if (chosen !== null && (hold || order.includes(chosen))) return chosen;
  return order[0] ?? null;
}

/** Text A to Z as people read it, numbers by size. */
export function compareValues(x: unknown, y: unknown): number {
  if (typeof x === 'number' && typeof y === 'number') return x - y;
  return String(x).localeCompare(String(y));
}

/** Grouping by a column: one group per shown value, ordered as the column sorts, rows with no value last. */
export function columnGrouper<T>(column: GridColumn<T>, rows: readonly T[]): GridGrouper<T> {
  const ranked = rows
    .map((r) => ({ v: column.value(r), t: cellText(column, r) }))
    .sort((a, b) =>
      a.v === null || b.v === null
        ? Number(a.v === null) - Number(b.v === null)
        : compareValues(a.v, b.v),
    );
  return {
    id: column.id,
    label: column.header,
    key: (r) => cellText(column, r),
    order: [...new Set(ranked.map((x) => x.t))],
  };
}

const FORMULA = /^[=+\-@\t\r]/;

/** One CSV cell. Text that a spreadsheet would run as a formula gets a leading apostrophe. */
function csvCell(text: string): string {
  const safe = FORMULA.test(text) ? `'${text}` : text;
  return /[",\r\n\t]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

/** The rows as CSV, each grouper's title first so the groups survive in the file. Lines end in CRLF. */
export function csvText<T>(
  columns: readonly GridColumn<T>[],
  rows: readonly T[],
  groupers: readonly GridGrouper<T>[],
): string {
  const head = [...groupers.map((g) => g.label), ...columns.map((c) => c.header)];
  const body = rows.map((r) => [
    ...groupers.map((g) => {
      const k = g.key(r);
      return k === null ? '' : (g.title?.(k) ?? k);
    }),
    ...columns.map((c) => cellText(c, r)),
  ]);
  return [head, ...body].map((line) => line.map(csvCell).join(',') + '\r\n').join('');
}
