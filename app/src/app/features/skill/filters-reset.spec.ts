import { Type } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { pickFilter } from '../../shared/filters/filters.testing';
import { FindingsTable } from './findings-table';
import { HistoryView } from './history-view';
import { improveState } from '../../shared/improve-state.testing';
import { SkillPage } from './skill-page';
import { ToolsTable } from './tools-table';

const run = (tool: string, severities: string[], kind = 'security') => ({
  tool,
  display: tool,
  kind,
  status: 'ok',
  score: null,
  verdict: '',
  duration_s: 1,
  counts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
  findings: severities.map((severity) => ({ tool, severity, title: severity, file: 'a.js' })),
});
const make = (maker: string) => ({ id: maker, maker, status: 'done', summary: '', error: '' });
const skill = (id: string, makers: string[]) => ({
  id,
  name: id,
  origin: {},
  improve: improveState(),
  versions: [
    { id: `${id}v2`, number: 2, created_by: 'edit', note: '', created_at: '2026-12-01' },
    { id: `${id}v1`, number: 1, created_by: 'import', note: '', created_at: '2026-12-01' },
  ],
  pipelines: [],
  installs: [],
  changes: [],
  switch_changes: [],
  same_name: [],
  usage: null,
  switch: null,
  makes: makers.map(make),
});

const LISTS = ['jobs.list', 'skills.list'];

/** Every table that can go from one skill or check straight to another, with its inputs for each. */
const TABLES: readonly {
  readonly name: string;
  readonly type: Type<unknown>;
  readonly first: Record<string, unknown>;
  readonly next: Record<string, unknown>;
  readonly pick: readonly [string, string];
  /** What the next one shows without being asked. */
  readonly rows: number;
}[] = [
  {
    name: 'maker runs',
    type: HistoryView,
    first: { skill: skill('a', ['One', 'Two']) },
    next: { skill: skill('b', ['Two', 'Three']) },
    pick: ['maker', 'One'],
    rows: 2,
  },
  {
    name: 'checkers',
    type: ToolsTable,
    first: { checkId: 'c1', runs: [run('One', []), run('Two', [], 'quality')] },
    next: { checkId: 'c2', runs: [run('Two', [], 'quality'), run('Three', [], 'quality')] },
    pick: ['kind', 'Security'],
    rows: 2,
  },
  {
    name: 'findings',
    type: FindingsTable,
    first: { checkId: 'c1', runs: [run('One', ['high', 'info']), run('Two', ['low'])] },
    next: { checkId: 'c2', runs: [run('Two', ['high', 'info']), run('Three', ['low'])] },
    pick: ['tool', 'One'],
    rows: 2,
  },
  {
    name: 'versions',
    type: SkillPage,
    first: { id: 'a' },
    next: { id: 'b' },
    pick: ['by', 'import'],
    rows: 2,
  },
];

describe('filters on a skill’s page', () => {
  for (const t of TABLES) {
    it(`should not carry over from one skill to the next: ${t.name}`, async () => {
      const call = (method: string, p: Record<string, string> = {}) =>
        Promise.resolve(
          method === 'skills.get' ? skill(p['skill_id'], []) : LISTS.includes(method) ? [] : null,
        );
      TestBed.configureTestingModule({
        providers: [
          provideRouter([]),
          { provide: Engine, useValue: { call, on: () => () => undefined } },
        ],
      });
      const fixture = TestBed.createComponent(t.type);
      const el = fixture.nativeElement as HTMLElement;
      const show = async (inputs: Record<string, unknown>) => {
        for (const [k, v] of Object.entries(inputs)) fixture.componentRef.setInput(k, v);
        for (let i = 0; i < 4; i++) await fixture.whenStable();
      };
      const rows = () => el.querySelectorAll('table.data tbody tr').length;
      await show(t.first);
      [...el.querySelectorAll('button')]
        .find((b) => b.textContent!.trim().startsWith('Versions'))
        ?.click();
      await fixture.whenStable();
      await pickFilter(el, t.pick[0], t.pick[1], () => fixture.whenStable());
      expect(rows()).toBe(1);
      await show(t.next);
      expect(rows()).toBe(t.rows);
    });
  }
});
