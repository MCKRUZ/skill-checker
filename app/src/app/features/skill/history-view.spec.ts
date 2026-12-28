import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';
import { Make, SkillDetail } from '../../core/models';
import { filterText, pickFilter } from '../../shared/filters/filters.testing';
import { HistoryView } from './history-view';

function make(id: string, over: Partial<Make> = {}): Make {
  return {
    id,
    skill_id: 's1',
    maker: 'Claude',
    mode: 'improve',
    from_version_id: null,
    to_version_id: null,
    status: 'done',
    summary: id,
    error: '',
    cost_usd: null,
    started_at: '2026-12-01T00:00:00Z',
    finished_at: null,
    ...over,
  };
}

const MAKES = [
  make('Tightened the triggers', { to_version_id: 'v2', cost_usd: 12 }),
  make('Nothing to fix', { status: 'no_change', cost_usd: 0.4 }),
  make('Stopped', { status: 'error', error: 'Ran out of money', maker: 'Other' }),
];

async function setup() {
  const fixture = TestBed.createComponent(HistoryView);
  const skill = { id: 's1', versions: [], pipelines: [], makes: MAKES };
  fixture.componentRef.setInput('skill', skill as unknown as SkillDetail);
  const settle = () => fixture.whenStable();
  await settle();
  const el = fixture.nativeElement as HTMLElement;
  const did = () => [...el.querySelectorAll('td.summary')].map((n) => n.textContent!.trim());
  return { el, did, settle };
}

describe('the maker runs', () => {
  it('should filter by what came of a run, any new version counting as one result', async () => {
    const { el, did, settle } = await setup();
    await pickFilter(el, 'result', 'new version', settle);
    expect(did()).toEqual(['Tightened the triggers']);
  });

  it('should filter by cost in dollars, and by the error shown when a run failed', async () => {
    const { el, did, settle } = await setup();
    await pickFilter(el, 'cost', '1 or more', settle);
    expect(did()).toEqual(['Tightened the triggers']);
    el.querySelector<HTMLButtonElement>('.clear')!.click();
    await settle();
    await filterText(el, 'did', 'money', settle);
    expect(did()).toEqual(['Ran out of money']);
  });
});
