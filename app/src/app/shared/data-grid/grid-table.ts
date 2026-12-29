import {
  ColumnDef,
  RowData,
  columnOrderingFeature,
  columnResizingFeature,
  columnSizingFeature,
  columnVisibilityFeature,
  createSortedRowModel,
  rowSortingFeature,
  tableFeatures,
} from '@tanstack/angular-table';
import { GridColumn, compareValues } from './grid-model';

/** The table engine's parts the shared table uses: sorting, and column size, order and hiding. */
export const GRID_FEATURES = tableFeatures({
  rowSortingFeature,
  columnSizingFeature,
  columnResizingFeature,
  columnOrderingFeature,
  columnVisibilityFeature,
  sortedRowModel: createSortedRowModel(),
});
export type GridFeatures = typeof GRID_FEATURES;

/** A column's smallest width when the page doesn't set one. */
export const MIN_SIZE = 64;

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
    enableHiding: c.hideable !== false,
  }));
}
