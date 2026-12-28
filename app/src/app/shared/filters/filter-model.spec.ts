import { describe, expect, it } from 'vitest';
import { GridColumn } from '../data-grid/grid-model';
import {
  ColumnFilter,
  Filters,
  When,
  choices,
  filterWords,
  isBlank,
  keptRows,
} from './filter-model';

const NOW = Date.parse('2026-12-28T12:00:00Z');
const ago = (days: number) => NOW - days * 86_400_000;

interface Skill {
  readonly name: string;
  readonly about: string;
  readonly runs: number | null;
  readonly last: number | null;
  readonly state: 'on' | 'some' | 'off';
}

const ROWS: readonly Skill[] = [
  { name: 'alpha', about: 'Writes tests', runs: 1, last: ago(2), state: 'on' },
  { name: 'beta', about: 'Reviews code', runs: 12, last: ago(20), state: 'some' },
  { name: 'gamma', about: 'Tests a page', runs: 0, last: null, state: 'off' },
  { name: 'delta', about: 'Plans work', runs: 14, last: ago(80), state: 'on' },
  { name: 'epsilon', about: 'Draws', runs: null, last: ago(200), state: 'on' },
];
const RANK = { on: 0, some: 1, off: 2 };
const STATE = { on: 'On', some: 'On in some places', off: 'Off' };

const COLUMNS: readonly GridColumn<Skill>[] = [
  {
    id: 'name',
    header: 'Skill',
    value: (s) => s.name,
    filter: 'text',
    filterOn: (s) => `${s.name} ${s.about}`,
  },
  { id: 'runs', header: 'Runs', value: (s) => s.runs, text: (s) => `~${s.runs}`, filter: 'number' },
  { id: 'last', header: 'Last used', value: (s) => s.last, filter: 'date' },
  {
    id: 'state',
    header: 'On',
    value: (s) => RANK[s.state],
    text: (s) => (s.state === 'some' ? 'Off, except in 2 of 9 projects' : STATE[s.state]),
    filter: 'choice',
    filterOn: (s) => STATE[s.state],
  },
];

const shown = (filters: Filters, rows = ROWS) =>
  keptRows(COLUMNS, filters, rows, '', NOW).map((s) => s.name);
const number = (min: number | null, max: number | null): ColumnFilter => ({
  kind: 'number',
  min,
  max,
});

describe('what a column filter keeps', () => {
  it('should compare numbers by size, so 1 never matches 12 or 14', () => {
    expect(shown({ runs: number(1, 1) })).toEqual(['alpha']);
    expect(shown({ runs: number(1, null) })).toEqual(['alpha', 'beta', 'delta']);
    expect(shown({ runs: number(null, 12) })).toEqual(['alpha', 'beta', 'gamma']);
    expect(shown({ runs: number(0, 0) }), 'zero is a number, not a missing one').toEqual(['gamma']);
  });

  it('should find the rows with no number, and leave them out of every range', () => {
    expect(shown({ runs: { kind: 'number', min: null, max: null, missing: true } })).toEqual([
      'epsilon',
    ]);
    expect(shown({ runs: number(0, null) })).not.toContain('epsilon');
  });

  it('should keep dates by how long ago, counting never as not lately', () => {
    const when = (w: When) => shown({ last: { kind: 'date', when: w } });
    expect(when('7')).toEqual(['alpha']);
    expect(when('30')).toEqual(['alpha', 'beta']);
    expect(when('90')).toEqual(['alpha', 'beta', 'delta']);
    expect(when('not30')).toEqual(['gamma', 'delta', 'epsilon']);
    expect(when('not90')).toEqual(['gamma', 'epsilon']);
    expect(when('never')).toEqual(['gamma']);
  });

  it('should keep any of the ticked values, read by the filter’s own words', () => {
    expect(shown({ state: { kind: 'choice', picked: ['Off'] } })).toEqual(['gamma']);
    expect(shown({ state: { kind: 'choice', picked: ['Off', 'On in some places'] } })).toEqual([
      'beta',
      'gamma',
    ]);
  });

  it('should look for typed words in what the column says to look in, any case', () => {
    expect(shown({ name: { kind: 'text', text: ' TEST ' } })).toEqual(['alpha', 'gamma']);
  });

  it('should keep only the rows that every filter keeps', () => {
    expect(shown({ runs: number(1, null), state: { kind: 'choice', picked: ['On'] } })).toEqual([
      'alpha',
      'delta',
    ]);
  });

  it('should ignore a filter on a column the table no longer has', () => {
    expect(shown({ gone: { kind: 'text', text: 'x' } })).toHaveLength(ROWS.length);
  });
});

describe('the values a choice filter offers', () => {
  const state = COLUMNS[3];
  const offered = (filters: Filters, rows = ROWS) =>
    choices(state, filters, rows, keptRows(COLUMNS, filters, rows, 'state', NOW));

  it('should list them as the column sorts, counting what the other filters keep', () => {
    expect(offered({ runs: number(1, null) })).toEqual([
      { value: 'On', count: 2 },
      { value: 'On in some places', count: 1 },
      { value: 'Off', count: 0 },
    ]);
  });

  it('should not let a column’s own ticks change its counts', () => {
    expect(offered({ state: { kind: 'choice', picked: ['Off'] } })[0]).toEqual({
      value: 'On',
      count: 3,
    });
  });

  it('should keep a ticked value on the list when a search left no row with it', () => {
    const ticked: Filters = { state: { kind: 'choice', picked: ['Off'] } };
    expect(offered(ticked, [ROWS[0]])).toEqual([
      { value: 'On', count: 1 },
      { value: 'Off', count: 0 },
    ]);
  });
});

describe('a filter in words', () => {
  it('should say what it keeps', () => {
    expect(filterWords({ kind: 'text', text: ' pdf ' })).toBe('“pdf”');
    expect(filterWords({ kind: 'choice', picked: ['On'] })).toBe('On');
    expect(filterWords({ kind: 'choice', picked: [''] })).toBe('(none)');
    expect(filterWords({ kind: 'choice', picked: ['On', 'Off'] })).toBe('2 picked');
    expect(filterWords(number(1, null))).toBe('1 or more');
    expect(filterWords(number(null, 1500))).toBe('Up to 1,500');
    expect(filterWords(number(2, 5))).toBe('2 to 5');
    expect(filterWords(number(3, 3))).toBe('Exactly 3');
    expect(filterWords(number(0, 0))).toBe('None');
    expect(filterWords({ kind: 'date', when: 'not90' })).toBe('Not in 90 days');
  });

  it('should call a one-click range by its own name, and any other numbers by their figures', () => {
    const ranges = [{ label: 'Under 1', min: null, max: 0.9999 }];
    expect(filterWords(number(null, 0.9999), ranges)).toBe('Under 1');
    expect(filterWords(number(null, 5), ranges)).toBe('Up to 5');
  });

  it('should not count an empty one as a filter', () => {
    expect(isBlank({ kind: 'text', text: '  ' })).toBe(true);
    expect(isBlank({ kind: 'choice', picked: [] })).toBe(true);
    expect(isBlank(number(null, null))).toBe(true);
    expect(isBlank(number(0, null))).toBe(false);
  });
});
