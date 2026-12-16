import {
  ColumnDef,
  RowData,
  columnFilteringFeature,
  columnOrderingFeature,
  columnResizingFeature,
  columnSizingFeature,
  columnVisibilityFeature,
  createFilteredRowModel,
  createSortedRowModel,
  rowSortingFeature,
  tableFeatures,
} from '@tanstack/angular-table';
import { GridColumn, cellText, compareValues } from './grid-model';

/** The table engine's parts the shared table uses: sorting, a filter per column, and column size, order and hiding. */
export const GRID_FEATURES = tableFeatures({
  rowSortingFeature,
  columnFilteringFeature,
  columnSizingFeature,
  columnResizingFeature,
  columnOrderingFeature,
  columnVisibilityFeature,
  sortedRowModel: createSortedRowModel(),
  filteredRowModel: createFilteredRowModel(),
});
export type GridFeatures = typeof GRID_FEATURES;

/** A column's smallest width when the page doesn't set one. */
export const MIN_SIZE = 64;

/** A column filter keeps a row when the shown words contain what was typed, or equal the choice picked. */
export function keeps(text: string, filter: string, exact: boolean): boolean {
  const f = filter.trim().toLowerCase();
  if (!f) return true;
  const t = text.toLowerCase();
  return exact ? t === f : t.includes(f);
}

/**
 * The engine's column definitions. A missing value reads as undefined so it sorts last in both
 * directions; a tie keeps the order the rows came in, so pass the rows already sorted A to Z.
 */
export function columnDefs<T extends RowData>(
  columns: readonly GridColumn<T>[],
): ColumnDef<GridFeatures, T>[] {
  return columns.map((c) => ({
    id: c.id,
    header: c.header,
    accessorFn: (row: T) => c.value(row) ?? undefined,
    size: c.size ?? 160,
    minSize: c.minSize ?? MIN_SIZE,
    sortUndefined: 'last',
    sortFn: (a, b, id) => compareValues(a.getValue(id), b.getValue(id)),
    filterFn: (row, _id, filter: string) =>
      keeps(cellText(c, row.original), filter, c.filter === 'choice'),
    enableHiding: c.hideable !== false,
  }));
}
