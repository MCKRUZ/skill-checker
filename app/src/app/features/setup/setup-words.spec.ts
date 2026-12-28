import { describe, expect, it } from 'vitest';
import { SetupView } from '../../core/setup-models';
import { setupItem } from '../overview/overview-words.spec';
import { ColumnFilter, keptRows } from '../../shared/filters/filter-model';
import {
  alerts,
  cell,
  columns,
  counts,
  filterColumns,
  gradeLine,
  groups,
  plain,
} from './setup-words';

const NOW = Date.parse('2026-12-20T12:00:00Z');

function view(): SetupView {
  return {
    groups: [
      { id: 'start', title: 'Before you type' },
      { id: 'hooks', title: 'Hooks' },
      { id: 'spend', title: 'Spend limits' },
    ],
    items: [
      setupItem({ id: 'start', state: 'good' }),
      setupItem({ id: 'skill_list', state: 'warn', title: 'Claude’s skill list' }),
      setupItem({ id: 'server_text', state: 'bad', title: 'Tool server instructions' }),
      setupItem({ id: 'slow_hooks', group: 'hooks', state: 'unknown' }),
    ],
    switched_off: [],
  };
}

describe('Your setup words', () => {
  it('should put each group’s worst item first and leave empty groups out', () => {
    const g = groups(view());
    expect(g.map((x) => x.id)).toEqual(['start', 'hooks']);
    expect(g[0].items.map((i) => i.id)).toEqual(['server_text', 'skill_list', 'start']);
    expect(g[0].state).toBe('bad');
  });

  it('should count states and pick the worst two for the Overview', () => {
    expect(counts(view())).toEqual({ bad: 1, warn: 1, unknown: 1, good: 1 });
    expect(alerts(view()).map((i) => i.id)).toEqual(['server_text', 'skill_list']);
  });

  it('should show each cell in plain words', () => {
    const hooks = columns(setupItem({ id: 'slow_hooks' }));
    const row = {
      event: 'PostToolUse',
      command: 'node x.js',
      runs: 40,
      average_ms: 2500,
      total_s: 100,
    };
    expect(hooks.map((c) => cell(row, c, NOW))).toEqual([
      'PostToolUse',
      'node x.js',
      '40',
      '2.5 s',
      '2 min',
    ]);
    const done = columns(setupItem({ id: 'done' }));
    const graded = {
      session: 'abcdef1234',
      title: '',
      at: '2026-12-19T12:00:00Z',
      cost: 3.5,
      outcome: 'partially_achieved',
      friction: 'wrong_approach',
      graded_by: 'insights',
    };
    expect(done.map((c) => cell(graded, c, NOW))).toEqual([
      'abcdef12',
      'yesterday',
      '$3.50',
      'Partly done',
      'Wrong approach',
      '/insights',
    ]);
  });

  it('should list an unused part as never used when the logs have no use of it', () => {
    const unused = columns(setupItem({ id: 'unused_plugins', group: 'unused' }));
    expect(unused.map((c) => cell({ name: 'caveman', last_used: '' }, c, NOW))).toEqual([
      'caveman',
      'Never',
    ]);
  });

  it('should promise what one press of Grade does, never more than the limit', () => {
    expect(gradeLine({ ungraded: 30, each_usd: 0.07, per_run: 13, limit_usd: 1 })).toBe(
      '30 recent sessions have no grade. One press grades up to 13, newest first, at about $0.070 each, ' +
        'and stops before $1.00.',
    );
    expect(gradeLine({ ungraded: 0, each_usd: 0.07, per_run: 13, limit_usd: 1 })).toContain(
      'already',
    );
    expect(plain('tool_failure')).toBe('Tool failure');
  });
});

describe('filtering an item’s rows', () => {
  const kept = (id: string, column: string, f: ColumnFilter, rows: Record<string, unknown>[]) => {
    const item = setupItem({ id, group: id, rows });
    return keptRows(filterColumns(item), { [column]: f }, item.rows, '', NOW).map((r) =>
      rows.indexOf(r),
    );
  };

  it('should compare sizes and money as numbers, however the cell words them', () => {
    const hooks = [
      { event: 'Stop', command: 'a', runs: 12, average_ms: 90, total_s: 1 },
      { event: 'Stop', command: 'b', runs: 1200, average_ms: 1500, total_s: 1800 },
      { event: 'PreToolUse', command: 'c', runs: 100, average_ms: null, total_s: null },
    ];
    const from = (min: number): ColumnFilter => ({ kind: 'number', min, max: null });
    expect(kept('slow_hooks', 'runs', from(100), hooks)).toEqual([1, 2]);
    expect(kept('slow_hooks', 'average_ms', from(1000), hooks)).toEqual([1]);
    expect(kept('slow_hooks', 'event', { kind: 'choice', picked: ['Stop'] }, hooks)).toEqual([
      0, 1,
    ]);
  });

  it('should read dates as dates, and find the parts that never ran', () => {
    const parts = [
      { name: 'a', last_used: '2026-12-19T00:00:00Z' },
      { name: 'b', last_used: '' },
    ];
    expect(kept('unused', 'last_used', { kind: 'date', when: '7' }, parts)).toEqual([0]);
    expect(kept('unused', 'last_used', { kind: 'date', when: 'never' }, parts)).toEqual([1]);
  });

  it('should tick outcomes by the words on screen', () => {
    const done = [{ outcome: 'fully_achieved' }, { outcome: 'not_achieved' }];
    const picked = { kind: 'choice', picked: ['Not done'] } as const;
    expect(kept('done', 'outcome', picked, done)).toEqual([1]);
  });
});
