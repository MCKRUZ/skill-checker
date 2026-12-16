import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { ColumnFiltersState, RowData, SortingState, injectTable } from '@tanstack/angular-table';
import { describe, expect, it } from 'vitest';
import { GridColumn } from './grid-model';
import { GRID_FEATURES, columnDefs } from './grid-table';

interface Pick {
  readonly name: string;
  readonly runs: number | null;
  readonly kind: string;
}

// Already A to Z, as the pages hand rows to the table.
const ROWS: readonly Pick[] = [
  { name: 'alpha', runs: 3, kind: 'tree' },
  { name: 'beta', runs: null, kind: 'vine' },
  { name: 'Charlie', runs: 3, kind: 'tree' },
  { name: 'delta', runs: 9, kind: 'tree' },
  { name: 'echo', runs: null, kind: 'vine' },
];

const COLUMNS: readonly GridColumn<Pick>[] = [
  { id: 'name', header: 'Name', value: (p) => p.name },
  { id: 'runs', header: 'Runs', value: (p) => p.runs },
  { id: 'kind', header: 'Kind', value: (p) => p.kind, filter: 'choice' },
];

/** The rows as the shared table's engine sorts and filters them; for page specs too. */
export function arranged<T extends RowData>(
  columns: readonly GridColumn<T>[],
  rows: readonly T[],
  sorting: SortingState,
  filters: ColumnFiltersState = [],
): T[] {
  const defs = columnDefs(columns);
  const table = TestBed.runInInjectionContext(() =>
    injectTable(() => ({
      features: GRID_FEATURES,
      columns: defs,
      data: rows,
      state: { sorting: signal(sorting)(), columnFilters: filters },
    })),
  );
  return table.getRowModel().rows.map((r) => r.original);
}

function shown(sorting: SortingState, filters: ColumnFiltersState = []): string[] {
  return arranged(COLUMNS, ROWS, sorting, filters).map((p) => p.name);
}

describe('the shared table’s sorting and filters', () => {
  it('should sort names as people read them, either way', () => {
    expect(shown([{ id: 'name', desc: false }])).toEqual([
      'alpha',
      'beta',
      'Charlie',
      'delta',
      'echo',
    ]);
    expect(shown([{ id: 'name', desc: true }])).toEqual([
      'echo',
      'delta',
      'Charlie',
      'beta',
      'alpha',
    ]);
  });

  it('should put missing values last in both directions, and keep ties A to Z', () => {
    expect(shown([{ id: 'runs', desc: true }])).toEqual([
      'delta',
      'alpha',
      'Charlie',
      'beta',
      'echo',
    ]);
    expect(shown([{ id: 'runs', desc: false }])).toEqual([
      'alpha',
      'Charlie',
      'delta',
      'beta',
      'echo',
    ]);
  });

  it('should keep rows whose words contain a text filter, or equal a choice', () => {
    expect(shown([], [{ id: 'name', value: 'LPH' }])).toEqual(['alpha']);
    expect(shown([], [{ id: 'kind', value: 'vine' }])).toEqual(['beta', 'echo']);
    expect(shown([], [{ id: 'kind', value: 'vin' }])).toEqual([]);
  });
});
